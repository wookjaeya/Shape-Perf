import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import reading_sheet as R  # noqa: E402

MODEL = os.path.join(os.path.dirname(HERE), "model", "cfs-v7.0.1")


def ev(i, actor, file=None, line=None, **more):
    e = {"id": i, "actor": actor, "module": actor.lower(), "loc": {"file": file, "line": line} if file else None}
    e.update(more)
    return e


def rel(p, c, key, state, layer="core-app", level="resource_dependency", rtype="sb_service"):
    return {"provider": p, "consumer": c, "resource": {"type": rtype, "key": key}, "state": state, "level": level,
            "layer": layer, "checks": {}, "activity": {"status": "ungated"}}


class ReadingSheetTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        events = [
            ev("model:sb_task_init", "CFE_SB", non_api_op="sb_task_init", effect="api", op="update"),
            ev("a#1", "A", "apps/a/a.c", 10, api="CFE_SB_CreatePipe"),
            ev("a#2", "A", "apps/a/a.c", 20, api="CFE_SB_TransmitMsg"),
            ev("b#1", "B", "apps/b/b.c", 5, api="CFE_SB_Subscribe"),
            ev("b#1+tx0", "B", "apps/b/b.c", 5, api="CFE_SB_Subscribe", effect="side_effects[0]",
               transmit={"message": "sb_subscription_report", "transmit_calls": ["sb#17"]}),
        ]
        relations = [
            rel("model:sb_task_init", "a#1", "CFE_SB", "ready"),
            rel("model:sb_task_init", "a#1", "CFE_SB", "other"),      # same unit, another state
            rel("model:sb_task_init", "a#2", "CFE_SB", "ready"),
            rel("b#1", "a#2", "2048", "subscribed", layer="app-app", rtype="sb_route"),
            rel("b#1+tx0", "a#1", "2062", "published", layer="app-app", rtype="sb_route"),
            rel("b#1", "a#2", "2049", "subscribed", layer="app-app", level="association", rtype="sb_route"),
        ]
        for name, rows in (("events.jsonl", events), ("relations.jsonl", relations)):
            R.write_jsonl(os.path.join(self.dir, name), rows)

    def test_units(self):
        units, summary = R.make_units(self.dir, MODEL)
        self.assertEqual((summary["units"], summary["rows"]), (4, 5))
        init = [u for u in units if u["provider"]["event"] == "model:sb_task_init"]
        self.assertEqual(sorted(u["rows"] for u in init), [1, 2])
        two = [u for u in init if u["rows"] == 2][0]
        self.assertEqual(sorted(two["states"]), ["other", "ready"])
        self.assertEqual(two["stratum"], "core-app/sb_task_init")
        self.assertIsNone(two["provider"]["line"])
        self.assertTrue(any("cfe_sb_task.c" in e for e in two["provider"]["evidence"]))
        tx = [u for u in units if u["provider"]["event"] == "b#1+tx0"][0]
        self.assertEqual(tx["stratum"], "app-app/side_transmit")
        self.assertTrue(tx["provider"]["side_transmit"])
        self.assertTrue(tx["provider"]["evidence"])
        self.assertEqual(summary["units_without_evidence"], 0)

    def test_sample_is_reproducible(self):
        units = [{"id": "%03d" % i, "stratum": "s/big" if i < 20 else "s/small"} for i in range(23)]
        a, plan = R.sample_units(units, 7, 5, 3)
        b, _ = R.sample_units(units, 7, 5, 3)
        self.assertEqual([u["id"] for u in a], [u["id"] for u in b])
        self.assertEqual(plan, {"s/big": {"population": 20, "sampled": 5}, "s/small": {"population": 3, "sampled": 3}})

    def test_score(self):
        units = [{"id": str(i), "stratum": "x" if i < 10 else "y"} for i in range(40)]
        sample = [dict(units[0], verdict="dependency"), dict(units[1], verdict="dependency"),
                  dict(units[2], verdict="no_dependency"), dict(units[3], verdict="undecided"),
                  dict(units[10], verdict="dependency"), dict(units[11], verdict=None)]
        res = R.score(sample, units)
        x, y = res["strata"]["x"], res["strata"]["y"]
        self.assertEqual((x["precision"], x["lower"], x["upper"]), (round(2 / 3, 4), 0.5, 0.75))
        self.assertEqual((y["read"], y["not_read"], y["precision"]), (1, 1, 1.0))
        # weighted by the population of the strata: 10 units of x, 30 of y
        self.assertEqual(res["overall"]["weighted_precision"], round((10 * 2 / 3 + 30 * 1.0) / 40, 4))
        with self.assertRaises(SystemExit):
            R.score([dict(units[0], verdict="yes")], units)


if __name__ == "__main__":
    unittest.main()
