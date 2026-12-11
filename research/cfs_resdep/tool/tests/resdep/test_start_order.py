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
  PEEK:
    resource: es_system_state
    op: query
    args:
      - {index: 0, role: key, what: state, normalize: "{value}"}
    pre: [reached]
    post: []
    on_unmet_pre:
      reached: {returns: NOT_YET, tolerated: false, evidence: ["%(e)s"]}
    unmet_pre_tolerated: false
    evidence: ["%(e)s"]
  CHILD:
    resource: svc
    op: use
    key_const: SVC
    args:
      - {index: 0, role: fn, what: entry, runs_in: new task}
    pre: []
    post: []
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


NULL_ROW = "null"


def build(order=("es", "b", "a"), app_uses=True, table_constant=True, rows=None, field=1, index="*",
          second_table=False, app_wait6=False, model=None):
    """ES, CFE_A and CFE_B in the core object table in `order`, one application APPX. rows: the table's rows
    (names, NULL_ROW for the null row; default `order` and a null row); field, index: the field and the index of the
    indirect call of CreateObjects; second_table: CreateObjects also calls the field of the rows of another table;
    app_wait6: APPX first waits for state 6. model: another model text (default MODEL)."""
    c = Case(model or MODEL)
    es = core(c, "es", "CFE_ES", "ES")
    es.fn("CreateObjects")
    target = LOAD(LOAD(LOAD("@CFG", F(0)), {"index": index, "var": "CreateObjects:iv1:0:1"}), F(field))
    es.call("CreateObjects", None, indirect=True, target=target)
    rows = list(order) + [NULL_ROW] if rows is None else rows
    es.glob("OBJTAB", ARRAY(len(rows), *[I(0, 64) if n == NULL_ROW else ADDR(f"@CFE_{n.upper()}_ModuleEntry")
                                         for n in rows]), constant=table_constant)
    es.glob("CFG", STRUCT(ADDR("@OBJTAB")), constant=True)
    if second_table:
        es.call("CreateObjects", None, indirect=True,
                target=LOAD(LOAD("@OBJTAB2", {"index": "*", "var": "CreateObjects:iv2:0:1"}), F(1)))
        es.glob("OBJTAB2", ARRAY(2, ADDR("@CFE_ES_ModuleEntry"), I(0, 64)), constant=True)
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
    if app_wait6:
        app.api("APPX_Main", "WAIT", {0: I(6), 1: I(1000)}, id="appx#wait6")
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
        self.assertEqual(r["checks"]["provider_runs_before_consumer"], False)

    def test_a_task_begins_during_the_action_that_starts_it(self):
        # ES finishes the record after the task exists (cfe_es_apps.c:848-869): the action's effect is not ordered
        # before the task's code; the action of an earlier row is
        out = run(build(order=("es", "b", "a")))
        r = rel(out, "core:CFE_B:es_core_start", "b#getb")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "may_run_before")
        self.assertNotIn("ordered_by_start_up", r["checks"]["not_required_because"])
        r = rel(out, "core:CFE_B:es_core_start", "a#getb")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "always_after")
        p = ev(out, "b#getb")["start_position"]
        self.assertEqual(p["from"], ev(out, "core:CFE_B:es_core_start")["start_position"]["from"])
        self.assertEqual(p["from"], p["to"])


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

    def test_the_wait_of_the_call_that_ends_the_start_is_on_both_sides(self):
        # the call raises RUNNING and then waits for the step (cfe_es_api.c:528-607): the effect that makes
        # RUNNING is before the next action, the wait may go on after the step
        out = run(build())
        r = rel(out, "step:3:es_main_start", "a#wait")
        self.assertEqual(r["checks"]["consumer_may_run_before_provider"], "may_run_before")
        wait, running = ev(out, "a#wait")["start_position"], ev(out, "a#wait+also0")["start_position"]
        self.assertIsNone(wait["to"])
        self.assertEqual(running["from"], running["to"])
        self.assertEqual(wait["from"], running["from"])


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
        c = build()
        a = [m for m in c.mods if m.name == "a"][0]
        a.api("A_Init", "PEEK", {0: I(3)}, id="a#peek")
        out = run(c)
        peek = rel(out, "step:3:es_main_start", "a#peek")
        self.assertFalse(peek["checks"]["initial_state_satisfies"])
        self.assertEqual(peek["checks"]["initial_state_from"]["consumer"], "before")
        # a consumer on both sides of the step keeps the value of the instances
        core_wait = rel(out, "step:3:es_main_start", "a#wait")
        self.assertEqual(core_wait["checks"]["initial_state_from"]["consumer"], "partly")
        self.assertTrue(core_wait["checks"]["initial_state_satisfies"])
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


