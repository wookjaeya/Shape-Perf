"""Pass 4 on writers of a possible cell, null pointer alternatives, tables without a default image that the program
fills, and loads of a table from an address (design.md 3.3 `cell`, 5)."""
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

    def test_program_writes_are_the_contents_of_a_table_without_image(self):
        r = self.one("gamma#share")
        self.assertEqual((r["key"], r["resolution"]), ("DELTA.Tbl", "may"))
        self.assertEqual(r["source"], "CFE_SB_MessageStringGet from default table image GAMMA.DefTbl")
        self.assertNotIn("no default table image", r.get("unresolved_parts") or "")
        self.assertEqual(r["counts"]["table_without_default_image_filled_by_program"], 1)
        self.assertEqual(r["counts"]["cell_may_writers"], 2)

    def test_pointer_written_through_a_possible_cell_is_a_may_alternative(self):
        plain, cell = self.one("gamma#ptrplain"), self.one("gamma#ptrcell")
        self.assertEqual((plain["key"], plain["resolution"]), ("GAMMA.One", "must"))
        self.assertEqual((cell["key"], cell["resolution"]), ("GAMMA.One", "may"))
        self.assertEqual(cell["counts"]["cell_may_writers"], 1)

    def test_a_string_copy_alone_fills_a_table_without_image(self):
        out = build(program_writes="string").run(infer=False)
        r, = [e["resource"] for e in by_call(out["events"], "gamma#share")]
        self.assertEqual((r["key"], r["resolution"]), ("DELTA.Tbl", "may"))
        self.assertEqual(r["counts"]["table_without_default_image_filled_by_program"], 1)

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
        self.assertEqual(names, ["table_contents_are_the_default_image"])
        self.assertEqual(run["stats"]["events_with_other_load_paths"], 1)
        self.assertEqual(run["stats"]["tables_without_default_image_filled_by_program"], 1)
        out = build(program_writes=False, address_load=False).run(infer=False)
        with open(os.path.join(out["paths"]["out"], "run.json")) as f:
            run = json.load(f)
        self.assertEqual((run["stats"]["events_with_other_load_paths"],
                          run["stats"]["tables_without_default_image_filled_by_program"]), (0, 0))

    def test_load_from_an_address_is_copied_into_the_relation_evidence(self):
        out = build(provider=True).run(infer=True)
        rel = [r for r in out["relations"] if r["consumer"].startswith("gamma#share")]
        self.assertTrue(rel, [r["consumer"] for r in out["relations"]])
        for r in rel:
            self.assertEqual([p["call"] for p in r["evidence"]["consumer"]["other_load_paths"]], ["gamma#loadaddr"])


if __name__ == "__main__":
    unittest.main()
