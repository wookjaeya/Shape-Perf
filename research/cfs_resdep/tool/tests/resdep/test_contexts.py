import unittest

from unittest import mock

from fixture import (ADDR, ARRAY, F, FN, GUARD, I, INIT, LOAD, PARAM, PHI, S, STRUCT, UNKNOWN, X, ZEROS, Case, Mod,
                     by_call, core_module)
from resdep.contexts import Contexts
from resdep.crossbuild import compare

DEFAULT_PSP = {
    "global": "CFE_PSP_BASE_MODULE_LIST", "startup_function": "OS_Application_Startup",
    "init_function": "CFE_PSP_ModuleInit", "dispatch_function": "CFE_PSP_ModuleInitList", "module_kind": "psp",
    "row_fields": {"Name": 0, "Api": 1}, "api_fields": {"ModuleType": 0, "Init": 2}}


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


def psp_case(table="CFE_PSP_BASE_MODULE_LIST", start="OS_Application_Startup", init="CFE_PSP_ModuleInit",
             dispatch="CFE_PSP_ModuleInitList", name_at=0, api_at=1, type_at=0, init_at=2, table_const=True,
             api_const=True, ext=None, param_alt=False, main="call", rows=None, extra_calls=0, init_calls=1,
             init_guards=None, init_loops=(), dispatch_sites=1, shared=False):
    """A PSP of four functions and a driver module. ext: None (the dispatcher reads the base list only), "empty"
    or "full" (it also reads the list of GLOBAL_CONFIGDATA, which holds no module or one), "null_name" (one row
    whose Name is null), "unknown_name", "addr_name", "empty_name" (one row whose Name is not known to be null).
    main: "call" (the start function calls the cFE main function after the module initialisation through constant
    globals), "none", "first" (before it), "twice" (two calls of it), "foreign" (a function of an application),
    "other_core" (a function of another core service), "same_name" (a function of an application that has the
    start-up actor's name), "variable" (a target that is not constant).
    init_calls, init_guards, init_loops: the calls of the module initialisation and the guards and loops that the
    extractor records for them (the callee is defined in the module of the start function, so it records them);
    dispatch_sites: the indirect calls of the Init slot of the base list; shared: a driver function called by the
    start-up function and by the child task."""
    case = build()
    psp = case.add(Mod("psp"), kind="psp")
    psp.fn(start).fn(init).fn(dispatch)
    if main == "first":
        psp.call(start, None, indirect=True, target=LOAD(LOAD("@GLOBAL_CONFIGDATA", F(12)), F(1)))
    psp.call(start, init, guards=init_guards, loops=init_loops)
    for _ in range(init_calls - 1):
        psp.call(start, init)
    psp.call(init, dispatch)
    slot = lambda lst: LOAD(LOAD(lst, X("*"), F(api_at)), F(init_at))
    alts = [slot("@" + table)]
    if ext:
        alts.append(slot(LOAD("@GLOBAL_CONFIGDATA", F(13))))
    if param_alt:
        alts.append(slot(PARAM(dispatch, 2)))
    for _ in range(dispatch_sites):
        psp.call(dispatch, None, indirect=True, target=PHI(*alts) if len(alts) > 1 else alts[0])
    for _ in range(extra_calls):
        psp.call(init, dispatch)
    row = lambda nm, api: STRUCT(*((S(nm) if isinstance(nm, str) else nm) if i == name_at else ADDR("@" + api)
                                   for i in (0, 1)))
    rows = rows or [row("driver", "DriverApi"), row("second", "SecondApi"), row("invalid", "InvalidApi"),
                    ZEROS(1, 16), row("after_sentinel", "UnusedApi")]
    psp.glob(table, ARRAY(len(rows), *rows), constant=table_const)
    driver = case.add(Mod("driver"), kind="psp")
    driver.fn("DriverInit").fn("SecondInit").fn("InvalidInit").fn("UnusedInit").fn("ExtInit").fn("DriverChild")
    for k, fn, tag, const in (("DriverApi", "DriverInit", 1, api_const), ("SecondApi", "SecondInit", 1, True),
                              ("InvalidApi", "InvalidInit", 0, True), ("UnusedApi", "UnusedInit", 1, True)):
        fields = {type_at: I(tag), init_at: FN(fn)}
        driver.glob(k, STRUCT(*(fields.get(i, I(0)) for i in range(max(type_at, init_at) + 1))), constant=const)
    driver.api("DriverInit", "OS_QueueCreate", {0: ADDR("@Queue"), 1: S("DriverQueue")}, id="driver#DriverInit")
    driver.api("DriverInit", "CFE_ES_CreateChildTask", {0: ADDR("@T"), 1: S("DriverChildTask"),
                                                         2: FN("DriverChild")}, id="driver#mkchild")
    driver.api("DriverChild", "OS_QueueCreate", {0: ADDR("@Queue"), 1: S("ChildQueue")}, id="driver#child")
    for fn in ("SecondInit", "InvalidInit", "UnusedInit", "ExtInit"):
        driver.api(fn, "OS_QueueCreate", {0: ADDR("@Queue"), 1: S("Q" + fn)}, id=f"driver#{fn}")
    if ext:
        fields = {type_at: I(1), init_at: FN("ExtInit")}
        driver.glob("ExtApi", STRUCT(*(fields.get(i, I(0)) for i in range(max(type_at, init_at) + 1))), constant=True)
        ext_names = {"full": S("ext"), "null_name": I(0, 64), "unknown_name": UNKNOWN("not read"),
                     "addr_name": ADDR("@ExtName"), "empty_name": S("")}
        ext_rows = [row(ext_names[ext], "ExtApi")] if ext in ext_names else []
        psp.glob("EXT_LIST", ARRAY(len(ext_rows) + 1, *ext_rows, ZEROS(1, 16)), constant=True)
        psp.glob("GLOBAL_CONFIGDATA", STRUCT(*([I(0)] * 12 + [ADDR("@GLOBAL_CFE_CONFIGDATA"), ADDR("@EXT_LIST")])),
                 constant=True)
    if shared:
        driver.fn("Shared")
        driver.call("DriverInit", "Shared")
        driver.call("DriverChild", "Shared")
        driver.api("Shared", "OS_QueueCreate", {0: ADDR("@Queue"), 1: S("SharedQueue")}, id="driver#shared")
    if main != "none":
        # the cFE main function is the SystemMain field of the configuration reached through GLOBAL_CONFIGDATA
        main_fn = {"foreign": "ALPHA_Other", "other_core": "CFE_TBL_Other", "same_name": "ES_AppMain"}.get(
            main, "CFE_ES_Main")
        if main == "same_name":  # an application that has the name of the start-up actor
            case.add(Mod("esapp"), kind="app")
            case.app("esapp.so", "ES_AppMain", "CFE_ES")
        host = next(m for m in case.mods if m.name == {"foreign": "alpha", "other_core": "tblsvc",
                                                       "same_name": "esapp"}.get(main, "es"))
        if main_fn not in [f["name"] for f in host.functions]:
            host.fn(main_fn)
        if not ext:
            psp.glob("GLOBAL_CONFIGDATA", STRUCT(*([I(0)] * 12 + [ADDR("@GLOBAL_CFE_CONFIGDATA")])), constant=True)
        psp.glob("GLOBAL_CFE_CONFIGDATA", STRUCT(I(0), FN(main_fn)), constant=main != "variable")
        if main != "first":
            for _ in range(2 if main == "twice" else 1):
                psp.call(start, None, indirect=True, target=LOAD(LOAD("@GLOBAL_CONFIGDATA", F(12)), F(1)))
    alpha = case.mods[0]
    alpha.api("ALPHA_Main", "OS_QueueGetIdByName", {0: ADDR("@AQ"), 1: S("DriverQueue")}, id="alpha#driver")
    alpha.api("ALPHA_Main", "OS_QueueGetIdByName", {0: ADDR("@AQ"), 1: S("ChildQueue")}, id="alpha#child")
    return case