def mod(case, name):
    return [m for m in case.mods if m.name == name][0]


def counts(out):
    with open(os.path.join(out["paths"]["out"], "run.json")) as f:
        return json.load(f)["start_order"]["counts"]


class BoundaryTest(unittest.TestCase):
    """The edges of the rules: equal times are not ordered, and the bounds of initial_state_at."""

    def test_equal_ends_are_not_ordered(self):
        self.assertEqual(compare({"from": 3, "to": 5}, {"from": 5, "to": None})[0], "may_run_before")
        self.assertEqual(compare({"from": 5, "to": None}, {"from": 3, "to": 5})[0], "may_run_before")
        self.assertEqual(compare({"from": 3, "to": 4}, {"from": 5, "to": None})[0], "always_after")
        self.assertEqual(compare({"from": 6, "to": None}, {"from": 3, "to": 5})[0], "always_before")

    def test_initial_state_at(self):
        from resdep.infer import initial_state_at

        def where(lo, hi, at=7):
            return initial_state_at({"start_position": {"from": lo, "to": hi, "initial_state_from":
                                                        {"op": "x", "step": 3, "time": at}}}, True)["consumer"]
        self.assertEqual(where(8, None), "after")
        self.assertEqual(where(7, 7), "partly")     # in the step's own action: not after it
        self.assertEqual(where(3, 6), "before")
        self.assertEqual(where(3, 7), "partly")
        self.assertEqual(where(3, None), "partly")  # no end: not before
        self.assertEqual(where(None, None), "unknown")


class SplitRulesTest(unittest.TestCase):
    def test_code_reached_from_both_sides_is_on_both_sides(self):
        c = build()
        a = mod(c, "a")
        a.fn("A_Common")
        at(a.call("A_Main", "A_Common", loops=[]), 5)
        at(a.call("A_Main", "A_Common", loops=[]), 35)
        a.api("A_Common", "USE_SVC", {}, id="a#common")
        out = run(c)
        p = ev(out, "a#common")["start_position"]
        self.assertIsNone(p["to"])
        self.assertEqual(p["from"], ev(out, "a#init")["start_position"]["from"])

    def test_running_call_in_a_loop_is_a_miss(self):
        c = build()
        wait = [x for x in mod(c, "a").api_calls if x["caller"] == "A_Main"][0]
        wait["loops"], wait["in_loop"] = [7], True
        out = run(c)
        self.assertEqual(out["contexts"]["start_order"]["splits"]["CFE_A:main"],
                         {"miss": "the first call that makes es_app running hold is under a condition or in a loop"})
        self.assertIsNone(ev(out, "a#init")["start_position"]["to"])

    def test_the_first_running_call_in_the_source_is_the_split(self):
        c = build()
        a = mod(c, "a")
        a.api("A_Main", "WAIT", {0: I(4), 1: I(1)}, id="a#wait4", loops=[])
        at(a, 40)
        out = run(c)
        self.assertEqual(out["contexts"]["start_order"]["splits"]["CFE_A:main"]["call"], "a#wait")

    def test_running_call_reached_before_the_first_one_is_a_miss(self):
        c = build()
        mod(c, "a").api("A_Init", "WAIT", {0: I(3), 1: I(1)}, id="a#early", loops=[])
        out = run(c)
        self.assertTrue(out["contexts"]["start_order"]["splits"]["CFE_A:main"]["miss"].startswith(
            "a call that may make es_app running hold is reached before the first one"))
        self.assertIsNone(ev(out, "a#init")["start_position"]["to"])

    def test_if_arg_bounds_decide_the_split_of_an_application(self):
        # waits counted for every application: the split is the first call that makes RUNNING for an application,
        # state 5 and not 6 (if_arg app: min 5, max 5)
        out = run(build(app_wait6=True), waits_counted_for_start_order="all")
        sp = out["contexts"]["start_order"]["splits"]["APPX:main"]
        self.assertEqual(sp["call"], "appx#wait5")
        # the action of an application does not wait for a state: the code before the split has no end
        self.assertIsNone(ev(out, "appx#use")["start_position"]["to"])

    def test_core_mode_does_not_split_applications(self):
        out = run(build(), waits_counted_for_start_order="core")
        self.assertIsNone(out["contexts"]["start_order"]["splits"].get("APPX:main"))
        self.assertIsNone(ev(out, "appx#use")["start_position"]["to"])
        self.assertEqual(counts(out)["waits_counted"], 3)


