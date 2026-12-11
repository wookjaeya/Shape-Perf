"""Messages that a service API sends inside the call (design.md 3.14): the model's side_effects with `sent_in`, the
send event in the task of the caller with the message ID read from the build, the relations with the receivers and
the subscribers of that ID, and the coverage record that accounts for every transmit the API code reaches."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

import fixture
from fixture import ADDR, LOAD, OUT, S, I, Case, Mod, core_module

from resdep.model import Model

MODEL = """
meta: {cfe: test, osal: test}
resource_types:
  sb_pipe:
    key: "{name}"
    key_evidence: ["sb.c:1"]
    states: [created]
    initial_state: {instances: [], evidence: ["sb.c:1"]}
    links:
      subscription:
        to: sb_route
        made_by:
          SUB: {pipe_arg: 1, key_arg: 0}
          SUB_LOCAL: {pipe_arg: 1, key_arg: 0}
        evidence: ["sb.c:1"]
  sb_route:
    key: "{msgid}"
    key_evidence: ["sb.c:1"]
    states: [subscribed, published]
    initial_state: {instances: [], evidence: ["sb.c:1"]}
    scoped_by: {resource: sb_pipe, states: [subscribed], evidence: ["sb.c:1"]}
  sb_service:
    key: "CFE_SB"
    key_evidence: ["sb.c:1"]
    states: [sub_reporting]
    initial_state: {instances: [], evidence: ["sb.c:1"]}
messages:
  report:
    what: report of a new subscription
    api: CFE_SB_TransmitMsg
    evidence: ["sb.c:1"]
transmits_not_modelled:
  EVS_Gen:
    what: event message
    why: later stage
    evidence: ["evs.c:1"]
apis:
  CFE_SB_CreatePipe:
    resource: sb_pipe
    op: create
    args:
      - {index: 0, role: out, what: pipe_id}
      - {index: 2, role: key, what: name, normalize: "{value}"}
    pre: []
    post: [created]
    evidence: ["sb.c:1"]
  SUB:
    resource: sb_route
    op: register
    args:
      - {index: 0, role: key, what: msgid, normalize: "{value}"}
      - {index: 1, role: key, what: pipe_id, via: handle, resource: sb_pipe}
    pre: []
    post: [subscribed]
    also:
      - {resource: sb_pipe, op: use, key: {arg: 1, via: handle}, pre: [created], evidence: ["sb.c:1"]}
    side_effects:
      - kind: transmit
        message: report
        when: reporting is enabled
        sent_in: {function: SendReport, evidence: ["sb.c:1"]}
        requires: {resource: sb_service, key: CFE_SB, states: [sub_reporting]}
        evidence: ["sb.c:1"]
    evidence: ["sb.c:1"]
  SUB_LOCAL:
    resource: sb_route
    op: register
    args:
      - {index: 0, role: key, what: msgid, normalize: "{value}"}
      - {index: 1, role: key, what: pipe_id, via: handle, resource: sb_pipe}
    pre: []
    post: [subscribed]
    also:
      - {resource: sb_pipe, op: use, key: {arg: 1, via: handle}, pre: [created], evidence: ["sb.c:1"]}
    transmits_not_made:
      - {function: SendReport, why: scope local, evidence: ["sb.c:1"]}
    evidence: ["sb.c:1"]
  CFE_SB_TransmitMsg:
    resource: sb_route
    op: send
    args:
      - {index: 0, role: key, what: message, via: location}
    pre: [subscribed]
    post: [published]
    on_unmet_pre:
      subscribed: {returns: CFE_SUCCESS, tolerated: true, evidence: ["sb.c:1"]}
    unmet_pre_tolerated: true
    evidence: ["sb.c:1"]
  CFE_SB_ReceiveBuffer:
    resource: sb_pipe
    op: receive
    args:
      - {index: 0, role: out, what: buffer}
      - {index: 1, role: key, what: pipe_id, via: handle}
    pre: [created]
    post: []
    also:
      - resource: sb_route
        op: receive
        key: {through_link: subscription, of_arg: 1}
        pre: [subscribed, published]
        removes: [published]
        on_unmet_pre:
          published: {returns: TIME_OUT, tolerated: false, evidence: ["sb.c:1"]}
        evidence: ["sb.c:1"]
    evidence: ["sb.c:1"]
  CFE_MSG_Init:
    resource: sb_route
    op: bind
    args:
      - {index: 0, role: out, what: message}
      - {index: 1, role: key, what: msgid, normalize: "{value}"}
    binds: {location_arg: 0, key_arg: 1}
    pre: []
    post: []
    evidence: ["msg.c:1"]
