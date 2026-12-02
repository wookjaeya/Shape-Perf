import unittest

from fixture import ADDR, FN, PHI, S, Case, Mod, by_call, core_module


def build():
    c = Case()
    a = c.add(Mod("alpha"))
    for f in ("ALPHA_Main", "ALPHA_Init", "ALPHA_Cmd", "ALPHA_Child", "ALPHA_Helper", "ALPHA_TimerCb"):
        a.fn(f)
    a.call("ALPHA_Main", "ALPHA_Init")
    a.call("ALPHA_Main", None, indirect=True, target=PHI(FN("ALPHA_Cmd")))
    a.call("ALPHA_Main", "UTIL_Function")
    a.glob("ALPHA_CmdTable", {"k": "array", "len": 1, "elems": [FN("ALPHA_Cmd")]}, constant=True)
    a.api("ALPHA_Init", "CFE_ES_CreateChildTask", {0: ADDR("@ALPHA_TaskId"), 1: S("ALPHA_CHILD"),
                                                    2: FN("ALPHA_Child")}, id="alpha#child")
    a.api("ALPHA_Init", "OS_TimerCreate", {0: ADDR("@ALPHA_TimerId"), 1: S("ALPHA_TMR"), 3: FN("ALPHA_TimerCb")},
          id="alpha#timer")
    a.call("ALPHA_Child", "ALPHA_Helper")
    a.api("ALPHA_Helper", "OS_QueueGetIdByName", {0: ADDR("@Q"), 1: S("BOOT_QUEUE")}, id="alpha#helper")
    a.api("ALPHA_Cmd", "OS_QueueCreate", {0: ADDR("@Q"), 1: S("CMDQ")}, id="alpha#cmd")
    a.api("ALPHA_TimerCb", "OS_QueueGetIdByName", {0: ADDR("@Q"), 1: S("CMDQ")}, id="alpha#cb")

    b = c.add(Mod("beta"))
    b.fn("BETA_Main").call("BETA_Main", "UTIL_Function")

    u = c.add(Mod("util"), kind="lib")
    u.fn("UTIL_Init").fn("UTIL_Function").fn("UTIL_Inner", linkage="internal").fn("UTIL_Unused")
    u.api("UTIL_Init", "OS_QueueCreate", {0: ADDR("@UQ"), 1: S("UTILQ")}, id="util#init")
    u.call("UTIL_Function", "UTIL_Inner")
    u.api("UTIL_Inner", "OS_QueueCreate", {0: ADDR("@UQ"), 1: S("SHAREDQ")}, id="util#shared")
    u.api("UTIL_Unused", "OS_QueueCreate", {0: ADDR("@UQ"), 1: S("UNUSEDQ")}, id="util#unused")

    t = c.add(core_module("tblsvc", "CFE_TBL", "CFE_TBL_TaskMain"), kind="core")
    t.fn("CFE_TBL_PublicApi")
    t.api("CFE_TBL_TaskMain", "OS_QueueCreate", {0: ADDR("@TQ"), 1: S("TBLQ")}, id="tblsvc#task")
    t.api("CFE_TBL_PublicApi", "OS_QueueCreate", {0: ADDR("@TQ"), 1: S("APIQ")}, id="tblsvc#api")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")

    c.lib("util", "UTIL_Init", "UTIL_LIB")
    c.app("alpha", "ALPHA_Main", "ALPHA")
    c.app("beta.so", "BETA_Main", "BETA")
    return c


class ContextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = build().run(infer=False)
        cls.ev = cls.out["events"]

    def one(self, call_id):
        es = by_call(self.ev, call_id)
        self.assertEqual(len(es), 1, es)
        return es[0]

    def test_roots(self):
        roots = {r["task"]: r for r in self.out["contexts"]["contexts"]["roots"]}
        self.assertIn("ALPHA:main", roots)
        self.assertIn("BETA:main", roots)
        self.assertIn("CFE_TBL:main", roots)
        self.assertEqual(roots["ALPHA:child:ALPHA_Child"]["origin"]["api_call"], "alpha#child")
        self.assertEqual(roots["ALPHA:callback:ALPHA_TimerCb"]["runs_in"], "timer context")
        self.assertEqual(roots["CFE_ES:startup"]["function"], "UTIL_Init")

    def test_main_and_child_task(self):
        self.assertEqual(self.one("alpha#child")["tasks"], ["ALPHA:main"])
        e = self.one("alpha#helper")
        self.assertEqual(e["tasks"], ["ALPHA:child:ALPHA_Child"])
        self.assertEqual((e["actor"], e["layer"]), ("ALPHA", "user-app"))

    def test_callback(self):
        self.assertEqual(self.one("alpha#cb")["tasks"], ["ALPHA:callback:ALPHA_TimerCb"])

    def test_indirect_only(self):
        e = self.one("alpha#cmd")
        self.assertEqual(e["tasks"], [])
        self.assertEqual(e["context_reason"], "reached only through indirect calls")
        self.assertEqual(e["actor"], "ALPHA")  # the code of an application module runs for that application

    def test_library_attributed_to_callers(self):
        es = by_call(self.ev, "util#shared")
        self.assertEqual(sorted(e["id"] for e in es), ["util#shared@ALPHA", "util#shared@BETA"])
        for e in es:
            self.assertEqual(e["layer"], "library")
            self.assertEqual(e["tasks"], [f"{e['actor']}:main"])
            self.assertEqual(e["resource"]["key"], "SHAREDQ")

    def test_library_entry_runs_in_startup_context(self):
        e = self.one("util#init")
        self.assertEqual((e["id"], e["actor"], e["tasks"]), ("util#init@CFE_ES", "CFE_ES", ["CFE_ES:startup"]))

    def test_unreached_library_code(self):
        e = self.one("util#unused")
        self.assertIsNone(e["actor"])
        self.assertEqual(e["context_reason"], "not called from any execution context")

    def test_core_service(self):
        e = self.one("tblsvc#task")
        self.assertEqual((e["actor"], e["actor_kind"], e["layer"], e["tasks"]),
                         ("CFE_TBL", "core", "core-service", ["CFE_TBL:main"]))
        e = self.one("tblsvc#api")
        self.assertIsNone(e["actor"])
        self.assertEqual(e["app"], "CFE_TBL")
        self.assertTrue(e["context_reason"].startswith("core service code not reached"))

    def test_startup_entries_in_configuration(self):
        conf = self.out["contexts"]["configuration"]
        self.assertEqual(sorted(a["name"] for a in conf["apps"]), ["ALPHA", "BETA"])
        self.assertEqual(sorted(a["name"] for a in conf["core_services"]), ["CFE_ES", "CFE_TBL"])
        self.assertEqual(conf["module_roles"]["beta"], "app")  # beta.so -> module beta
        self.assertEqual(conf["module_roles"]["util"], "lib")
        self.assertEqual(conf["startup_actor"], "CFE_ES")

    def test_follow_resolved_indirect_calls_parameter(self):
        out = build().run(infer=False, params={"follow_resolved_indirect_calls": True})
        e = by_call(out["events"], "alpha#cmd")[0]
        self.assertEqual(e["tasks"], ["ALPHA:main"])


if __name__ == "__main__":
    unittest.main()