class ChildTest(unittest.TestCase):
    def build(self, from_code_without_actor):
        c = build()
        es = mod(c, "es")
        es.fn("ES_Spawn").fn("ES_Child")
        at(es.call("ES_Main", "ES_Spawn", loops=[]), 40)
        es.api("ES_Spawn", "CHILD", {0: FN("ES_Child")}, id="es#spawn")
        es.api("ES_Child", "USE_SVC", {}, id="es#child")
        if from_code_without_actor:
            es.call("CreateObjects", "ES_Spawn")
        return run(c)

    def test_a_child_task_has_no_end_and_starts_at_its_creating_call(self):
        out = self.build(False)
        p = ev(out, "es#child")["start_position"]
        self.assertIsNone(p["to"])
        self.assertEqual(p["from"], ev(out, "es#spawn")["start_position"]["from"])
        self.assertEqual(counts(out)["created_also_from_code_without_actor"], 0)

    def test_creating_function_also_called_by_code_without_an_actor(self):
        # CreateObjects is code of the start-up context that no task reaches: the child may start from the first
        # action of the sequence on
        out = self.build(True)
        p = ev(out, "es#child")["start_position"]
        self.assertEqual(p["from"], 1)
        self.assertIn("CFE_ES:child:ES_Child: also created by code without an actor", p["parts"])
        self.assertGreater(counts(out)["created_also_from_code_without_actor"], 0)
        from resdep.order import part_kind
        self.assertEqual(part_kind("CFE_ES:child:ES_Child: also created by code without an actor"),
                         "child task also created by code without an actor")


