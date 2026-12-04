import unittest
from types import SimpleNamespace

from fixture import ADDR, F, I, LOAD, OUT, RET, S, Case, Mod, core_module

RETRY = {"used": True, "tests": [{"op": "eq", "rhs": I(0)}], "returned": False}


def build():
    c = Case()
    a = c.add(Mod("alpha"))
    a.fn("ALPHA_Main").fn("ALPHA_Child")
    a.api("ALPHA_Main", "CFE_TBL_Register", {0: ADDR("@A", F(0)), 1: S("Tbl")}, id="alpha#reg")
    a.api("ALPHA_Main", "CFE_TBL_Unregister", {0: LOAD("@A", F(0), frm=[OUT("alpha#reg")])}, id="alpha#unreg")
    a.api("ALPHA_Main", "OS_QueueCreate", {0: ADDR("@Q"), 1: S("SHAREDQ")}, id="alpha#q")
    a.api("ALPHA_Main", "OS_QueueCreate", {0: ADDR("@Q"), 1: S("BOOT_QUEUE")}, id="alpha#boot")
    a.api("ALPHA_Main", "CFE_MSG_Init", {0: ADDR("@A", F(2)), 1: I(0x0883)}, id="alpha#init")
    a.api("ALPHA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@A", F(2))}, id="alpha#send")
    a.api("ALPHA_Main", "CFE_ES_CreateChildTask", {0: ADDR("@T"), 1: S("ACHILD"), 2: {"k": "fn", "v": "ALPHA_Child"}},
          id="alpha#mkchild")
    # inside one actor: a classic race, not a result
    a.api("ALPHA_Child", "CFE_TBL_Share", {0: ADDR("@A", F(5)), 1: S("ALPHA.Tbl")}, id="alpha#selfshare")

    b = c.add(Mod("beta"))
    b.fn("BETA_Main")
    b.api("BETA_Main", "CFE_TBL_Share", {0: ADDR("@B"), 1: S("ALPHA.Tbl")}, id="beta#share")
    b.api("BETA_Main", "OS_QueueGetIdByName", {0: ADDR("@B"), 1: S("SHAREDQ")}, id="beta#qget")
    b.api("BETA_Main", "OS_QueueGetIdByName", {0: ADDR("@B"), 1: S("BOOT_QUEUE")}, id="beta#boot")
    b.api("BETA_Main", "CFE_SB_CreatePipe", {0: ADDR("@B", F(1)), 2: S("BPIPE")}, id="beta#pipe")
    b.api("BETA_Main", "CFE_SB_Subscribe", {0: I(0x0883), 1: LOAD("@B", F(1), frm=[OUT("beta#pipe")])},
          id="beta#sub")
    b.api("BETA_Main", "CFE_TBL_Share", {0: ADDR("@B"), 1: S("NOBODY.Tbl")}, id="beta#none")

    g = c.add(Mod("gamma"))
    g.fn("GAMMA_Main")
    g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("@G"), 1: S("ALPHA.Tbl")}, in_loop=True, result=RETRY,
          id="gamma#retry")
    g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("@G"), 1: RET("GAMMA_Name")}, id="gamma#unknown")

    d = c.add(Mod("delta"))
    d.fn("DELTA_Main")
    d.api("DELTA_Main", "OS_QueueCreate", {0: ADDR("@D"), 1: S("SHAREDQ")}, id="delta#q")

    # a module of the build that the startup script does not start
    e = c.add(Mod("eps"))
    e.fn("EPS_Main")
    e.api("EPS_Main", "OS_QueueCreate", {0: ADDR("@E"), 1: S("ORPHANQ")}, id="eps#q")
    e.api("EPS_Main", "OS_QueueCreate", {0: ADDR("@E"), 1: S("SHAREDQ")}, id="eps#q2")
    b.api("BETA_Main", "OS_QueueGetIdByName", {0: ADDR("@B"), 1: S("ORPHANQ")}, id="beta#orphan")

    c.add(core_module("tblsvc", "CFE_TBL", "CFE_TBL_TaskMain"), kind="core")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
    for n in ("alpha", "beta", "gamma", "delta"):
        c.app(n, n.upper() + "_Main", n.upper())
    return c


class InferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = build().run()
        cls.rel = cls.out["relations"]

    def find(self, provider, consumer, rows=None):
        rows = self.rel if rows is None else rows
        return [r for r in rows if r["provider"] == provider and r["consumer"] == consumer]

    def test_required_candidate(self):
        r, = self.find("alpha#reg", "beta#share")
        self.assertEqual((r["level"], r["state"], r["match"], r["layer"]),
                         ("required_candidate", "registered", "must", "app-app"))
        ch = r["checks"]
        self.assertEqual((ch["initial_state_satisfies"], ch["other_providers"], ch["unmet_pre_tolerated"],
                          ch["consumer_on_failure"]), (False, 0, False, "unknown"))

    def test_removals_attached(self):
        r, = self.find("alpha#reg", "beta#share")
        self.assertEqual(r["removals"], ["alpha#unreg"])
        self.assertTrue(r["checks"]["state_can_be_removed"])
        self.assertEqual(r["checks"]["removed_by_non_api_ops"], ["tbl_cleanup_app"])

    def test_retry_demotes(self):
        r, = self.find("alpha#reg", "gamma#retry")
        self.assertEqual(r["level"], "resource_dependency")
        self.assertEqual(r["checks"]["consumer_on_failure"], "retries")
        self.assertEqual(r["checks"]["not_required_because"], ["consumer_retries"])

    def test_other_provider_demotes(self):
        rows = [r for r in self.rel if r["consumer"] == "beta#qget"]
        self.assertEqual(sorted(r["provider"] for r in rows), ["alpha#q", "delta#q"])
        for r in rows:
            self.assertEqual(r["level"], "resource_dependency")
            self.assertEqual(r["checks"]["other_providers"], 1)
            self.assertIn("other_providers", r["checks"]["not_required_because"])

    def test_initial_state_demotes(self):
        r, = self.find("alpha#boot", "beta#boot")
        self.assertTrue(r["checks"]["initial_state_satisfies"])
        self.assertEqual(r["level"], "resource_dependency")

    def test_tolerated_precondition_demotes(self):
        r, = self.find("beta#sub", "alpha#send")
        self.assertEqual((r["level"], r["state"]), ("resource_dependency", "subscribed"))
        self.assertTrue(r["checks"]["unmet_pre_tolerated"])

    def test_association(self):
        rows = self.find("beta#share", "gamma#retry") + self.find("gamma#retry", "beta#share")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["level"], rows[0]["state"]), ("association", None))

    def test_unknown_consumer(self):
        rows = [r for r in self.rel if r["consumer"] == "gamma#unknown"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["level"], r["provider"]), ("unknown", None))
        self.assertIn("run-time value", r["why_unknown"])
        self.assertEqual(r["checks"]["candidate_providers"], 1)

    def test_same_actor_is_a_by_product(self):
        self.assertEqual(self.find("alpha#reg", "alpha#selfshare"), [])
        r, = self.find("alpha#reg", "alpha#selfshare", self.out["same_actor"])
        self.assertEqual(r["layer"], "same-app")
        self.assertFalse(r["same_task"])
        for x in self.rel:
            self.assertNotEqual(x.get("provider_actor"), x.get("consumer_actor") or "-")

    def test_unprovided(self):
        u = [x for x in self.out["unprovided"] if x["consumer"] == "beta#none"]
        self.assertEqual(len(u), 1)
        self.assertEqual((u[0]["state"], u[0]["resource"]["key"]), ("registered", "NOBODY.Tbl"))
        self.assertFalse(any(x["consumer"] == "beta#share" for x in self.out["unprovided"]))

    def test_unprovided_rows_have_a_kind(self):
        u, = [x for x in self.out["unprovided"] if x["consumer"] == "beta#none"]
        self.assertEqual((u["kind"], u["providers"]), ("no_provider", []))

    def test_provider_without_an_actor(self):
        # EPS is built but the startup script does not start it: its create forms no relation, and the
        # consumer is not silently taken as provided for
        ev, = [e for e in self.out["events"] if e["id"] == "eps#q"]
        self.assertIsNone(ev["actor"])
        self.assertEqual([r for r in self.rel if "eps#q" in (r["provider"], r["consumer"])], [])
        u, = [x for x in self.out["unprovided"] if x["consumer"] == "beta#orphan"]
        self.assertEqual((u["kind"], u["providers"], u["providers_without_actor"], u["state"]),
                         ("providers_without_actor", ["eps#q"], 1, "created"))
        # the reason says what the tool found, not that the code is not run
        self.assertIn("the tool found no actor", u["reason"])
        self.assertNotIn("no actor of the configuration runs", u["reason"])
        ctx, = u["provider_contexts"]
        self.assertEqual((ctx["event"], ctx["function"]), ("eps#q", ev["function"]))
        self.assertEqual(ctx["context_reason"], ev["context_reason"])
        self.assertTrue(ctx["context_reason"])
        import json, os
        with open(os.path.join(self.out["paths"]["out"], "infer_run.json")) as fh:
            counts = json.load(fh)["counts"]
        self.assertEqual(counts["unprovided_by_kind"], {"no_provider": 1, "providers_without_actor": 1})
        # a provider with an actor beside it: the relation is there, and the check counts the one without
        r, = self.find("alpha#q", "beta#qget")
        self.assertEqual(r["checks"]["providers_without_actor"], 1)
        self.assertEqual(r["checks"]["other_providers"], 1)   # DELTA; the event without an actor is not one
        self.assertEqual(r["checks"]["providers_off"], {"off": 0, "of": 2, "all": False})
        self.assertFalse(any(x["consumer"] == "beta#qget" for x in self.out["unprovided"]))

    def test_core_app_layer(self):
        rows = [r for r in self.rel if r["provider"] == "model:tbl_task_init" and r["consumer"] == "alpha#reg+also0"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["layer"], rows[0]["state"]), ("core-app", "ready"))

    def test_levels_are_known(self):
        self.assertTrue({r["level"] for r in self.rel} <=
                        {"association", "resource_dependency", "required_candidate", "unknown"})


