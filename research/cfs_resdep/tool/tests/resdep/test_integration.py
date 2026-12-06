"""Behaviour added when the extractor and the pipeline were joined on the target:
link keys (receive through the pipe's subscriptions), weak writers of a handle, a returned buffer
as a location, names that are the first member of a table row, core object table operations and
the two checks of pass 5 (provider starts the consumer's actor, consumer tests the unmet code)."""

import unittest

import yaml

from fixture import (ADDR, ARRAY, Case, I, LOAD, MODEL_YAML, Mod, OUT, RET, S, STRUCT, core_module,
                     table_image)


def _model():
    m = yaml.safe_load(MODEL_YAML)
    rt = m["resource_types"]
    rt["sb_pipe"]["links"] = {"subscription": {
        "to": "sb_route", "made_by": {"CFE_SB_Subscribe": {"pipe_arg": 1, "key_arg": 0}},
        "evidence": ["sb.c:10"]}}
    apis = m["apis"]
    apis["CFE_SB_ReceiveBuffer"]["also"] = [{
        "resource": "sb_route", "op": "receive", "key": {"through_link": "subscription", "of_arg": 1},
        "pre": ["subscribed", "published"],
        "on_unmet_pre": {"published": {"returns": ["CFE_SB_NO_MESSAGE"], "tolerated": False,
                                       "evidence": ["sb.c:11"]}},
        "evidence": ["sb.c:12"]}]
    m.setdefault("codes", {})["CFE_SB_NO_MESSAGE"] = -905969662
    ops = rt["es_app"]["non_api_ops"]
    ops["es_startup_entry"]["fn"] = {"script_field": 2, "runs_in": "new task"}
    ops["core_start"] = {
        "actor": "CFE_ES", "runs_in": "start-up", "key": {"core_entry_field": "Name"}, "op": "create",
        "post": ["registered"], "fn": {"runs_in": "new task"}, "evidence": ["es.c:9"]}
    apis["CFE_ES_GetAppID"] = {
        "resource": "es_app", "op": "query", "key_from": "caller", "args": [{"index": 0, "role": "out"}],
        "pre": ["registered"], "post": [],
        "on_unmet_pre": {"registered": {"returns": "CFE_ES_ERR_RESOURCEID_NOT_VALID", "tolerated": False,
                                        "evidence": ["es.c:10"]}},
        "evidence": ["es.c:11"]}
    return yaml.safe_dump(m, sort_keys=False)


# CFE_SB_NO_MESSAGE as the extractor writes it: the unsigned value and the signed reading
NO_MESSAGE = {"k": "int", "v": 0xCA000002, "bits": 32, "s": -905969662}


def build():
    c = Case(_model())
    p = c.add(Mod("pub"))
    p.fn("PUB_Main")
    p.api("PUB_Main", "CFE_MSG_Init", {0: ADDR("@PUB_Data", {"field": 1}), 1: I(0x0900)}, id="pub#init")
    p.api("PUB_Main", "CFE_SB_TransmitMsg", {0: ADDR("@PUB_Data", {"field": 1})}, id="pub#send")
    # a buffer returned by one call site carries the bind of that site
    buf = RET("CFE_SB_AllocateMessageBuffer")
    buf["site"] = {"file": "pub.c", "line": 7, "col": 3}
    p.api("PUB_Main", "CFE_MSG_Init", {0: buf, 1: I(0x0901)}, id="pub#init2")
    p.api("PUB_Main", "CFE_SB_TransmitMsg", {0: buf}, id="pub#send2")
    p.api("PUB_Main", "CFE_MSG_Init", {0: ADDR("@PUB_Data", {"field": 2}), 1: I(0x0902)}, id="pub#init3")
    p.api("PUB_Main", "CFE_SB_TransmitMsg", {0: ADDR("@PUB_Data", {"field": 2})}, id="pub#send3")
    c.app("pub.so", "PUB_Main", "PUB")

    s = c.add(Mod("sub"))
    s.fn("SUB_Main")
    s.api("SUB_Main", "CFE_SB_CreatePipe", {0: ADDR("@SUB_Data"), 2: S("SUB_PIPE")}, id="sub#pipe")
    s.api("SUB_Main", "CFE_SB_CreatePipe", {0: ADDR("@SUB_Data", {"field": 1}), 2: S("SUB_PIPE2")},
          id="sub#pipe2")
    # the second pipe handle: an exact writer and a weak one (the folded first-member write of sub#pipe)
    weak = OUT("sub#pipe")
    weak["scope"] = "maybe_enclosing"
    pipe2 = LOAD("@SUB_Data", {"field": 1}, frm=[OUT("sub#pipe2"), weak])
    pipe1 = LOAD("@SUB_Data", frm=[OUT("sub#pipe")])
    s.api("SUB_Main", "CFE_SB_Subscribe", {0: I(0x0900), 1: pipe1}, id="sub#s1")
    s.api("SUB_Main", "CFE_SB_Subscribe", {0: I(0x0901), 1: pipe1}, id="sub#s2")
    s.api("SUB_Main", "CFE_SB_Subscribe", {0: I(0x0902), 1: pipe2}, id="sub#s3")
    s.api("SUB_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:SUB_Main:Buf"), 1: pipe1}, id="sub#recv",
          in_loop=False, result={"used": True, "returned": False,
                                 "tests": [{"op": "eq", "rhs": NO_MESSAGE, "site": {"file": "s.c", "line": 1}}]})
    s.api("SUB_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:SUB_Main:Buf"), 1: pipe2}, id="sub#recv2",
          result={"used": True, "returned": False, "tests": [{"op": "ne", "rhs": I(0), "site": {}}]})
    s.api("SUB_Main", "CFE_ES_GetAppID", {0: ADDR("local:SUB_Main:Id")}, id="sub#id",
          result={"used": True, "returned": False, "tests": [{"op": "ne", "rhs": I(0), "site": {}}]})
    # a name that is the first member of a table row: the path ends at the row
    s.api("SUB_Main", "OS_QueueGetIdByName", {0: ADDR("@Q"), 1: ADDR("@SUB_Names", {"index": "*"})},
          id="sub#names")
    s.glob("SUB_Names", ARRAY(2, STRUCT(S("NAME_A"), I(1)), STRUCT(S("NAME_B"), I(2))))
    c.app("sub.so", "SUB_Main", "SUB")

    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
    return c


