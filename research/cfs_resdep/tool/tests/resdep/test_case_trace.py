"""One provider application that creates named objects in a loop over its own name list, and one consumer that
looks the names of its configuration table up in a loop over the rows, skipping rows without a name. The tests
follow one relation from the provider's call to the consumer's call through the table row, the trace that a row
without a name leaves, what is recorded about the loops, and the comparison of two builds."""
import json
import os
import unittest

from fixture import ADDR, ARRAY, F, GUARD, I, INIT, LOAD, OUT, PHI, S, STRUCT, UNKNOWN, XV, Case, Mod, by_call, \
    core_module, table_image
from resdep.crossbuild import compare

V = "CONS_Init:iv1:0:1"      # the counter of the loop over the table rows
W = "CONS_Init:iv8:0:1"      # the counter of a second loop around the lookup alone
DONE = "CONS_Init:iv4:0:1"   # the counter of a loop that ends before the lookup
P = "PROV_Main:iv1:0:1"
TESTED = {"used": True, "tests": [{"op": "ne", "rhs": I(0)}], "returned": True}


def counter(var, bound, line):
    return GUARD(PHI(I(0), {"k": "binop", "op": "add", "lhs": UNKNOWN("loop-carried value"), "rhs": I(1)}),
                 "lt", I(bound), bits=32, lvar=var, line=line)


def build(names=("Q0", "Q1"), second_loop=False, in_loop=True, provider=True, shift=False, counters=True,
          loops="listed", finished_loop=False, through_buffer=False, init_call="once"):
    """loops: "listed" (the facts list the loops around the lookup: header 1 of the row loop and, with
    second_loop, header 8 of a loop around the lookup alone), or None (facts without the field).
    finished_loop: a counted loop of header 4 that ends before the lookup (its exit guard dominates the call).
    through_buffer: the name of the row is copied to a buffer and the buffer is passed.
    init_call: how CONS_Main calls CONS_Init, the function of the lookup: "once" (one call site outside every
    loop), "loop" (the call site is in a loop of CONS_Main), "both" (two call sites, one of each), "pointer"
    (CONS_Init is also passed as a function pointer) or "unlisted" (the call site does not list its loops)."""
    c = Case()
    if provider:
        p = c.add(Mod("prov"))
        p.fn("PROV_Main")
        p.glob("PROV_Names", ARRAY(2, STRUCT(S("Q0"), I(4)), STRUCT(S("Q1"), I(4))))
        p.api("PROV_Main", "OS_QueueCreate", {0: ADDR("@PROV_Ids", XV(P, 2)), 1: ADDR("@PROV_Names", XV(P, 2))},
              guards=[counter(P, 2, 20)], in_loop=True, id="prov#create")
        c.app("prov", "PROV_Main", "PROV")
    m = c.add(Mod("cons"))
    m.fn("CONS_Main").fn("CONS_Init")
    if init_call in ("once", "both", "pointer"):
        m.call("CONS_Main", "CONS_Init")
    if init_call in ("loop", "both"):
        m.call("CONS_Main", "CONS_Init", loops=[3])
    if init_call == "pointer":
        m.call("CONS_Main", "Register", fn_args=[(0, "CONS_Init")])
    if init_call == "unlisted":
        m.call("CONS_Main", "CONS_Init", loops=None)
    if shift:
        # a call that the other build does not have: the ids and the lines of the calls after it move
        m.api("CONS_Init", "OS_QueueCreate", {0: ADDR("@CONS_Own"), 1: S("CONSQ")}, id="cons#own")
    m.api("CONS_Main", "CFE_TBL_Register", {0: ADDR("@CONS_Data", F(1)), 1: S("Cfg")}, id="cons#reg")
    h = LOAD("@CONS_Data", F(1), frm=[OUT("cons#reg")])
    m.api("CONS_Main", "CFE_TBL_GetAddress", {0: ADDR("@CONS_Data", F(2)), 1: h}, id="cons#addr")
    tbl = LOAD("@CONS_Data", F(2), frm=[INIT(I(0, 64)), OUT("cons#addr")])
    name = ADDR(tbl, F(1), XV(V, 2), F(1))
    guards = [counter(V, 2, 30)] if counters else []
    guards.append(GUARD(LOAD(tbl, F(1), XV(V, 2), F(1), bits=8), "ne", I(0, 8), bits=8, line=31))
    if second_loop:
        guards.append(counter(W, 25, 32))
    if finished_loop:
        # the exit side of `for (j = 0; j < 3; j++)`: the extractor writes it as a guard of the call
        done = counter(DONE, 3, 29)
        done["taken"] = False
        guards.insert(1, done)
    if through_buffer:
        name = ADDR("@CONS_Buf", frm=[{"copy_from": name, "site": {"file": "x.c", "line": 28, "col": 1}}])
    listed = None
    if loops == "listed" and in_loop:
        listed = ([8] if second_loop else []) + [1]
    m.api("CONS_Init", "OS_QueueGetIdByName", {0: ADDR("@CONS_Ids", XV(V, 2)), 1: name}, guards=guards,
          in_loop=in_loop, result=TESTED, id="cons#lookup" + ("2" if shift else ""), loops=listed)
    rows = ARRAY(2, *[STRUCT(I(5 + i), S(n)) for i, n in enumerate(names)])
    c.add(table_image("cons_cfg", "CONS_Cfg", "CONS.Cfg", STRUCT(I(3), rows)), kind="table")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
    c.app("cons", "CONS_Main", "CONS")
    return c


