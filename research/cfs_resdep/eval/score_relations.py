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
    return provider, kind, key, consumer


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


def score(annotations, events, relations):
    sites = {}
    for event in events:
        event_id = event["id"]
        if event_id in sites:
            raise ValueError(f"repeated event id: {event_id}")
        sites[event_id] = site(event.get("actor"), event.get("loc"))
    predictions = set()
    rows_without_site = 0
    levels = Counter()
    for row in relations:
        level = row["level"]
        if level not in LEVELS:
            raise ValueError(f"unexpected relation level: {level}")
        levels[level] += 1
        if level not in DEPENDENCY_LEVELS:
            continue
        provider, consumer = sites[row["provider"]], sites[row["consumer"]]
        if not provider or not consumer:
            rows_without_site += 1
            continue
        if provider[0] == consumer[0]:
            raise ValueError("use relations.jsonl; same-actor dependency supplied")
        predictions.add(relation_key(provider, row["resource"], consumer))

    total = Counter()
    by_layer = {}
    by_resource_type = {}
    cases = []
    for key, row in annotations.items():
        emitted = key in predictions
        verdict = row["verdict"]
        if verdict == "undecided":
            result = "undecided_predicted" if emitted else "undecided_unpredicted"
        elif verdict == "dependency":
            result = "true_positive" if emitted else "false_negative"
        else:
            result = "false_positive" if emitted else "true_negative"
        total[result] += 1
        by_layer.setdefault(row["layer"], Counter())[result] += 1
        by_resource_type.setdefault(key[1], Counter())[result] += 1
        cases.append(dict(row, result=result))
    other = predictions.difference(annotations)
    return {"relation_rows_by_level": levels, "dependency_rows_without_site": rows_without_site,
            "unique_located_predictions": len(predictions), "on_annotated_pairs": summarize(total),
            "by_annotation_layer": {layer: summarize(c) for layer, c in by_layer.items()},
            "by_resource_type": {kind: summarize(c) for kind, c in by_resource_type.items()},
            "cases": cases,
            "unannotated_predictions": [describe(k) for k in sorted(other, key=json.dumps)]}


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