def by_id(events, prefix):
    return [e for e in events if e["id"] == prefix or e["id"].startswith(prefix + "/")]


class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = build().run()
        cls.ev = cls.out["events"]
        cls.rel = cls.out["relations"]

    def keys(self, prefix):
        return sorted(str(e["resource"]["key"]) for e in by_id(self.ev, prefix))

    def test_receive_keys_through_subscription_link(self):
        self.assertEqual(self.keys("sub#recv+also0"), [str(0x0900), str(0x0901)])
        e = by_id(self.ev, "sub#recv+also0")[0]
        self.assertTrue(e["resource"]["source"].startswith("link subscription of sb_pipe SUB_PIPE by "))

    def test_weak_writer_dropped_when_exact_one_exists(self):
        self.assertEqual(self.keys("sub#s3+also0"), ["SUB_PIPE2"])
        self.assertEqual(self.keys("sub#recv2+also0"), [str(0x0902)])
        kept = build().run(infer=False, params={"weak_sources": "keep"})["events"]
        self.assertEqual(sorted(e["resource"]["key"] for e in by_id(kept, "sub#s3+also0")),
                         ["SUB_PIPE", "SUB_PIPE2"])

    def test_returned_buffer_is_a_location(self):
        e, = by_id(self.ev, "pub#send2")
        self.assertEqual((e["resource"]["key"], e["resource"]["source"]),
                         (str(0x0901), "bound by pub#init2 (CFE_MSG_Init)"))

    def test_first_member_name_of_rows(self):
        self.assertEqual(self.keys("sub#names"), ["NAME_A", "NAME_B"])

    def test_core_object_table_operation(self):
        e, = [x for x in self.ev if x["id"] == "core:CFE_ES:core_start"]
        self.assertEqual((e["actor"], e["resource"]["key"]), ("CFE_ES", "CFE_ES"))

    def test_published_dependency_and_unmet_code_check(self):
        r, = [x for x in self.rel if x["provider"] == "pub#send" and x["consumer"].startswith("sub#recv+also0")]
        self.assertEqual((r["level"], r["state"]), ("resource_dependency", "published"))
        self.assertEqual(r["checks"]["consumer_tests_unmet_codes"], ["CFE_SB_NO_MESSAGE"])
        self.assertIn("consumer_tests_unmet_code", r["checks"]["not_required_because"])
        r, = [x for x in self.rel if x["provider"] == "pub#send2" and x["consumer"].startswith("sub#recv+also0")]
        self.assertEqual(r["level"], "resource_dependency")

    def test_required_without_unmet_code_test(self):
        r, = [x for x in self.rel if x["consumer"].startswith("sub#recv2+also0") and x["state"] == "published"]
        self.assertEqual(r["level"], "required_candidate")
        self.assertEqual(r["checks"]["consumer_tests_unmet_codes"], [])

    def test_provider_starts_consumer(self):
        r, = [x for x in self.rel if x["consumer"] == "sub#id"]
        self.assertEqual((r["provider"], r["level"]), ("startup:2:es_startup_entry", "resource_dependency"))
        self.assertTrue(r["checks"]["provider_starts_consumer"])
        self.assertIn("provider_starts_consumer", r["checks"]["not_required_because"])


if __name__ == "__main__":
    unittest.main()
