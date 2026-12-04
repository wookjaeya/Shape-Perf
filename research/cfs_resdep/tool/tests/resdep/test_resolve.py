import unittest

from fixture import (ADDR, ARRAY, F, FMT, I, INIT, LOAD, OUT, PARAM, PHI, RET, S, STORE, STRUCT, UNKNOWN, X,
                     ZEROS, Case, Mod, by_call, core_module, keys, table_image)


def build():
    c = Case()
    a = c.add(Mod("alpha"))
    for f in ("ALPHA_Main", "ALPHA_Init", "ALPHA_Ext"):
        a.fn(f)
    a.call("ALPHA_Main", "ALPHA_Init")
    a.call("ALPHA_Main", "UTIL_MakeQueue", args=[(0, S("AQ"))])
    # constant name, normalised with the application name
    a.api("ALPHA_Init", "CFE_TBL_Register", {0: ADDR("@ALPHA_Data", F(1)), 1: S("Tbl")}, id="alpha#reg")
    # handle flow: the handle written by alpha#reg, cleared before (init and memset are not handles)
    h = LOAD("@ALPHA_Data", F(1), frm=[INIT(I(0)), STORE(I(0)), OUT("alpha#reg")])
    a.api("ALPHA_Init", "CFE_TBL_GetAddress", {0: ADDR("@ALPHA_Data", F(4)), 1: h}, id="alpha#addr")
    a.api("ALPHA_Init", "CFE_TBL_Unregister", {0: h}, id="alpha#unreg")
    # phi: two names
    a.api("ALPHA_Init", "OS_QueueCreate", {0: ADDR("@Q"), 1: PHI(S("Q1"), S("Q2"))}, id="alpha#phi")
    # location flow: the message ID bound by CFE_MSG_Init on the same buffer
    a.api("ALPHA_Init", "CFE_MSG_Init", {0: ADDR("@ALPHA_Data", F(2)), 1: I(0x0883)}, id="alpha#init")
    a.api("ALPHA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@ALPHA_Data", F(2), F(0), F(0))}, id="alpha#send")
    # two binds on one buffer
    a.api("ALPHA_Init", "CFE_MSG_Init", {0: ADDR("@ALPHA_Data", F(3)), 1: I(0x0884)}, id="alpha#init2")
    a.api("ALPHA_Init", "CFE_MSG_Init", {0: ADDR("@ALPHA_Data", F(3)), 1: I(0x0885)}, id="alpha#init3")
    a.api("ALPHA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@ALPHA_Data", F(3))}, id="alpha#send2")
    # a buffer without a bind
    a.api("ALPHA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@ALPHA_Data", F(9))}, id="alpha#send3")
    # snprintf-built name
    a.api("ALPHA_Init", "OS_QueueCreate",
          {0: ADDR("@Q"), 1: ADDR("local:ALPHA_Init:Buf", frm=[FMT("%s_%02d", S("ALPHAQ"), I(3))])}, id="alpha#fmt")
    # an external function keeps its parameter as an alternative; nobody else calls it
    a.api("ALPHA_Ext", "OS_QueueCreate", {0: ADDR("@Q"), 1: PHI(S("ONLYQ"), PARAM("ALPHA_Ext", 0))}, id="alpha#ext")
    a.call("ALPHA_Init", "ALPHA_Ext")
    # unresolved values
    a.api("ALPHA_Init", "OS_QueueGetIdByName", {0: ADDR("@Q"), 1: RET("ALPHA_GetName")}, id="alpha#ret")
    a.api("ALPHA_Init", "OS_QueueGetIdByName", {0: ADDR("@Q"), 1: UNKNOWN("more alternatives than max_alts")},
          id="alpha#bound")
    a.api("ALPHA_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:ALPHA_Main:Buf"), 1: LOAD("@P", frm=[])},
          id="alpha#rcv")
    a.api("ALPHA_Main", "CFE_SB_Subscribe",
          {0: LOAD(LOAD("local:ALPHA_Main:Buf", frm=[OUT("alpha#rcv")]), F(1)), 1: LOAD("@P", frm=[])},
          id="alpha#ext_in")
    a.api("ALPHA_Init", "OS_QueueCreate", {0: ADDR("@Q"), 1: PHI(S(""), S("Z"))}, id="alpha#zero")

    b = c.add(Mod("beta"))
    b.fn("BETA_Main").call("BETA_Main", "UTIL_MakeQueue")
    b.api("BETA_Main", "CFE_TBL_Register", {0: ADDR("@BETA_Data", F(0)), 1: S("DefTbl")}, id="beta#reg")
    b.api("BETA_Main", "CFE_TBL_GetAddress",
          {0: ADDR("@BETA_Data", F(3)), 1: LOAD("@BETA_Data", F(0), frm=[OUT("beta#reg")])}, id="beta#addr")
    tbl_ptr = LOAD("@BETA_Data", F(3), frm=[INIT(I(0, 64)), OUT("beta#addr")])
    b.api("BETA_Main", "CFE_TBL_Share", {0: ADDR("local:BETA_Main:H"), 1: ADDR(tbl_ptr, X("*"), F(1))},
          id="beta#share")
    c.add(table_image("beta_def", "BETA_DefTbl", "BETA.DefTbl",
                      ARRAY(5, STRUCT(I(1), S("ALPHA.Tbl")), STRUCT(I(0), S("")), STRUCT(I(2), S("GAMMA.Other")),
                            ZEROS(2, 44))), kind="table")

    # two images with one table name: the image of the file that the application loads is used
    b.api("BETA_Main", "CFE_TBL_Register", {0: ADDR("@BETA_Data", F(5)), 1: S("SubTbl")}, id="beta#reg2")
    h2 = LOAD("@BETA_Data", F(5), frm=[OUT("beta#reg2")])
    b.api("BETA_Main", "CFE_TBL_Load", {0: h2, 1: I(0), 2: S("/cf/beta_sub.tbl")}, id="beta#load2")
    b.api("BETA_Main", "CFE_TBL_GetAddress", {0: ADDR("@BETA_Data", F(6)), 1: h2}, id="beta#addr2")
    ptr2 = LOAD("@BETA_Data", F(6), frm=[OUT("beta#addr2")])
    b.api("BETA_Main", "CFE_SB_Subscribe", {0: LOAD(ptr2, X("*"), F(0), frm=[], ), 1: LOAD("@P", frm=[])},
          id="beta#sub2")
    c.add(table_image("beta_sub", "BETA_Sub", "BETA.SubTbl", ARRAY(2, STRUCT(STRUCT(I(0x0801)), I(1)),
                                                                     STRUCT(STRUCT(I(0x0802)), I(1)))),
          kind="table")
    c.add(table_image("beta_sub_alt", "BETA_Sub", "BETA.SubTbl", ARRAY(1, STRUCT(STRUCT(I(0x0999)), I(1)))),
          kind="table")

    u = c.add(Mod("util"), kind="lib")
    u.fn("UTIL_Init").fn("UTIL_MakeQueue").fn("UTIL_Orphan")
    u.api("UTIL_MakeQueue", "OS_QueueCreate", {0: ADDR("@UQ"), 1: PARAM("UTIL_MakeQueue", 1 - 1)}, id="util#mk")
    u.api("UTIL_Orphan", "CFE_TBL_Register", {0: ADDR("@UQ"), 1: S("Orphan")}, id="util#orphan")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")

    c.lib("util", "UTIL_Init", "UTIL_LIB")
    c.app("alpha", "ALPHA_Main", "ALPHA")
    c.app("beta", "BETA_Main", "BETA")
    return c


class ResolveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = build().run(infer=False)
        cls.ev = cls.out["events"]

    def res(self, call_id, effect="api"):
        es = by_call(self.ev, call_id, effect)
        self.assertTrue(es, call_id)
        return es

    def test_constant_with_app_name(self):
        e, = self.res("alpha#reg")
        self.assertEqual(e["resource"]["key"], "ALPHA.Tbl")
        self.assertEqual(e["resource"]["resolution"], "must")
        self.assertEqual(e["op"], "register")

    def test_phi_gives_may_alternatives(self):
        es = self.res("alpha#phi")
        self.assertEqual(keys(es), ["Q1", "Q2"])
        self.assertEqual(sorted(e["id"] for e in es), ["alpha#phi/k0", "alpha#phi/k1"])
        for e in es:
            self.assertEqual(e["resource"]["resolution"], "may")
            self.assertEqual(sorted(e["resource"]["alts"]), ["Q1", "Q2"])

    def test_handle_flow(self):
        for cid in ("alpha#addr", "alpha#unreg"):
            e, = self.res(cid)
            self.assertEqual(e["resource"]["key"], "ALPHA.Tbl")
            self.assertEqual(e["resource"]["resolution"], "must")
            self.assertEqual(e["resource"]["source"], "handle from alpha#reg (CFE_TBL_Register)")

    def test_location_flow(self):
        e, = self.res("alpha#send")
        self.assertEqual((e["resource"]["key"], e["resource"]["resolution"]), ("2179", "must"))
        self.assertEqual(e["resource"]["source"], "bound by alpha#init (CFE_MSG_Init)")
        es = self.res("alpha#send2")
        self.assertEqual(keys(es), ["2180", "2181"])
        self.assertTrue(all(x["resource"]["resolution"] == "may" for x in es))
        e, = self.res("alpha#send3")
        self.assertEqual(e["resource"]["resolution"], "unknown")
        self.assertIn("no bind call on the location", e["resource"]["why_unknown"])

    def test_bind_event_itself(self):
        e, = self.res("alpha#init")
        self.assertEqual((e["op"], e["resource"]["key"]), ("bind", "2179"))

    def test_table_image_lookup(self):
        es = self.res("beta#share")
        self.assertEqual(keys(es), ["ALPHA.Tbl", "GAMMA.Other"])
        for e in es:
            self.assertEqual(e["resource"]["resolution"], "may")
            self.assertEqual(e["resource"]["source"], "default table image BETA.DefTbl")
            self.assertEqual(e["resource"]["counts"]["zero_rows_skipped"], 3)

    def test_table_image_chosen_by_loaded_file(self):
        es = self.res("beta#sub2")
        self.assertEqual(keys(es), ["2049", "2050"])
        self.assertEqual(es[0]["resource"]["counts"]["table_image_chosen_by_load_file"], 1)

    def test_snprintf_name(self):
        e, = self.res("alpha#fmt")
        self.assertEqual((e["resource"]["key"], e["resource"]["resolution"]), ("ALPHAQ_03", "must"))

    def test_wrapper_parameter_across_modules(self):
        es = {e["actor"]: e for e in self.res("util#mk")}
        self.assertEqual(es["ALPHA"]["resource"]["key"], "AQ")
        self.assertEqual(es["ALPHA"]["resource"]["resolution"], "must")
        self.assertEqual(es["ALPHA"]["layer"], "library")
        self.assertIsNone(es["BETA"]["resource"]["key"])
        self.assertEqual(es["BETA"]["resource"]["reasons"][0]["category"], "parameter with unknown callers")

    def test_parameter_without_other_callers(self):
        e, = self.res("alpha#ext")
        self.assertEqual((e["resource"]["key"], e["resource"]["resolution"]), ("ONLYQ", "must"))

    def test_unresolved_reasons(self):
        cats = {}
        for cid in ("alpha#ret", "alpha#bound", "alpha#ext_in"):
            e, = self.res(cid)
            self.assertEqual(e["resource"]["resolution"], "unknown")
            cats[cid] = e["resource"]["reasons"][0]["category"]
        self.assertEqual(cats, {"alpha#ret": "run-time value", "alpha#bound": "bound hit",
                                "alpha#ext_in": "external input"})
        e, = self.res("util#orphan")
        self.assertEqual(e["resource"]["reasons"][0]["category"], "no execution context")
        by = self.out["unresolved"]["by_reason"]
        for c in ("run-time value", "bound hit", "external input", "no execution context",
                  "parameter with unknown callers"):
            self.assertGreaterEqual(by[c], 1, c)

    def test_zero_alternative_dropped(self):
        e, = self.res("alpha#zero")
        self.assertEqual((e["resource"]["key"], e["resource"]["resolution"]), ("Z", "must"))
        self.assertEqual(e["resource"]["counts"]["zero_alternatives_dropped"], 1)

    def test_also_effect(self):
        e, = self.res("alpha#reg", "also[0]")
        self.assertEqual(e["id"], "alpha#reg+also0")
        self.assertEqual((e["resource"]["type"], e["resource"]["key"], e["when"]), ("tbl_service", "CFE_TBL", "on error"))

    def test_startup_entries_become_events(self):
        es = [e for e in self.ev if e.get("non_api_op") == "es_startup_entry"]
        self.assertEqual(sorted(e["resource"]["key"] for e in es), ["ALPHA", "BETA"])
        for e in es:
            self.assertEqual((e["actor"], e["tasks"], e["op"]), ("CFE_ES", ["CFE_ES:startup"], "create"))

    def test_event_fields(self):
        e, = self.res("alpha#send")
        for f in ("id", "app", "layer", "module", "tasks", "resource", "op", "api", "cond", "in_loop", "loc"):
            self.assertIn(f, e)
        self.assertEqual(e["loc"]["file"], "apps/alpha/alpha.c")


if __name__ == "__main__":
    unittest.main()
