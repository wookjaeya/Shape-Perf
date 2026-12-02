import unittest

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

    def test_core_app_layer(self):
        rows = [r for r in self.rel if r["provider"] == "model:tbl_task_init" and r["consumer"] == "alpha#reg+also0"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["layer"], rows[0]["state"]), ("core-app", "ready"))

    def test_levels_are_known(self):
        self.assertTrue({r["level"] for r in self.rel} <=
                        {"association", "resource_dependency", "required_candidate", "unknown"})


if __name__ == "__main__":
    unittest.main()