class UnfollowedIndirectCallTest(unittest.TestCase):
    """Code that an address-taken function reaches may be called by any indirect call that the graph does not
    follow, from the earliest such call on, with no end (design.md 3.13)."""

    def check(self, out, p, c):
        return rel(out, p, c)["checks"]["consumer_may_run_before_provider"]

    def build(self, indirect_in=None, provider_taken=False, consumer_taken=False):
        c = build()
        a = mod(c, "a")
        a.fn("A_Cb")
        a.call("A_Init", "A_Cb")
        a.api("A_Cb", "USE_SVC", {}, id="a#cb")
        if consumer_taken:
            a.call("A_Loop", "A_Cb")
        a.glob("A_CBTAB", STRUCT(FN("A_Cb")), constant=True)
        if provider_taken:
            mod(c, "b").glob("B_TAB", STRUCT(FN("B_Init")), constant=True)
        if indirect_in == "a_after":
            at(mod(c, "a").call("A_Main", None, indirect=True), 35)
        elif indirect_in == "es_loop":
            mod(c, "es").call("ES_Loop", None, indirect=True)
        return run(c)

    def test_address_taken_code_before_the_split_is_opened_by_an_unfollowed_indirect_call(self):
        out = self.build("a_after")
        p = ev(out, "a#cb")["start_position"]
        self.assertEqual((p["from"], p["to"]), (11, None))
        self.assertEqual(counts(out)["events_opened_by_unfollowed_indirect_calls"], 1)
        self.assertEqual(out["contexts"]["start_order"]["opened_by_unfollowed_indirect_calls"], ["a#cb: a:A_Cb"])
        # code that no address-taken function reaches keeps its end
        p = ev(out, "a#init")["start_position"]
        self.assertEqual(p["from"], p["to"])

    def test_without_an_unfollowed_indirect_call_it_keeps_its_end(self):
        # the only indirect call is the start function's call of the EarlyInit rows, whose targets were read
        out = self.build(None)
        p = ev(out, "a#cb")["start_position"]
        self.assertEqual(p["from"], p["to"])
        self.assertEqual(counts(out)["events_opened_by_unfollowed_indirect_calls"], 0)
        self.assertEqual(counts(out)["read_dispatch_sites"], 1)
        self.assertIsNone(counts(out)["earliest_unfollowed_indirect_call"])

    def test_provider_opened_by_the_indirect_call_of_another_task(self):
        # B_Init is address-taken and ES's loop has an indirect call the graph does not follow: ES may call B_Init
        # from ES's own start (7) on, so CFE_A's initialisation is not always after it
        out = self.build("es_loop", provider_taken=True)
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertEqual((p["from"], p["to"]), (7, None))
        self.assertEqual(self.check(out, "model:svc_task_init", "a#init"), "may_run_before")
        self.assertEqual(counts(out)["earliest_unfollowed_indirect_call"], 7)

    def test_the_indirect_call_of_a_child_starts_with_the_task_that_creates_it(self):
        # the only unfollowed indirect call is in a child task that CFE_A creates in its initialisation: no such call
        # runs before CFE_A's start (11), and the consumer in address-taken code reached from CFE_A's loop keeps 11
        c = build()
        a = mod(c, "a")
        a.fn("A_Child").fn("A_Cb")
        a.api("A_Init", "CHILD", {0: FN("A_Child")}, id="a#spawn")
        a.call("A_Child", None, indirect=True)
        a.call("A_Loop", "A_Cb")
        a.api("A_Cb", "USE_SVC", {}, id="a#cb")
        a.glob("A_CBTAB", STRUCT(FN("A_Cb")), constant=True)
        out = run(c)
        self.assertEqual(counts(out)["earliest_unfollowed_indirect_call"], 11)
        self.assertEqual(ev(out, "a#cb")["start_position"]["from"], 11)

    def test_without_the_address_the_provider_keeps_its_end(self):
        out = self.build("es_loop")
        self.assertEqual(self.check(out, "model:svc_task_init", "a#init"), "always_after")

    def test_consumer_starts_at_the_earliest_unfollowed_indirect_call(self):
        out = self.build("es_loop", consumer_taken=True)
        p = ev(out, "a#cb")["start_position"]
        self.assertEqual((p["from"], p["to"]), (7, None))
        self.assertIn("CFE_A: may be called by an indirect call that the graph does not follow", p["parts"])
        self.assertEqual(self.check(out, "model:svc_task_init", "a#cb"), "may_run_before")

    def child(self, also_in_table):
        c = build()
        a = mod(c, "a")
        a.fn("A_Child")
        a.api("A_Init", "CHILD", {0: FN("A_Child")}, id="a#spawn")
        a.api("A_Child", "USE_SVC", {}, id="a#child")
        if also_in_table:
            a.glob("A_CTAB", STRUCT(FN("A_Child")), constant=True)
        mod(c, "es").call("ES_Loop", None, indirect=True)
        return run(c)

    def test_child_entry_whose_address_only_starts_the_child_is_excluded(self):
        out = self.child(False)
        self.assertEqual(ev(out, "a#child")["start_position"]["from"], 11)
        self.assertEqual(self.check(out, "model:svc_task_init", "a#child"), "always_after")
        self.assertEqual(counts(out)["address_taken_entries_excluded"], {"main": 3, "child": 1})

    def target_case(self, in_entry_dispatch):
        # an indirect call whose resolved target names the child entry: in the task entry function of the task
        # creation (parameter task_entry_functions; ES's task entry point calls the entry kept in the task record)
        # or in other code
        c = build()
        a = mod(c, "a")
        a.fn("A_Child")
        a.api("A_Init", "CHILD", {0: FN("A_Child")}, id="a#spawn")
        a.api("A_Child", "USE_SVC", {}, id="a#child")
        es = mod(c, "es")
        if in_entry_dispatch:
            es.fn("ES_TaskEntry")
            es.call("ES_TaskEntry", None, indirect=True, target=FN("A_Child"))
        else:
            es.call("ES_Loop", None, indirect=True, target=FN("A_Child"))
        return run(c, task_entry_functions=[{"function": "ES_TaskEntry", "evidence": "es.c:1"}])

    def test_a_resolved_target_in_the_task_entry_function_is_the_start_of_the_task(self):
        out = self.target_case(True)
        self.assertEqual(ev(out, "a#child")["start_position"]["from"], 11)
        self.assertEqual(counts(out)["address_taken_entries_excluded_with_target_reads"], 1)
        self.assertEqual(counts(out)["start_sites_in_task_entry_functions"], 1)

    def test_a_resolved_target_elsewhere_is_a_call_of_the_entry(self):
        # ES's loop calls the child entry through a pointer: that call is not the start of CFE_A's child, so the
        # entry is not excluded and its code may run from ES's start (7) on
        out = self.target_case(False)
        self.assertEqual(ev(out, "a#child")["start_position"]["from"], 7)
        self.assertEqual(self.check(out, "model:svc_task_init", "a#child"), "may_run_before")
        self.assertEqual(counts(out)["address_taken_entries_excluded"], {"main": 3})
        self.assertEqual(counts(out)["entries_named_by_other_indirect_calls"], 1)

    def test_a_main_entry_named_by_another_indirect_call_is_not_excluded(self):
        c = build()
        mod(c, "es").call("ES_Loop", None, indirect=True, target=FN("A_Main"))
        out = run(c)
        p = ev(out, "a#init")["start_position"]
        self.assertEqual((p["from"], p["to"]), (7, None))
        self.assertEqual(self.check(out, "model:svc_task_init", "a#init"), "may_run_before")

    def test_child_entry_whose_address_is_also_in_a_table_is_not_excluded(self):
        out = self.child(True)
        self.assertEqual(ev(out, "a#child")["start_position"]["from"], 7)
        self.assertEqual(self.check(out, "model:svc_task_init", "a#child"), "may_run_before")
        self.assertEqual(counts(out)["address_taken_entries_excluded"], {"main": 3})

    def test_application_code_is_not_called_before_its_module_is_loaded(self):
        c = build()
        app = mod(c, "appx")
        app.fn("APPX_Cb")
        app.call("APPX_Main", "APPX_Cb")
        app.api("APPX_Cb", "USE_SVC", {}, id="appx#cb")
        app.glob("APPX_TAB", STRUCT(FN("APPX_Cb")), constant=True)
        mod(c, "es").call("ES_Loop", None, indirect=True)
        out = run(c)
        load = ev(out, "appx#use")["start_position"]["from"]
        self.assertEqual(ev(out, "appx#cb")["start_position"]["from"], load)
        self.assertGreater(load, 7)

    def test_creating_function_reached_by_an_unfollowed_indirect_call(self):
        c = build()
        es = mod(c, "es")
        es.fn("ES_Spawn").fn("ES_Child")
        at(es.call("ES_Main", "ES_Spawn", loops=[]), 40)
        es.api("ES_Spawn", "CHILD", {0: FN("ES_Child")}, id="es#spawn")
        es.api("ES_Child", "USE_SVC", {}, id="es#child")
        mod(c, "b").glob("B_TAB", STRUCT(FN("ES_Spawn")), constant=True)
        mod(c, "b").call("B_Loop", None, indirect=True)
        out = run(c)
        p = ev(out, "es#child")["start_position"]
        self.assertEqual(p["from"], 7)
        self.assertIn("CFE_ES:child:ES_Child: also created through an indirect call that the graph does not follow",
                      p["parts"])
        self.assertEqual(counts(out)["created_also_by_unfollowed_indirect_calls"], 1)