"""

REPORT_MID = 2062


def build(reach_report=True, model=MODEL):
    """SB (a core module) whose SUB and SUB_LOCAL reach SendReport, which sends REPORT_MID; OTHER (not in the
    model) reaches it too. RPT and TWO subscribe; LIS subscribes to the report locally and receives on its pipe."""
    c = Case(model)
    sb = c.add(core_module("sb", "CFE_SB", "SB_Main"), kind="core")
    for f in ("SUB", "SUB_LOCAL", "SubFull", "SendReport", "OTHER", "SendEvent"):
        sb.fn(f)
    sb.call("SUB", "SubFull")
    sb.call("SUB_LOCAL", "SubFull")
    sb.call("OTHER", "SendReport")
    sb.call("SUB", "SendEvent")
    if reach_report:
        sb.call("SubFull", "SendReport")
    sb.api("SendReport", "CFE_MSG_Init", {0: ADDR("local:SendReport:Msg"), 1: I(REPORT_MID)}, id="sb#init")
    sb.api("SendReport", "CFE_SB_TransmitMsg", {0: ADDR("local:SendReport:Msg")}, id="sb#tx")
    evs = c.add(core_module("evs", "CFE_EVS", "EVS_Main"), kind="core")
    evs.fn("EVS_Gen")
    evs.api("EVS_Gen", "CFE_MSG_Init", {0: ADDR("local:EVS_Gen:Msg"), 1: I(2056)}, id="evs#init")
    evs.api("EVS_Gen", "CFE_SB_TransmitMsg", {0: ADDR("local:EVS_Gen:Msg")}, id="evs#tx")
    sb.call("SendEvent", "EVS_Gen")
    for name, mid in (("rpt", 0x0900), ("two", 0x0901)):
        a = c.add(Mod(name))
        main = f"{name.upper()}_Main"
        a.fn(main)
        a.api(main, "CFE_SB_CreatePipe", {0: ADDR(f"@{name}_Pipe"), 2: S(f"{name}_PIPE")}, id=f"{name}#pipe")
        a.api(main, "SUB", {0: I(mid), 1: LOAD(f"@{name}_Pipe", frm=[OUT(f"{name}#pipe")])}, id=f"{name}#sub")
        c.app(name, main, name.upper())
    lis = c.add(Mod("lis"))
    lis.fn("LIS_Main")
    lis.api("LIS_Main", "CFE_SB_CreatePipe", {0: ADDR("@lis_Pipe"), 2: S("LIS_PIPE")}, id="lis#pipe")
    pipe = LOAD("@lis_Pipe", frm=[OUT("lis#pipe")])
    lis.api("LIS_Main", "SUB_LOCAL", {0: I(REPORT_MID), 1: pipe}, id="lis#sub")
    lis.api("LIS_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:LIS_Main:Buf"), 1: pipe}, id="lis#recv")
    lis.api("LIS_Main", "OTHER", {}, id="lis#other")
    c.app("lis", "LIS_Main", "LIS")
    return c.run()


def ev(out, eid):
    found = [e for e in out["events"] if e["id"] == eid]
    return found[0] if found else None


def rel(out, p, c, rows="relations"):
    found = [r for r in out[rows] if r["provider"] == p and r["consumer"] == c]
    return found[0] if found else None


def run_json(out):
    with open(os.path.join(out["paths"]["out"], "run.json")) as fh:
        return json.load(fh)


class SendEventTest(unittest.TestCase):
    def test_a_send_event_in_the_task_of_the_caller(self):
        out = build()
        e = ev(out, "rpt#sub+tx0")
        self.assertIsNotNone(e)
        self.assertEqual((e["actor"], e["tasks"], e["op"], e["api"], e["effect"]),
                         ("RPT", ["RPT:main"], "send", "SUB", "side_effects[0]"))
        self.assertEqual((e["resource"]["type"], e["resource"]["key"], e["resource"]["resolution"]),
                         ("sb_route", str(REPORT_MID), "must"))
        self.assertEqual(e["transmit"]["sent_in"], "SendReport")
        self.assertEqual(e["transmit"]["transmit_calls"], ["sb#tx"])
        self.assertIsNone(e["result"])

    def test_no_report_for_an_api_whose_code_does_not_send_it(self):
        out = build()
        self.assertIsNone(ev(out, "lis#sub+tx0"))

    def test_not_reached_in_the_build_gives_no_event(self):
        out = build(reach_report=False)
        self.assertIsNone(ev(out, "rpt#sub+tx0"))
        probs = run_json(out)["side_effect_transmits"]["problems"]
        self.assertEqual([p["why"] for p in probs], ["the code of SUB does not reach SendReport by direct calls in "
                                                    "the build"])


class RelationTest(unittest.TestCase):
    def test_the_receiver_of_the_report(self):
        out = build()
        r = rel(out, "rpt#sub+tx0", "lis#recv+also0")
        self.assertIsNotNone(r)
        self.assertEqual((r["state"], r["level"], r["layer"]), ("published", "resource_dependency", "app-app"))
        self.assertEqual(r["provider_condition"], "reporting is enabled")
        self.assertEqual(r["provider_transmit"]["sent_in"], "SendReport")

    def test_the_subscriber_of_the_report_although_the_call_names_another_pipe(self):
        # the report names no pipe: the pipe of the subscribe call that sends it does not scope it
        out = build()
        r = rel(out, "lis#sub", "rpt#sub+tx0")
        self.assertIsNotNone(r)
        self.assertEqual((r["state"], r["level"]), ("subscribed", "resource_dependency"))

    def test_pairs_of_reports_are_counted_not_written(self):
        out = build()
        self.assertIsNone(rel(out, "rpt#sub+tx0", "two#sub+tx0"))
        self.assertIsNone(rel(out, "two#sub+tx0", "rpt#sub+tx0"))
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            self.assertEqual(json.load(fh)["counts"]["side_effect_associations_dropped"], 1)


ENABLE_OP = """    non_api_ops:
      enable_reporting:
        what: command that switches reporting on
        actor: CFE_SB
        runs_in: service task
        trigger: a command message
        key: CFE_SB
        op: control
        post: [sub_reporting]
        evidence: ["sb.c:1"]
