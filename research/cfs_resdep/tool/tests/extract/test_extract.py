#!/usr/bin/env python3
"""Fixture tests of resdep-extract.

Every file in expected/ names one C fixture. The fixture is compiled to
bitcode with the flags of tool/scripts/build_bitcode.py, the extractor is run
on it, and the checks of the expected file are applied to the facts.

Check forms (one JSON object each):
  {"section": S, "where": W, "count": N, "match": M}
      the records of section S that match W; there must be N of them
      (default 1) and each must match M
  {"section": S, "contains": [M, ...]}
      for every M at least one record of section S matches it
  {"section": "api_calls", "same": [{"where": W, "arg": i}, ...]}
      the argument values selected this way are equal
  {"section": S, "absent": M}
      no record of section S matches M
  {"top": M}
      the whole document matches M

Matching: a dict matches when every key of the pattern is present and its
value matches; a list matches element by element (same length); the pattern
{"$contains": [..]} matches a list in which every listed pattern matches some
element; {"$absent": true} as a value means the key is not there; {"$any":
true} matches anything; scalars match by equality.

Environment:
  RESDEP_EXTRACT    path of the extractor binary (required)
  RESDEP_TEST_WORK  directory for bitcode and facts (required, outside the repository)
  RESDEP_CLANG      compiler (default clang-18)
  RESDEP_FACTS_DIR  optional: a directory of facts files to validate as well
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import unittest

# two test classes run passes 4-5 (tool/resdep) on the facts of a fixture: no bytecode in the repository
sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.environ.get("RESDEP_EXTRACT", "")
WORK = os.environ.get("RESDEP_TEST_WORK", "")
CLANG = os.environ.get("RESDEP_CLANG", "clang-18")
APIS = os.path.join(HERE, "apis_fixture.json")

# Same compile flags as tool/scripts/build_bitcode.py.
CFLAGS = ["-w", "-c", "-emit-llvm", "-g", "-O0", "-Xclang", "-disable-O0-optnone",
          "-ffile-prefix-map=" + HERE + "=.", "-I", os.path.join(HERE, "fixtures", "stubs")]


def build_facts(fixture: str, module: str, extra: list[str] | None = None, tag: str = "") -> dict:
    src = os.path.join(HERE, "fixtures", fixture)
    bc = os.path.join(WORK, module + ".bc")
    out = os.path.join(WORK, module + tag + ".json")
    subprocess.run([CLANG] + CFLAGS + ["-o", bc, src], check=True, cwd=HERE)
    subprocess.run([EXTRACT, "--module", module, "--apis", APIS, "--in", bc, "--out", out] + (extra or []),
                   check=True)
    with open(out) as f:
        return json.load(f)


def matches(pat, val) -> bool:
    if isinstance(pat, dict):
        if pat.get("$any") is True:
            return True
        if "$contains" in pat:
            return isinstance(val, list) and all(any(matches(p, v) for v in val) for p in pat["$contains"])
        if not isinstance(val, dict):
            return False
        for k, p in pat.items():
            if isinstance(p, dict) and p.get("$absent") is True:
                if k in val:
                    return False
                continue
            if k not in val or not matches(p, val[k]):
                return False
        return True
    if isinstance(pat, list):
        return isinstance(val, list) and len(pat) == len(val) and all(matches(p, v) for p, v in zip(pat, val))
    return type(pat) is type(val) and pat == val


# ---------------------------------------------------------------- grammar of the facts

AV_KEYS = {
    "int": {"v", "bits"}, "str": {"v"}, "fn": {"v"}, "addr": {"loc"}, "load": {"loc", "from"},
    "param": {"func", "index"}, "ret": {"callee", "site"}, "binop": {"op", "lhs", "rhs"},
    "phi": {"alts"}, "unknown": {"why"}, "struct": {"fields"}, "array": {"len", "elems"},
    "zeros": {"n", "bytes"},
}
SRC_KINDS = ("init", "store", "api_out", "fmt", "bounded_string", "copy_from", "passed_to")
OPS = ("eq", "ne", "lt", "le", "gt", "ge")
SCOPES = ("enclosing", "maybe_enclosing", "part")
BOUNDS = ("max_depth", "guard_depth", "max_alts", "max_nodes")


def check_site(s, where):
    assert isinstance(s, dict) and set(s) == {"file", "line", "col"}, f"{where}: bad site {s}"
    assert not s["file"].startswith("./"), f"{where}: file not cleaned {s}"


def check_path(path, where):
    for st in path:
        notes = {}
        if st.get("index") == "*":
            # a variable index may keep its index variable and the number of elements
            notes = {k: st[k] for k in ("var", "n") if k in st}
            st = {k: v for k, v in st.items() if k not in notes}
            if notes:
                assert isinstance(notes.get("var"), str) and ":" in notes["var"], f"{where}: bad step notes {notes}"
                assert isinstance(notes.get("n", 1), int) and notes.get("n", 1) > 0, f"{where}: bad step notes {notes}"
        assert len(st) == 1, f"{where}: bad step {st}"
        (k, v), = st.items()
        assert k in ("field", "index", "offset"), f"{where}: bad step {st}"
        assert isinstance(v, int) or (k == "index" and v == "*"), f"{where}: bad step {st}"


def check_loc(loc, where, sids=None):
    assert set(loc) == {"base", "path"}, f"{where}: bad loc keys {sorted(loc)}"
    b = loc["base"]
    if isinstance(b, str):
        assert b.startswith("@") or b.startswith("local:"), f"{where}: bad base {b}"
    else:
        check_av(b, where + ".base", sids)
    check_path(loc["path"], where)
    if loc["path"]:
        last = loc["path"][-1]
        assert last not in ({"field": 0}, {"index": 0}), f"{where}: path ends with a zero step {loc['path']}"


def check_src(s, where, sids=None):
    kinds = [k for k in SRC_KINDS if k in s]
    assert len(kinds) == 1, f"{where}: source kinds {kinds} in {sorted(s)}"
    k = kinds[0]
    if k in ("init", "store", "copy_from"):
        check_av(s[k], where + "." + k, sids)
    elif k == "bounded_string":
        for key in ("bounded_string", "default", "source_size", "dest_size"):
            check_av(s[key], where + "." + key, sids)
    elif k == "api_out":
        assert isinstance(s[k], str) and "#" in s[k] and isinstance(s["arg"], int), f"{where}: {s}"
    elif k == "fmt":
        assert s[k] is None or isinstance(s[k], str), f"{where}: {s}"
        for i, a in enumerate(s["args"]):
            check_av(a, f"{where}.fmt[{i}]", sids)
    elif k == "passed_to":
        assert isinstance(s[k], str) and isinstance(s["arg"], int), f"{where}: {s}"
    if k != "init" and k != "api_out":
        check_site(s["site"], where)
    if "scope" in s:
        assert s["scope"] in SCOPES, f"{where}: scope {s['scope']}"
    # a writer through a pointer read from a cell that may be the cell of the read (design.md 3.3)
    if "cell" in s:
        assert s["cell"] == "may" and "dst" not in s, f"{where}: cell {s['cell']!r}"
    # Notes of a write (design.md 3.10). "dst": a store that wrote exactly the location, its destination path
    # with index variables. "sid": a write inside a guard operand, its number in the section "stores". Either
    # comes with "in", the function of the write; a write may carry both, or "sid" without "dst".
    if "dst" in s:
        assert k in ("store", "bounded_string") and "scope" not in s, f"{where}: dst on {sorted(s)}"
        check_path(s["dst"], where + ".dst")
        assert any("var" in st for st in s["dst"]), f"{where}: dst without an index variable"
    if "sid" in s:
        assert k in ("store", "copy_from", "fmt", "passed_to"), f"{where}: sid on {sorted(s)}"
        assert isinstance(s["sid"], int) and not isinstance(s["sid"], bool) and s["sid"] >= 0, f"{where}: sid {s['sid']}"
        if sids is not None:
            sids.append((s["sid"], s.get("in"), where))
    if "dst" in s or "sid" in s or "in" in s:
        assert ("dst" in s or "sid" in s) and isinstance(s.get("in"), str) and s["in"], \
            f"{where}: a write with {sorted(x for x in s if x in ('dst', 'sid', 'in'))} (dst or sid, with in)"


def check_av(av, where, sids=None):
    """sids: a list that collects (sid, in, where) of the writes that name a record of the section "stores"."""
    assert isinstance(av, dict) and av.get("k") in AV_KEYS, f"{where}: not a value: {str(av)[:80]}"
    k = av["k"]
    missing = AV_KEYS[k] - set(av)
    assert not missing, f"{where}: {k} lacks {sorted(missing)}"
    if "cut" in av:
        assert av["cut"] in BOUNDS, f"{where}: cut {av['cut']}"
    if "trunc" in av:
        assert isinstance(av["trunc"], int) and av["trunc"] > 0 and k not in ("int", "phi"), f"{where}: trunc"
    if k == "int":
        assert isinstance(av["v"], int) and 0 <= av["v"] < (1 << av["bits"]), f"{where}: {av}"
    elif k in ("addr", "load"):
        check_loc(av["loc"], where + ".loc", sids)
        for i, s in enumerate(av.get("from", [])):
            check_src(s, f"{where}.from[{i}]", sids)
    elif k == "ret":
        check_site(av["site"], where)
    elif k == "binop":
        check_av(av["lhs"], where + ".lhs", sids)
        check_av(av["rhs"], where + ".rhs", sids)
    elif k == "phi":
        assert len(av["alts"]) >= 2, f"{where}: phi with {len(av['alts'])} alternative(s)"
        for i, a in enumerate(av["alts"]):
            assert a["k"] != "phi", f"{where}: nested phi"
            check_av(a, f"{where}.alts[{i}]", sids)
    elif k == "struct":
        for i, a in enumerate(av["fields"]):
            check_av(a, f"{where}.fields[{i}]")
    elif k == "array":
        n = 0
        for i, a in enumerate(av["elems"]):
            check_av(a, f"{where}.elems[{i}]")
            n += a["n"] if a["k"] == "zeros" else 1
        assert n == av["len"], f"{where}: array of {av['len']} lists {n} elements"


def check_guard(g, where, sids=None, gap_allowed=False):
    """One GUARD (design.md 3.5) with the notes of 3.10."""
    assert g["op"] in OPS and isinstance(g["taken"], bool), f"{where}: guard {sorted(g)}"
    check_av(g["lhs"], where + ".guard.lhs", sids)
    check_av(g["rhs"], where + ".guard.rhs", sids)
    check_site(g["site"], where)
    assert isinstance(g.get("bits", 1), int) and g.get("lext", "z") in ("z", "s") and \
        g.get("rext", "z") in ("z", "s") and g.get("switch", True) is True and \
        isinstance(g.get("unsigned", True), bool), f"{where}: guard notes"
    for k in ("lvar", "rvar"):
        assert isinstance(g.get(k, "f:v"), str) and ":" in g.get(k, "f:v"), f"{where}: guard {k} {g.get(k)!r}"
    if "gap" in g:
        assert gap_allowed and g["gap"] is True, f"{where}: gap on a guard outside the section stores"
    known = {"lhs", "op", "rhs", "taken", "site", "bits", "lext", "rext", "switch", "unsigned", "lvar", "rvar", "gap"}
    assert set(g) <= known, f"{where}: guard keys {sorted(set(g) - known)}"


def check_loops(loops, where):
    """Header blocks of the loops around a call, innermost first: positions of blocks, each once."""
    assert isinstance(loops, list), f"{where}: loops is not a list"
    assert all(isinstance(b, int) and not isinstance(b, bool) and b >= 0 for b in loops), f"{where}: loops {loops}"
    assert len(set(loops)) == len(loops), f"{where}: a loop is listed twice: {loops}"


def check_facts(d, module=None):
    """Structural check of one facts document against docs/design.md 3.3-3.5."""
    for key in ("module", "params", "functions", "calls", "api_calls", "globals", "param_flows"):
        assert key in d, f"missing section {key}"
    if module is not None:
        assert d["module"] == module
    p = d["params"]
    for key in BOUNDS:
        assert isinstance(p[key], int) and isinstance(p["bound_hits"][key], int), f"params.{key}"
    # counts of the copy and indirect-call rules (design.md 3.3); facts written before them have none
    if "indirect_calls" in p:
        ic = p["indirect_calls"]
        assert p["indirect_target_rule"] in ("exact", "module"), "params.indirect_target_rule"
        # every indirect call is either bound or unresolved (design.md 3.12)
        assert ic["indirect_sites_bound"] + ic["indirect_targets_unresolved"] == ic["sites"], f"params.indirect_calls {ic}"
    assert p["passes"] == ["mem2reg", "sroa"]
    names = set()
    sids = []  # (sid, in, where) of the writes inside guard operands
    for f in d["functions"]:
        assert {"name", "file", "line", "linkage"} <= set(f)
        names.add(f["name"])
    for c in d["calls"]:
        assert {"caller", "callee", "site", "indirect", "fn_args"} <= set(c)
        assert c["caller"] in names
        assert (c["callee"] is None) == c["indirect"]
        check_site(c["site"], "calls")
        if "target" in c:
            check_av(c["target"], "calls.target")
        if "bound" in c:
            assert c["indirect"] and c["bound"] and all(f in names for f in c["bound"]), f"calls: bound {c['bound']}"
        # the guards of a direct call to a function of the module (design.md 3.10)
        for g in c.get("guards", []):
            assert not c["indirect"], f"calls: guards on an indirect call in {c['caller']}"
            check_guard(g, f"calls {c['caller']}>{c['callee']}", sids)
        # the loops of the caller around the call site: beside the guards of a direct call (design.md 3.3)
        if "loops" in c:
            assert not c["indirect"] and c["callee"] in names, f"calls: loops on {c['caller']}>{c['callee']}"
            check_loops(c["loops"], f"calls {c['caller']}>{c['callee']}")
    ids = set()
    for i, c in enumerate(d["api_calls"]):
        w = c["id"]
        assert c["id"] == f"{d['module']}#{i + 1}", f"id {c['id']} at position {i}"
        ids.add(c["id"])
        assert c["caller"] in names
        check_site(c["site"], w)
        for a in c["args"]:
            assert a["role"] in ("key", "out", "fn", "val")
            check_av(a["value"], f"{w}.arg{a['index']}")
        r = c["result"]
        assert isinstance(r["used"], bool) and isinstance(r["returned"], bool)
        for t in r["tests"]:
            assert t["op"] in OPS
            check_av(t["rhs"], w + ".test")
        for g in c["guards"]:
            check_guard(g, w, sids)
        assert isinstance(c["in_loop"], bool)
        # the loops around the call, innermost first (optional: facts written before the field have none)
        if "loops" in c:
            check_loops(c["loops"], w)
            assert c["in_loop"] == bool(c["loops"]), f"{w}: in_loop {c['in_loop']} with loops {c['loops']}"
    for g in d["globals"]:
        assert {"name", "constant", "init"} <= set(g)
        if g["init"] is not None:
            check_av(g["init"], "global " + g["name"])
    for f in d["param_flows"]:
        assert f["func"] in names and f["to_api_call"] in ids
        assert isinstance(f["param"], int) and isinstance(f["to_arg"], int)
    # The section "stores" (design.md 3.10): one record for each write that a guard operand lists with a "sid".
    stores = {}
    for st in d.get("stores", []):
        w = f"stores[{st.get('sid')}]"
        assert {"sid", "in", "site", "sure", "guards"} <= set(st), f"{w}: keys {sorted(st)}"
        assert isinstance(st["sid"], int) and st["sid"] not in stores, f"{w}: sid"
        assert st["in"] in names and isinstance(st["sure"], bool), f"{w}: in {st['in']!r}, sure {st['sure']!r}"
        check_site(st["site"], w)
        inner = []
        for g in st["guards"]:
            check_guard(g, w, inner, gap_allowed=True)
        assert not inner, f"{w}: a value inside the section names sid {inner[0][0]}"
        stores[st["sid"]] = st["in"]
    for sid, fn, where in sids:
        assert stores.get(sid) == fn, f"{where}: sid {sid} in {fn!r} is not a record of the section stores"


# ---------------------------------------------------------------- tests

def run_check(tc: unittest.TestCase, facts: dict, chk: dict, label: str):
    if "top" in chk:
        tc.assertTrue(matches(chk["top"], facts), f"{label}: document does not match {chk['top']}")
        return
    recs = facts[chk["section"]]
    if "same" in chk:
        vals = []
        for sel in chk["same"]:
            hit = [r for r in recs if matches(sel["where"], r)]
            tc.assertEqual(len(hit), 1, f"{label}: {sel['where']} selects {len(hit)} records")
            args = [a["value"] for a in hit[0]["args"] if a["index"] == sel["arg"]]
            tc.assertEqual(len(args), 1, f"{label}: no argument {sel['arg']}")
            vals.append(args[0])
        for v in vals[1:]:
            tc.assertEqual(vals[0], v, f"{label}: values differ")
        return
    if "contains" in chk:
        for pat in chk["contains"]:
            tc.assertTrue(any(matches(pat, r) for r in recs),
                          f"{label}: nothing in {chk['section']} matches {json.dumps(pat)}")
        return
    if "absent" in chk:
        tc.assertFalse(any(matches(chk["absent"], r) for r in recs),
                       f"{label}: {chk['section']} has a record matching {json.dumps(chk['absent'])}")
        return
    hit = [r for r in recs if matches(chk["where"], r)]
    tc.assertEqual(len(hit), chk.get("count", 1),
                   f"{label}: {json.dumps(chk['where'])} selects {len(hit)} records")
    for r in hit:
        tc.assertTrue(matches(chk.get("match", {}), r),
                      f"{label}: record does not match\n  want {json.dumps(chk.get('match'))}\n  have {json.dumps(r)}")


class FixtureTests(unittest.TestCase):
    """One test per expected file; added below."""


def _make(path: str):
    def test(self):
        with open(path) as f:
            exp = json.load(f)
        facts = build_facts(exp["fixture"], exp["module"])
        check_facts(facts, exp["module"])
        for i, chk in enumerate(exp["checks"]):
            run_check(self, facts, chk, f"{os.path.basename(path)} check {i + 1} ({chk.get('note', '')})")
    return test


for _p in sorted(glob.glob(os.path.join(HERE, "expected", "*.json"))):
    setattr(FixtureTests, "test_" + os.path.splitext(os.path.basename(_p))[0], _make(_p))


class ToolTests(unittest.TestCase):
    def test_same_input_same_bytes(self):
        build_facts("f_table_ptr_loop.c", "det", tag="-1")
        build_facts("f_table_ptr_loop.c", "det", tag="-2")
        with open(os.path.join(WORK, "det-1.json"), "rb") as a, open(os.path.join(WORK, "det-2.json"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_depth_bound_is_recorded_and_counted(self):
        # i_wrapper_chain needs three steps from the parameter to the caller.
        full = build_facts("i_wrapper_chain.c", "bound", tag="-full")
        self.assertEqual(full["params"]["bound_hits"]["max_depth"], 0)
        cut = build_facts("i_wrapper_chain.c", "bound", ["--max-depth", "2", "--guard-depth", "0"], tag="-cut")
        check_facts(cut, "bound")
        self.assertEqual(cut["params"]["max_depth"], 2)
        self.assertEqual(cut["params"]["guard_depth"], 0)
        key = [a["value"] for c in cut["api_calls"] for a in c["args"] if a["role"] == "key"]
        self.assertEqual(key, [{"k": "param", "func": "Level1", "index": 0, "cut": "max_depth"}])
        self.assertEqual(cut["params"]["bound_hits"]["max_depth"], 1)
        self.assertEqual(cut["params"]["api_args_cut"]["max_depth"], 1)

    def test_alternative_bound_is_counted(self):
        d = build_facts("b_wrapper_queue.c", "alts", ["--max-alts", "1"], tag="-1")
        check_facts(d, "alts")
        self.assertEqual(d["params"]["max_alts"], 1)
        self.assertGreater(d["params"]["bound_hits"]["max_alts"], 0)

    def test_indirect_target_rule_module(self):
        # s_indirect_module under the rule "module". Dispatch: the alternatives through the dispatcher's
        # parameter and the writer of unknown extent are set aside, but the table's address leaves the module
        # (Touch), so Handle1 is not bound and keeps its parameter. Run: the alternative through the runner's
        # parameter is set aside and Keep is bound; the call still keeps the writes of a call through a
        # pointer to its argument, because a target from another module may write it.
        d = build_facts("s_indirect_module.c", "smod", ["--indirect-target-rule", "module"], tag="-module")
        check_facts(d, "smod")
        p = d["params"]
        self.assertEqual(p["indirect_target_rule"], "module")
        ic = p["indirect_calls"]
        self.assertEqual((ic["indirect_sites_bound"], ic["alternatives_set_aside"], ic["address_escapes"],
                          ic["unresolved_by_reason"]["own_argument_written_and_not_every_target_bound"]),
                         (1, 1, 1, 1))
        bound = {c["caller"]: c.get("bound") for c in d["calls"] if c["indirect"]}
        self.assertEqual(bound, {"Dispatch": None, "Run": ["Keep"]})
        key = {c["caller"]: [a["value"] for a in c["args"] if a["index"] == 1][0] for c in d["api_calls"]}
        self.assertEqual(key["Handle1"]["loc"]["base"], {"k": "param", "func": "Handle1", "index": 0})
        self.assertEqual([sorted(s) for s in key["Run"]["from"]],
                         [["init"], ["arg", "passed_to", "site"]])
        self.assertEqual(key["Run"]["from"][1]["passed_to"], "(indirect)")
        r = subprocess.run([EXTRACT, "--module", "x", "--apis", APIS, "--in", "x.bc", "--out", "x.json",
                            "--indirect-target-rule", "other"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)

    def test_bad_arguments_are_refused(self):
        r = subprocess.run([EXTRACT, "--module", "x"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)


class CheckerTests(unittest.TestCase):
    """The notes of a write that the structural check accepts (design.md 3.10); no extractor run."""

    SITE = {"file": "a.c", "line": 3, "col": 1}
    VAL = {"k": "int", "v": 1, "bits": 32}
    VAR = [{"field": 2}, {"index": "*", "var": "F:iv1:0:1", "n": 4}]

    def src(self, **notes):
        return dict({"store": self.VAL, "site": self.SITE}, **notes)

    def test_notes_of_a_write(self):
        sids = []
        check_src(self.src(), "t")
        check_src(self.src(dst=self.VAR, **{"in": "F"}), "t")              # an exact store
        check_src(self.src(sid=3, **{"in": "F"}), "t", sids)               # a write in a guard operand
        check_src(self.src(sid=4, dst=self.VAR, **{"in": "F"}), "t", sids)  # both
        check_src(self.src(sid=5, scope="enclosing", fn="memcpy", **{"in": "G"}), "t", sids)
        check_src({"copy_from": self.VAL, "site": self.SITE, "sid": 6, "in": "G"}, "t", sids)
        self.assertEqual([(a, b) for a, b, _w in sids], [(3, "F"), (4, "F"), (5, "G"), (6, "G")])
        for bad in (self.src(**{"in": "F"}),                      # a function without dst or sid
                    self.src(sid=3), self.src(dst=self.VAR),       # dst or sid without the function
                    self.src(sid="3", **{"in": "F"}), self.src(sid=-1, **{"in": "F"}),
                    self.src(dst=[{"field": 2}], **{"in": "F"}),   # a destination without an index variable
                    {"init": self.VAL, "sid": 1, "in": "F"}, {"api_out": "m#1", "arg": 0, "sid": 1, "in": "F"}):
            with self.assertRaises(AssertionError, msg=str(bad)):
                check_src(bad, "t")

    def doc(self, guard_from, stores):
        g = {"lhs": {"k": "load", "loc": {"base": "@G", "path": []}, "from": guard_from, "bits": 32}, "op": "ne",
             "rhs": self.VAL, "taken": True, "site": self.SITE, "bits": 32}
        return {"module": "m", "params": dict({b: 1 for b in BOUNDS}, bound_hits={b: 0 for b in BOUNDS},
                                              passes=["mem2reg", "sroa"]),
                "functions": [{"name": "F", "file": "a.c", "line": 1, "linkage": "external"}],
                "calls": [{"caller": "F", "callee": "F", "site": self.SITE, "indirect": False, "fn_args": [],
                           "guards": [g]}],
                "api_calls": [{"id": "m#1", "api": "X", "caller": "F", "site": self.SITE, "args": [],
                               "result": {"used": False, "returned": False, "tests": []}, "guards": [g],
                               "in_loop": False}],
                "globals": [], "param_flows": [], "stores": stores}

    def test_sid_names_a_record_of_the_section_stores(self):
        rec = {"sid": 0, "in": "F", "site": self.SITE, "sure": True,
               "guards": [{"lhs": self.VAL, "op": "eq", "rhs": self.VAL, "taken": True, "site": self.SITE, "gap": True}]}
        check_facts(self.doc([self.src(sid=0, **{"in": "F"})], [rec]))
        check_facts(self.doc([self.src()], []))
        with self.assertRaises(AssertionError):   # no record
            check_facts(self.doc([self.src(sid=0, **{"in": "F"})], []))
        with self.assertRaises(AssertionError):   # the record is of another function
            check_facts(self.doc([self.src(sid=0, **{"in": "F"})], [dict(rec, **{"in": "H"})]))
        with self.assertRaises(AssertionError):   # a gap branch outside the section stores
            d = self.doc([self.src()], [])
            d["api_calls"][0]["guards"][0]["gap"] = True
            check_facts(d)


class LoopReadingTests(unittest.TestCase):
    """The loop reading of passes 4-5 on the facts of a real C fixture (m_loops_lookup.c): the readings are
    taken from the loops that the extractor lists, and the guards of a finished loop do not change them."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        from resdep.infer import consumer_loop
        from resdep.resolve import loop_record

        class Effect:
            key = {"kind": "arg", "index": 1}
        facts = build_facts("m_loops_lookup.c", "m")
        cls.by_fn = {}
        for c in facts["api_calls"]:
            if c["api"] != "OS_QueueGetIdByName":
                continue
            lp = loop_record(c, Effect)
            ev = {"in_loop": c["in_loop"], "function": c["caller"], "loop": lp}
            cls.by_fn[c["caller"]] = (lp, consumer_loop(ev) if lp else None)

    def reading(self, fn):
        return self.by_fn[fn][1]["reading"]

    def test_finished_loops_do_not_count(self):
        for fn in ("RowsWithInnerLoopBefore", "AfterALoop"):
            lp, cl = self.by_fn[fn]
            self.assertEqual(cl["reading"], "every_loop_indexes_the_key", fn)
            self.assertEqual(len(lp["counters_of_other_loops"]), 1, fn)
            self.assertFalse(lp["counters_of_other_loops"][0]["taken"], fn)
            self.assertEqual(len(lp["enclosing"]), 1, fn)

    def test_retry_loops_are_seen_with_or_without_a_tested_counter(self):
        lp, cl = self.by_fn["RowsWithRetry"]
        self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key")
        self.assertEqual([x["counters"] for x in cl["loops_that_do_not_index_the_key"]], [[]])
        lp, cl = self.by_fn["RowsWithCountedRetry"]
        self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key")
        self.assertEqual([[(c["op"], c["bound"]) for c in x["counters"]]
                          for x in cl["loops_that_do_not_index_the_key"]], [[("lt", 25)]])
        self.assertEqual(len(cl["loops_that_index_the_key"]), 1)

    def test_copied_name_is_not_called_the_same_key(self):
        lp, cl = self.by_fn["RowsThroughABuffer"]
        self.assertEqual(lp["key_index_variables"], [])
        self.assertEqual(cl["reading"], "a_loop_does_not_index_the_key")

    def test_call_outside_the_loops_of_its_function(self):
        self.assertEqual(self.by_fn["One"], (None, None))