def lookup_relations(out):
    return [r for r in out["relations"] if r.get("consumer_api") == "OS_QueueGetIdByName"]


def unprovided_names(out):
    # the fixture loads no table, which gives an unprovided row of its own; it is not looked at here
    return [u for u in out["unprovided"] if u["resource"]["type"] == "osal_queue"]


class Trace(unittest.TestCase):
    def test_relation_carries_its_evidence(self):
        out = build().run()
        rels = {r["resource"]["key"]: r for r in lookup_relations(out)}
        self.assertEqual(sorted(rels), ["Q0", "Q1"])
        r = rels["Q0"]
        self.assertEqual((r["level"], r["state"], r["provider_actor"], r["consumer_actor"]),
                         ("required_candidate", "created", "PROV", "CONS"))
        p, c = r["evidence"]["provider"], r["evidence"]["consumer"]
        prov, = [e for e in out["events"] if e["id"] == r["provider"]]
        cons, = [e for e in out["events"] if e["id"] == r["consumer"]]
        # both call sites, without the events file
        self.assertEqual((p["loc"], p["function"]), (prov["loc"], "PROV_Main"))
        self.assertEqual((c["loc"], c["function"]), (cons["loc"], "CONS_Init"))
        # the row of the provider's list and the row of the consumer's table that the key was read from
        self.assertEqual(p["key_rows"], {"count": 1, "rows": ["initializer of PROV_Names[0]"]})
        self.assertEqual(c["key_rows"], {"count": 1, "rows": ["default table image CONS.Cfg[0]"]})
        self.assertEqual(c["key_source"], "default table image CONS.Cfg")
        # the image of the table: module, object and source file
        self.assertEqual(c["source_images"], [{"table": "CONS.Cfg", "module": "tables/cons_cfg",
                                               "object": "CONS_Cfg",
                                               "files": ["apps/tables/cons_cfg/tables/cons_cfg.c"]}])
        self.assertNotIn("source_images", p)
        # the guard that turns the lookup on, with the value it read in that row
        g, = c["configuration_guards"]
        self.assertEqual((g["at"], g["site"], g["verdict"], g["lhs_values"], g["rhs_values"]),
                         ("call", {"file": "x.c", "line": 31}, "holds", [ord("Q")], [0]))
        # every row satisfies the guard, so no row had to be fixed to decide it
        self.assertNotIn("guard_rows", c)
        self.assertEqual(r["activity"]["decided_by"], ["consumer"])
        # the second row is a relation of its own, with its own rows
        self.assertEqual(rels["Q1"]["evidence"]["consumer"]["key_rows"]["rows"], ["default table image CONS.Cfg[1]"])
        self.assertEqual(rels["Q1"]["evidence"]["provider"]["key_rows"]["rows"], ["initializer of PROV_Names[1]"])
        self.assertEqual(out["rows_without_key"], [])

    def test_events_name_the_rows_of_their_keys(self):
        out = build().run()
        got = {e["resource"]["key"]: e["resource"]["key_rows"]["rows"] for e in by_call(out["events"], "cons#lookup")}
        self.assertEqual(got, {"Q0": ["default table image CONS.Cfg[0]"], "Q1": ["default table image CONS.Cfg[1]"]})
        # a constant key was read from no row
        e, = by_call(out["events"], "cons#reg")
        self.assertNotIn("key_rows", e["resource"])
        self.assertNotIn("source_images", e["resource"])

    def test_one_row_without_a_name_leaves_a_trace(self):
        out = build(names=("", "Q1")).run()
        self.assertEqual([r["resource"]["key"] for r in lookup_relations(out)], ["Q1"])
        t, = out["rows_without_key"]
        self.assertEqual((t["call"], t["actor"], t["api"], t["resource"]), (
            "cons#lookup", "CONS", "OS_QueueGetIdByName", {"type": "osal_queue", "key": None}))
        self.assertEqual(t["rows"], {"count": 1, "rows": ["default table image CONS.Cfg[0]"]})
        self.assertEqual(t["source_images"][0]["files"], ["apps/tables/cons_cfg/tables/cons_cfg.c"])
        self.assertEqual(t["own_status_on_rows"], {"off": 1})   # the lookup's own guard fails in that row
        self.assertEqual((t["keys_of_other_rows"], t["states_needed"], t["relations"]), (["Q1"], ["created"], 1))
        self.assertNotIn("event_without_key", t)
        # the relation of the other row shows it too
        r, = lookup_relations(out)
        self.assertEqual(r["evidence"]["consumer"]["rows_without_key"], t["rows"])
        self.assertEqual(r["evidence"]["consumer"]["key_rows"]["rows"], ["default table image CONS.Cfg[1]"])
        # no key is made up: nothing names Q0 on the consumer side, and no row is reported as unprovided
        self.assertFalse([e for e in by_call(out["events"], "cons#lookup") if e["resource"]["key"] != "Q1"])
        self.assertEqual(unprovided_names(out), [])
        # the guard was decided with the row of the key fixed
        self.assertEqual(r["evidence"]["consumer"]["guard_rows"], [1])
        self.assertEqual(r["evidence"]["consumer"]["configuration_guards"][0]["verdict"], "holds")
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            counts = json.load(fh)["counts"]
        self.assertEqual((counts["calls_with_rows_without_key"], counts["rows_without_key"]), (1, 1))

    def test_every_row_without_a_name(self):
        out = build(names=("", "")).run()
        t, = out["rows_without_key"]
        self.assertEqual(t["rows"]["count"], 2)
        self.assertEqual(t["keys_of_other_rows"], [])
        self.assertEqual((t["event_without_key"]["id"], t["event_without_key"]["status"]), ("cons#lookup", "off"))
        self.assertTrue(t["event_without_key"]["why_unknown"].startswith("empty key: "))
        self.assertEqual(t["relations"], 0)
        r, = lookup_relations(out)
        self.assertEqual((r["level"], r["provider"], r["activity"]["status"]), ("unknown", None, "off"))
        self.assertEqual(r["evidence"]["provider"], None)
        self.assertEqual(r["evidence"]["consumer"]["rows_without_key"]["count"], 2)

    def test_name_that_nobody_creates(self):
        out = build(names=("NOPE", "Q1")).run()
        self.assertEqual([r["resource"]["key"] for r in lookup_relations(out)], ["Q1"])
        u, = unprovided_names(out)
        self.assertEqual((u["kind"], u["resource"]["key"], u["consumer_actor"]), ("no_provider", "NOPE", "CONS"))
        self.assertEqual(u["evidence"]["consumer"]["key_rows"]["rows"], ["default table image CONS.Cfg[0]"])
        self.assertEqual(u["evidence"]["provider"], None)
        self.assertEqual(out["rows_without_key"], [])

    def test_provider_absent(self):
        out = build(provider=False).run()
        self.assertEqual(lookup_relations(out), [])
        self.assertEqual(sorted((u["kind"], u["resource"]["key"]) for u in unprovided_names(out)),
                         [("no_provider", "Q0"), ("no_provider", "Q1")])