"""


class NeverEnabledTest(unittest.TestCase):
    """A message sent inside the call only while a service state holds is not sent where that state never holds
    before the call: no initial state, and every provider of it starts after the call ends (design.md 3.14)."""

    def infer(self, provider_position, with_provider=True):
        from resdep.infer import Inference
        d = tempfile.mkdtemp()
        text = MODEL
        if with_provider:
            text = MODEL.replace('    states: [sub_reporting]\n    initial_state: {instances: [], evidence: ["sb.c:1"]}\n',
                                 '    states: [sub_reporting]\n    initial_state: {instances: [], evidence: ["sb.c:1"]}\n'
                                 + ENABLE_OP)
            self.assertNotEqual(text, MODEL)
        with open(os.path.join(d, "m.yaml"), "w") as fh:
            fh.write(text)
        model = Model.load(d, strict=False)
        route = {"type": "sb_route", "key": str(REPORT_MID), "resolution": "must"}
        req = {"resource": "sb_service", "key": "CFE_SB", "states": ["sub_reporting"]}

        def tx(name, lo, hi):
            return {"id": f"{name}#sub+tx0", "call": f"{name}#sub", "actor": name.upper(), "api": "SUB",
                    "effect": "side_effects[0]", "op": "send", "resource": dict(route), "tasks": [f"{name.upper()}:main"],
                    "transmit": {"message": "report", "sent_in": "SendReport", "requires": req},
                    "start_position": {"from": lo, "to": hi}}
        events = [tx("early", 3, 3), tx("late", 9, None),
                  {"id": "lis#recv+also0", "call": "lis#recv", "actor": "LIS", "api": "CFE_SB_ReceiveBuffer",
                   "effect": "also[0]", "op": "receive", "resource": dict(route), "tasks": ["LIS:main"],
                   "start_position": {"from": 7, "to": None}}]
        if with_provider:
            events.append({"id": "model:enable_reporting", "call": None, "actor": "CFE_SB",
                           "non_api_op": "enable_reporting", "op": "control", "tasks": ["CFE_SB:main"],
                           "resource": {"type": "sb_service", "key": "CFE_SB", "resolution": "must"},
                           "start_position": provider_position})
        return Inference(model, events).run()

    def pairs(self, inf):
        return {(r["provider"], r["consumer"]) for r in inf.relations}

    def test_a_send_before_every_provider_of_the_state_is_not_made(self):
        inf = self.infer({"from": 5, "to": None})
        self.assertEqual([(n["event"], n["states"]) for n in inf.never_enabled],
                         [("early#sub+tx0", [{"state": "sub_reporting", "providers": ["model:enable_reporting"],
                                              "ordered_by": ["start_up_order"]}])])
        self.assertEqual(inf.counts["side_transmits_never_enabled"], 1)
        self.assertNotIn(("early#sub+tx0", "lis#recv+also0"), self.pairs(inf))
        self.assertIn(("late#sub+tx0", "lis#recv+also0"), self.pairs(inf))
        self.assertFalse([u for u in inf.unprovided if u["consumer"] == "early#sub+tx0"])

    def test_a_provider_that_may_run_before_keeps_the_send(self):
        inf = self.infer({"from": 3, "to": None})
        self.assertEqual(inf.never_enabled, [])
        self.assertIn(("early#sub+tx0", "lis#recv+also0"), self.pairs(inf))

    def test_a_provider_without_a_position_keeps_the_send(self):
        inf = self.infer({"from": None, "to": None, "why_unknown": "no execution context"})
        self.assertEqual(inf.never_enabled, [])
        self.assertIn(("early#sub+tx0", "lis#recv+also0"), self.pairs(inf))

    def test_no_provider_event_keeps_the_send_and_is_counted(self):
        inf = self.infer(None, with_provider=False)
        self.assertEqual(inf.never_enabled, [])
        self.assertEqual(inf.counts["side_transmits_requires_without_provider"], 2)
        self.assertIn(("early#sub+tx0", "lis#recv+also0"), self.pairs(inf))


SPLIT = "WaitForSystemState at sb_task.c:93"


class TaskOrderTest(unittest.TestCase):
    """The service's own task: its send in the part before the call that ends the task's start and the provider of
    the required state in the part from that call on. Both intervals begin at the same time, but one task runs in
    program order (order.task_order); a core application does not run its first part again (cfe_es_apps.c:81-86)."""

    def infer(self, kind, send_parts, op_parts):
        from resdep.infer import Inference
        d = tempfile.mkdtemp()
        text = MODEL.replace('    states: [sub_reporting]\n    initial_state: {instances: [], evidence: ["sb.c:1"]}\n',
                             '    states: [sub_reporting]\n    initial_state: {instances: [], evidence: ["sb.c:1"]}\n'
                             + ENABLE_OP)
        with open(os.path.join(d, "m.yaml"), "w") as fh:
            fh.write(text)
        model = Model.load(d, strict=False)
        route = {"type": "sb_route", "key": str(REPORT_MID), "resolution": "must"}
        req = {"resource": "sb_service", "key": "CFE_SB", "states": ["sub_reporting"]}
        events = [{"id": "own#sub+tx0", "call": "own#sub", "actor": "CFE_SB", "actor_kind": kind, "api": "SUB",
                   "effect": "side_effects[0]", "op": "send", "resource": dict(route), "tasks": ["CFE_SB:main"],
                   "transmit": {"message": "report", "sent_in": "SendReport", "requires": req},
                   "start_position": {"from": 5, "to": 5, "parts": send_parts}},
                  {"id": "lis#recv+also0", "call": "lis#recv", "actor": "LIS", "api": "CFE_SB_ReceiveBuffer",
                   "effect": "also[0]", "op": "receive", "resource": dict(route), "tasks": ["LIS:main"],
                   "start_position": {"from": 9, "to": None, "parts": ["LIS:main: whole task"]}},
                  {"id": "model:enable_reporting", "call": None, "actor": "CFE_SB", "actor_kind": kind,
                   "non_api_op": "enable_reporting", "op": "control", "tasks": ["CFE_SB:main"],
                   "resource": {"type": "sb_service", "key": "CFE_SB", "resolution": "must"},
                   "start_position": {"from": 5, "to": None, "parts": op_parts}}]
        return Inference(model, events).run()

    def test_a_send_before_the_split_of_a_core_task_is_not_made(self):
        inf = self.infer("core", [f"CFE_SB:main: before {SPLIT}"], [f"CFE_SB:main: after {SPLIT}"])
        self.assertEqual([(n["event"], n["states"]) for n in inf.never_enabled],
                         [("own#sub+tx0", [{"state": "sub_reporting", "providers": ["model:enable_reporting"],
                                            "ordered_by": ["task_order"]}])])
        self.assertEqual(inf.counts["side_transmits_never_enabled_by_task_order"], 1)
        self.assertNotIn(("own#sub+tx0", "lis#recv+also0"), {(r["provider"], r["consumer"]) for r in inf.relations})

    def test_an_application_task_keeps_the_send(self):
        # an application can be restarted: the first part of its task may run again after the provider
        inf = self.infer("app", [f"CFE_SB:main: before {SPLIT}"], [f"CFE_SB:main: after {SPLIT}"])
        self.assertEqual(inf.never_enabled, [])

    def test_other_parts_keep_the_send(self):
        for send, op in (([f"CFE_SB:main: before {SPLIT}", f"CFE_SB:main: after {SPLIT}"],
                          [f"CFE_SB:main: after {SPLIT}"]),
                         ([f"CFE_SB:main: before {SPLIT}"], ["CFE_SB:main: whole task"]),
                         ([f"CFE_SB:main: before {SPLIT}"], [f"CFE_SB:other: after {SPLIT}"]),
                         ([f"CFE_SB:main: before {SPLIT}"], ["CFE_SB:main: after WaitForSystemState at sb.c:7"]),
                         ([f"CFE_SB:main: after {SPLIT}"], [f"CFE_SB:main: after {SPLIT}"])):
            inf = self.infer("core", send, op)
            self.assertEqual(inf.never_enabled, [], (send, op))
            self.assertIn(("own#sub+tx0", "lis#recv+also0"), {(r["provider"], r["consumer"]) for r in inf.relations})


class CoverageTest(unittest.TestCase):
    def test_every_transmit_in_reach_is_accounted_for(self):
        cov = run_json(build())["side_effect_transmits"]["coverage"]
        self.assertEqual(cov["pairs"], {"modelled": 1, "not_made": 1, "not_modelled": 1, "not_accounted": 1})
        self.assertEqual(cov["not_accounted"], [{"api": "OTHER", "function": "SendReport"}])
        self.assertEqual(cov["by_transmitting_function"]["EVS_Gen"]["class"], {"not_modelled": 1})
        # the call sites outside the service modules whose callee reaches a function left out on purpose (the
        # subscribe calls of RPT and TWO)
        self.assertEqual(cov["calls_from_outside_reaching_not_modelled"], {"EVS_Gen": 2})

    def test_callbacks_indirect_calls_and_the_transmit_path(self):
        # WALK (called by an application) passes CbSend to ForEach, which calls it through its parameter: the
        # callback runs inside the call, so its transmit is in the reach of WALK. A resolved indirect call is
        # followed too. The code of the transmit call itself (CFE_SB_TransmitMsg, defined in the service module)
        # is not entered: its give of a semaphore is not a message, and neither is that of WAKE. TaskOnly sends
        # only from the service's own task.
        c = Case(MODEL.replace("messages:\n", OSAL_GIVE + "messages:\n").replace("\napis:\n", "\napis:\n" + OSAL_GIVE_API))
        sb = c.add(core_module("sb", "CFE_SB", "SB_Main"), kind="core")
        for f in ("WALK", "ForEach", "CbSend", "RES", "ResTarget", "CFE_SB_TransmitMsg", "WAKE", "TaskOnly"):
            sb.fn(f)
        sb.call("WALK", "ForEach", fn_args=[(0, "CbSend")])
        sb.call("ForEach", None, indirect=True, target={"k": "param", "func": "ForEach", "index": 0})
        sb.api("CbSend", "CFE_MSG_Init", {0: ADDR("local:CbSend:Msg"), 1: I(0x0910)}, id="sb#cbinit")
        sb.api("CbSend", "CFE_SB_TransmitMsg", {0: ADDR("local:CbSend:Msg")}, id="sb#cbtx")
        sb.call("RES", None, indirect=True, target={"k": "fn", "v": "ResTarget"})
        sb.api("ResTarget", "CFE_SB_TransmitMsg", {0: ADDR("@Res_Msg")}, id="sb#restx")
        sb.api("CFE_SB_TransmitMsg", "OS_BinSemGive", {0: LOAD("@Sem")}, id="sb#give")
        sb.api("WAKE", "OS_BinSemGive", {0: LOAD("@Sem")}, id="sb#wake")
        sb.call("SB_Main", "TaskOnly")
        sb.api("TaskOnly", "CFE_SB_TransmitMsg", {0: ADDR("@Hk_Msg")}, id="sb#hk")
        app = c.add(Mod("app"))
        app.fn("APP_Main")
        for i, api in enumerate(("WALK", "RES", "CFE_SB_TransmitMsg", "WAKE")):
            app.api("APP_Main", api, {0: ADDR("@App_Msg")} if api == "CFE_SB_TransmitMsg" else {}, id=f"app#{i}")
        c.app("app", "APP_Main", "APP")
        cov = run_json(c.run())["side_effect_transmits"]["coverage"]
        self.assertEqual(sorted((x["api"], x["function"]) for x in cov["not_accounted"]),
                         [("RES", "ResTarget"), ("WALK", "CbSend")])
        self.assertEqual(cov["reached_only_through_resolved_indirect_calls"],
                         [{"api": "RES", "function": "ResTarget"}, {"api": "WALK", "function": "CbSend"}])
        self.assertEqual(cov["transmitting_functions_not_reached_from_outside"], ["TaskOnly"])
        self.assertEqual(cov["address_taken_functions_reaching_transmits"], ["CbSend"])
        self.assertEqual([(x["kinds"], x["functions"]) for x in cov["unresolved_indirect_calls_in_reach"]],
                         [("param", 1)])


OSAL_GIVE = """  osal_binsem:
    key: "{name}"
    key_evidence: ["os.c:1"]
    states: [given]
    initial_state: {instances: [], evidence: ["os.c:1"]}
