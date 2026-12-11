import json
import os
import unittest

from fixture import ADDR, F, GUARD, I, S
from test_activity import Fix

from resdep.report import ANY_RULE, NO_RULE, activity_tables, deciding_guards, run_report

ENTRY = "the function is an entry function"
POINTER = "the function is called through a pointer"


def guard(line, verdict, counts=None, caller=None):
    g = {"site": {"file": "a.c", "line": line}, "op": "ne", "taken": True, "verdict": verdict}
    if counts:
        g["counts"] = counts
    if caller:
        g.update(caller=caller, callee="F", call_site={"file": "a.c", "line": line + 1})
    return g


def event(eid, status, guards=(), caller_guards=(), fn="F", module="m", api="X", line=10, **activity):
    a = dict({"status": status, "guards": list(guards), "other_writers": []}, **activity)
    if caller_guards:
        a["callers"] = dict(a.get("callers") or {}, guards=list(caller_guards))
    return {"id": eid, "call": eid.split("/")[0], "module": module, "function": fn, "api": api,
            "loc": {"file": "a.c", "line": line}, "activity": a}


def relation(p, c, status, sides, decided, pa="A", ca="B", level="association", layer="app-app", key="k",
             state=None, rtype="t", **activity):
    return {"provider": p, "consumer": c, "provider_actor": pa, "consumer_actor": ca, "level": level, "layer": layer,
            "resource": {"type": rtype, "key": key}, "state": state,
            "activity": dict({"status": status, "provider": sides[0], "consumer": sides[1], "decided_by": decided},
                             **activity)}


