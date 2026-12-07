"""Start-up order (design.md 3.13): the order of the core object table read from the build, the model's rules of
the start-up context, the start position of every event, the check consumer_may_run_before_provider, the events of
the steps of the start-up, and the initial state that holds only from a step."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

import fixture
from fixture import ADDR, ARRAY, FN, F, I, LOAD, S, STRUCT, Case, Mod

from resdep.order import compare, union

E = "cfe/es.c:1"
MODEL = """
meta: {cfe: test, osal: test}
resource_types:
  es_app:
    key: "{name}"
    key_evidence: ["%(e)s"]
    states: [registered, running]
    initial_state: {instances: [], evidence: ["%(e)s"]}
    non_api_ops:
      es_core_start:
        what: creation of the core applications
        actor: CFE_ES
        runs_in: the start-up context
        trigger: core start-up
        key: {core_entry_field: Name}
        op: create
        post: [registered]
        fn: {what: TaskMain, runs_in: new task}
        start_order: {early_init: first, next_after: {resource: es_app, state: running}, evidence: ["%(e)s"]}
        evidence: ["%(e)s"]
      es_startup_entry:
        what: start of an application from the startup script
        actor: CFE_ES
        runs_in: the start-up context
        trigger: "a startup-script entry whose first field is CFE_APP"
        key: {script_field: 3}
        op: create
        post: [registered]
        fn: {script_field: 2, runs_in: new task}
        start_order: {next_after: created, evidence: ["%(e)s"]}
        evidence: ["%(e)s"]
  es_system_state:
    key: "{level}"
    key_evidence: ["%(e)s"]
    states: [reached]
    initial_state:
      instances:
        - {key: 3, states: [reached], evidence: ["%(e)s"]}
      evidence: ["%(e)s"]
      holds_from: {op: es_main_start, step: 3, evidence: ["%(e)s"]}
    non_api_ops:
      es_main_start:
        what: the start-up sequence
        actor: CFE_ES
        runs_in: the start-up context
        trigger: core start-up
        key: {from_steps: key}
        op: update
        post: [reached]
        steps:
          - {key: 3, when: all core applications started, evidence: ["%(e)s"]}
          - {key: 4, when: entries processed, evidence: ["%(e)s"]}
          - {key: 5, when: applications running, evidence: ["%(e)s"]}
        sequence:
          - {ops: [es_core_start], order_from: core object table}
          - {step: 3}
          - {ops: [es_startup_entry], order_from: startup script}
          - {step: 4}
          - {step: 5}
        evidence: ["%(e)s"]
  svc:
    key: "SVC"
    key_evidence: ["%(e)s"]
    states: [ready]
    initial_state: {instances: [], evidence: ["%(e)s"]}
    non_api_ops:
      svc_task_init:
        what: initialisation of the service task
        actor: CFE_B
        runs_in: service task
        key: SVC
        op: update
        post: [ready]
        performed_in: {function: B_Init, evidence: ["%(e)s"]}
        evidence: ["%(e)s"]
apis:
  WAIT:
    resource: es_system_state
    op: use
    args:
      - {index: 0, role: key, what: state, normalize: "{value}"}
      - {index: 1, role: val, what: timeout}
    pre: [reached]
    post: []
    on_unmet_pre:
      reached: {returns: TIMED_OUT, blocks: until reached or timeout, tolerated: false, evidence: ["%(e)s"]}
    unmet_pre_tolerated: false
    also:
      - resource: es_app
        op: update
        key: {caller: true}
        post_if:
          - {state: running, when: core 3 or app 5, if_arg: {index: 0, core: {min: 3}, app: {min: 5, max: 5}}}
        evidence: ["%(e)s"]
    evidence: ["%(e)s"]
  USE_SVC:
    resource: svc
    op: use
    key_const: SVC
    args: []
    pre: [ready]
    post: []
    on_unmet_pre:
      ready: {returns: NOT_READY, tolerated: false, evidence: ["%(e)s"]}
    unmet_pre_tolerated: false
    evidence: ["%(e)s"]
  GET_ID:
    resource: es_app
    op: query
    args:
      - {index: 0, role: key, what: name, normalize: "{value}"}
    pre: [registered]
    post: []
    on_unmet_pre:
      registered: {returns: NOT_FOUND, tolerated: false, evidence: ["%(e)s"]}
    unmet_pre_tolerated: false
    evidence: ["%(e)s"]
