"""Command codes (design.md 3.14): the code of the message a send event sends, read from the calls that write it
(set_by, cleared_by) at the sending site; the events of the messages that trigger command-triggered operations
(non_api_ops with trigger_message), keyed by the IDs their task receives and the code the dispatch compares; and the
matching of a send with a trigger by message ID and code."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

import fixture
from fixture import ADDR, ARRAY, GUARD, I, LOAD, OUT, PHI, S, UNKNOWN, Case, Mod, core_module

from resdep.model import Model

E = "sb.c:1"
MODEL = """
meta: {cfe: test, osal: test}
resource_types:
  sb_pipe:
    key: "{name}"
    key_evidence: ["%(e)s"]
    states: [created]
    initial_state: {instances: [], evidence: ["%(e)s"]}
    links:
      subscription:
        to: sb_route
        made_by:
          SUB: {pipe_arg: 1, key_arg: 0}
        evidence: ["%(e)s"]
  sb_route:
    key: "{msgid}"
    key_evidence: ["%(e)s"]
    states: [subscribed, published]
    initial_state: {instances: [], evidence: ["%(e)s"]}
  svc_state:
    key: "SVC"
    key_evidence: ["%(e)s"]
    states: [enabled]
    initial_state: {instances: [], evidence: ["%(e)s"]}
    non_api_ops:
      svc_cmd_enable:
        what: command that enables the service feature
        actor: CFE_SVC
        runs_in: service task
        trigger: enable command
        trigger_message: {msgid: {macro: SVC_CMD_MID}, command_code: {macro: SVC_ENABLE_CC}}
        key: SVC
        op: control
        post: [enabled]
        performed_in: {function: EnableCmd, evidence: ["%(e)s"]}
        evidence: ["%(e)s"]
      svc_cmd_reset:
        what: command whose dispatch the facts do not show
        actor: CFE_SVC
        runs_in: service task
        trigger: reset command
        trigger_message: {msgid: {macro: SVC_CMD_MID}, command_code: {macro: SVC_RESET_CC}}
        key: SVC
        op: control
        post: []
        performed_in: {function: ResetCmd, evidence: ["%(e)s"]}
        evidence: ["%(e)s"]
command_code:
  set_by:
    SET_CODE: {message_arg: 0, code_arg: 1, evidence: ["%(e)s"]}
  cleared_by:
    CFE_MSG_Init: {message_arg: 0, value: 0, evidence: ["%(e)s"]}
  read_by:
    GET_CODE: {message_arg: 0, code_arg: 1, evidence: ["%(e)s"]}
  trigger: {resource: sb_route, pre: [published], tolerated: true, evidence: ["%(e)s"]}
apis:
  CFE_SB_CreatePipe:
    resource: sb_pipe
    op: create
    args:
      - {index: 0, role: out, what: pipe_id}
      - {index: 2, role: key, what: name, normalize: "{value}"}
    pre: []
    post: [created]
    evidence: ["%(e)s"]
  SUB:
    resource: sb_route
    op: register
    args:
      - {index: 0, role: key, what: msgid, normalize: "{value}"}
      - {index: 1, role: key, what: pipe_id, via: handle, resource: sb_pipe}
    pre: []
    post: [subscribed]
    also:
      - {resource: sb_pipe, op: use, key: {arg: 1, via: handle}, pre: [created], evidence: ["%(e)s"]}
    evidence: ["%(e)s"]
  CFE_SB_TransmitMsg:
    resource: sb_route
    op: send
    args:
      - {index: 0, role: key, what: message, via: location}
    pre: [subscribed]
    post: [published]
    on_unmet_pre:
      subscribed: {returns: CFE_SUCCESS, tolerated: true, evidence: ["%(e)s"]}
    unmet_pre_tolerated: true
    evidence: ["%(e)s"]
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
        evidence: ["%(e)s"]
    evidence: ["%(e)s"]
  CFE_MSG_Init:
    resource: sb_route
    op: bind
    args:
      - {index: 0, role: out, what: message}
      - {index: 1, role: key, what: msgid, normalize: "{value}"}
    binds: {location_arg: 0, key_arg: 1}
    pre: []
    post: []
    evidence: ["%(e)s"]
