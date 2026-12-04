"""Synthetic examples for the relation evaluator. No held-out labels are used."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import score_relations as scorer


def annotation(key, verdict):
    return {"provider": {"actor": "P", "file": "p.c", "line": 10},
            "consumer": {"actor": "C", "file": "c.c", "line": 20},
            "resource": {"type": "R", "key": key}, "verdict": verdict,
            "evidence": "Synthetic test", "layer": "app-app"}


def relation(key, level="resource_dependency", provider="p", consumer="c"):
    return {"provider": provider, "consumer": consumer, "resource": {"type": "R", "key": key},
            "level": level, "activity": {"status": "off"}}


def write_jsonl(path, records):
    path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")


class RelationScores(unittest.TestCase):
    def test_pipeline_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verdicts = ["dependency", "no_dependency", "dependency", "undecided", "undecided",
                        "no_dependency", "dependency"]
            write_jsonl(root / "annotations.jsonl", [annotation(i, v) for i, v in enumerate(verdicts)])
            events = [
                {"id": "p", "actor": "P", "loc": {"file": "./p.c", "line": 10}},
                {"id": "p-task", "actor": "P", "loc": {"file": "./p.c", "line": 10}},
                {"id": "c", "actor": "C", "loc": {"file": "c.c", "line": 20}},
                {"id": "unlocated", "actor": "P", "loc": None},
            ]
            predictions = [relation(0), relation(0, "required_candidate", provider="p-task"),
                           relation(1), relation(2, "association"), relation(3),
                           relation(5, "association"), relation(6, "unknown", provider=None),
                           relation("0"), relation(0, provider="c", consumer="p"),
                           relation(0, provider="unlocated")]
            write_jsonl(root / "events.jsonl", events)
            write_jsonl(root / "relations.jsonl", predictions)
            run = subprocess.run([sys.executable, scorer.__file__, str(root / "annotations.jsonl"), str(root)],
                                 text=True, capture_output=True, check=True)
        report = json.loads(run.stdout)
        self.assertEqual(report["dependency_rows_without_site"], 1)
        self.assertEqual(report["unique_located_predictions"], 5)
        self.assertEqual(len(report["unannotated_predictions"]), 2)
        metrics = report["on_annotated_pairs"]
        self.assertEqual(metrics["counts"], {
            "true_positive": 1, "false_positive": 1, "false_negative": 2, "true_negative": 1,
            "undecided_predicted": 1, "undecided_unpredicted": 1})
        self.assertEqual(report["by_annotation_layer"]["app-app"], metrics)
        self.assertEqual(report["by_resource_type"]["R"], metrics)
        self.assertEqual(metrics["precision_adjudicated"]["value"], 1 / 2)
        self.assertEqual(metrics["precision_lower"]["value"], 1 / 3)
        self.assertEqual(metrics["precision_upper"]["value"], 2 / 3)
        self.assertEqual(metrics["recall_adjudicated"]["value"], 1 / 3)
        self.assertEqual(metrics["recall_lower"]["value"], 1 / 4)
        self.assertEqual(metrics["recall_upper"]["value"], 1 / 2)

    def test_zero_denominators(self):
        metrics = scorer.summarize(scorer.Counter(true_negative=1))
        self.assertIsNone(metrics["precision_adjudicated"]["value"])
        self.assertIsNone(metrics["recall_adjudicated"]["value"])

    def test_duplicate_annotations_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "annotations.jsonl"
            write_jsonl(path, [annotation(1, "dependency"), annotation(1, "no_dependency")])
            with self.assertRaisesRegex(ValueError, "repeated annotation"):
                scorer.read_annotations(path)


if __name__ == "__main__":
    unittest.main()