class OtherGuards(unittest.TestCase):
    def test_conditions_of_a_side_that_are_not_configuration_guards(self):
        """The provider creates only when its own lookup of the name fails: the relation line shows that guard,
        beside the configuration guard of the consumer."""
        from fixture import RET
        c = build()
        prov = c.mods[0]
        prov.api_calls[0]["guards"].append(GUARD(RET("OS_QueueGetIdByName", "prov#lookup"), "eq", I(0), taken=False,
                                                 line=21))
        out = c.run()
        r = [x for x in lookup_relations(out) if x["resource"]["key"] == "Q0" and x["provider"] == "prov#create/k0"][0]
        pg = r["evidence"]["provider"]["other_guards"]
        self.assertEqual([(g["site"]["line"], g["op"], g["taken"], g["lhs"], g["rhs"]) for g in pg],
                         [(20, "lt", True, "one of several values", "2"),
                          (21, "eq", False, "result of OS_QueueGetIdByName (prov#lookup)", "0")])
        self.assertEqual(pg[0]["loop_counter"], P)
        self.assertNotIn("configuration_guards", r["evidence"]["provider"])
        # the consumer: its configuration guard (line 31) is shown with its values, the loop test apart
        cons = r["evidence"]["consumer"]
        self.assertEqual([g["site"]["line"] for g in cons["configuration_guards"]], [31])
        self.assertEqual([(g["site"]["line"], g.get("loop_counter")) for g in cons["other_guards"]], [(30, V)])


