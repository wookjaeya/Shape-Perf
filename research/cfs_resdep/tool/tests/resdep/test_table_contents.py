"""Pass 4 on writers of a possible cell, null pointer alternatives, tables without a default image (whose contents
are not taken from what the program writes there), and loads of a table from an address (design.md 3.3 `cell`,
5)."""
import json
import os
import unittest

from fixture import (ADDR, ARRAY, F, I, INIT, LOAD, MODEL_YAML, OUT, PHI, S, STORE, STRUCT, X, Case, Mod, by_call,
                     table_image)

MODEL = MODEL_YAML.replace(
    "      - {index: 1, role: val, what: source_type}\n",
    "      - {index: 1, role: val, what: source_type, values: {file: 0, address: 1}, evidence: [\"tbl.c:15\"]}\n") + """
buffer_transforms:
  CFE_SB_MessageStringGet:
    dst: 0
    src: 1
    default: 2
    dst_size: 3
    src_size: 4
    evidence: ["string.c:1"]
"""
SITE = {"file": "x.c", "line": 7, "col": 1}


def copied_name(source_ptr, cell=True):
    """A bounded string copy of the name at [*].f1 of the table that source_ptr points at."""
    s = {"bounded_string": ADDR(source_ptr, X("*"), F(1)), "default": I(0, 64), "source_size": I(16, 64),
         "dest_size": I(16, 64), "fn": "CFE_SB_MessageStringGet", "site": SITE}
    if cell:
        s["cell"] = "may"
    return s


def build(program_writes=True, address_load=True, provider=False):
    """program_writes: True (a string copy and a memset), "string" (the string copy only) or False."""
    c = Case(MODEL)
    g = c.add(Mod("gamma"))
    g.fn("GAMMA_Main")
    # a results table without a default image: registered, its address taken
    g.api("GAMMA_Main", "CFE_TBL_Register", {0: ADDR("@G", F(0)), 1: S("ResTbl")}, id="gamma#regres")
    g.api("GAMMA_Main", "CFE_TBL_GetAddress", {0: ADDR("@G", F(1)), 1: LOAD("@G", F(0), frm=[OUT("gamma#regres")])},
          id="gamma#addrres")
    # a definition table with a default image, loaded from its file and from an address
    g.api("GAMMA_Main", "CFE_TBL_Register", {0: ADDR("@G", F(2)), 1: S("DefTbl")}, id="gamma#regdef")
    hdef = LOAD("@G", F(2), frm=[OUT("gamma#regdef")])
    g.api("GAMMA_Main", "CFE_TBL_Load", {0: hdef, 1: I(0), 2: S("/cf/gamma_def.tbl")}, id="gamma#loadfile")
    if address_load:
        g.api("GAMMA_Main", "CFE_TBL_Load", {0: hdef, 1: PHI(I(1), I(1)), 2: ADDR("@GAMMA_Default")},
              id="gamma#loadaddr")
    g.api("GAMMA_Main", "CFE_TBL_GetAddress", {0: ADDR("@G", F(3)), 1: hdef}, id="gamma#addrdef")
    defptr = LOAD("@G", F(3), frm=[INIT(I(0, 64)), OUT("gamma#addrdef")])
    # the name read through the results table pointer; the program wrote it there (possible cell)
    resptr = LOAD("@G", F(1), frm=[INIT(I(0, 64)), OUT("gamma#addrres")])
    frm = [copied_name(defptr)] if program_writes else []
    if program_writes is True:
        frm.append(STORE(I(0, 8), fn="memset", scope="enclosing", cell="may"))
    g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("local:GAMMA_Main:H"), 1: ADDR(resptr, X(4), F(2), frm=frm)},
          id="gamma#share")
    # a pointer that is one of a table row or null
    names = ADDR("@NAMES", X("*"))
    g.glob("NAMES", ARRAY(2, STRUCT(S("GAMMA.Tbl"), I(0)), STRUCT(S("GAMMA.Tbl"), I(1))))
    g.api("GAMMA_Main", "CFE_TBL_Share",
          {0: ADDR("local:GAMMA_Main:H"), 1: ADDR(LOAD("@G", F(4), frm=[STORE(PHI(names, I(0, 64)))]), F(0))},
          id="gamma#nullalt")
    # a plain writer and a writer of a possible cell
    g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("local:GAMMA_Main:H"), 1: LOAD("@G", F(5), frm=[STORE(S("GAMMA.Tbl"))])},
          id="gamma#plain")
    g.api("GAMMA_Main", "CFE_TBL_Share",
          {0: ADDR("local:GAMMA_Main:H"), 1: LOAD("@G", F(6), frm=[STORE(S("GAMMA.Tbl"), cell="may")])},
          id="gamma#cellmay")
    # another table of the module, also loaded from an address: not evidence for the tables read above
    g.api("GAMMA_Main", "CFE_TBL_Register", {0: ADDR("@G", F(8)), 1: S("OtherTbl")}, id="gamma#regother")
    if address_load:
        g.api("GAMMA_Main", "CFE_TBL_Load",
              {0: LOAD("@G", F(8), frm=[OUT("gamma#regother")]), 1: I(1), 2: ADDR("@GAMMA_Other")},
              id="gamma#loadother")
    # a pointer written through a possible cell: what it points at is a possible value
    g.glob("ONE", STRUCT(S("GAMMA.One"), I(0)))
    g.api("GAMMA_Main", "CFE_TBL_Share",
          {0: ADDR("local:GAMMA_Main:H"), 1: ADDR(LOAD("@G", F(7), frm=[STORE(ADDR("@ONE"), cell="may")]), F(0))},
          id="gamma#ptrcell")
    g.api("GAMMA_Main", "CFE_TBL_Share",
          {0: ADDR("local:GAMMA_Main:H"), 1: ADDR(LOAD("@G", F(9), frm=[STORE(ADDR("@ONE"))]), F(0))},
          id="gamma#ptrplain")
    if provider:
        d = c.add(Mod("delta"))
        d.fn("DELTA_Main")
        d.api("DELTA_Main", "CFE_TBL_Register", {0: ADDR("@D", F(0)), 1: S("Tbl")}, id="delta#reg")
        c.app("delta", "DELTA_Main", "DELTA")
    c.add(table_image("gamma_def", "GAMMA_Def", "GAMMA.DefTbl",
                      ARRAY(2, STRUCT(I(1), S("DELTA.Tbl")), STRUCT(I(0), S("")))), kind="table")
    c.app("gamma", "GAMMA_Main", "GAMMA")
    return c


class TableContentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = build().run(infer=False)

    def one(self, call_id):
        es = by_call(self.out["events"], call_id)
        self.assertEqual(len(es), 1, es)
        return es[0]["resource"]

    def test_writer_of_a_possible_cell_is_a_may_alternative(self):
        plain, cell = self.one("gamma#plain"), self.one("gamma#cellmay")
        self.assertEqual((plain["key"], plain["resolution"]), ("GAMMA.Tbl", "must"))
        self.assertEqual((cell["key"], cell["resolution"]), ("GAMMA.Tbl", "may"))
        self.assertEqual(cell["counts"]["cell_may_writers"], 1)

    def test_table_without_image_stays_a_reason_when_the_program_writes_it(self):
        # table contents are the default image only (design.md 5): what the program writes at the address of a
        # table without a default image is not taken as its contents. The writes of the location still give
        # their values; the read through the table's address keeps its reason.
        r = self.one("gamma#share")
        self.assertEqual((r["key"], r["resolution"]), ("DELTA.Tbl", "may"))
        self.assertEqual(r["source"], "CFE_SB_MessageStringGet from default table image GAMMA.DefTbl")
        self.assertIn("no default table image named GAMMA.ResTbl", r.get("unresolved_parts") or "")
        self.assertNotIn("table_without_default_image_filled_by_program", r["counts"])
        self.assertEqual(r["counts"]["cell_may_writers"], 2)

    def test_pointer_written_through_a_possible_cell_is_a_may_alternative(self):
        plain, cell = self.one("gamma#ptrplain"), self.one("gamma#ptrcell")
        self.assertEqual((plain["key"], plain["resolution"]), ("GAMMA.One", "must"))
        self.assertEqual((cell["key"], cell["resolution"]), ("GAMMA.One", "may"))
        self.assertEqual(cell["counts"]["cell_may_writers"], 1)

    def test_a_string_copy_alone_does_not_fill_a_table_without_image(self):
        out = build(program_writes="string").run(infer=False)
        r, = [e["resource"] for e in by_call(out["events"], "gamma#share")]
        self.assertEqual((r["key"], r["resolution"]), ("DELTA.Tbl", "may"))
        self.assertIn("no default table image named GAMMA.ResTbl", r.get("unresolved_parts") or "")
        self.assertNotIn("table_without_default_image_filled_by_program", r["counts"])

    def test_table_without_image_and_without_program_writes_stays_a_reason(self):
        out = build(program_writes=False).run(infer=False)
        r, = [e["resource"] for e in by_call(out["events"], "gamma#share")]
        self.assertIsNone(r["key"])
        self.assertIn("no default table image named GAMMA.ResTbl", r["why_unknown"])

    def test_null_alternative_of_a_pointer_is_dropped(self):
        r = self.one("gamma#nullalt")
        self.assertEqual((r["key"], r["resolution"]), ("GAMMA.Tbl", "must"))
        self.assertEqual(r["counts"]["null_pointer_alternatives_dropped"], 1)
        self.assertIsNone(r.get("unresolved_parts"))

    def test_load_from_an_address_is_evidence_not_a_key(self):
        r = self.one("gamma#share")
        self.assertEqual(r["other_load_paths"], [{"call": "gamma#loadaddr", "api": "CFE_TBL_Load",
                                                 "loc": "apps/gamma/gamma.c:205", "source": "address",
                                                 "table": "GAMMA.DefTbl"}])
        self.assertEqual(r["alts"], [])
        out = build(address_load=False).run(infer=False)
        r2, = [e["resource"] for e in by_call(out["events"], "gamma#share")]
        self.assertEqual(r2["key"], "DELTA.Tbl")
        self.assertNotIn("other_load_paths", r2)

    def test_assumption_is_recorded(self):
        with open(os.path.join(self.out["paths"]["out"], "run.json")) as f:
            run = json.load(f)
        names = [a["name"] for a in run["assumptions"]]
        self.assertEqual(names, ["table_contents_are_the_default_image", "member_extent_of_calls_to_other_modules",
                                 "c_type_rule_for_reads_not_placed",
                                 "closed_world_does_not_see_names_looked_up_at_run_time"])
        self.assertEqual(run["stats"]["events_with_other_load_paths"], 1)
        # the assumption is the default image only: no clause for tables the program fills, and no count of it
        table = run["assumptions"][0]
        self.assertNotIn("writes through its address", table["text"])
        self.assertEqual(table["counts"], ["stats.events_with_other_load_paths"])
        self.assertNotIn("tables_without_default_image_filled_by_program", run["stats"])
        out = build(program_writes=False, address_load=False).run(infer=False)
        with open(os.path.join(out["paths"]["out"], "run.json")) as f:
            run = json.load(f)
        self.assertEqual(run["stats"]["events_with_other_load_paths"], 0)

    def test_member_extent_and_closed_world_are_summed_over_the_modules(self):
        # the extractor records the member-extent assumption and the closed world per module (design.md 3.12,
        # 5); run.json sums them and lists the calls the assumption was applied to, with their module
        class Rec(Mod):
            def __init__(self, name, me, cw):
                super().__init__(name)
                self.me, self.cw = me, cw

            def to_json(self):
                d = super().to_json()
                d["params"].update(member_extent=self.me, closed_world=self.cw,
                                   type_rule={"reads": 1, "sites": [f"{self.name}.c:3"], "copies": 1,
                                              "copy_sites": [f"{self.name}.c:5"], "discarded_pass_reads": 2,
                                              "discarded_pass_sites": ["x.c:1", "x.c:2"]})
                return d

        call = {"site": {"file": "a.c", "line": 4, "col": 1}, "callee": "API", "arg": 0, "use": "writes",
                "member": {"k": "addr", "loc": {"base": "@G", "path": []}}, "member_bytes": 8,
                "callee_in_build": True}
        case = Case()
        for name, n in (("alpha", 1), ("beta", 2)):
            m = case.add(Rec(name, {"unsummarised_rule": "not_applied", "applied": n,
                                    "applied_callee_in_build": n, "applied_over_unsummarised": 0, "violated": 1,
                                    "applied_with_print_only_conversions": n - 1,
                                    "kept_unplaced_by_pointer_distance": n - 1,
                                    "applied_kept_rest_moved_by_bytes": n,
                                    "not_applied": {"the whole variable is passed": n,
                                                    "the callee reaches outside the member": 1,
                                                    "the callee's code is not summarised completely": 1},
                                    "calls": [call] * (n - 1) + [dict(call, print_only=[f"p.c:{n} PRINT"])],
                                    "violations": [dict(call, use="escape")],
                                    "not_summarised": [dict(call, detail="F: converted to an integer")],
                                    **({"discarded_pass": {
                                        "address_escapes": {"HandA": "R"},
                                        "not_applied": {"the callee's code is not summarised completely": 1},
                                        "violations": [],
                                        "not_summarised": [dict(call, use="escape", detail="T: a length")]}}
                                       if name == "beta" else {})},
                             {"known": True, "build_modules": 2, "external_definitions": 3,
                              "treated_as_internal": n, "decided_by_it": ["G"], "named_by_strings": ["N"]}))
            m.fn("Main")
            case.app(name, "Main", name.upper())
        out = case.run(infer=False)
        with open(os.path.join(out["paths"]["out"], "run.json")) as f:
            run = json.load(f)
        me = run["member_extent"]
        self.assertEqual((me["applied"], me["applied_callee_in_build"], me["violated"]), (3, 3, 2))
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 1)
        self.assertEqual(me["applied_kept_rest_moved_by_bytes"], 3)
        self.assertEqual(me["not_applied"], {"the callee reaches outside the member": 2,
                                             "the callee's code is not summarised completely": 2,
                                             "the whole variable is passed": 3})
        self.assertEqual((me["unsummarised_rule"], me["applied_over_unsummarised"], me["unit"]),
                         ("not_applied", 0, "(call, argument, use, address alternative)"))
        self.assertEqual([(c["module"], c["detail"]) for c in me["not_summarised"]],
                         [("alpha", "F: converted to an integer"), ("beta", "F: converted to an integer")])
        self.assertEqual([c["module"] for c in me["calls"]], ["alpha", "beta", "beta"])
        # the callee's conversions to an integer that is only printed (design.md 5), relied on by the applications
        self.assertEqual((me["applied_with_print_only_conversions"], me["print_only_conversions"]),
                         (1, {"count": 2, "sites": ["p.c:1 PRINT", "p.c:2 PRINT"]}))
        self.assertEqual([c["module"] for c in me["violations"]], ["alpha", "beta"])
        # the refusals made on an index set aside when the bindings were decided again (design.md 3.12)
        dp = me["discarded_pass"]
        self.assertEqual((dp["modules"], dp["address_escapes"], dp["not_applied"]),
                         (["beta"], {"beta:HandA": "R"}, {"the callee's code is not summarised completely": 1}))
        self.assertEqual([(c["module"], c["detail"]) for c in dp["not_summarised"]], [("beta", "T: a length")])
        cw = run["closed_world"]
        self.assertEqual((cw["modules_known"], cw["treated_as_internal"], cw["decided_by_it"]),
                         (2, 3, ["alpha:G", "beta:G"]))
        self.assertEqual(cw["named_by_strings"], ["alpha:N", "beta:N"])
        # the reads that relied on C's type rule (design.md 5), summed with their modules
        tr = run["type_rule"]
        self.assertEqual((tr["reads"], tr["sites"], tr["discarded_pass_reads"]),
                         (2, ["alpha:alpha.c:3", "beta:beta.c:3"], 4))
        self.assertEqual(tr["discarded_pass_sites"], ["alpha:x.c:1", "alpha:x.c:2", "beta:x.c:1", "beta:x.c:2"])
        # the loads of such a type the rule did not cover because they are copies
        self.assertEqual((tr["copies"], tr["copy_sites"], tr["discarded_pass_copies"]),
                         (2, ["alpha:alpha.c:5", "beta:beta.c:5"], 0))
        # the records are not repeated in the extractor parameters
        self.assertTrue(all("member_extent" not in p["params"] and "type_rule" not in p["params"]
                            for p in run["extractor_params"]))

    def test_load_from_an_address_is_copied_into_the_relation_evidence(self):
        out = build(provider=True).run(infer=True)
        rel = [r for r in out["relations"] if r["consumer"].startswith("gamma#share")]
        self.assertTrue(rel, [r["consumer"] for r in out["relations"]])
        for r in rel:
            self.assertEqual([p["call"] for p in r["evidence"]["consumer"]["other_load_paths"]], ["gamma#loadaddr"])


if __name__ == "__main__":
    unittest.main()