class Tables(unittest.TestCase):
    """The tables are counted from the events and relations as they are."""

    def setUp(self):
        self.events = [
            event("m#1/k0", "on", [guard(5, "holds")]),
            event("m#1/k1", "on", [guard(5, "holds")]),
            event("m#2", "on", [guard(7, "holds", {"copies_of_configuration_values_read": 1,
                                                    "initial_zero_sources_dropped": 2})]),
            event("m#3", "off", [guard(8, "holds"), guard(9, "fails", {"writers_that_are_off_calls": 1})]),
            event("m#4", "off", caller_guards=[guard(20, "fails", caller="G")]),
            event("m#5", "undecided", [guard(11, "holds")], guards_not_evaluated=1,
                  status_reason="1 guard(s) of the call were not evaluated"),
            event("m#6", "some", [guard(12, "some")]),
            # ungated events
            event("m#7", "ungated", entry_function=True),
            event("m#8", "ungated"),
            event("m#9", "ungated", guards_not_evaluated=2, callers_unknown=POINTER),
            event("m#10", "ungated", callers={"status": "ungated", "own_status": "ungated", "guards_not_evaluated": 1}),
            event("m#11", "ungated", caller_paths={"paths": 2, "without_guards": 1, "with_guards_not_evaluated": 1,
                                                   "with_configuration_guards": 0}),
            event("m#12", "ungated", caller_paths_not_followed={POINTER: 1}),
            event("m#13", "ungated", callers_unknown=POINTER),
            event("model:op", "ungated", fn=None),
        ]

    def test_events_by_deciding_call(self):
        t = activity_tables(self.events, None)
        rows = {(r["status"], r["call"]): r for r in t["events_by_deciding_call"]}
        self.assertEqual(len(rows), 6)                       # ungated events are not in the table
        self.assertEqual((rows[("on", "m#1")]["events"], rows[("on", "m#1")]["guards"]), (2, "a.c:5"))
        self.assertEqual(rows[("on", "m#1")]["loc"], "a.c:10")
        self.assertEqual(rows[("off", "m#3")]["guards"], "a.c:9")      # the failing guard, not the one that holds
        self.assertEqual(rows[("off", "m#4")]["guards"], "a.c:20 [call site in G]")
        self.assertEqual(rows[("undecided", "m#5")]["guards"],
                         "not evaluated: 1 guard(s) of the call were not evaluated")
        self.assertEqual(sum(r["events"] for r in t["events_by_deciding_call"]), 7)
        self.assertEqual(deciding_guards(self.events[6]), ["a.c:12"])
        self.assertNotIn("relations_by_side_status", t)

    def test_ungated_events_by_unevaluated_guards(self):
        t = activity_tables(self.events, None)
        u = t["ungated_events"]
        self.assertEqual(u["total"], 8)
        self.assertEqual((u["with_a_guard_not_evaluated"], u["with_own_guard_not_evaluated"],
                          u["with_guard_not_evaluated_on_every_caller_path"],
                          u["with_guard_not_evaluated_on_some_caller_path"]), (3, 1, 1, 1))
        # m#7 (an entry function) and m#8 (every path followed to one)
        self.assertEqual(u["no_guard_not_evaluated_and_every_path_followed_to_an_entry_function"], 2)
        # m#12 (a path ends at a pointer call) and m#13 (the callers are not seen at all)
        self.assertEqual(u["no_guard_not_evaluated_on_the_part_seen_and_callers_not_all_seen"], 2)
        self.assertEqual(u["operations_of_the_model_without_a_call"], 1)
        self.assertEqual(sum(r["events"] for r in t["ungated_events_by_unevaluated_guards"]), 8)
        own = {r["callers"]: r["events"] for r in t["ungated_events_by_unevaluated_guards"]
               if r["own_guards_not_evaluated"] == "yes"}
        self.assertEqual(own, {"callers not seen: " + POINTER: 1})

    def test_gated_events_by_counted_rule(self):
        r = activity_tables(self.events, None)["gated_events_by_counted_rule"]
        self.assertEqual(r[NO_RULE], {"on": 2, "off": 1, "undecided": 1, "some": 1})
        self.assertEqual(r[ANY_RULE], {"on": 1, "off": 1})
        self.assertEqual(r["initial_zero_sources_dropped"], {"on": 1})
        self.assertEqual(r["copies_of_configuration_values_read"], {"on": 1})
        self.assertEqual(r["writers_that_are_off_calls"], {"off": 1})
        gated = sum(1 for e in self.events if e["activity"]["status"] != "ungated")
        self.assertEqual(sum(r[NO_RULE].values()) + sum(r[ANY_RULE].values()), gated)

    def test_relations(self):
        rel = [
            relation("m#1/k0", "m#8", "on", ("on", "ungated"), ["provider"]),
            relation("m#1/k1", "m#8", "on", ("on", "ungated"), ["provider"]),
            relation("m#8", "m#2", "on", ("ungated", "on"), ["consumer"]),
            relation("m#1/k0", "m#2", "on", ("on", "on"), ["provider", "consumer"]),
            relation("m#3", "m#4", "off", ("off", "off"), ["provider", "consumer"]),
            relation("m#8", "m#3", "off", ("ungated", "off"), ["consumer"]),
            relation("m#2", "m#9", "undecided", ("on", "ungated"), ["consumer"],
                     status_reason="the consumer has no configuration guard and 2 guard(s) on its call path were "
                                   "not evaluated", guards_not_evaluated={"consumer": 2}),
            relation(None, "m#8", "ungated", (None, "ungated"), ["consumer"], level="unknown", layer=None),
        ]
        t = activity_tables(self.events, rel)
        sides = {(r["provider"], r["consumer"], r["status"]): r["relations"] for r in t["relations_by_side_status"]}
        self.assertEqual(sides, {("on", "ungated", "on"): 2, ("ungated", "on", "on"): 1, ("on", "on", "on"): 1,
                                 ("off", "off", "off"): 1, ("ungated", "off", "off"): 1,
                                 ("on", "ungated", "undecided"): 1, ("(no event)", "ungated", "ungated"): 1})
        self.assertEqual(t["on_relations"], {"total": 4, "both_sides_on": 1,
                                             "one_side_on_other_without_configuration_guards": 3,
                                             "one_side_on_no_provider_event": 0})
        calls = {(r["status"], r["decided_by"], r["call"]): r for r in t["relations_by_deciding_call"]}
        self.assertEqual(calls[("on", "provider", "m#1")]["relations"], 2)     # two key alternatives of one call
        self.assertEqual(calls[("on", "provider+consumer", "m#1 + m#2")]["guards"], "a.c:5 | a.c:7")
        self.assertEqual(calls[("off", "provider+consumer", "m#3 + m#4")]["relations"], 1)   # one row, not two
        self.assertEqual(calls[("undecided", "consumer", "m#9")]["guards"],
                         "no configuration guard; not evaluated: 2 guard(s) on the call path")
        # every gated relation is in exactly one row
        self.assertEqual(sum(r["relations"] for r in t["relations_by_deciding_call"]), 7)
        self.assertEqual(t["relations_by_deciding_module"]["on"], {"m": 3, "m + m": 1})

    def test_app_app_connections(self):
        dep = dict(level="resource_dependency", rtype="sb_route")
        rel = [
            relation("m#1/k0", "m#8", "on", ("on", "ungated"), ["provider"], "A", "B", key="6", state="subscribed", **dep),
            relation("m#8", "m#1/k0", "on", ("ungated", "on"), ["consumer"], "B", "A", key="6", state="published", **dep),
            relation("m#8", "m#7", "ungated", ("ungated", "ungated"), [], "B", "A", key="7", state="published", **dep),
            relation("m#8", "m#7", "ungated", ("ungated", "ungated"), [], "C", "A", key="7", state="published",
                     level="required_candidate", rtype="sb_route"),
            # not counted: an association, and a dependency of another layer
            relation("m#8", "m#7", "ungated", ("ungated", "ungated"), [], "A", "B", key="6"),
            relation("m#8", "m#7", "ungated", ("ungated", "ungated"), [], "CFE_SB", "A", key="6", layer="core-app", **dep),
        ]
        a = activity_tables(self.events, rel)["app_app_dependencies"]
        self.assertEqual((a["rows"], a["connections"], a["unordered_actor_pairs"], a["ordered_actor_pairs"]),
                         (4, 3, 2, 3))
        first = a["list"][0]
        self.assertEqual((first["actors"], first["key"], first["rows"], first["states"], first["directions"],
                          first["statuses"]),
                         (["A", "B"], "6", 2, ["published", "subscribed"], ["A>B", "B>A"], {"on": 2}))
        self.assertEqual(a["rows_by_status"], {"on": 2, "ungated": 2})


