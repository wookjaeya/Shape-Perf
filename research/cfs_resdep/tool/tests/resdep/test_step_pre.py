"""What a step of the start-up sequence needs before it is taken (design.md 3.14): the model's steps[].pre with the
key {created_before_step: true}. The tool makes one event per instance that the actions before the step create (read
from the build), so an application's RUNNING provides the step that the waits of other applications need."""

import unittest

from test_start_order import MODEL, build, ev, rel, run

from resdep.model import Model

STEP5 = "          - {key: 5, when: applications running, evidence: [\"cfe/es.c:1\"]}\n"
STEP5_PRE = """          - key: 5
            when: applications running
            evidence: ["cfe/es.c:1"]
            pre:
              resource: es_app
              op: use
              key: {created_before_step: true}
              states: [running]
              on_unmet_pre:
                running: {effect: goes on after a timeout, tolerated: true, evidence: ["cfe/es.c:1"]}
              evidence: ["cfe/es.c:1"]
"""
assert STEP5 in MODEL
MODEL_PRE = MODEL.replace(STEP5, STEP5_PRE)


class StepPreEventsTest(unittest.TestCase):
    def test_one_event_per_instance_created_before_the_step(self):
        out = run(build(model=MODEL_PRE))
        pre = sorted(e["id"] for e in out["events"] if e.get("effect") == "steps[5].pre")
        self.assertEqual(pre, ["step:5:es_main_start+pre:APPX", "step:5:es_main_start+pre:CFE_A",
                               "step:5:es_main_start+pre:CFE_B", "step:5:es_main_start+pre:CFE_ES"])
        e = ev(out, "step:5:es_main_start+pre:APPX")
        self.assertEqual((e["resource"]["type"], e["resource"]["resolution"], e["op"], e["actor"]),
                         ("es_app", "must", "use", "CFE_ES"))
        step = ev(out, "step:5:es_main_start")["start_position"]
        self.assertEqual((e["start_position"]["from"], e["start_position"]["to"]), (step["from"], step["to"]))
        import json
        import os
        with open(os.path.join(out["paths"]["out"], "run.json")) as fh:
            self.assertEqual(json.load(fh)["start_order"]["step_pre"]["events"], 4)

    def test_without_pre_there_is_no_such_event(self):
        out = run(build())
        self.assertFalse([e for e in out["events"] if (e.get("effect") or "").startswith("steps[")])


class StepPreRelationTest(unittest.TestCase):
    def test_the_running_of_an_application_provides_the_step(self):
        out = run(build(model=MODEL_PRE))
        r = rel(out, "appx#wait5+also0", "step:5:es_main_start+pre:APPX")
        self.assertEqual((r["state"], r["level"], r["layer"]), ("running", "resource_dependency", "core-app"))
        self.assertTrue(r["checks"]["unmet_pre_tolerated"])
        self.assertIn("unmet_pre_tolerated", r["checks"]["not_required_because"])
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "may_run_before")
        # the chain goes on: the step provides the wait of the application
        self.assertEqual(rel(out, "step:5:es_main_start", "appx#wait5")["state"], "reached")

    def test_a_core_application_is_running_before_the_step(self):
        out = run(build(model=MODEL_PRE))
        r = rel(out, "a#wait+also0", "step:5:es_main_start+pre:CFE_A")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_after")
        self.assertIn("ordered_by_start_up", r["checks"]["not_required_because"])


class StepPreModelCheckTest(unittest.TestCase):
    def check(self, text):
        import os
        import tempfile
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "m.yaml"), "w") as fh:
            fh.write(text)
        m = Model.load(d, strict=False)
        m.check()
        return m.errors

    def test_the_form_is_checked(self):
        self.assertEqual(self.check(MODEL_PRE), [])
        bad_key = MODEL_PRE.replace("key: {created_before_step: true}", "key: every application")
        self.assertTrue([e for e in self.check(bad_key) if "created_before_step" in e])
        bad_state = MODEL_PRE.replace("states: [running]\n              on_unmet_pre:",
                                      "states: [stopped]\n              on_unmet_pre:")
        self.assertTrue([e for e in self.check(bad_state) if "state 'stopped'" in e])
        no_tol = MODEL_PRE.replace("tolerated: true, evidence", "evidence")
        self.assertTrue([e for e in self.check(no_tol) if "needs tolerated" in e])


if __name__ == "__main__":
    unittest.main()