class ProvidersOff(unittest.TestCase):
    """A consumer whose providers are all off with the default configuration is flagged; nothing is removed
    and the necessity checks do not look at activity."""

    def build(self, second_provider, unattributed=False, same_actor=False):
        c = Case()
        a = c.add(Mod("alpha"))
        a.fn("ALPHA_Main")
        a.glob("ALPHA_Mode", I(5))   # a non-zero initializer is a configuration value
        off = {"lhs": LOAD("@ALPHA_Mode", frm=[{"init": I(5)}], bits=32), "op": "eq", "rhs": I(4), "taken": True,
               "site": {"file": "a.c", "line": 9, "col": 1}, "bits": 32}
        if not same_actor:
            a.api("ALPHA_Main", "OS_QueueCreate", {0: ADDR("@Q"), 1: S("Q1")}, guards=[off], id="alpha#q")
        b = c.add(Mod("beta"))
        b.fn("BETA_Main")
        if same_actor:
            # the only provider is of the consumer's own actor, and off
            b.glob("BETA_Mode", I(5))
            b.api("BETA_Main", "OS_QueueCreate", {0: ADDR("@Q"), 1: S("Q1")}, id="beta#q",
                  guards=[dict(off, lhs=LOAD("@BETA_Mode", frm=[{"init": I(5)}], bits=32))])
        b.api("BETA_Main", "OS_QueueGetIdByName", {0: ADDR("@B"), 1: S("Q1")}, id="beta#get")
        if unattributed:
            # a module that the startup script does not start: its create has no actor and is not gated
            e = c.add(Mod("eps"))
            e.fn("EPS_Init")
            e.api("EPS_Init", "OS_QueueCreate", {0: ADDR("@E"), 1: S("Q1")}, id="eps#q")
        if second_provider:
            d = c.add(Mod("delta"))
            d.fn("DELTA_Main")
            d.api("DELTA_Main", "OS_QueueCreate", {0: ADDR("@D"), 1: S("Q1")}, id="delta#q")
            c.app("delta", "DELTA_Main", "DELTA")
        c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
        c.app("alpha", "ALPHA_Main", "ALPHA")
        c.app("beta", "BETA_Main", "BETA")
        return c.run()

    def test_every_provider_off(self):
        out = self.build(False)
        ev, = [e for e in out["events"] if e["id"] == "alpha#q"]
        self.assertEqual(ev["activity"]["status"], "off")
        r, = [x for x in out["relations"] if x["consumer"] == "beta#get"]
        # the relation stays, with its level; the level is the one it has without looking at activity
        self.assertEqual((r["provider"], r["level"], r["activity"]["status"]), ("alpha#q", "required_candidate", "off"))
        self.assertEqual(r["checks"]["providers_off"], {"off": 1, "of": 1, "all": True})
        self.assertEqual(r["checks"]["other_providers"], 0)
        u, = out["unprovided"]
        self.assertEqual((u["kind"], u["consumer"], u["providers"], u["providers_off"]),
                         ("providers_off", "beta#get", ["alpha#q"], 1))
        self.assertEqual(u["reason"], "every provider of the state is off with the default configuration")
        import json, os
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            irun = json.load(fh)
        self.assertEqual(irun["activity"]["relations_whose_providers_are_all_off"], 1)
        self.assertEqual(irun["counts"]["unprovided_by_kind"], {"providers_off": 1})
        self.assertEqual((u["providers_of_the_same_actor"], u["provider_contexts"]), (0, []))

    def test_off_provider_beside_a_provider_without_actor(self):
        """The provider that has an actor is off, and another event creates the same queue in code that the tool
        could not attribute: "every provider is off" is not said."""
        out = self.build(False, unattributed=True)
        r, = [x for x in out["relations"] if x["consumer"] == "beta#get"]
        self.assertEqual(r["checks"]["providers_off"], {"off": 1, "of": 1, "all": False})
        self.assertEqual(r["checks"]["providers_without_actor"], 1)
        u, = out["unprovided"]
        self.assertEqual((u["kind"], u["providers"], u["providers_off"], u["providers_without_actor"]),
                         ("providers_off_or_without_actor", ["alpha#q", "eps#q"], 1, 1))
        self.assertEqual(u["reason"], "every provider that has an actor is off with the default configuration (1); "
                                      "1 provider(s) have no actor and are not known to be off")
        self.assertEqual([x["event"] for x in u["provider_contexts"]], ["eps#q"])
        import json, os
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            irun = json.load(fh)
        self.assertEqual(irun["activity"]["relations_whose_providers_are_all_off"], 0)
        self.assertEqual(irun["counts"]["unprovided_by_kind"], {"providers_off_or_without_actor": 1})
        self.assertEqual(irun["counts"]["unprovided_by_consumer_actor"],
                         {"consumer_with_actor": {"providers_off_or_without_actor": 1}})

    def test_off_provider_of_the_same_actor(self):
        """The relation with a provider of the consumer's own actor is in same_actor.jsonl; the row says so."""
        out = self.build(False, same_actor=True)
        self.assertEqual([x for x in out["relations"] if x["consumer"] == "beta#get"], [])
        r, = [x for x in out["same_actor"] if x["consumer"] == "beta#get"]
        self.assertEqual((r["provider"], r["checks"]["providers_off"]), ("beta#q", {"off": 1, "of": 1, "all": True}))
        u, = out["unprovided"]
        self.assertEqual((u["kind"], u["providers"], u["providers_of_the_same_actor"]), ("providers_off", ["beta#q"], 1))

    def test_one_provider_off_and_one_not(self):
        out = self.build(True)
        rows = {x["provider"]: x for x in out["relations"] if x["consumer"] == "beta#get"}
        self.assertEqual(set(rows), {"alpha#q", "delta#q"})
        for r in rows.values():
            self.assertEqual(r["checks"]["providers_off"], {"off": 1, "of": 2, "all": False})
            # the provider that is off still counts as another provider: necessity is not recounted
            self.assertEqual((r["checks"]["other_providers"], r["level"]), (1, "resource_dependency"))
        self.assertEqual((rows["alpha#q"]["activity"]["status"], rows["delta#q"]["activity"]["status"]),
                         ("off", "ungated"))
        self.assertEqual(out["unprovided"], [])


