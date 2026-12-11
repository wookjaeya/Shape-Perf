"""Score structural dependencies on a pre-annotated set of directed relations."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tool"))
from resdep import LEVELS
from resdep.report import DEPENDENCY_LEVELS
from resdep.util import ResdepError, read_jsonl


def site(actor, loc):
    if not isinstance(loc, dict) or not isinstance(actor, str) or not actor:
        return None
    path, line = loc.get("file"), loc.get("line")
    if not isinstance(path, str) or not path or type(line) is not int or line < 1:
        return None
    return actor, path.removeprefix("./"), line


def relation_key(provider, resource, consumer):
    kind, key = resource["type"], resource["key"]
    if not isinstance(kind, str) or not kind or type(key) not in (int, str):
        raise ValueError("resource needs a type and a string or integer key")
    # Keys are compared as strings: 2048 and "2048" are the same key (the tool writes sb_route keys as strings).
    return provider, kind, str(key), consumer


def describe(key):
    provider, kind, value, consumer = key
    fields = ("actor", "file", "line")
    return {"provider": dict(zip(fields, provider)), "resource": {"type": kind, "key": value},
            "consumer": dict(zip(fields, consumer))}


def read_annotations(path):
    annotations = {}
    for i, row in enumerate(read_jsonl(path), 1):
        if not isinstance(row, dict):
            raise ValueError(f"{path}, record {i}: expected an annotation object")
        provider = site(row["provider"]["actor"], row["provider"])
        consumer = site(row["consumer"]["actor"], row["consumer"])
        if not provider or not consumer or provider[0] == consumer[0]:
            raise ValueError(f"{path}, record {i}: need two located sites with different actors")
        key = relation_key(provider, row["resource"], consumer)
        if key in annotations:
            raise ValueError(f"{path}, record {i}: repeated annotation for {key}")
        if row["verdict"] not in ("dependency", "no_dependency", "undecided"):
            raise ValueError(f"{path}, record {i}: invalid verdict")
        if row["layer"] not in ("app-app", "core-app", "core-core", "other"):
            raise ValueError(f"{path}, record {i}: invalid layer")
        if not isinstance(row.get("evidence"), str) or not row["evidence"].strip():
            raise ValueError(f"{path}, record {i}: record the reason for the verdict")
        annotations[key] = row
    if not annotations:
        raise ValueError(f"{path}: no annotations")
    return annotations


def summarize(counts):
    tp, fp = counts["true_positive"], counts["false_positive"]
    fn = counts["false_negative"]
    pending_hit, pending_miss = counts["undecided_predicted"], counts["undecided_unpredicted"]

    def ratio(n, d):
        return {"numerator": n, "denominator": d, "value": n / d if d else None}

    return {
        "counts": dict(counts),
        "precision_adjudicated": ratio(tp, tp + fp),
        "recall_adjudicated": ratio(tp, tp + fn),
        # Range over assignments of pending labels within the annotated pairs.
        "precision_lower": ratio(tp, tp + fp + pending_hit),
        "precision_upper": ratio(tp + pending_hit, tp + fp + pending_hit),
        "recall_lower": ratio(tp, tp + fn + pending_miss),
        "recall_upper": ratio(tp + pending_hit, tp + pending_hit + fn),
    }


MATCH_CLASSES = ("must", "may")


def match_class(matches):
    """Class of one prediction: "must" when any row that supports it is a must-match, else "may"."""
    for name in MATCH_CLASSES:
        if name in matches:
            return name
    return "unspecified"


def index_events(events):
    """Event id -> site, the sites that have an event, and (site, type, key) for every key an event can carry."""
    sites, event_sites, keyed = {}, set(), set()
    for event in events:
        event_id = event["id"]
        if event_id in sites:
            raise ValueError(f"repeated event id: {event_id}")
        where = sites[event_id] = site(event.get("actor"), event.get("loc"))
        resource = event.get("resource")
        if not where or not isinstance(resource, dict) or not isinstance(resource.get("type"), str):
            continue
        event_sites.add(where)
        alternatives = resource.get("alts")
        for key in [resource.get("key"), *(alternatives if isinstance(alternatives, list) else [])]:
            if type(key) in (int, str):
                keyed.add((where, resource["type"], str(key)))
    return sites, event_sites, keyed


def event_match(where, kind, value, event_sites, keyed):
    """"match": an event at the site carries the key; "site_only": the site has events but none with this key."""
    if (where, kind, value) in keyed:
        return "match"
    return "site_only" if where in event_sites else "none"


def score(annotations, events, relations):
    sites, event_sites, keyed = index_events(events)
    predictions = {}
    rows_without_site = 0
    levels = Counter()
    layer_rows = {}
    for number, row in enumerate(relations, 1):
        level = row["level"]
        if level not in LEVELS:
            raise ValueError(f"relations record {number}: unexpected relation level: {level}")
        levels[level] += 1
        if level not in DEPENDENCY_LEVELS:
            continue
        for end in ("provider", "consumer"):
            if row[end] not in sites:
                raise ValueError(f"relations record {number}: {end} event {row[end]} is not in the events")
        provider, consumer = sites[row["provider"]], sites[row["consumer"]]
        layer = layer_rows.setdefault(row.get("layer"), Counter())
        if not provider or not consumer:
            rows_without_site += 1
            layer["without_site"] += 1
            continue
        layer["located"] += 1
        if provider[0] == consumer[0]:
            raise ValueError(f"relations record {number}: same-actor dependency row {row['provider']} -> "
                             f"{row['consumer']} (actor {provider[0]}, {level}); score the pipeline's "
                             "relations.jsonl, which has none")
        predictions.setdefault(relation_key(provider, row["resource"], consumer), set()).add(row.get("match"))
    classes = {key: match_class(matches) for key, matches in predictions.items()}

    total = Counter()
    by_layer = {}
    by_resource_type = {}
    by_class = {name: Counter() for name in (*MATCH_CLASSES, "unspecified")}
    cases = []
    without_event = []
    for key, row in annotations.items():
        provider, kind, value, consumer = key
        ends = {"provider": event_match(provider, kind, value, event_sites, keyed),
                "consumer": event_match(consumer, kind, value, event_sites, keyed)}
        emitted = key in predictions
        testable = emitted or all(state == "match" for state in ends.values())
        verdict = row["verdict"]
        if verdict == "undecided":
            result = "undecided_predicted" if emitted else "undecided_unpredicted"
        elif verdict == "dependency":
            result = "true_positive" if emitted else "false_negative"
        elif emitted:
            result = "false_positive"
        else:
            # A negative that matches no event says nothing about the tool.
            result = "true_negative" if testable else "not_testable"
        total[result] += 1
        by_layer.setdefault(row["layer"], Counter())[result] += 1
        by_resource_type.setdefault(kind, Counter())[result] += 1
        case = dict(row, result=result, event_match=ends)
        if emitted:
            by_class[classes[key]][result] += 1
            case["prediction_match"] = classes[key]
        if not testable:
            without_event.append(dict(describe(key), verdict=verdict, layer=row["layer"], result=result,
                                      event_match=ends))
        cases.append(case)
    other = set(predictions).difference(annotations)
    for key in other:
        by_class[classes[key]]["unannotated"] += 1
    match_report = {}
    for name, counts in by_class.items():
        located = sum(1 for key in predictions if classes[key] == name)
        if not located:
            continue
        tp, fp = counts["true_positive"], counts["false_positive"]
        match_report[name] = {
            "located_predictions": located, "unannotated": counts["unannotated"],
            "true_positive": tp, "false_positive": fp, "undecided_predicted": counts["undecided_predicted"],
            "precision_adjudicated": {"numerator": tp, "denominator": tp + fp,
                                      "value": tp / (tp + fp) if tp + fp else None}}
    layers = {}
    for layer, counts in sorted(layer_rows.items(), key=lambda item: str(item[0])):
        layers[str(layer)] = {"located": counts["located"], "without_site": counts["without_site"],
                              "annotatable": counts["located"] > 0}
    return {"relation_rows_by_level": levels, "dependency_rows_without_site": rows_without_site,
            "dependency_rows_by_layer": layers,
            "unique_located_predictions": len(predictions), "on_annotated_pairs": summarize(total),
            "by_annotation_layer": {layer: summarize(c) for layer, c in by_layer.items()},
            "by_resource_type": {kind: summarize(c) for kind, c in by_resource_type.items()},
            "by_prediction_match": match_report,
            "annotations_without_event": {
                "count": len(without_event),
                "by_verdict": dict(Counter(item["verdict"] for item in without_event)),
                "annotations": without_event},
            "cases": cases,
            "unannotated_predictions": [dict(describe(k), match=classes[k])
                                        for k in sorted(other, key=json.dumps)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path, help="blinded reviewer JSON Lines")
    parser.add_argument("pipeline", type=Path, help="directory with events.jsonl and relations.jsonl")
    args = parser.parse_args()
    try:
        report = score(read_annotations(args.annotations), read_jsonl(args.pipeline / "events.jsonl"),
                       read_jsonl(args.pipeline / "relations.jsonl"))
    except (ResdepError, ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