class CodeWithoutActorTest(unittest.TestCase):
    """Code that code without an actor also reaches by direct calls may run from that code's earliest place on,
    with no end; not only when it creates a child task (design.md 3.13)."""

    def test_provider_also_called_by_the_start_up_context(self):
        c = build()
        mod(c, "es").call("CreateObjects", "B_Init")
        out = run(c)
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertEqual((p["from"], p["to"]), (1, None))
        self.assertIn("CFE_B: also reached from code without an actor", p["parts"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")

    def test_consumer_also_called_by_the_start_up_context(self):
        c = build()
        a = mod(c, "a")
        a.fn("A_Helper")
        a.call("A_Init", "A_Helper")
        a.api("A_Helper", "USE_SVC", {}, id="a#help")
        mod(c, "es").call("CreateObjects", "A_Helper")
        out = run(c)
        p = ev(out, "a#help")["start_position"]
        self.assertEqual((p["from"], p["to"]), (1, None))
        self.assertEqual(counts(out)["events_also_reached_from_code_without_actor"], 1)
        self.assertEqual(rel(out, "model:svc_task_init", "a#help")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")


class SplitGuardChildTest(unittest.TestCase):
    """The call that ends a core task's start must be the first call that makes RUNNING hold for its application:
    also a child task or callback of the same application created before it may make it hold (the wait sets RUNNING
    for the application of the calling task, cfe_es_api.c:463-471,533-573)."""

    def build(self, waits):
        c = build()
        b = mod(c, "b")
        b.fn("B_Child").fn("B_Work")
        b.api("B_Init", "CHILD", {0: FN("B_Child")}, id="b#spawn")
        b.call("B_Child", "B_Work")
        if waits:
            b.api("B_Work", "WAIT", {0: I(3), 1: I(30000)}, id="b#childwait")
        return run(c)

    def test_a_child_created_before_the_call_that_may_set_running_is_a_miss(self):
        out = self.build(True)
        self.assertEqual(list(out["contexts"]["start_order"]["splits"]["CFE_B:main"]), ["miss"])
        self.assertIn("a task of the application created before", out["contexts"]["start_order"]["splits"]
                      ["CFE_B:main"]["miss"])
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertIsNone(p["to"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")

    def test_a_child_that_does_not_set_running_keeps_the_split(self):
        out = self.build(False)
        self.assertIn("call", out["contexts"]["start_order"]["splits"]["CFE_B:main"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "always_after")

    def test_a_call_into_another_module_before_the_split_is_scanned(self):
        # B's initialisation calls a function of CFE_A's module directly (the graph does not follow it), and that
        # function waits: it may make RUNNING hold for CFE_B before B's own wait
        c = build()
        mod(c, "a").fn("A_Wait")
        mod(c, "a").api("A_Wait", "WAIT", {0: I(3), 1: I(30000)}, id="a#otherwait")
        mod(c, "b").call("B_Init", "A_Wait")
        out = run(c)
        self.assertIn("miss", out["contexts"]["start_order"]["splits"]["CFE_B:main"])


class CrossModuleCallTest(unittest.TestCase):
    """A direct call into a module whose code the graph does not follow runs the callee in the caller's task: the
    callee may run from the start of the caller's roots on, with no end (design.md 3.13)."""

    def build(self, caller_root):
        c = build()
        a = mod(c, "a")
        a.fn("A_H")
        a.call("A_Init", "A_H")
        a.api("A_H", "USE_SVC", {}, id="a#h")
        if caller_root:
            mod(c, "es").call("ES_Loop", "A_H")
        return run(c)

    def test_function_called_by_another_task_across_modules(self):
        out = self.build(True)
        p = ev(out, "a#h")["start_position"]
        self.assertEqual((p["from"], p["to"]), (7, None))
        self.assertIn("CFE_A: also called from another task by a call the graph does not follow", p["parts"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#h")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")
        self.assertEqual(counts(out)["events_also_called_across_modules"], 1)

    def test_without_the_call_it_keeps_its_end(self):
        out = self.build(False)
        p = ev(out, "a#h")["start_position"]
        self.assertEqual((p["from"], p["to"]), (11, 11))
        self.assertEqual(rel(out, "model:svc_task_init", "a#h")["checks"]["consumer_may_run_before_provider"],
                         "always_after")

    def test_provider_called_by_another_task_across_modules(self):
        c = build()
        mod(c, "es").call("ES_Loop", "B_Init")
        out = run(c)
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertEqual((p["from"], p["to"]), (7, None))
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")


def with_psp(c, bsp_calls_b=False, start_calls_b=False, weak_default=False):
    """A PSP whose start function runs the module initialisation and then calls ES's main function through constant
    globals (as in test_contexts.psp_case), and a BSP main that calls the start function. weak_default: the BSP module
    also defines a default start function of the same name (the build links the PSP's), so the facts resolve main's
    call to the BSP's own definition."""
    psp = c.add(Mod("psp"), kind="psp")
    start, init, dispatch = "OS_Application_Startup", "CFE_PSP_ModuleInit", "CFE_PSP_ModuleInitList"
    psp.fn(start).fn(init).fn(dispatch).fn("DrvInit")
    psp.call(start, init)
    psp.call(init, dispatch)
    psp.call(dispatch, None, indirect=True, target=LOAD(LOAD("@CFE_PSP_BASE_MODULE_LIST", fixture.X("*"), F(1)),
                                                         F(2)))
    psp.glob("CFE_PSP_BASE_MODULE_LIST", ARRAY(2, STRUCT(S("drv"), ADDR("@DrvApi")), fixture.ZEROS(1, 16)),
             constant=True)
    psp.glob("DrvApi", STRUCT(I(1), I(0), FN("DrvInit")), constant=True)
    psp.glob("GLOBAL_CONFIGDATA", STRUCT(*([I(0)] * 12 + [ADDR("@GLOBAL_CFE_CONFIGDATA")])), constant=True)
    psp.glob("GLOBAL_CFE_CONFIGDATA", STRUCT(I(0), FN("ES_Main")), constant=True)
    if start_calls_b:
        psp.call(start, "B_Init")
    psp.call(start, None, indirect=True, target=LOAD(LOAD("@GLOBAL_CONFIGDATA", F(12)), F(1)))
    bsp = c.add(Mod("bsp"), kind="osal")
    bsp.fn("main").fn("BSP_Run")
    if weak_default:
        bsp.fn(start)
    bsp.call("main", start)
    bsp.call("main", "BSP_Run")
    if bsp_calls_b:
        bsp.call("BSP_Run", "B_Init")
    return c


class PlatformStartCodeTest(unittest.TestCase):
    """The PSP's start function and the code that calls it (the BSP main) run at the platform start-up, before the
    start-up sequence: code they reach is bounded by the first action (design.md 3.13, 4.1)."""

    def test_the_platform_start_is_read(self):
        out = run(with_psp(build()))
        acts = out["contexts"]["start_order"]["actions"]
        self.assertEqual(acts[0]["what"], "platform start-up (before the cFE main function is called)")
        # the PSP's dispatch of the Init slots, the start function's call of the main function, ES's EarlyInit call
        self.assertEqual(counts(out)["read_dispatch_sites"], 3)
        self.assertEqual(counts(out)["platform_start_functions"], 2)

    def test_code_the_start_function_calls(self):
        out = run(with_psp(build(), start_calls_b=True))
        p = ev(out, "model:svc_task_init")["start_position"]
        self.assertEqual((p["from"], p["to"]), (1, None))

    def test_code_the_bsp_main_reaches(self):
        for weak in (False, True):
            out = run(with_psp(build(), bsp_calls_b=True, weak_default=weak))
            p = ev(out, "model:svc_task_init")["start_position"]
            self.assertEqual((p["from"], p["to"]), (1, None), weak)
            self.assertEqual(counts(out)["platform_start_functions"], 3 if weak else 2)


C1_TABLE = {"global": "OBJTAB1", "fields": {"ObjectType": 0, "ObjectName": 1, "FuncPtrUnion": 2},
            "core_task_types": [1], "evidence": "es_start.h:1-9"}


def c1_build(function_call_types):
    """ES, CFE_A and CFE_B as task rows of one typed table, one function-call row; ES's start function calls the
    function field of the rows (the facts name every function of the field, also the task entries)."""
    c = Case(MODEL)
    es = core(c, "es", "CFE_ES", "ES")
    a = core(c, "a", "CFE_A", "A")
    b = core(c, "b", "CFE_B", "B")
    for m in (es, a, b):
        m.globals[:] = []
    a.api("A_Init", "USE_SVC", {}, id="a#init")
    es.fn("CreateObjects").fn("ES_Call")
    row = lambda t, n, f: STRUCT(I(t), S(n), STRUCT(FN(f)))
    es.glob("OBJTAB1", ARRAY(5, row(4, "call", "ES_Call"), row(1, "CFE_ES", "ES_Main"), row(1, "CFE_B", "B_Main"),
                             row(1, "CFE_A", "A_Main"), fixture.ZEROS(1, 24)))
    alts = fixture.PHI(FN("ES_Call"), FN("ES_Main"), FN("B_Main"), FN("A_Main"))
    es.call("CreateObjects", None, indirect=True,
            target=LOAD("@OBJTAB1", {"index": "*", "var": "CreateObjects:iv1:0:1"}, F(2), frm=[{"init": alts}]))
    es.call("ES_Loop", None, indirect=True)   # an unfollowed indirect call from ES's start on
    table = dict(C1_TABLE)
    if function_call_types is not None:
        table["function_call_types"] = function_call_types
    return run(c, core_object_table=table, core_start_function=None)


class TypedTableDispatchTest(unittest.TestCase):
    """A cFE that declares its core services in one typed table calls the function field only of the rows of its
    function-call type (C1 cfe_es_start.c:718,831-839): that call is a read dispatch site, and the task entries the
    facts also name in its target are not called there."""

    def test_the_function_call_site_is_read(self):
        out = c1_build([4])
        self.assertEqual(counts(out)["read_dispatch_sites"], 1)
        co = out["contexts"]["configuration"]["core_order"]
        self.assertEqual(co["function_call_targets"], ["ES_Call"])
        # the three task entries the facts name at that site are not called there
        self.assertEqual(counts(out)["address_taken_entries_excluded_named_but_not_called"], 3)
        self.assertEqual(counts(out)["entries_named_by_other_indirect_calls"], 0)
        p = ev(out, "a#init")["start_position"]
        self.assertEqual(p["from"], p["to"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "always_after")

    def test_without_the_function_call_types_the_call_names_the_task_entries(self):
        out = c1_build(None)
        self.assertEqual(counts(out)["read_dispatch_sites"], 0)
        self.assertEqual(counts(out)["entries_named_by_other_indirect_calls"], 3)
        p = ev(out, "a#init")["start_position"]
        self.assertIsNone(p["to"])
        self.assertEqual(rel(out, "model:svc_task_init", "a#init")["checks"]["consumer_may_run_before_provider"],
                         "may_run_before")


class EarliestCountTest(unittest.TestCase):
    def test_the_earliest_unfollowed_indirect_call_is_counted_without_address_taken_code(self):
        c = build()
        mod(c, "es").call("ES_Loop", None, indirect=True)
        out = run(c)
        self.assertEqual(counts(out)["earliest_unfollowed_indirect_call"], 7)


class FollowedTargetTest(unittest.TestCase):
    def test_a_resolved_target_the_graph_drops_is_not_followed(self):
        # with follow_resolved_indirect_calls the graph follows a resolved target only into a followed module; a
        # target in a core module is dropped, so the call is still one the graph does not follow
        c = build()
        mod(c, "b").glob("B_TAB", STRUCT(FN("B_Init")), constant=True)
        mod(c, "es").call("ES_Loop", None, indirect=True, target=FN("B_Init"))
        for follow in (False, True):
            out = run(c, follow_resolved_indirect_calls=follow)
            p = ev(out, "model:svc_task_init")["start_position"]
            self.assertEqual((p["from"], p["to"]), (7, None), follow)


class TableRefusalTest(unittest.TestCase):
    def problems(self, out):
        return [p["what"] for p in out["contexts"]["configuration"]["problems"]]

    def test_table_without_null_row(self):
        out = run(build(rows=["es", "b", "a"]))
        self.assertIn("core start order not read: the table has no null row", self.problems(out))
        self.assertIsNone(out["contexts"]["configuration"]["core_order"]["rows"])

    def test_rows_after_the_null_row_are_not_read(self):
        out = run(build(rows=["es", "b", NULL_ROW, "a"]))
        co = out["contexts"]["configuration"]["core_order"]
        self.assertEqual([r["name"] for r in co["rows"]], ["CFE_ES", "CFE_B"])
        self.assertIn("core services that are not rows of the core object table", self.problems(out))

    def test_two_tables_are_refused(self):
        out = run(build(second_table=True))
        self.assertTrue([p for p in self.problems(out) if "exactly one table" in p])
        self.assertIsNone(out["contexts"]["configuration"]["core_order"]["rows"])

    def test_only_the_early_init_field_of_every_row_is_read(self):
        for kw in ({"field": 2}, {"index": 0}):
            out = run(build(**kw))
            self.assertTrue([p for p in self.problems(out) if "exactly one table" in p], kw)
            self.assertIsNone(out["contexts"]["configuration"]["core_order"]["rows"], kw)


class ConsumerWithoutActorTest(unittest.TestCase):
    def test_a_provided_consumer_without_an_actor_is_listed(self):
        c = build()
        b = mod(c, "b")
        b.fn("B_Unreached")
        b.api("B_Unreached", "USE_SVC", {}, id="b#lost")
        out = run(c)
        self.assertFalse([u for u in out["unprovided"] if u["consumer"] == "b#lost"])
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as f:
            r = json.load(f)
        self.assertIn("b#lost ready", r["consumers_without_actor_provided"])
        self.assertEqual(r["counts"]["consumers_without_actor_provided"], len(r["consumers_without_actor_provided"]))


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