class Loops(unittest.TestCase):
    def check(self, **kw):
        out = build(**kw).run()
        r = [x for x in lookup_relations(out) if x["resource"]["key"] == "Q0"][0]
        e = [x for x in out["events"] if x["id"] == r["consumer"]][0]
        return r, e

    def test_loop_over_the_rows(self):
        r, e = self.check()
        self.assertEqual(e["loop"], {"counters": [{"var": V, "header": 1, "op": "lt", "taken": True, "bound": 2,
                                                   "side": "lhs", "site": {"file": "x.c", "line": 30}}],
                                     "key_index_variables": [V], "enclosing": [1]})
        cl = r["checks"]["consumer_loop"]
        self.assertEqual(cl["reading"], "every_loop_indexes_the_key")
        self.assertEqual(cl["loops_that_index_the_key"], [{"header": 1, "variables": [V]}])
        self.assertEqual(cl["loops_that_do_not_index_the_key"], [])
        # A loop that looks each row up once is not a retry. CONS_Init is called once from the entry function
        # of the task, so a failed lookup is not seen to be made again: a required order is a candidate.
        self.assertEqual((r["checks"]["consumer_on_failure"], r["level"]), ("returns_error", "required_candidate"))
        self.assertNotIn("not_required_because", r["checks"])
        self.assertEqual(e["call_paths"], {"paths": 1, "from_a_task_entry_without_a_loop": 1,
                                           "through_a_loop_of_a_caller": 0, "from_a_callback": 0, "not_followed": 0,
                                           "loops_not_listed": 0, "ends": {"task entry": 1}})
        self.assertEqual(r["checks"]["consumer_call_paths"]["reading"], "once_from_a_task_entry")

    def test_callers_decide_whether_a_failed_call_is_made_again(self):
        want = {"once": ("once_from_a_task_entry", "required_candidate", None),
                # the function of the lookup is called in a loop of its caller: the lookup is made again
                "loop": ("called_again", "resource_dependency", ["consumer_called_again"]),
                # one path from the task entry without a loop is enough for a candidate on that path
                "both": ("once_from_a_task_entry", "required_candidate", None),
                # called through a pointer as well: the direct call sites are not all its callers
                "pointer": ("callers_not_seen", "resource_dependency", ["consumer_callers_not_seen"]),
                # facts that do not list the loops of the call site
                "unlisted": ("callers_not_seen", "resource_dependency", ["consumer_callers_not_seen"])}
        for how, (reading, level, why) in want.items():
            r, e = self.check(init_call=how)
            cp = r["checks"]["consumer_call_paths"]
            self.assertEqual((cp["reading"], r["level"], r["checks"].get("not_required_because")),
                             (reading, level, why), how)
            self.assertEqual(r["checks"]["consumer_on_failure"], "returns_error", how)
        r, e = self.check(init_call="both")
        self.assertEqual((e["call_paths"]["paths"], e["call_paths"]["through_a_loop_of_a_caller"]), (2, 1))
        r, e = self.check(init_call="pointer")
        self.assertEqual(e["call_paths"]["ends"], {"the function is called through a pointer": 1})
        r, e = self.check(init_call="unlisted")
        self.assertEqual(e["call_paths"]["loops_not_listed"], 1)

    def test_call_in_a_callback_is_made_again(self):
        from resdep.infer import consumer_call_paths
        cp = {"paths": 1, "from_a_task_entry_without_a_loop": 0, "through_a_loop_of_a_caller": 0,
              "from_a_callback": 1, "not_followed": 0, "loops_not_listed": 0, "ends": {"callback entry": 1}}
        self.assertEqual(consumer_call_paths({"call": "x#1", "call_paths": cp})["reading"], "called_again")
        self.assertEqual(consumer_call_paths({"call": "x#1"})["reading"], "callers_not_seen")
        self.assertIsNone(consumer_call_paths({"call": None}))   # an operation of the model has no call

    def test_second_loop_around_the_lookup(self):
        r, e = self.check(second_loop=True)
        self.assertEqual(e["loop"]["enclosing"], [8, 1])
        cl = r["checks"]["consumer_loop"]
        self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key")
        self.assertEqual(cl["loops_that_do_not_index_the_key"],
                         [{"header": 8, "counters": [{"var": W, "op": "lt", "taken": True, "bound": 25,
                                                      "site": {"file": "x.c", "line": 32}}]}])
        self.assertEqual(cl["loops_that_index_the_key"], [{"header": 1, "variables": [V]}])
        # the loop that does not index the key repeats the lookup of one row: a retry
        self.assertEqual((r["checks"]["consumer_on_failure"], r["level"], r["checks"]["not_required_because"]),
                         ("retries", "resource_dependency", ["consumer_retries"]))

    def test_loop_that_ended_before_the_lookup(self):
        """`for (j...) Prep(j);` before the lookup, inside the row loop: its exit guard dominates the lookup, and
        its counter is not a counter of a loop around the lookup."""
        r, e = self.check(finished_loop=True)
        self.assertEqual(e["loop"]["enclosing"], [1])
        self.assertEqual([c["var"] for c in e["loop"]["counters"]], [V])
        self.assertEqual([(c["var"], c["taken"]) for c in e["loop"]["counters_of_other_loops"]], [(DONE, False)])
        cl = r["checks"]["consumer_loop"]
        self.assertEqual(cl["reading"], "every_loop_indexes_the_key")
        self.assertEqual(cl["loops_that_do_not_index_the_key"], [])

    def test_key_read_through_memory(self):
        """The name of the row is copied to a buffer first: the key argument has no index variable, and the
        reading does not say that the key is the same on every pass."""
        from resdep.resolve import loop_record

        class Eff:
            key = {"kind": "arg", "index": 1}
        buf = ADDR("@CONS_Buf", frm=[{"copy_from": ADDR("@T", XV(V, 2), F(1)), "site": {"file": "x.c", "line": 28}}])
        call = {"caller": "CONS_Init", "in_loop": True, "loops": [1], "guards": [counter(V, 2, 30)],
                "args": [{"index": 1, "value": buf}]}
        lp = loop_record(call, Eff)
        self.assertEqual((lp["enclosing"], lp["key_index_variables"]), ([1], []))
        from resdep.infer import consumer_loop
        cl = consumer_loop({"in_loop": True, "function": "CONS_Init", "loop": lp})
        self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key")
        self.assertEqual(cl["key_index_variables"], [])
        self.assertEqual([x["header"] for x in cl["loops_that_do_not_index_the_key"]], [1])

    def test_loop_without_a_tested_counter(self):
        """A loop whose header tests no counter (do-while) is listed all the same."""
        r, e = self.check(counters=False)
        self.assertEqual(e["loop"], {"counters": [], "key_index_variables": [V], "enclosing": [1]})
        self.assertEqual(r["checks"]["consumer_loop"]["reading"], "every_loop_indexes_the_key")

    def test_facts_without_the_list_of_loops(self):
        r, e = self.check(loops=None, second_loop=True)
        self.assertNotIn("enclosing", e["loop"])
        cl = r["checks"]["consumer_loop"]
        self.assertEqual(cl["reading"], "loops_not_listed")
        self.assertEqual([c["var"] for c in cl["counters_tested"]], [V, W])
        # which loops are around the call is not known: the tested call in a loop stays a retry
        self.assertEqual((r["checks"]["consumer_on_failure"], r["level"]), ("retries", "resource_dependency"))

    def test_counter_with_step_zero_or_of_another_function_does_not_index(self):
        from resdep.infer import consumer_loop
        for var in ("CONS_Init:iv1:0:0", "OTHER:iv1:0:1"):
            cl = consumer_loop({"in_loop": True, "function": "CONS_Init",
                                "loop": {"enclosing": [1], "counters": [], "key_index_variables": [var]}})
            self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key", var)

    def test_call_outside_a_loop_has_no_record(self):
        r, e = self.check(in_loop=False)
        self.assertNotIn("loop", e)
        self.assertNotIn("consumer_loop", r["checks"])

    def test_extension_mark_of_a_variable_is_not_part_of_its_name(self):
        from resdep.resolve import counter_name
        self.assertEqual(counter_name(V + ":s"), V)
        self.assertEqual(counter_name(V + ":z"), V)
        self.assertEqual(counter_name(V), V)

    def test_counts_by_reading(self):
        out = build(second_loop=True).run()
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            readings = json.load(fh)["counts"]["consumer_loop_readings"]
        self.assertEqual(list(readings), ["a_loop_does_not_index_the_key"])
        self.assertEqual(sum(readings["a_loop_does_not_index_the_key"].values()), 2)