"""
OSAL_GIVE_API = """  OS_BinSemGive:
    resource: osal_binsem
    op: send
    args:
      - {index: 0, role: key, what: sem_id, via: handle}
    pre: []
    post: [given]
    evidence: ["os.c:1"]
"""


SIDE = """
  sent_in: {function: SendReport, evidence: ["sb.c:1"]}"""


class ModelCheckTest(unittest.TestCase):
    def errors(self, text):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "m.yaml"), "w") as fh:
            fh.write(text)
        m = Model.load(d, strict=False)
        m.check()
        return m.errors

    def test_form(self):
        self.assertEqual(self.errors(MODEL), [])
        bad = MODEL.replace("        message: report\n", "        message: report\n        deferred: true\n")
        self.assertTrue([e for e in self.errors(bad) if "sent_in is for a transmit made inside the call" in e])
        bad = MODEL.replace("    api: CFE_SB_TransmitMsg\n", "    api: CFE_SB_ReceiveBuffer\n")
        self.assertTrue([e for e in self.errors(bad) if "whose api is a model API with op send" in e])
        bad = MODEL.replace("states: [sub_reporting]}", "states: [enabled]}")
        self.assertTrue([e for e in self.errors(bad) if ".requires: needs resource" in e])
        bad = MODEL.replace("{function: SendReport, why: scope local,", "{function: SendReport,")
        self.assertTrue([e for e in self.errors(bad) if "transmits_not_made[0]: needs function, why" in e])


CHECK_MODEL = os.path.join(fixture.TOOL, "..", "model", "cfs-v7.0.1", "check_model.py")


class CheckModelSourceTest(unittest.TestCase):
    """check_model.py against a source tree: the function of sent_in is defined in a cited .c range, a function of
    transmits_not_made is named by the cited lines, and a function of transmits_not_modelled is defined there."""

    def run_check(self, sent_in="SendReport", not_made="SendReport", not_modelled="EVS_Gen"):
        root, mdir = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(root, "sb.c"), "w") as fh:
            fh.write("int SendReport(int Id)\n{\n    return 0;\n}\n"
                     "int SubLocal(int Id)\n{\n    return Full(Id, LOCAL); /* no SendReport */\n}\n")
        with open(os.path.join(root, "evs.c"), "w") as fh:
            fh.write("void EVS_Gen(void)\n{\n}\n")
        with open(os.path.join(mdir, "m.yaml"), "w") as fh:
            fh.write("""meta: {cfe: x, osal: x, bundle: x}