""" % {"e": E}

START_FUNCTION = {"function": "CreateObjects", "evidence": "es.c:1"}


def at(mod, line):
    """Put the last call of a module on a source line (API calls share their site with the call list)."""
    mod.calls[-1]["site"]["line"] = line
    return mod


def core(case, name, service, prefix):
    """A core module whose main task initialises (line 10), makes the call that sets RUNNING (line 20) and then
    loops (line 30)."""
    m = case.add(Mod(name), kind="core")
    main, init, loop = f"{prefix}_Main", f"{prefix}_Init", f"{prefix}_Loop"
    m.fn(main).fn(init).fn(loop)
    m.glob(f"CFE_{name.upper()}_ModuleEntry",
           STRUCT(S(service), FN(f"{prefix}_EarlyInit"), FN(main), I(0, 64), I(70), I(8192)), constant=True)
    at(m.call(main, init, loops=[]), 10)
    m.api(main, "WAIT", {0: I(3), 1: I(30000)}, loops=[], id=f"{name}#wait")
    at(m, 20)
    at(m.call(main, loop, loops=[3]), 30)
    return m


def build(order=("es", "b", "a"), app_uses=True, table_constant=True):
    """ES, CFE_A and CFE_B in the core object table in `order`, one application APPX."""
    c = Case(MODEL)
    es = core(c, "es", "CFE_ES", "ES")
    es.fn("CreateObjects")
    target = LOAD(LOAD(LOAD("@CFG", F(0)), {"index": "*", "var": "CreateObjects:iv1:0:1"}), F(1))
    es.call("CreateObjects", None, indirect=True, target=target)
    es.glob("OBJTAB", ARRAY(4, *[ADDR(f"@CFE_{n.upper()}_ModuleEntry") for n in order], I(0, 64)),
            constant=table_constant)
    es.glob("CFG", STRUCT(ADDR("@OBJTAB")), constant=True)
    a = core(c, "a", "CFE_A", "A")
    b = core(c, "b", "CFE_B", "B")
    # CFE_A uses the service in its initialisation and in its loop, and looks CFE_B up in its initialisation
    a.api("A_Init", "USE_SVC", {}, id="a#init")
    a.api("A_Loop", "USE_SVC", {}, id="a#loop")
    a.api("A_Init", "GET_ID", {0: S("CFE_B")}, id="a#getb")
    b.api("B_Init", "GET_ID", {0: S("CFE_B")}, id="b#getb")
    app = c.add(Mod("appx"))
    app.fn("APPX_Main").fn("APPX_Helper")
    if app_uses:
        app.api("APPX_Main", "USE_SVC", {}, id="appx#use")
    app.api("APPX_Main", "WAIT", {0: I(5), 1: I(1000)}, id="appx#wait5")
    app.api("APPX_Main", "WAIT", {0: I(3), 1: I(1000)}, id="appx#wait3")
    app.api("APPX_Helper", "USE_SVC", {}, id="appx#helper")  # no task reaches it
    c.app("appx", "APPX_Main", "APPX")
    return c


def run(case, **params):
    p = {"core_start_function": START_FUNCTION}
    p.update(params)
    return case.run(params=p)


def ev(out, eid):
    return [e for e in out["events"] if e["id"] == eid][0]


def rel(out, provider, consumer, rows="relations"):
    return [r for r in out[rows] if r["provider"] == provider and r["consumer"] == consumer][0]


class PureRulesTest(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(compare({"from": 3, "to": 3}, {"from": 4, "to": None})[0], "always_after")
        self.assertEqual(compare({"from": 6, "to": None}, {"from": 4, "to": 4})[0], "always_before")
        self.assertEqual(compare({"from": 4, "to": None}, {"from": 4, "to": None})[0], "may_run_before")
        # two events of the same gap are not ordered
        self.assertEqual(compare({"from": 4, "to": 4}, {"from": 4, "to": None})[0], "may_run_before")
        self.assertEqual(compare({"from": None, "to": None, "why_unknown": "x"}, {"from": 4, "to": 4})[0], "unknown")
        self.assertEqual(compare(None, {"from": 4, "to": 4})[0], "unknown")

    def test_union(self):
        u = union({"from": 4, "to": 4, "parts": ["a"]}, {"from": 6, "to": None, "parts": ["b"]})
        self.assertEqual((u["from"], u["to"], u["parts"]), (4, None, ["a", "b"]))


class CoreOrderTest(unittest.TestCase):
    def test_rows_are_read_in_table_order_not_by_name(self):
        out = run(build(order=("es", "b", "a")))
        co = out["contexts"]["configuration"]["core_order"]
        self.assertEqual([r["name"] for r in co["rows"]], ["CFE_ES", "CFE_B", "CFE_A"])
        self.assertEqual(co["table"], "OBJTAB")
        self.assertEqual([r["early_init"] for r in co["rows"]], ["ES_EarlyInit", "B_EarlyInit", "A_EarlyInit"])
        acts = [a["what"] for a in out["contexts"]["start_order"]["actions"]]
        self.assertLess(acts.index([a for a in acts if "A_EarlyInit" in a][0]),
                        acts.index([a for a in acts if "es_core_start" in a][0]))
        self.assertEqual([a.split(":")[0] for a in acts if "es_core_start" in a], ["row 0 CFE_ES", "row 1 CFE_B",
                                                                                 "row 2 CFE_A"])

    def test_table_that_is_not_constant_is_not_read(self):
        out = run(build(table_constant=False))
        probs = [p["what"] for p in out["contexts"]["configuration"]["problems"]]
        self.assertIn("core start order not read: the table is not exactly one constant global with an "
                      "initializer", probs)
        self.assertIsNone(out["contexts"]["configuration"]["core_order"]["rows"])
        # without the order the core tasks have no place, and nothing is said about their order
        self.assertIsNone(ev(out, "a#init")["start_position"]["from"])
        r = rel(out, "model:svc_task_init", "a#init")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "unknown")

    def test_parameter_none_switches_the_reading_off(self):
        out = run(build(), core_start_function=None)
        self.assertEqual(out["contexts"]["configuration"]["core_order"]["note"],
                         "parameter core_start_function is None")


class PositionsTest(unittest.TestCase):
    def test_split_at_the_call_that_sets_running(self):
        out = run(build(order=("es", "b", "a")))
        sp = out["contexts"]["start_order"]["splits"]["CFE_A:main"]
        self.assertEqual((sp["call"], sp["api"]), ("a#wait", "WAIT"))
        init, loop = ev(out, "a#init")["start_position"], ev(out, "a#loop")["start_position"]
        self.assertEqual(init["from"], init["to"])          # ends before the next action
        self.assertIsNone(loop["to"])                      # goes on
        self.assertEqual(init["from"], loop["from"])       # waits are not counted (default)

    def test_service_operation_is_placed_where_its_function_runs(self):
        out = run(build())
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertEqual(p["parts"], ["CFE_B:main: before WAIT at apps/b/b.c:20"])

    def test_unreached_code_of_an_application_module(self):
        out = run(build())
        p = ev(out, "appx#helper")["start_position"]
        self.assertEqual(p["parts"], ["APPX: code of its module that no task reaches"])
        self.assertEqual(p["from"], ev(out, "appx#use")["start_position"]["from"])


class CheckTest(unittest.TestCase):
    def test_order_follows_the_table(self):
        out = run(build(order=("es", "b", "a")))
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "always_after")
        self.assertEqual(rel(out, "model:svc_task_init", "a#loop")["checks"]["consumer_may_run_before_provider"],
                         "always_after")
        out = run(build(order=("es", "a", "b")))
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "always_before")
        self.assertEqual(rel(out, "model:svc_task_init", "a#loop")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")
        # the application starts after every core application is RUNNING, whatever the order
        self.assertEqual(rel(out, "model:svc_task_init", "appx#use")["checks"]["consumer_may_run_before_provider"],
                         "always_after")

    def test_always_after_is_a_reason_not_to_be_required(self):
        out = run(build(order=("es", "b", "a")))
        r = rel(out, "model:svc_task_init", "appx#use")
        self.assertEqual(r["level"], "resource_dependency")
        self.assertIn("ordered_by_start_up", r["checks"]["not_required_because"])
        self.assertEqual(r["checks"]["start_order"]["reason"], "the provider ends before the consumer starts")

    def test_always_before_and_may_run_before_do_not_change_the_level(self):
        out = run(build(order=("es", "a", "b")))
        for consumer in ("a#init", "a#loop"):
            r = rel(out, "model:svc_task_init", consumer)
            self.assertNotIn("ordered_by_start_up", r["checks"].get("not_required_because") or [])
        # the level is what the other checks give (here: the callers of a core main task are not followed)
        r = rel(out, "model:svc_task_init", "a#init")
        self.assertEqual((r["level"], r["checks"]["not_required_because"]),
                         ("resource_dependency", ["consumer_callers_not_seen"]))

    def test_old_checks_stay(self):
        out = run(build())
        r = rel(out, "core:CFE_B:es_core_start", "b#getb")
        self.assertTrue(r["checks"]["provider_starts_consumer"])
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_after")
        self.assertEqual(r["checks"]["provider_runs_before_consumer"], False)


class StepsTest(unittest.TestCase):
    def test_one_event_per_step(self):
        out = run(build())
        ids = sorted(e["id"] for e in out["events"] if e.get("non_api_op") == "es_main_start")
        self.assertEqual(ids, ["step:3:es_main_start", "step:4:es_main_start", "step:5:es_main_start"])
        self.assertEqual(ev(out, "step:5:es_main_start")["resource"]["key"], "5")

    def test_a_wait_for_a_state_is_provided_by_its_step(self):
        out = run(build())
        r = rel(out, "step:5:es_main_start", "appx#wait5")
        self.assertEqual(r["state"], "reached")
        self.assertNotEqual(r["level"], "association")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "may_run_before")
        self.assertFalse([u for u in out["unprovided"] if u["consumer"] == "appx#wait5"])

    def test_a_core_wait_is_before_its_step(self):
        out = run(build())
        r = rel(out, "step:3:es_main_start", "a#wait")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_before")


class LibraryTest(unittest.TestCase):
    """A library's initialisation function runs in the start-up context at its line and returns before the next
    line is read (es_startup_lib_entry: next_after returned)."""

    def run_with_lib(self, lib_first):
        c = build()
        lib = c.add(Mod("libz"), kind="lib")
        lib.fn("LIBZ_Init")
        lib.api("LIBZ_Init", "GET_ID", {0: S("APPX")}, id="libz#get")
        line = "CFE_LIB, libz, LIBZ_Init, LIBZ, 0, 0, 0x0, 0;"
        if lib_first:
            c.startup_lines.insert(0, line)
        else:
            c.startup_lines.append(line)
        model = MODEL.replace("""        start_order: {next_after: created, evidence: ["%s"]}
        evidence: ["%s"]