class ProviderRunsBeforeConsumer(unittest.TestCase):
    """The rule of pass 5 on events (the pass-4 field runs_before_actors is set by the configuration)."""

    @staticmethod
    def item(actor, kind, before=None):
        ev = {"actor_kind": kind}
        if before is not None:
            ev["runs_before_actors"] = before
        return SimpleNamespace(ev=ev, actor=actor)

    def test_rule(self):
        from resdep.infer import provider_runs_before_consumer as rule
        before = self.item("platform", "platform", True)
        self.assertTrue(rule(before, self.item("SCH_LAB", "app")))
        self.assertTrue(rule(before, self.item("CFE_TIME", "core")))
        # not before: a platform event whose tasks go on, an event without the field, the same actor, a consumer
        # that is also platform code, an actor that is not known
        self.assertFalse(rule(self.item("platform", "platform", False), self.item("SCH_LAB", "app")))
        self.assertFalse(rule(self.item("platform", "platform"), self.item("SCH_LAB", "app")))
        self.assertFalse(rule(before, self.item("platform", "platform", True)))
        self.assertFalse(rule(before, self.item(None, None)))
        # only platform code is covered, whatever else an event says
        self.assertFalse(rule(self.item("SCH_LAB", "app", True), self.item("HS", "app")))


if __name__ == "__main__":
    unittest.main()