class Report(unittest.TestCase):
    """The report of a small run carries the tables, as JSON and as Markdown."""

    def test_report_of_a_run(self):
        f = Fix()
        f.g.fn("GAMMA_Send", linkage="internal").fn("GAMMA_Loop")
        f.g.call("GAMMA_Main", "GAMMA_Loop")
        f.g.call("GAMMA_Loop", "GAMMA_Send")
        f.g.call("GAMMA_Main", "Register", fn_args=[(0, "GAMMA_Loop")])   # GAMMA_Loop is also called by pointer
        on = f.share([GUARD(f.mode(), "eq", I(3))], key=S("ALPHA.Tbl"))
        off = f.share([GUARD(f.mode(), "eq", I(4), line=61)], key=S("BETA.Tbl"))
        unknown = GUARD(ADDR("@GAMMA_Data", F(3)), "ne", I(0, 64))
        below = f.share([unknown], key=S("ALPHA.Tbl"), caller="GAMMA_Send")
        out = f.run()
        a = f.act(below)
        self.assertEqual((a["status"], a["guards_not_evaluated"]), ("ungated", 1))
        # the path above GAMMA_Send ends at a function that is called through a pointer
        self.assertEqual(a["caller_paths_not_followed"], {POINTER: 1})
        self.assertNotIn("caller_paths_not_followed", f.act(on))
        run_report(out["paths"]["out"])
        with open(os.path.join(out["paths"]["out"], "report.json")) as fh:
            rep = json.load(fh)
        act, ra = rep["activity"], rep["relations"]["activity"]
        calls = {(r["status"], r["call"]): r for r in act["events_by_deciding_call"]}
        self.assertEqual(set(calls), {("on", on), ("off", off)})
        self.assertEqual((calls[("off", off)]["guards"], calls[("off", off)]["events"]), ("x.c:61", 1))
        u = act["ungated_events"]
        self.assertEqual((u["with_own_guard_not_evaluated"], u["with_a_guard_not_evaluated"]), (1, 1))
        self.assertEqual(u["total"], sum(r["events"] for r in act["ungated_events_by_unevaluated_guards"]))
        self.assertEqual(act["gated_events_by_counted_rule"], {NO_RULE: {"on": 1, "off": 1}})
        # alpha#reg (no guard) provides the table that the call under a guard that holds shares: one side is on
        self.assertEqual(ra["on_relations"]["total"], ra["on_relations"]["one_side_on_other_without_configuration_guards"])
        self.assertGreaterEqual(ra["on_relations"]["total"], 1)
        self.assertEqual(ra["on_relations"]["both_sides_on"], 0)
        sides = {(r["provider"], r["consumer"], r["status"]) for r in ra["by_side_status"]}
        self.assertIn(("ungated", "on", "on"), sides)
        self.assertIn(("ungated", "off", "off"), sides)
        self.assertTrue(all(r["call"] in (on, off) for r in ra["by_deciding_call"]))
        self.assertEqual(sum(r["relations"] for r in ra["by_deciding_call"]),
                         sum(n for st, n in ra["by_status"].items() if st != "ungated"))
        self.assertEqual(ra["by_deciding_module"]["on"], {"gamma": ra["on_relations"]["total"]})
        aa = rep["relations"]["app_app_dependencies"]
        self.assertEqual(aa["rows"], sum(c["rows"] for c in aa["list"]))
        self.assertEqual(aa["connections"], len(aa["list"]))
        self.assertIn("by_kind", rep["unprovided"])
        with open(os.path.join(out["paths"]["out"], "report.md")) as fh:
            md = fh.read()
        for title in ("### Relations by the status of each side", "### Gated relations by deciding call",
                      "### Gated events by deciding call", "### Ungated events by the guards that were not evaluated",
                      "### App-app dependencies as connections", "one count per function"):
            self.assertIn(title, md)
        with open(os.path.join(out["paths"]["out"], "run.json")) as fh:
            c = json.load(fh)["activity"]["callers"]
        self.assertEqual((c["effects_with_caller_paths_not_followed"], c["events_with_caller_paths_not_followed"]),
                         (1, 1))


if __name__ == "__main__":
    unittest.main()
