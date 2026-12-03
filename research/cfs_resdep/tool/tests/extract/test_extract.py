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
SRC_KINDS = ("init", "store", "api_out", "fmt", "copy_from", "passed_to")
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


def check_loc(loc, where):
    assert set(loc) == {"base", "path"}, f"{where}: bad loc keys {sorted(loc)}"
    b = loc["base"]
    if isinstance(b, str):
        assert b.startswith("@") or b.startswith("local:"), f"{where}: bad base {b}"
    else:
        check_av(b, where + ".base")
    check_path(loc["path"], where)
    if loc["path"]:
        last = loc["path"][-1]
        assert last not in ({"field": 0}, {"index": 0}), f"{where}: path ends with a zero step {loc['path']}"


def check_src(s, where):
    kinds = [k for k in SRC_KINDS if k in s]
    assert len(kinds) == 1, f"{where}: source kinds {kinds} in {sorted(s)}"
    k = kinds[0]
    if k in ("init", "store", "copy_from"):
        check_av(s[k], where + "." + k)
    elif k == "api_out":
        assert isinstance(s[k], str) and "#" in s[k] and isinstance(s["arg"], int), f"{where}: {s}"
    elif k == "fmt":
        assert s[k] is None or isinstance(s[k], str), f"{where}: {s}"
        for i, a in enumerate(s["args"]):
            check_av(a, f"{where}.fmt[{i}]")
    elif k == "passed_to":
        assert isinstance(s[k], str) and isinstance(s["arg"], int), f"{where}: {s}"
    if k != "init" and k != "api_out":
        check_site(s["site"], where)
    if "scope" in s:
        assert s["scope"] in SCOPES, f"{where}: scope {s['scope']}"
    if "dst" in s or "in" in s:
        # a store that wrote exactly the location: its destination path with index variables
        assert k == "store" and "scope" not in s and isinstance(s.get("in"), str), f"{where}: {sorted(s)}"
        check_path(s["dst"], where + ".dst")
        assert any("var" in st for st in s["dst"]), f"{where}: dst without an index variable"


def check_av(av, where):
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
        check_loc(av["loc"], where + ".loc")
        for i, s in enumerate(av.get("from", [])):
            check_src(s, f"{where}.from[{i}]")
    elif k == "ret":
        check_site(av["site"], where)
    elif k == "binop":
        check_av(av["lhs"], where + ".lhs")
        check_av(av["rhs"], where + ".rhs")
    elif k == "phi":
        assert len(av["alts"]) >= 2, f"{where}: phi with {len(av['alts'])} alternative(s)"
        for i, a in enumerate(av["alts"]):
            assert a["k"] != "phi", f"{where}: nested phi"
            check_av(a, f"{where}.alts[{i}]")
    elif k == "struct":
        for i, a in enumerate(av["fields"]):
            check_av(a, f"{where}.fields[{i}]")
    elif k == "array":
        n = 0
        for i, a in enumerate(av["elems"]):
            check_av(a, f"{where}.elems[{i}]")
            n += a["n"] if a["k"] == "zeros" else 1
        assert n == av["len"], f"{where}: array of {av['len']} lists {n} elements"


def check_facts(d, module=None):
    """Structural check of one facts document against docs/design.md 3.3-3.5."""
    for key in ("module", "params", "functions", "calls", "api_calls", "globals", "param_flows"):
        assert key in d, f"missing section {key}"
    if module is not None:
        assert d["module"] == module
    p = d["params"]
    for key in BOUNDS:
        assert isinstance(p[key], int) and isinstance(p["bound_hits"][key], int), f"params.{key}"
    assert p["passes"] == ["mem2reg", "sroa"]
    names = set()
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
            assert g["op"] in OPS and isinstance(g["taken"], bool)
            check_av(g["lhs"], w + ".guard.lhs")
            check_av(g["rhs"], w + ".guard.rhs")
            check_site(g["site"], w)
            assert isinstance(g.get("bits", 1), int) and g.get("lext", "z") in ("z", "s") and \
                g.get("rext", "z") in ("z", "s") and g.get("switch", True) is True, f"{w}: guard notes"
        assert isinstance(c["in_loop"], bool)
    for g in d["globals"]:
        assert {"name", "constant", "init"} <= set(g)
        if g["init"] is not None:
            check_av(g["init"], "global " + g["name"])
    for f in d["param_flows"]:
        assert f["func"] in names and f["to_api_call"] in ids
        assert isinstance(f["param"], int) and isinstance(f["to_arg"], int)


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

    def test_bad_arguments_are_refused(self):
        r = subprocess.run([EXTRACT, "--module", "x"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)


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


if __name__ == "__main__":
    if not EXTRACT or not WORK:
        sys.exit("set RESDEP_EXTRACT and RESDEP_TEST_WORK (see run_tests.sh)")
    os.makedirs(WORK, exist_ok=True)
    if len(sys.argv) >= 3 and sys.argv[1] == "--dump":
        # --dump <fixture.c> <module>: print the facts of one fixture
        json.dump(build_facts(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "m"), sys.stdout, indent=1)
        sys.exit(0)
    unittest.main()
