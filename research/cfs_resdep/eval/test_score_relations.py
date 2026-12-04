"""Synthetic examples for the relation evaluator. No held-out labels are used."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import score_relations as scorer

P = ("P", "p.c", 10)
C = ("C", "c.c", 20)


def located(where):
    return {"actor": where[0], "file": where[1], "line": where[2]}


def annotation(key, verdict, layer="app-app", kind="R", provider=P, consumer=C):
    return {"provider": located(provider), "consumer": located(consumer),
            "resource": {"type": kind, "key": key}, "verdict": verdict,
            "evidence": "Synthetic test", "layer": layer}


def event(event_id, where, key="k", kind="R", alts=()):
    loc = {"file": where[1], "line": where[2]} if where[1] else None
    return {"id": event_id, "actor": where[0], "loc": loc,
            "resource": {"type": kind, "key": key, "alts": list(alts)}}


def relation(key, level="resource_dependency", provider="p", consumer="c", match="must", kind="R",
             layer="app-app"):
    return {"provider": provider, "consumer": consumer, "resource": {"type": kind, "key": key},
            "level": level, "match": match, "layer": layer, "activity": {"status": "off"}}


def write_jsonl(path, records):
    path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")


def read(rows):
    with tempfile.TemporaryDirectory() as tmp:
        write_jsonl(Path(tmp) / "annotations.jsonl", rows)
        return scorer.read_annotations(Path(tmp) / "annotations.jsonl")


def run_score(annotations, events, relations):
    return scorer.score(read(annotations), events, relations)


class RelationScores(unittest.TestCase):
    def test_pipeline_cli(self):
        keys = [str(i) for i in range(9)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verdicts = ["dependency", "no_dependency", "dependency", "undecided", "undecided",
                        "no_dependency", "dependency", "dependency", "dependency"]
            write_jsonl(root / "annotations.jsonl", [annotation(i, v) for i, v in enumerate(verdicts)])
            events = [
                event("p", ("P", "./p.c", 10), "0", alts=keys),
                event("p-task", P, "0", alts=keys),
                event("c", C, "0", alts=keys),
                event("unlocated", ("P", None, None), "0", alts=keys),
                # a model operation: it has a file name but no line
                {"id": "model", "actor": "P", "loc": {"file": "core object table", "line": None},
                 "resource": {"type": "R", "key": "0", "alts": keys}},
            ]
            predictions = [
                relation(0), relation(0, "required_candidate", provider="p-task"),
                relation(1), relation(2, "association"), relation(3),
                relation(5, "association"), relation(6, "unknown", provider=None),
                # 7 is predicted only as required_candidate; 8 only by a row without a call site
                relation(7, "required_candidate", provider="p-task"), relation(8, provider="model"),
                relation("0"),  # the same key as 0: one prediction
                relation(0, provider="c", consumer="p"),  # reverse direction is a different pair
                relation(0, provider="unlocated"),
                relation(0, "association", provider="p-task", consumer="p"),  # same actor, not a dependency
            ]
            write_jsonl(root / "events.jsonl", events)
            write_jsonl(root / "relations.jsonl", predictions)
            run = subprocess.run([sys.executable, scorer.__file__, str(root / "annotations.jsonl"), str(root)],
                                 text=True, capture_output=True, check=True)
        report = json.loads(run.stdout)
        self.assertEqual(report["dependency_rows_without_site"], 2)
        self.assertEqual(report["unique_located_predictions"], 5)
        self.assertEqual(len(report["unannotated_predictions"]), 1)
        metrics = report["on_annotated_pairs"]
        self.assertEqual(metrics["counts"], {
            "true_positive": 2, "false_positive": 1, "false_negative": 3, "true_negative": 1,
            "undecided_predicted": 1, "undecided_unpredicted": 1})
        self.assertEqual(report["by_annotation_layer"]["app-app"], metrics)
        self.assertEqual(report["by_resource_type"]["R"], metrics)
        self.assertEqual(metrics["precision_adjudicated"]["value"], 2 / 3)
        self.assertEqual(metrics["precision_lower"]["value"], 1 / 2)
        self.assertEqual(metrics["precision_upper"]["value"], 3 / 4)
        self.assertEqual(metrics["recall_adjudicated"]["value"], 2 / 5)
        self.assertEqual(metrics["recall_lower"]["value"], 1 / 3)
        self.assertEqual(metrics["recall_upper"]["value"], 1 / 2)
        self.assertEqual(report["annotations_without_event"]["count"], 0)

    def test_required_candidate_is_a_positive_prediction(self):
        events = [event("p", P), event("c", C)]
        report = run_score([annotation("k", "dependency")], events,
                           [relation("k", "required_candidate")])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"true_positive": 1})
        report = run_score([annotation("k", "dependency")], events, [relation("k", "association")])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"false_negative": 1})

    def test_layers_and_resource_types_are_separate(self):
        a, b = ("A", "a.c", 1), ("B", "b.c", 2)
        events = [event("p", P, "k"), event("c", C, "k"), event("a", a, "x", "S"), event("b", b, "x", "S")]
        annotations = [annotation("k", "dependency"),
                       annotation("x", "dependency", "core-app", "S", provider=a, consumer=b),
                       annotation("y", "no_dependency", "core-core", "S", provider=a, consumer=b)]
        report = run_score(annotations, events, [relation("k")])
        self.assertEqual(report["by_annotation_layer"]["app-app"]["counts"], {"true_positive": 1})
        self.assertEqual(report["by_annotation_layer"]["core-app"]["counts"], {"false_negative": 1})
        self.assertEqual(report["by_annotation_layer"]["core-core"]["counts"], {"not_testable": 1})
        self.assertEqual(report["by_resource_type"]["R"]["counts"], {"true_positive": 1})
        self.assertEqual(report["by_resource_type"]["S"]["counts"], {"false_negative": 1, "not_testable": 1})

    def test_same_site_in_two_actors(self):
        other = ("Q", "p.c", 10)
        events = [event("p", P), event("q", other), event("c", C)]
        annotations = [annotation("k", "dependency", provider=P),
                       annotation("k", "no_dependency", provider=other)]
        report = run_score(annotations, events, [relation("k", provider="q")])
        by_actor = {case["provider"]["actor"]: case["result"] for case in report["cases"]}
        self.assertEqual(by_actor, {"P": "false_negative", "Q": "false_positive"})

    def test_sites_need_actor_file_and_line(self):
        self.assertEqual(scorer.site("P", {"file": "./p.c", "line": 10}), P)
        for loc in (None, {"file": "p.c"}, {"file": "p.c", "line": None}, {"file": "p.c", "line": 0},
                    {"file": "p.c", "line": True}, {"file": "p.c", "line": "10"}, {"file": "", "line": 1}):
            self.assertIsNone(scorer.site("P", loc), loc)
        self.assertIsNone(scorer.site("", {"file": "p.c", "line": 1}))

    def test_annotation_needs_a_line_and_two_actors(self):
        for field, value in (("line", None), ("line", 0), ("line", "10"), ("actor", "C")):
            row = annotation("k", "dependency")
            if field == "line":
                row["provider"]["line"] = value
            else:
                row["provider"]["actor"] = value
            with self.assertRaisesRegex(ValueError, "two located sites with different actors"):
                read([row])
        row = annotation("k", "dependency")
        del row["provider"]["line"]
        with self.assertRaisesRegex(ValueError, "two located sites"):
            read([row])

    def test_same_actor_dependency_row_names_the_row(self):
        events = [event("p", P), event("p2", ("P", "p2.c", 3)), event("c", C)]
        relations = [relation("k"), relation("k", provider="p", consumer="p2")]
        with self.assertRaisesRegex(ValueError, "record 2: same-actor dependency row p -> p2"):
            run_score([annotation("k", "dependency")], events, relations)
        relations[1]["level"] = "association"
        run_score([annotation("k", "dependency")], events, relations)

    def test_same_actor_row_fails_the_cli_with_a_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_jsonl(root / "annotations.jsonl", [annotation("k", "dependency")])
            write_jsonl(root / "events.jsonl", [event("p", P), event("p2", ("P", "p2.c", 3))])
            write_jsonl(root / "relations.jsonl", [relation("k", consumer="p2")])
            run = subprocess.run([sys.executable, scorer.__file__, str(root / "annotations.jsonl"), str(root)],
                                 text=True, capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("same-actor dependency row p -> p2", run.stderr)

    def test_unknown_event_id_names_the_row(self):
        with self.assertRaisesRegex(ValueError, "record 1: consumer event nope is not in the events"):
            run_score([annotation("k", "dependency")], [event("p", P)], [relation("k", consumer="nope")])

    def test_negative_that_matches_no_event_is_not_a_true_negative(self):
        wrong = [("consumer line", {"consumer": ("C", "c.c", 21)}),
                 ("consumer actor", {"consumer": ("LIB", "c.c", 20)}),
                 ("provider file", {"provider": ("P", "q.c", 10)})]
        for name, sites in wrong:
            with self.subTest(name):
                events = [event("p", P), event("c", C)]
                report = run_score([annotation("k", "no_dependency", **sites)], events, [relation("k")])
                counts = report["on_annotated_pairs"]["counts"]
                self.assertEqual(counts, {"not_testable": 1})
                self.assertEqual(report["by_annotation_layer"]["app-app"]["counts"], counts)
                without = report["annotations_without_event"]
                self.assertEqual((without["count"], without["by_verdict"]), (1, {"no_dependency": 1}))
                self.assertEqual(without["annotations"][0]["result"], "not_testable")
                # the wrong prediction is still listed as unannotated, not hidden
                self.assertEqual(len(report["unannotated_predictions"]), 1)

    def test_negative_with_a_wrong_key_is_not_testable(self):
        events = [event("p", P), event("c", C)]
        report = run_score([annotation("other", "no_dependency")], events, [relation("k")])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"not_testable": 1})
        self.assertEqual(report["annotations_without_event"]["annotations"][0]["event_match"],
                         {"provider": "site_only", "consumer": "site_only"})

    def test_negative_that_matches_events_is_a_true_negative(self):
        events = [event("p", P, "k", alts=["k", "alt"]), event("c", C, "alt")]
        report = run_score([annotation("alt", "no_dependency")], events, [])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"true_negative": 1})
        self.assertEqual(report["annotations_without_event"]["count"], 0)

    def test_dependency_and_undecided_without_event_are_listed_and_keep_their_result(self):
        events = [event("p", P), event("c", C, key=None)]  # the consumer key is unresolved
        report = run_score([annotation("k", "dependency"), annotation("j", "undecided")], events, [])
        self.assertEqual(report["on_annotated_pairs"]["counts"],
                         {"false_negative": 1, "undecided_unpredicted": 1})
        without = report["annotations_without_event"]
        self.assertEqual(without["count"], 2)
        self.assertEqual(without["annotations"][0]["event_match"], {"provider": "match", "consumer": "site_only"})

    def test_keys_are_compared_as_strings(self):
        events = [event("p", P, "2048"), event("c", C, "2048")]
        report = run_score([annotation(2048, "dependency")], events, [relation("2048")])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"true_positive": 1})
        report = run_score([annotation("2048", "no_dependency")], events, [relation(2048)])
        self.assertEqual(report["on_annotated_pairs"]["counts"], {"false_positive": 1})
        with self.assertRaisesRegex(ValueError, "repeated annotation"):
            read([annotation(1, "dependency"), annotation("1", "no_dependency")])

    def test_match_classes_are_reported_separately(self):
        alternatives = ["a", "b", "c"]
        events = [event("p", P, "a", alts=alternatives), event("c", C, "a", alts=alternatives),
                  event("p2", ("P", "p.c", 30), "m"), event("c2", ("C", "c.c", 40), "m")]
        annotations = [annotation("a", "dependency"), annotation("b", "no_dependency"),
                       annotation("m", "dependency", provider=("P", "p.c", 30), consumer=("C", "c.c", 40))]
        relations = [relation(key, match="may") for key in alternatives]
        relations += [relation("m", provider="p2", consumer="c2", match="may"),
                      relation("m", provider="p2", consumer="c2", match="must")]
        report = run_score(annotations, events, relations)
        self.assertEqual(report["by_prediction_match"]["may"], {
            "located_predictions": 3, "unannotated": 1, "true_positive": 1, "false_positive": 1,
            "undecided_predicted": 0, "precision_adjudicated": {"numerator": 1, "denominator": 2, "value": 1 / 2}})
        # a prediction supported by a must row and a may row counts as must
        self.assertEqual(report["by_prediction_match"]["must"]["true_positive"], 1)
        self.assertEqual(report["by_prediction_match"]["must"]["precision_adjudicated"]["value"], 1.0)
        self.assertEqual({row["match"] for row in report["unannotated_predictions"]}, {"may"})
        self.assertEqual({case["prediction_match"] for case in report["cases"]}, {"may", "must"})

    def test_alternatives_that_are_not_annotated_do_not_change_precision(self):
        events = [event("p", P, "a", alts=["a", "b", "c", "d"]), event("c", C, "a", alts=["a", "b", "c", "d"])]
        one = run_score([annotation("a", "dependency")], events, [relation("a", match="may")])
        many = run_score([annotation("a", "dependency")], events,
                         [relation(key, match="may") for key in "abcd"])
        self.assertEqual(one["on_annotated_pairs"]["precision_adjudicated"],
                         many["on_annotated_pairs"]["precision_adjudicated"])
        self.assertEqual(many["by_prediction_match"]["may"]["unannotated"], 3)

    def test_rows_with_and_without_a_site_are_counted_per_layer(self):
        events = [event("p", P), event("c", C), {"id": "model", "actor": "P", "loc": None,
                                                 "resource": {"type": "R", "key": "k", "alts": []}}]
        relations = [relation("k"), relation("k", provider="model", layer="core-core"),
                     relation("k", provider="model", layer="core-core"),
                     relation("k", provider="model", layer="core-app"),
                     relation("k", "association", layer="core-core")]
        report = run_score([annotation("k", "dependency")], events, relations)
        self.assertEqual(report["dependency_rows_without_site"], 3)
        self.assertEqual(report["dependency_rows_by_layer"], {
            "app-app": {"located": 1, "without_site": 0, "annotatable": True},
            "core-app": {"located": 0, "without_site": 1, "annotatable": False},
            "core-core": {"located": 0, "without_site": 2, "annotatable": False}})

    def test_zero_denominators(self):
        metrics = scorer.summarize(scorer.Counter(true_negative=1))
        self.assertIsNone(metrics["precision_adjudicated"]["value"])
        self.assertIsNone(metrics["recall_adjudicated"]["value"])

    def test_duplicate_annotations_fail(self):
        with self.assertRaisesRegex(ValueError, "repeated annotation"):
            read([annotation(1, "dependency"), annotation(1, "no_dependency")])


if __name__ == "__main__":
    unittest.main()