def whats(out):
    return [p["what"] for p in out["contexts"]["configuration"]["problems"]]


class PspStartupTest(unittest.TestCase):
    def entries(self, out):
        return [e["entry"] for e in out["contexts"]["configuration"]["platform_entries"]]

    def actors(self, out):
        return {e["function"]: e["actor"] for e in out["events"] if e["module"] == "driver"}

    def test_only_registered_initializers_get_platform_context(self):
        out = psp_case().run()
        config = out["contexts"]["configuration"]
        self.assertEqual(self.entries(out), ["DriverInit", "SecondInit"])
        entry = config["platform_entries"][0]
        self.assertEqual((entry["module"], entry["origin"]["row"]), ("driver", 0))
        driver_events = {e["function"]: e for e in out["events"] if e["module"] == "driver"}
        expected, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
        self.assertEqual((expected["actor"], expected["actor_kind"], expected["layer"]),
                         ("platform", "platform", "platform"))
        self.assertTrue(all(driver_events[fn]["actor"] is None for fn in ("InvalidInit", "UnusedInit")))
        relation, = [r for r in out["relations"] if r.get("provider") == expected["id"]
                     and r.get("consumer") == "alpha#driver"]
        self.assertEqual((relation["state"], relation["match"]), ("created", "must"))
        self.assertEqual(whats(out), [])  # a clean configuration records no problem

    def test_requires_dispatch_through_the_initializer_slot(self):
        out = psp_case(init_at=2).run(infer=False, params={"psp_base_modules": dict(
            DEFAULT_PSP, api_fields={"ModuleType": 0, "Init": 3})})
        self.assertEqual(self.entries(out), [])
        self.assertIsNone(by_call(out["events"], "driver#DriverInit")[0]["actor"])
        self.assertIn("platform start-up: not read: the dispatch function does not call the Init slot of the base "
                      "list at exactly one place", whats(out))

    # ---- the parameter: names and field positions are the target's, the cFS PSP is the default
    def test_names_and_positions_are_parameters(self):
        case = psp_case(table="MY_LIST", start="Boot", init="InitAll", dispatch="InitEach", name_at=1, api_at=0,
                        type_at=2, init_at=1)
        params = {"psp_base_modules": {
            "global": "MY_LIST", "startup_function": "Boot", "init_function": "InitAll", "dispatch_function": "InitEach",
            "module_kind": "psp", "row_fields": {"Name": 1, "Api": 0}, "api_fields": {"ModuleType": 2, "Init": 1}}}
        out = case.run(infer=False, params=params)
        self.assertEqual(self.entries(out), ["DriverInit", "SecondInit"])
        self.assertEqual(whats(out), [])
        # the default names do not find this PSP, and the output says so
        out = psp_case(table="MY_LIST", start="Boot", init="InitAll", dispatch="InitEach").run(infer=False)
        self.assertEqual(self.entries(out), [])
        self.assertEqual(whats(out), ["platform start-up: not read: the start function is not defined in exactly "
                                      "one module of the platform kind"])

    def test_module_kind_is_a_parameter(self):
        out = psp_case().run(infer=False, params={"psp_base_modules": dict(DEFAULT_PSP, module_kind="osal")})
        self.assertEqual(self.entries(out), [])
        self.assertEqual(whats(out)[0], "platform start-up: not read: the start function is not defined in exactly "
                                        "one module of the platform kind")

    def test_incomplete_parameter_is_recorded_and_none_switches_it_off(self):
        out = psp_case().run(infer=False, params={"psp_base_modules": {"global": "CFE_PSP_BASE_MODULE_LIST"}})
        self.assertEqual((self.entries(out), whats(out)), ([], ["parameter psp_base_modules is incomplete"]))
        out = psp_case().run(infer=False, params={"psp_base_modules": dict(DEFAULT_PSP, row_fields={"Name": 0})})
        self.assertEqual(whats(out), ["parameter psp_base_modules is incomplete"])
        out = psp_case().run(infer=False, params={"psp_base_modules": None})
        self.assertEqual((self.entries(out), whats(out)), ([], []))

    # ---- every refusal is recorded
    def test_no_psp_in_the_build(self):
        out = build().run(infer=False)
        self.assertEqual(whats(out), ["platform start-up: not read: the start function is not defined in exactly "
                                      "one module of the platform kind"])

    def test_table_not_constant(self):
        out = psp_case(table_const=False).run(infer=False)
        self.assertEqual(self.entries(out), [])
        p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
        self.assertEqual((p["what"], p["global"]), ("platform start-up: not read: the list is not exactly one "
                                                    "constant global with an initializer", "CFE_PSP_BASE_MODULE_LIST"))
        self.assertIsNone(self.actors(out)["DriverInit"])

    def test_api_global_not_constant(self):
        out = psp_case(api_const=False).run(infer=False)
        self.assertEqual(self.entries(out), ["SecondInit"])  # the other row is still read
        p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
        self.assertEqual((p["what"], p["api_global"], p["name"], p["row"]),
                         ("platform start-up: the API global of the row is not exactly one constant global with an "
                          "initializer", "DriverApi", "driver", 0))
        self.assertIsNone(self.actors(out)["DriverInit"])

    def test_extension_list_that_is_empty_is_understood_and_one_that_is_not_is_recorded(self):
        out = psp_case(ext="empty").run(infer=False)
        self.assertEqual((self.entries(out), whats(out)), (["DriverInit", "SecondInit"], []))
        out = psp_case(ext="full").run(infer=False)
        self.assertEqual(self.entries(out), ["DriverInit", "SecondInit"])
        p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
        self.assertEqual((p["what"], p["list"], p["rows"]),
                         ("platform start-up: a second list is dispatched and is not empty: its modules are not "
                          "taken as platform entries", "EXT_LIST", 2))
        self.assertIsNone(self.actors(out)["ExtInit"])

    def test_list_read_through_the_parameter_needs_the_calls_to_match(self):
        # the dispatcher is called twice (two lists) and reads its parameter: the calls match the alternatives
        out = psp_case(ext="empty", param_alt=True, extra_calls=1).run(infer=False)
        self.assertEqual(whats(out), [])
        out = psp_case(ext="empty", param_alt=True).run(infer=False)  # one call for two alternatives
        p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
        self.assertEqual((p["what"], p["calls"], p["alternatives"]),
                         ("platform start-up: the dispatch function also reads its list argument and the calls to it "
                          "do not match the other alternatives", 1, 2))

    def test_unrecognised_alternative(self):
        case = psp_case(ext="empty")
        psp = next(m for m in case.mods if m.name == "psp")
        for c in psp.calls:
            if c.get("indirect") and c["caller"] == "CFE_PSP_ModuleInitList":
                c["target"]["alts"].append(LOAD("@Other", F(0)))
        out = case.run(infer=False)
        self.assertEqual(self.entries(out), ["DriverInit", "SecondInit"])
        p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
        self.assertEqual(p["what"], "platform start-up: an alternative of the dispatch call target is not a list "
                                    "that can be read")

    def test_rows_that_do_not_fit(self):
        bad_ptr = STRUCT(S("noaddr"), I(0, 64))
        rows = [bad_ptr, STRUCT(S("missing"), ADDR("@MissingApi")), STRUCT(S("driver"), ADDR("@DriverApi")),
                STRUCT(S("strtype"), ADDR("@StrTypeApi")), STRUCT(S("noinit"), ADDR("@NoInitApi")),
                STRUCT(S("nullinit"), ADDR("@NullInitApi")), STRUCT(S("lost"), ADDR("@LostApi"))]
        case = psp_case(rows=rows)
        driver = next(m for m in case.mods if m.name == "driver")
        driver.fn("LostFn")
        driver.glob("StrTypeApi", STRUCT(S("x"), I(0), FN("SecondInit"), I(0)), constant=True)
        driver.glob("NoInitApi", STRUCT(I(1), I(0), I(5), I(0)), constant=True)
        driver.glob("NullInitApi", STRUCT(I(1), I(0), I(0), I(0)), constant=True)  # a null Init is skipped
        driver.glob("LostApi", STRUCT(I(1), I(0), FN("NotDefinedAnywhere"), I(0)), constant=True)
        out = case.run(infer=False)
        self.assertEqual(self.entries(out), ["DriverInit"])
        got = {(p["what"].replace("platform start-up: ", ""), p.get("row")) for p in
               out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")}
        self.assertEqual(got, {
            ("row without the address of an API global", 0),
            ("the API global of the row is not exactly one constant global with an initializer", 1),
            ("module type of the row is not an integer", 3),
            ("Init of the row is not a function", 4),
            ("Init function of the row is not defined in exactly one module", 6),
            ("the list has no null name: the dispatcher reads past its rows", None)})

    def test_start_function_that_does_not_call_the_initialisation(self):
        case = psp_case()
        psp = next(m for m in case.mods if m.name == "psp")
        psp.calls = [c for c in psp.calls if c["callee"] != "CFE_PSP_ModuleInit"]
        out = case.run(infer=False)
        self.assertEqual(self.entries(out), [])
        self.assertEqual(whats(out)[0], "platform start-up: not read: the start function does not call the module "
                                        "initialisation, or it does not call the dispatch function (direct calls)")

    # ---- the order of the platform's start-up and the applications (F1)
    def relation(self, out, consumer):
        r, = [r for r in out["relations"] if r["provider"].startswith("driver#DriverInit")
              and r["consumer"] == consumer]
        return r

    def test_start_order_is_read_from_the_start_function(self):
        out = psp_case().run()
        order = out["contexts"]["configuration"]["platform_start_order"]
        self.assertEqual((order["function"], order["main_function"], order["main_module"], order["actor"]),
                         ("OS_Application_Startup", "CFE_ES_Main", "es", "CFE_ES"))
        self.assertEqual(order["actors_started_after"], 4)  # alpha, beta, es, tblsvc
        self.assertLess(order["init_call"]["line"], order["main_call"]["line"])
        ev, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
        self.assertTrue(ev["runs_before_actors"])
        self.assertNotIn("runs_before_actors", by_call(out["events"], "alpha#driver")[0])
        r = self.relation(out, "alpha#driver")
        # the order is fixed: the relation is a resource dependency, not a candidate, and the reason is recorded
        self.assertEqual((r["level"], r["match"], r["state"]), ("resource_dependency", "must", "created"))
        self.assertTrue(r["checks"]["provider_runs_before_consumer"])
        self.assertFalse(r["checks"]["provider_starts_consumer"])
        self.assertEqual(r["checks"]["not_required_because"], ["provider_runs_before_consumer"])

    def test_a_platform_task_that_goes_on_is_not_before_the_applications(self):
        out = psp_case().run()
        ev, = [e for e in out["events"] if e["call"] == "driver#child"]
        self.assertEqual((ev["actor"], ev["tasks"]), ("platform", ["platform:child:DriverChild"]))
        self.assertFalse(ev["runs_before_actors"])
        r, = [r for r in out["relations"] if r["provider"].startswith("driver#child") and r["consumer"] == "alpha#child"]
        self.assertEqual((r["level"], r["checks"]["provider_runs_before_consumer"]), ("required_candidate", False))

    def test_start_order_not_established(self):
        reasons = {
            "none": "no single call of the start-up actor's entry after it",
            "first": "no single call of the start-up actor's entry after it",
            "twice": "no single call of the start-up actor's entry after it",
            "foreign": "no single call of the start-up actor's entry after it",
            "other_core": "no single call of the start-up actor's entry after it",
            "same_name": "no single call of the start-up actor's entry after it",
            "variable": "no single call of the start-up actor's entry after it",
        }
        for main, why in reasons.items():
            with self.subTest(main=main):
                out = psp_case(main=main).run()
                self.assertIsNone(out["contexts"]["configuration"]["platform_start_order"])
                self.assertIn("platform start order not established: " + why, whats(out))
                ev, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
                self.assertFalse(ev["runs_before_actors"])
                r = self.relation(out, "alpha#driver")
                self.assertEqual((r["level"], r["checks"]["provider_runs_before_consumer"]),
                                 ("required_candidate", False))


    def test_start_order_with_the_call_conditions_the_extractor_records(self):
        # the callee of the initialisation call is in the module of the start function: the extractor records its
        # guards and loops, and the order is not established when there are any, or when there are two calls
        why = "platform start order not established: the module initialisation is not called exactly once " \
              "without a recorded guard or loop"
        for name, kw in (("guard", {"init_guards": [GUARD(LOAD("@Mode"), "ne", I(0))]}), ("loop", {"init_loops": [3]}),
                         ("two calls", {"init_calls": 2})):
            with self.subTest(name):
                out = psp_case(**kw).run()
                self.assertIsNone(out["contexts"]["configuration"]["platform_start_order"])
                self.assertIn(why, whats(out))
                ev, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
                self.assertFalse(ev["runs_before_actors"])
        # the reading itself is not affected
        out = psp_case(init_guards=[], init_loops=[], dispatch_sites=1).run(infer=False)
        self.assertIsNotNone(out["contexts"]["configuration"]["platform_start_order"])

    def test_the_assumptions_of_the_order_are_recorded(self):
        # three assumptions, among them the one the facts cannot check: the init call (to another module) and the
        # indirect main call carry no guard or loop record, so their being unconditional is stated, not tested
        assumed = psp_case().run(infer=False)["contexts"]["configuration"]["platform_start_order"]["assumed"]
        self.assertEqual(len(assumed), 3)
        self.assertIn("without a condition and not in a loop", assumed[0])
        self.assertIn("only for a direct call to a function defined in the same module", assumed[0])
        self.assertIn("comes later in the source runs later", assumed[1])
        self.assertIn("started by the code that the main function runs", assumed[2])

    def test_two_dispatch_sites_for_the_base_list(self):
        out = psp_case(dispatch_sites=2).run(infer=False)
        self.assertEqual(self.entries(out), [])
        self.assertEqual(whats(out), ["platform start-up: not read: the dispatch function does not call the Init "
                                      "slot of the base list at exactly one place"])

    def test_cut_values_are_not_followed_to_the_main_function(self):
        def cut(what):
            case = psp_case()
            psp = next(m for m in case.mods if m.name == "psp")
            main_call, = [c for c in psp.calls if c["indirect"] and c["caller"] == "OS_Application_Startup"]
            config = {g["name"]: g for g in psp.globals}
            if what == "target":
                main_call["target"]["cut"] = True
            elif what == "pointer":  # the address of the configuration in GLOBAL_CONFIGDATA
                config["GLOBAL_CONFIGDATA"]["init"]["fields"][12]["cut"] = True
            else:  # the function in the SystemMain field
                config["GLOBAL_CFE_CONFIGDATA"]["init"]["fields"][1]["cut"] = True
            return case.run(infer=False)
        self.assertIsNotNone(psp_case().run(infer=False)["contexts"]["configuration"]["platform_start_order"])
        for what in ("target", "pointer", "function"):
            with self.subTest(what):
                out = cut(what)
                self.assertIsNone(out["contexts"]["configuration"]["platform_start_order"])
                self.assertIn("platform start order not established: no single call of the start-up actor's entry "
                              "after it", whats(out))

    # ---- the tasks of an event decide whether it ends before the applications
    def test_event_reached_from_a_start_up_task_and_a_child_task_does_not_end_before(self):
        out = psp_case(shared=True).run()
        ev, = [e for e in out["events"] if e["call"] == "driver#shared"]
        self.assertEqual(ev["tasks"], ["platform:child:DriverChild", "platform:startup:driver:DriverInit"])
        self.assertIs(ev["runs_before_actors"], False)
        ev, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
        self.assertIs(ev["runs_before_actors"], True)

    def test_platform_event_without_a_task_does_not_end_before(self):
        # no configuration gives a platform actor without a task; the attribution is replaced to check the rule
        original = Contexts.attributions

        def attributions(ctx, module, fn):
            got = original(ctx, module, fn)
            return [(a, [], r) for a, _t, r in got] if fn == "DriverInit" else got
        with mock.patch.object(Contexts, "attributions", attributions):
            out = psp_case().run(infer=False)
        ev, = [e for e in out["events"] if e["call"] == "driver#DriverInit"]
        self.assertEqual((ev["actor"], ev["tasks"]), ("platform", []))
        self.assertIs(ev["runs_before_actors"], False)

    def test_cross_build_comparison_sees_the_start_order(self):
        a, b = psp_case().run(), psp_case(main="none").run()
        diff = [d for d in compare(a["paths"]["out"], b["paths"]["out"])["relations"]["different"]
                if d["consumer_id"] == "alpha#driver" and d["provider_id"].startswith("driver#DriverInit")]
        self.assertEqual(len(diff), 1)
        self.assertEqual(diff[0]["fields"]["checks.provider_runs_before_consumer"], [True, False])

    # ---- the list of the base modules: every refusal is recorded
    def test_row_name_that_is_not_known_ends_the_reading_with_a_problem(self):
        for name, nm in (("unknown", UNKNOWN("not read")), ("empty string", S("")), ("address", ADDR("@Name")),
                         ("integer", I(5, 64))):
            with self.subTest(name):
                rows = [STRUCT(S("driver"), ADDR("@DriverApi")), STRUCT(nm, ADDR("@SecondApi")),
                        STRUCT(S("invalid"), ADDR("@InvalidApi")), ZEROS(1, 16)]
                out = psp_case(rows=rows).run(infer=False)
                self.assertEqual(self.entries(out), ["DriverInit"])  # the row before it is read, none after it
                p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
                self.assertEqual((p["what"], p["row"]), ("platform start-up: the name of a row is not a string: the "
                                                         "rows from it on are not read", 1))

    def test_row_with_a_null_name_is_the_end_of_the_list(self):
        rows = [STRUCT(S("driver"), ADDR("@DriverApi")), STRUCT(I(0, 64), ADDR("@SecondApi")),
                STRUCT(S("after"), ADDR("@UnusedApi"))]
        out = psp_case(rows=rows).run(infer=False)
        self.assertEqual((self.entries(out), whats(out)), (["DriverInit"], []))

    def test_extension_list_whose_first_row_is_not_known_to_be_empty_is_recorded(self):
        out = psp_case(ext="null_name").run(infer=False)  # a null name ends the list at once
        self.assertEqual((self.entries(out), whats(out)), (["DriverInit", "SecondInit"], []))
        for ext in ("unknown_name", "addr_name", "empty_name"):
            with self.subTest(ext):
                out = psp_case(ext=ext).run(infer=False)
                self.assertEqual(self.entries(out), ["DriverInit", "SecondInit"])
                p, = [p for p in out["contexts"]["configuration"]["problems"] if p["what"].startswith("platform")]
                self.assertEqual((p["what"], p["list"]),
                                 ("platform start-up: a second list is dispatched and its first row is not known "
                                  "to be empty: its modules are not taken as platform entries", "EXT_LIST"))
                self.assertIsNone(self.actors(out)["ExtInit"])

    def test_parameter_that_is_not_a_description_or_has_no_valid_position(self):
        bad = ["x", [1], 0, {}, dict(DEFAULT_PSP, row_fields=[0, 1]),
               dict(DEFAULT_PSP, row_fields={"Name": -1, "Api": 1}),
               dict(DEFAULT_PSP, row_fields={"Name": True, "Api": 1}),
               dict(DEFAULT_PSP, row_fields={"Name": 0, "Api": False}),
               dict(DEFAULT_PSP, api_fields={"ModuleType": 0, "Init": -2})]
        for i, value in enumerate(bad):
            with self.subTest(i=i):
                out = psp_case().run(infer=False, params={"psp_base_modules": value})
                self.assertEqual((self.entries(out), whats(out)), ([], ["parameter psp_base_modules is incomplete"]))


if __name__ == "__main__":
    unittest.main()