""" % (E, E), """        start_order: {next_after: created, evidence: ["%s"]}
        evidence: ["%s"]
  es_lib:
    key: "{name}"
    key_evidence: ["%s"]
    states: [registered]
    initial_state: {instances: [], evidence: ["%s"]}
    non_api_ops:
      es_startup_lib_entry:
        what: load of a library
        actor: CFE_ES
        runs_in: the start-up context
        trigger: "a startup-script entry whose first field is CFE_LIB"
        key: {script_field: 3}
        op: create
        post: [registered]
        start_order: {next_after: returned, evidence: ["%s"]}
        evidence: ["%s"]
""" % ((E,) * 6), 1).replace("{ops: [es_startup_entry], order_from: startup script}",
                             "{ops: [es_startup_entry, es_startup_lib_entry], order_from: startup script}")
        c.model_yaml = model
        return run(c)

    def test_library_code_is_at_its_line(self):
        out = self.run_with_lib(lib_first=True)
        p = ev(out, "libz#get@CFE_ES")["start_position"]
        self.assertEqual((p["from"], p["parts"]), (p["to"], ["CFE_ES:startup: startup script line 1"]))
        r = rel(out, "startup:2:es_startup_entry", "libz#get@CFE_ES", rows="same_actor")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_before")
        out = self.run_with_lib(lib_first=False)
        r = rel(out, "startup:1:es_startup_entry", "libz#get@CFE_ES", rows="same_actor")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_after")


class InitialStateFromTest(unittest.TestCase):
    def test_initial_state_holds_only_after_its_step(self):
        out = run(build())
        core_wait = rel(out, "step:3:es_main_start", "a#wait")
        self.assertFalse(core_wait["checks"]["initial_state_satisfies"])
        self.assertEqual(core_wait["checks"]["initial_state_from"]["consumer"], "before")
        app_wait = rel(out, "step:3:es_main_start", "appx#wait3")
        self.assertTrue(app_wait["checks"]["initial_state_satisfies"])
        self.assertEqual(app_wait["checks"]["initial_state_from"]["consumer"], "after")
        self.assertIn("initial_state_satisfies", app_wait["checks"]["not_required_because"])


class WaitModeTest(unittest.TestCase):
    def test_counted_core_waits_put_the_loop_after_core_ready(self):
        out = run(build(order=("es", "a", "b")), waits_counted_for_start_order="core")
        self.assertEqual(rel(out, "model:svc_task_init", "a#loop")["checks"]["consumer_may_run_before_provider"],
                         "always_after")
        sp = out["contexts"]["start_order"]["splits"]["CFE_A:main"]
        self.assertEqual(sp["waits_for_step"], 3)

    def test_unknown_mode_is_recorded(self):
        out = run(build(), waits_counted_for_start_order="maybe")
        self.assertIn("parameter waits_counted_for_start_order 'maybe' is not one of",
                      " ".join(out["contexts"]["start_order"]["problems"]))


class SplitMissTest(unittest.TestCase):
    def test_conditional_running_call_is_a_miss(self):
        c = build()
        a = [m for m in c.mods if m.name == "a"][0]
        wait = [x for x in a.api_calls if x["caller"] == "A_Main"][0]
        wait["guards"] = [fixture.GUARD(I(1), "eq", I(1))]
        out = run(c)
        self.assertEqual(out["contexts"]["start_order"]["splits"]["CFE_A:main"],
                         {"miss": "the first call that makes es_app running hold is under a condition or in a loop"})
        p = ev(out, "a#init")["start_position"]
        self.assertIsNone(p["to"])  # the whole task, without an end
        with open(os.path.join(out["paths"]["out"], "run.json")) as f:
            counts = json.load(f)["start_order"]["counts"]
        self.assertEqual(sum(counts["split_missed"].values()), 1)


MODEL_CHECK_BAD = [
    ("{ops: [es_core_start], order_from: core object table}", "{ops: [nothing], order_from: core object table}",
     "needs ops (non_api_ops) and order_from"),
    ("- {step: 4}", "- {step: 9}", "step 9 is not a step key of es_main_start"),
    ("holds_from: {op: es_main_start, step: 3,", "holds_from: {op: es_main_start, step: 7,",
     "initial_state.holds_from: needs op (a non_api_op) and one of its step keys"),
    ("next_after: created,", "next_after: later,", "start_order.next_after: must be one of"),
    ("if_arg: {index: 0, core: {min: 3}", "if_arg: {index: 4, core: {min: 3}", "post_if[0].if_arg: needs index"),
    ("performed_in: {function: B_Init,", "performed_in: {name: B_Init,", "performed_in: needs function"),
]


class ModelFieldsTest(unittest.TestCase):
    def test_model_check(self):
        from resdep.model import Model
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "m.yaml"), "w") as f:
            f.write(MODEL)
        m = Model.load(d, strict=False)
        m.check()
        self.assertEqual(m.errors, [])
        for old, new, msg in MODEL_CHECK_BAD:
            self.assertEqual(MODEL.count(old), 1, old)
            with open(os.path.join(d, "m.yaml"), "w") as f:
                f.write(MODEL.replace(old, new))
            m = Model.load(d, strict=False)
            m.check()
            self.assertIn(msg, "\n".join(m.errors), new)

    def test_check_model_against_the_source(self):
        root, mdir = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(root, "t.c"), "w") as f:
            f.write("int T_Init(void)\n{\n    return 0;\n}\nint T_Main(void)\n{\n    return T_Init();\n}\n")

        def check(performed, step=3, order_from="startup script"):
            with open(os.path.join(mdir, "m.yaml"), "w") as f:
                f.write("meta: {cfe: x, osal: x, bundle: x}\nresource_types:\n  r:\n    key: R\n    owner_service: X\n"
                        "    states: [s]\n    state_ops:\n      s: {created_by: [], removed_by: [], evidence: [\"t.c:1\"]}\n"
                        "    initial_state: {instances: [], evidence: [\"t.c:1\"], holds_from: {op: seq, step: %d, "
                        "evidence: [\"t.c:1\"]}}\n"
                        "    non_api_ops:\n      init:\n        performed_in: {function: %s, evidence: [\"t.c:1-4\"]}\n"
                        "        start_order: {next_after: returned, evidence: [\"t.c:5-8\"]}\n"
                        "        evidence: [\"t.c:1-4\"]\n"
                        "      seq:\n        key: {from_steps: key}\n        steps:\n"
                        "          - {key: 3, when: w, evidence: [\"t.c:5\"]}\n"
                        "        sequence:\n          - {ops: [init], order_from: %s}\n          - {step: 3}\n"
                        "        evidence: [\"t.c:5-8\"]\ncodes: {}\n" % (step, performed, order_from))
            r = subprocess.run([sys.executable, fixture_check_model(), mdir, root], capture_output=True, text=True)
            return r.returncode, r.stdout
        self.assertEqual(check("T_Init")[0], 0, check("T_Init")[1])
        rc, out = check("T_Main")
        self.assertEqual(rc, 1)
        self.assertIn("performed_in 'T_Main': no cited .c range contains the definition", out)
        rc, out = check("T_Init", step=4)
        self.assertIn("holds_from: step 4 is not a step of seq", out)
        rc, out = check("T_Init", order_from="a table")
        self.assertIn("order_from 'a table' not in", out)


def fixture_check_model():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "model", "cfs-v7.0.1",
                        "check_model.py")


class CrossBuildTest(unittest.TestCase):
    def test_the_check_is_compared_between_builds(self):
        from resdep.crossbuild import CHECK_FIELDS
        self.assertIn("consumer_may_run_before_provider", CHECK_FIELDS)


if __name__ == "__main__":
    unittest.main()