class CrossBuild(unittest.TestCase):
    def test_match_by_place_and_key(self):
        a = build().run()
        b = build(second_loop=True, shift=True).run()
        # the ids and the lines of the lookup differ between the two builds
        ea = by_call(a["events"], "cons#lookup")[0]
        eb = by_call(b["events"], "cons#lookup2")[0]
        self.assertNotEqual(ea["loc"], eb["loc"])
        res = compare(a["paths"]["out"], b["paths"]["out"])
        ev = res["events"]
        self.assertEqual(ev["only_a"], [])
        self.assertEqual([x["id"] for x in ev["only_b"]], ["cons#own"])
        self.assertEqual(ev["matched"], len(a["events"]))
        self.assertGreaterEqual(ev["line_moved"], 2)
        # the lookup events are matched, and what differs is the second counter
        d = [x for x in ev["different"] if "OS_QueueGetIdByName" in x["key"]]
        self.assertEqual(len(d), 2)
        # counters are compared without their function and header block, which move between builds
        self.assertEqual(d[0]["fields"], {"loop.depth": [1, 2],
                                          "loop.counters": [[["iv:0:1", "lt", 2]],
                                                            [["iv:0:1", "lt", 2], ["iv:0:1", "lt", 25]]]})
        self.assertIn("loop.depth", res["fields_compared"]["events"])
        self.assertIn("cond", res["fields_compared"]["not_compared"])
        self.assertEqual((d[0]["a"]["id"], d[0]["b"]["id"]), ("cons#lookup/k0", "cons#lookup2/k0"))
        rel = res["relations"]
        self.assertEqual((rel["only_a"], rel["only_b"]), ([], []))
        diff = [d for d in rel["different"] if "OS_QueueGetIdByName" in (d["consumer"] or "")]
        self.assertEqual(len(diff), 2)
        for d in diff:
            # the build without the second loop looks each row up once; the other one retries
            self.assertEqual(d["fields"], {"checks.consumer_loop.reading": ["every_loop_indexes_the_key",
                                                                            "a_loop_does_not_index_the_key"],
                                           "checks.consumer_on_failure": ["returns_error", "retries"],
                                           "checks.not_required_because": [None, ["consumer_retries"]],
                                           "level": ["required_candidate", "resource_dependency"]})
            self.assertNotEqual(d["consumer_loc"], d["b_consumer_loc"])
            self.assertEqual(d["provider_loc"], d["b_provider_loc"])
        self.assertEqual(rel["matched"], rel["same"] + len(rel["different"]))

    def test_identical_outputs(self):
        a = build().run()
        res = compare(a["paths"]["out"], a["paths"]["out"])
        for part in ("events", "relations", "unprovided"):
            self.assertEqual((res[part]["only_a"], res[part]["only_b"], res[part]["different"]), ([], [], []))
            self.assertEqual(res[part]["matched"], res[part]["a"])

    def test_row_of_one_side_only(self):
        a = build().run()
        b = build(names=("", "Q1")).run()
        res = compare(a["paths"]["out"], b["paths"]["out"])
        gone = [x for x in res["relations"]["only_a"] if "| Q0" in (x["consumer"] or "")]
        self.assertEqual(len(gone), 1)
        self.assertEqual(res["relations"]["only_b"], [])
        # the event of the other row is matched although its id lost the alternative suffix
        d = [x for x in res["events"]["different"] if "Q1" in x["key"] and "OS_QueueGetIdByName" in x["key"]]
        self.assertEqual((d[0]["a"]["id"], d[0]["b"]["id"]), ("cons#lookup/k1", "cons#lookup"))
        self.assertEqual(d[0]["fields"]["rows_without_key"], [None, 1])


if __name__ == "__main__":
    unittest.main()