""" % {"e": E}

CMD, HK = 0x1801, 0x1802


def set_code(mod, caller, msg, code, line, guards=None, loops=()):
    """A recorded call of the code setter (the extractor lists its arguments, guards and loops)."""
    mod.call(caller, "SET_CODE", args=[(0, msg), (1, code)], guards=guards, loops=loops)
    mod.calls[-1]["site"]["line"] = line


def api_at(mod, caller, api, args, line, cid, guards=(), in_loop=False):
    mod.api(caller, api, args, guards=guards, in_loop=in_loop, id=cid)
    mod.calls[-1]["site"]["line"] = line


def build(dispatch_guard=True):
    """CFE_SVC subscribes its pipe to CMD and HK and receives on it; its dispatch calls EnableCmd when the code read
    by GET_CODE is 9 (dispatch_guard) and ResetCmd through a table (no call in the facts). Application SND sends the
    command message twice, with code 9 and then (after a check) 11; GLB sends a global message whose code is set in
    another function; ROW sends messages whose ID and code come from the same rows of two arrays; NOC sends one
    whose code nothing writes; UNK one whose code the facts do not resolve."""
    c = Case(MODEL)
    svc = c.add(core_module("svc", "CFE_SVC", "SVC_Main"), kind="core")
    svc.fn("Dispatch").fn("EnableCmd").fn("ResetCmd")
    svc.api("SVC_Main", "CFE_SB_CreatePipe", {0: ADDR("@SVC_Pipe"), 2: S("SVC_PIPE")}, id="svc#pipe")
    pipe = LOAD("@SVC_Pipe", frm=[OUT("svc#pipe")])
    svc.api("SVC_Main", "SUB", {0: I(CMD), 1: pipe}, id="svc#sub1")
    svc.api("SVC_Main", "SUB", {0: I(HK), 1: pipe}, id="svc#sub2")
    svc.api("SVC_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:SVC_Main:Buf"), 1: pipe}, id="svc#recv")
    svc.call("SVC_Main", "Dispatch")
    code = LOAD("local:Dispatch:Fc", frm=[{"passed_to": "GET_CODE", "arg": 1,
                                           "site": {"file": "x.c", "line": 40, "col": 1}}], bits=16)
    svc.call("Dispatch", "EnableCmd", guards=[GUARD(code, "eq", I(9), switch=True)] if dispatch_guard else [])

    snd = c.add(Mod("snd"))
    snd.fn("SND_Main")
    msg = ADDR("local:SND_Main:Cmd")
    api_at(snd, "SND_Main", "CFE_MSG_Init", {0: msg, 1: I(CMD)}, 10, "snd#init")
    set_code(snd, "SND_Main", msg, I(9), 11)
    api_at(snd, "SND_Main", "CFE_SB_TransmitMsg", {0: msg}, 12, "snd#tx1")
    check = GUARD({"k": "ret", "callee": "CFE_SB_TransmitMsg", "site": {"file": "x.c", "line": 12, "col": 1}},
                  "ne", I(0), taken=False, line=13)
    set_code(snd, "SND_Main", msg, I(11), 14, guards=[check])
    api_at(snd, "SND_Main", "CFE_SB_TransmitMsg", {0: msg}, 15, "snd#tx2", guards=[check])
    c.app("snd", "SND_Main", "SND")

    glb = c.add(Mod("glb"))
    glb.fn("GLB_Main").fn("GLB_Init")
    gmsg = ADDR("@GLB_Msg")
    api_at(glb, "GLB_Init", "CFE_MSG_Init", {0: gmsg, 1: I(CMD)}, 10, "glb#init")
    set_code(glb, "GLB_Init", gmsg, I(5), 11)
    api_at(glb, "GLB_Main", "CFE_SB_TransmitMsg", {0: gmsg}, 20, "glb#tx")
    glb.call("GLB_Main", "GLB_Init")
    c.app("glb", "GLB_Main", "GLB")

    row = c.add(Mod("row"))
    row.fn("ROW_Main").fn("ROW_Init")
    v = "ROW_Init:iv1:0:1"
    elem = ADDR("@ROW_Msgs", {"index": "*", "var": v, "n": 2})
    row.glob("ROW_Ids", ARRAY(2, I(CMD), I(HK)), constant=True)
    row.glob("ROW_Codes", ARRAY(2, I(9, 16), I(0, 16)), constant=True)
    api_at(row, "ROW_Init", "CFE_MSG_Init", {0: elem, 1: LOAD("@ROW_Ids", {"index": "*", "var": v, "n": 2})}, 10,
           "row#init", in_loop=True)
    set_code(row, "ROW_Init", elem, LOAD("@ROW_Codes", {"index": "*", "var": v, "n": 2}, bits=16), 11, loops=[1])
    api_at(row, "ROW_Main", "CFE_SB_TransmitMsg", {0: ADDR("@ROW_Msgs", {"index": "*"})}, 20, "row#tx")
    row.call("ROW_Main", "ROW_Init")
    c.app("row", "ROW_Main", "ROW")

    noc = c.add(Mod("noc"))
    noc.fn("NOC_Main")
    api_at(noc, "NOC_Main", "CFE_SB_TransmitMsg", {0: ADDR("local:NOC_Main:Copy")}, 10, "noc#tx")
    c.app("noc", "NOC_Main", "NOC")

    unk = c.add(Mod("unk"))
    unk.fn("UNK_Main")
    umsg = ADDR("local:UNK_Main:Cmd")
    api_at(unk, "UNK_Main", "CFE_MSG_Init", {0: umsg, 1: I(CMD)}, 10, "unk#init")
    set_code(unk, "UNK_Main", umsg, UNKNOWN("value of a message"), 11)
    api_at(unk, "UNK_Main", "CFE_SB_TransmitMsg", {0: umsg}, 12, "unk#tx")
    c.app("unk", "UNK_Main", "UNK")
    return c.run()


def ev(out, eid):
    found = [e for e in out["events"] if e["id"] == eid]
    return found[0] if found else None


def rel(out, p, c):
    found = [r for r in out["relations"] if r["provider"] == p and r["consumer"] == c]
    return found[0] if found else None


def run_json(out):
    with open(os.path.join(out["paths"]["out"], "run.json")) as fh:
        return json.load(fh)


class SendCodeTest(unittest.TestCase):
    def test_the_last_write_before_the_send(self):
        out = build()
        a, b = ev(out, "snd#tx1")["resource"]["command_code"], ev(out, "snd#tx2")["resource"]["command_code"]
        self.assertEqual((a["values"], a["resolution"], a["rule"]), ([9], "must", "last_write_before_the_send"))
        self.assertEqual((b["values"], b["resolution"]), ([11], "must"))

    def test_every_write_of_a_message_written_elsewhere(self):
        out = build()
        g = ev(out, "glb#tx")["resource"]["command_code"]
        self.assertEqual((g["values"], g["resolution"], g["rule"]), ([0, 5], "may", "every_write_of_the_message"))

    def test_rows_that_give_the_id_give_the_code(self):
        out = build()
        codes = {e["resource"]["key"]: e["resource"]["command_code"]["values"]
                 for e in out["events"] if e.get("call") == "row#tx"}
        # the clearing write (code 0) of the bind stays beside the code of the row
        self.assertEqual(codes, {str(CMD): [0, 9], str(HK): [0]})

    def test_no_write_leaves_the_code_unknown(self):
        out = build()
        n = ev(out, "noc#tx")["resource"]["command_code"]
        self.assertEqual((n["values"], n["resolution"]), (None, "unknown"))


def service(c):
    """The service of build(): its dispatch calls EnableCmd when the read code is 9."""
    svc = c.add(core_module("svc", "CFE_SVC", "SVC_Main"), kind="core")
    svc.fn("Dispatch").fn("EnableCmd").fn("ResetCmd")
    svc.api("SVC_Main", "CFE_SB_CreatePipe", {0: ADDR("@SVC_Pipe"), 2: S("SVC_PIPE")}, id="svc#pipe")
    pipe = LOAD("@SVC_Pipe", frm=[OUT("svc#pipe")])
    svc.api("SVC_Main", "SUB", {0: I(CMD), 1: pipe}, id="svc#sub1")
    svc.api("SVC_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:SVC_Main:Buf"), 1: pipe}, id="svc#recv")
    svc.call("SVC_Main", "Dispatch")
    code = LOAD("local:Dispatch:Fc", frm=[{"passed_to": "GET_CODE", "arg": 1,
                                           "site": {"file": "x.c", "line": 40, "col": 1}}], bits=16)
    svc.call("Dispatch", "EnableCmd", guards=[GUARD(code, "eq", I(9), switch=True)])


def two_buffers(which):
    """Application TWO writes code 9 into local message A and 11 into local message B and sends A, B or one of
    the two (which: "A", "B", "AB")."""
    c = Case(MODEL)
    service(c)
    m = c.add(Mod("two"))
    m.fn("TWO_Main")
    a, b = ADDR("local:TWO_Main:A"), ADDR("local:TWO_Main:B")
    api_at(m, "TWO_Main", "CFE_MSG_Init", {0: a, 1: I(CMD)}, 10, "two#initA")
    set_code(m, "TWO_Main", a, I(9), 11)
    api_at(m, "TWO_Main", "CFE_MSG_Init", {0: b, 1: I(CMD)}, 12, "two#initB")
    set_code(m, "TWO_Main", b, I(11), 13)
    api_at(m, "TWO_Main", "CFE_SB_TransmitMsg", {0: {"A": a, "B": b, "AB": PHI(a, b)}[which]}, 14, "two#tx")
    c.app("two", "TWO_Main", "TWO")
    return c.run()


def rows(codes):
    """Application ROW of build() with the given array of codes (the IDs are CMD and HK)."""
    c = Case(MODEL)
    service(c)
    row = c.add(Mod("row"))
    row.fn("ROW_Main").fn("ROW_Init")
    v = "ROW_Init:iv1:0:1"
    elem = ADDR("@ROW_Msgs", {"index": "*", "var": v, "n": 2})
    row.glob("ROW_Ids", ARRAY(2, I(CMD), I(HK)), constant=True)
    row.glob("ROW_Codes", codes, constant=True)
    api_at(row, "ROW_Init", "CFE_MSG_Init", {0: elem, 1: LOAD("@ROW_Ids", {"index": "*", "var": v, "n": 2})}, 10,
           "row#init", in_loop=True)
    set_code(row, "ROW_Init", elem, LOAD("@ROW_Codes", {"index": "*", "var": v, "n": 2}, bits=16), 11, loops=[1])
    api_at(row, "ROW_Main", "CFE_SB_TransmitMsg", {0: ADDR("@ROW_Msgs", {"index": "*"})}, 20, "row#tx")
    row.call("ROW_Main", "ROW_Init")
    c.app("row", "ROW_Main", "ROW")
    return c.run()


def to_trigger(out, call):
    trig = {e["id"] for e in out["events"] if "+trigger" in e["id"]}
    return [r for r in out["relations"] if r.get("consumer") in trig and str(r.get("provider", "")).startswith(call)]


class SeveralMessagesTest(unittest.TestCase):
    """The last write before the send is taken per message location (design.md 3.14)."""

    def test_one_message(self):
        a, b = two_buffers("A"), two_buffers("B")
        ca, cb = ev(a, "two#tx")["resource"]["command_code"], ev(b, "two#tx")["resource"]["command_code"]
        self.assertEqual((ca["values"], ca["resolution"]), ([9], "must"))
        self.assertEqual((cb["values"], cb["resolution"]), ([11], "must"))
        self.assertEqual(len(to_trigger(a, "two#tx")), 1)
        self.assertEqual(to_trigger(b, "two#tx"), [])

    def test_one_of_two_messages_gives_both_codes(self):
        out = two_buffers("AB")
        cc = ev(out, "two#tx")["resource"]["command_code"]
        self.assertEqual((cc["values"], cc["resolution"], cc["rule"]), ([9, 11], "may", "last_write_before_the_send"))
        self.assertEqual(len(to_trigger(out, "two#tx")), 1)


class RowCodeNotResolvedTest(unittest.TestCase):
    def test_known_codes(self):
        out = rows(ARRAY(2, I(9, 16), I(0, 16)))
        codes = {e["resource"]["key"]: e["resource"]["command_code"] for e in out["events"] if e.get("call") == "row#tx"}
        self.assertEqual(codes[str(CMD)]["values"], [0, 9])
        self.assertNotIn("message_ids_with_unresolved_code", codes[str(CMD)])
        self.assertEqual(len(to_trigger(out, "row#tx")), 1)

    def test_a_row_whose_code_is_not_resolved_may_have_any_code(self):
        out = rows(ARRAY(2, UNKNOWN("not constant"), I(0, 16)))
        codes = {e["resource"]["key"]: e["resource"]["command_code"] for e in out["events"] if e.get("call") == "row#tx"}
        self.assertEqual(codes[str(CMD)]["resolution"], "unknown")
        self.assertEqual(codes[str(HK)]["resolution"], "may")   # the other row is known
        self.assertEqual(len(to_trigger(out, "row#tx")), 1)
        self.assertEqual(run_json(out)["command_codes"]["row_join_ids_with_unresolved_code"], 1)


class TriggerTest(unittest.TestCase):
    def test_trigger_events_are_keyed_by_received_ids_and_the_compared_code(self):
        out = build()
        trig = sorted((e["resource"]["key"], tuple(e["resource"]["command_code"]["values"]))
                      for e in out["events"] if e.get("effect") == "trigger_message")
        self.assertEqual(trig, [(str(CMD), (9,)), (str(HK), (9,))])
        t = ev(out, "model:svc_cmd_enable+trigger/k0")
        self.assertEqual((t["actor"], t["op"], t["tasks"]), ("CFE_SVC", "receive", ["CFE_SVC:main"]))
        why = run_json(out)["command_codes"]["triggers"]["svc_cmd_reset"]
        self.assertEqual((why["read"], why["why"]), (False, "no direct call of the performed_in function is in the facts"))

    def test_without_the_dispatch_guard_there_is_no_trigger(self):
        out = build(dispatch_guard=False)
        self.assertFalse([e for e in out["events"] if e.get("effect") == "trigger_message"])

    def test_the_send_with_the_code_provides_the_trigger(self):
        out = build()
        k = [e["id"] for e in out["events"] if e.get("effect") == "trigger_message"
             and e["resource"]["key"] == str(CMD)][0]
        r = rel(out, "snd#tx1", k)
        self.assertEqual((r["level"], r["state"]), ("resource_dependency", "published"))
        self.assertEqual(r["checks"]["command_code"]["match"], "same")
        # the second send carries another code: the same message ID, but another message. The pair forms no
        # relation, not even an association
        self.assertIsNone(rel(out, "snd#tx2", k) or rel(out, k, "snd#tx2"))
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            self.assertGreaterEqual(json.load(fh)["counts"]["command_code_excluded_pairs"], 1)
        # a message whose code is not known may carry any code
        r3 = rel(out, "unk#tx", k)
        self.assertEqual((r3["level"], r3["checks"]["command_code"]["match"]), ("resource_dependency", "code_not_known"))
        self.assertEqual(ev(out, "unk#tx")["resource"]["command_code"]["resolution"], "unknown")
        # the code of rows that give another ID does not reach this one
        hk = [e["id"] for e in out["events"] if e.get("effect") == "trigger_message"
              and e["resource"]["key"] == str(HK)][0]
        row_hk = [e["id"] for e in out["events"] if e.get("call") == "row#tx" and e["resource"]["key"] == str(HK)][0]
        self.assertIsNone(rel(out, row_hk, hk) or rel(out, hk, row_hk))

    def test_a_send_of_another_code_is_not_a_provider(self):
        # the only send of HK carries code 0 and the trigger keyed by HK needs code 9: that send does not provide
        # the trigger, so the trigger is unprovided (no_provider), and the relation of the CMD trigger does not count
        # GLB (code 5) among the other providers. ROW (code 9) and UNK (code not known) are counted.
        out = build()
        hk = [e["id"] for e in out["events"] if e.get("effect") == "trigger_message"
              and e["resource"]["key"] == str(HK)][0]
        cmd = [e["id"] for e in out["events"] if e.get("effect") == "trigger_message"
               and e["resource"]["key"] == str(CMD)][0]
        rows = [(u["kind"], u["providers"]) for u in out["unprovided"] if u["consumer"] == hk]
        self.assertEqual(rows, [("no_provider", [])])
        self.assertEqual(rel(out, "snd#tx1", cmd)["checks"]["other_provider_actors"], ["ROW", "UNK"])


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
        bad = MODEL.replace("SET_CODE: {message_arg: 0, code_arg: 1,", "SET_CODE: {message_arg: 0,")
        self.assertTrue([x for x in self.errors(bad) if "set_by.SET_CODE: needs message_arg, code_arg" in x])
        bad = MODEL.replace("trigger_message: {msgid: {macro: SVC_CMD_MID}, command_code: {macro: SVC_ENABLE_CC}}",
                            "trigger_message: {msgid: SVC_CMD_MID}")
        self.assertTrue([x for x in self.errors(bad) if "trigger_message needs msgid and command_code" in x])
        bad = MODEL.replace("pre: [published], tolerated: true", "pre: [sent], tolerated: true")
        self.assertTrue([x for x in self.errors(bad) if "command_code.trigger: needs resource" in x])

    def test_exported_as_recorded_calls(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "m.yaml"), "w") as fh:
            fh.write(MODEL)
        apis = Model.load(d).api_list()
        self.assertEqual(apis["recorded_calls"], {"SET_CODE": {"args": [0, 1]}})
        self.assertNotIn("SET_CODE", apis)


CHECK_MODEL = os.path.join(fixture.TOOL, "..", "model", "cfs-v7.0.1", "check_model.py")


class CheckModelSourceTest(unittest.TestCase):
    def run_check(self, setter="SetCode"):
        root, mdir = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(root, "msg.c"), "w") as fh:
            fh.write("int SetCode(void *Msg, int Code)\n{\n    return 0;\n}\nint GetCode(void *Msg, int *Code)\n{\n"
                     "    return 0;\n}\nint Init(void *Msg)\n{\n    return 0;\n}\n")
        with open(os.path.join(mdir, "m.yaml"), "w") as fh:
            fh.write("""meta: {cfe: x, osal: x, bundle: x}
resource_types:
  r:
    key: "{name}"
    owner_service: X
    states: [published]
    state_ops:
      published: {created_by: [], removed_by: [], evidence: ["msg.c:1"]}
    initial_state: {instances: [], evidence: ["msg.c:1"]}
command_code:
  set_by:
    %s: {message_arg: 0, code_arg: 1, evidence: ["msg.c:1-4"]}
  cleared_by:
    Init: {message_arg: 0, value: 0, evidence: ["msg.c:9-12"]}
  read_by:
    GetCode: {message_arg: 0, code_arg: 1, evidence: ["msg.c:5-8"]}
  trigger: {resource: r, pre: [published], tolerated: true, evidence: ["msg.c:1"]}
codes: {}
""" % setter)
        r = subprocess.run([sys.executable, CHECK_MODEL, mdir, root], capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_against_the_source(self):
        rc, out = self.run_check()
        self.assertEqual(rc, 0, out)
        rc, out = self.run_check(setter="PutCode")
        self.assertIn("command_code/set_by/PutCode: no cited .c range contains the definition", out)


if __name__ == "__main__":
    unittest.main()