resource_types:
  r:
    key: "{name}"
    owner_service: X
    states: [s]
    state_ops:
      s: {created_by: [], removed_by: [], evidence: ["sb.c:1"]}
    initial_state: {instances: [], evidence: ["sb.c:1"]}
apis:
  SubLocal:
    resource: r
    op: register
    args: [{index: 0, role: key, what: id, normalize: "{value}"}]
    pre: []
    post: [s]
    removes: []
    success: []
    on_unmet_pre: {}
    unmet_pre_tolerated: false
    side_effects:
      - kind: transmit
        message: report
        sent_in: {function: %s, evidence: ["sb.c:1-4"]}
        evidence: ["sb.c:1-4"]
    transmits_not_made:
      - {function: %s, why: scope local, evidence: ["sb.c:5-8"]}
    evidence: ["sb.c:5-8"]
transmits_not_modelled:
  %s: {what: event message, why: later, evidence: ["evs.c:1-3"]}
codes: {}
""" % (sent_in, not_made, not_modelled))
        r = subprocess.run([sys.executable, CHECK_MODEL, mdir, root], capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_against_the_source(self):
        rc, out = self.run_check()
        self.assertEqual(rc, 0, out)
        rc, out = self.run_check(sent_in="SendOther")
        self.assertIn("sent_in 'SendOther': no cited .c range contains the definition", out)
        rc, out = self.run_check(not_made="SendOther")
        self.assertIn("the cited lines do not name SendOther", out)
        rc, out = self.run_check(not_modelled="EVS_Other")
        self.assertIn("no cited .c range contains the definition of EVS_Other", out)


if __name__ == "__main__":
    unittest.main()
