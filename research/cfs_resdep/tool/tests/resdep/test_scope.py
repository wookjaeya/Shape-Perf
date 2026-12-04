"""States that exist per instance of another resource type (model scoped_by), and pairs of callers of a
single-instance service state.

A subscription is a destination of one pipe: another application's subscription of the same message ID
does not satisfy a receive on this application's pipe, while any subscription satisfies a transmit,
which names no pipe."""

import json
import os
import unittest

import yaml

from fixture import ADDR, Case, I, LOAD, Mod, OUT, S, core_module
from test_integration import _model


def _scoped_model():
    m = yaml.safe_load(_model())
    m["resource_types"]["sb_route"]["scoped_by"] = {
        "resource": "sb_pipe", "states": ["subscribed"], "evidence": ["sb.c:20"]}
    return yaml.safe_dump(m, sort_keys=False)


def build(model_yaml):
    c = Case(model_yaml)
    for name, pipe in (("one", "ONE_PIPE"), ("two", "TWO_PIPE")):
        m = c.add(Mod(name))
        main = name.upper() + "_Main"
        m.fn(main)
        m.api(main, "CFE_SB_CreatePipe", {0: ADDR(f"@{name}_Data"), 2: S(pipe)}, id=f"{name}#pipe")
        handle = LOAD(f"@{name}_Data", frm=[OUT(f"{name}#pipe")])
        m.api(main, "CFE_SB_Subscribe", {0: I(0x0900), 1: handle}, id=f"{name}#sub")
        m.api(main, "CFE_SB_ReceiveBuffer", {0: ADDR(f"local:{main}:Buf"), 1: handle}, id=f"{name}#recv")
        m.api(main, "CFE_TBL_Register", {0: ADDR(f"@{name}_Tbl"), 1: S("Tbl")}, id=f"{name}#reg")
        c.app(f"{name}.so", main, name.upper())
    p = c.add(Mod("pub"))
    p.fn("PUB_Main")
    p.api("PUB_Main", "CFE_MSG_Init", {0: ADDR("@PUB_Data", {"field": 1}), 1: I(0x0900)}, id="pub#init")
    p.api("PUB_Main", "CFE_SB_TransmitMsg", {0: ADDR("@PUB_Data", {"field": 1})}, id="pub#send")
    c.app("pub.so", "PUB_Main", "PUB")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
    return c



def rows(rel, provider, consumer_prefix, state):
    return [r for r in rel if r["provider"] == provider and r["consumer"].startswith(consumer_prefix)
            and r.get("state") == state]


class ScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scoped = build(_scoped_model()).run()
        cls.plain = build(_model()).run()

    def test_other_pipe_subscription_does_not_provide_a_receive(self):
        rel = self.scoped["relations"]
        self.assertEqual(rows(rel, "one#sub", "two#recv+also0", "subscribed"), [])
        self.assertEqual(rows(rel, "two#sub", "one#recv+also0", "subscribed"), [])
        # without the model declaration the same pair is reported, which is the fault being fixed
        self.assertTrue(rows(self.plain["relations"], "one#sub", "two#recv+also0", "subscribed"))

    def test_own_subscription_is_a_same_actor_by_product(self):
        same = self.scoped["same_actor"]
        self.assertTrue(rows(same, "two#sub", "two#recv+also0", "subscribed"))

    def test_transmit_is_not_scoped(self):
        rel = self.scoped["relations"]
        for sub in ("one#sub", "two#sub"):
            r = rows(rel, sub, "pub#send", "subscribed")
            self.assertEqual(len(r), 1, sub)
            self.assertEqual(r[0]["level"], "resource_dependency")
            self.assertEqual(r[0]["checks"]["other_providers"], 1)

    def test_published_reaches_both_receivers(self):
        rel = self.scoped["relations"]
        for recv in ("one#recv+also0", "two#recv+also0"):
            self.assertTrue(rows(rel, "pub#send", recv, "published"), recv)

    def test_singleton_service_pairs_are_counted_not_written(self):
        rel = self.scoped["relations"]
        self.assertEqual([r for r in rel if r["resource"]["type"] == "tbl_service"
                          and r["level"] == "association"], [])
        with open(os.path.join(self.scoped["paths"]["out"], "infer_run.json")) as f:
            counts = json.load(f)["counts"]
        self.assertGreater(counts["singleton_associations_dropped"], 0)
        self.assertGreater(counts["scope_excluded_pairs"], 0)


if __name__ == "__main__":
    unittest.main()