class CountdownTests(unittest.TestCase):
    """Passes 4-5 on the facts of a real C fixture (n_countdown.c): a guard on a location that is counted down
    after it was copied from the table is not decided, whichever way the countdown is written."""

    def test_countdowns_are_not_decided(self):
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        sys.path.insert(0, os.path.join(HERE, "..", "resdep"))
        import fixture as fx

        class Raw(fx.Mod):
            def __init__(self, name, doc):
                super().__init__(name)
                self.doc = doc

            def to_json(self):
                return self.doc
        c = fx.Case()
        c.add(Raw("count", build_facts("n_countdown.c", "count")))
        c.add(fx.table_image("count_rows", "COUNT_Rows", "COUNT.Rows",
                             fx.ARRAY(2, fx.STRUCT(fx.S("Q0"), fx.I(5)), fx.STRUCT(fx.S("Q1"), fx.I(5)))), kind="table")
        c.add(fx.core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
        c.app("count", "COUNT_Main", "COUNT")
        out = c.run()
        got = {e["resource"]["key"]: e["activity"] for e in out["events"] if e.get("api") == "CFE_TBL_Share"}
        for key in ("A.Direct", "A.ViaTemp", "A.ViaFn", "A.ViaPtr", "A.Swap"):
            a = got[key]
            self.assertEqual((a["status"], a["guards"][0]["verdict"]), ("undecided", "undecided"), key)
            self.assertIn("cyclic value", a["guards"][0]["reason"], key)
        # the location that is only copied is decided by the table value
        a = got["A.Kept"]
        self.assertEqual((a["status"], a["guards"][0]["verdict"], a["guards"][0]["lhs_values"]), ("on", "holds", [5]))


class BoundedStringTests(unittest.TestCase):
    def test_copied_keys_and_zero_table(self):
        sys.path.insert(0, os.path.join(HERE, "..", "resdep"))
        import fixture as fx

        facts = build_facts("o_bounded_string.c", "copy")
        check_facts(facts)
        globals_by_name = {g["name"]: g for g in facts["globals"]}
        self.assertEqual(globals_by_name["ZeroTable"]["init"]["len"], 2)
        copies = [s for call in facts["api_calls"] if call["api"] == "CFE_TBL_Share"
                  for arg in call["args"] if arg["index"] == 1
                  for s in arg["value"].get("from", []) if "bounded_string" in s]
        self.assertTrue(any(copy.get("in") == "Fill" and "dst" in copy for copy in copies))
        self.assertTrue(all(call["api"] != "CFE_SB_MessageStringGet" for call in facts["api_calls"]))

        class Raw(fx.Mod):
            def to_json(self):
                return facts

        model = fx.MODEL_YAML + """
buffer_transforms:
  CFE_SB_MessageStringGet:
    dst: 0
    src: 1
    default: 2
    dst_size: 3
    src_size: 4
    evidence: ["string.c:1"]
"""
        case = fx.Case(model)
        case.add(Raw("copy"))
        case.app("copy", "Consumer", "COPY")
        owner = case.add(fx.Mod("owner"))
        owner.fn("Owner")
        for name in ("One", "Two", "Alpha", "Fallback"):
            owner.api("Owner", "CFE_TBL_Register", {
                0: fx.ADDR("@Handle_" + name), 1: fx.S(name),
            }, id="owner#" + name)
        case.app("owner", "Owner", "OWNER")
        out = case.run()
        by_line = {}
        for event in out["events"]:
            if event.get("api") == "CFE_TBL_Share" and event["effect"] == "api":
                by_line.setdefault(event["loc"]["line"], set()).add(event["resource"]["key"])
        self.assertEqual(list(by_line.values()),
                         [{"OWNER.One", "OWNER.Two"}, {"OWNER.Alp"}, {"OWNER.Fallback"}, {None}])
        links = {r["resource"]["key"] for r in out["relations"]
                 if r.get("provider_actor") == "OWNER" and r.get("consumer_actor") == "COPY"
                 and r["level"] in ("resource_dependency", "required_candidate")}
        self.assertEqual(links, {"OWNER.One", "OWNER.Two", "OWNER.Fallback"})


class FactsDirTests(unittest.TestCase):
    """Structural check of an existing facts directory (whole-target smoke run)."""

    def test_facts_dir(self):
        d = os.environ.get("RESDEP_FACTS_DIR")
        if not d:
            self.skipTest("RESDEP_FACTS_DIR not set")
        files = sorted(glob.glob(os.path.join(d, "**", "*.json"), recursive=True))
        self.assertTrue(files, "no facts files")
        for p in files:
            with open(p) as f:
                doc = json.load(f)
            with self.subTest(facts=os.path.relpath(p, d)):
                check_facts(doc)
        # one line for the run record (run_dev.sh reads it): a skipped test prints nothing
        sys.stderr.write(f"facts files checked: {len(files)}\n")


if __name__ == "__main__":
    if not EXTRACT or not WORK:
        sys.exit("set RESDEP_EXTRACT and RESDEP_TEST_WORK (see run_tests.sh)")
    os.makedirs(WORK, exist_ok=True)
    if len(sys.argv) >= 3 and sys.argv[1] == "--dump":
        # --dump <fixture.c> <module>: print the facts of one fixture
        json.dump(build_facts(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "m"), sys.stdout, indent=1)
        sys.exit(0)
    unittest.main()
