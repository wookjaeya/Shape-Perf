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
import importlib.util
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


def build_symbols(modules: list[tuple[str, str]], tag: str) -> str:
    """The build's symbol list for the given (fixture, module) pairs (run_target.py does the same for a
    target): each module's external definitions and references, merged into one file."""
    merged = {}
    for fixture, module in modules:
        src = os.path.join(HERE, "fixtures", fixture)
        bc = os.path.join(WORK, module + ".bc")
        out = os.path.join(WORK, module + ".symbols.json")
        subprocess.run([CLANG] + CFLAGS + ["-o", bc, src], check=True, cwd=HERE)
        subprocess.run([EXTRACT, "--list-symbols", "--module", module, "--in", bc, "--out", out, "--apis", APIS],
                       check=True)
        with open(out) as f:
            d = json.load(f)
        assert d["module"] == module
        merged[module] = {k: d[k] for k in ("defines", "references", "params", "reach", "varargs", "strings",
                                            "strings_cut", "limits")
                          if k in d}
    path = os.path.join(WORK, f"build_symbols-{tag}.json")
    with open(path, "w") as f:
        json.dump({"modules": merged}, f)
    return path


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
        if "receiver_not_pinned" in ic:
            assert sum(ic["receiver_not_pinned_by_reason"].values()) == ic["receiver_not_pinned"], f"params.indirect_calls {ic}"
        # bindings that did not settle are not kept, and the counts say so
        if ic.get("not_settled"):
            assert ic["indirect_sites_bound"] == 0 and ic.get("receiver_pinned", 0) == 0, f"params.indirect_calls {ic}"
            assert not any("bound" in c for c in d["calls"]), "calls: bound although not settled"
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
        # receiver-selected callbacks: pinned rows and the reasons a bound target is not pinned (design.md 3.12)
        for x in c.get("pinned", []):
            assert x["fn"] in c.get("bound", []) and isinstance(x["arg"], int), f"calls: pinned {x}"
            for a in x["at"]:
                check_av(a, "calls.pinned")
        for x in c.get("not_pinned", []):
            assert x["fn"] in c.get("bound", []) and x["why"], f"calls: not_pinned {x}"
        assert not ({x["fn"] for x in c.get("pinned", [])} & {x["fn"] for x in c.get("not_pinned", [])})
        # the guards of a direct call to a function of the module (design.md 3.10)
        for g in c.get("guards", []):
            assert not c["indirect"], f"calls: guards on an indirect call in {c['caller']}"
            check_guard(g, f"calls {c['caller']}>{c['callee']}", sids)
        # the loops of the caller around the call site: beside the guards of a direct call (design.md 3.3), or of a
        # recorded call, which also lists the values of some arguments (design.md 3.14)
        if "args" in c:
            assert not c["indirect"] and c["callee"] not in names, f"calls: args on {c['caller']}>{c['callee']}"
            assert isinstance(c["args"], list) and "loops" in c, f"calls: recorded call {c['caller']}>{c['callee']}"
            for a in c["args"]:
                assert set(a) == {"index", "value"} and isinstance(a["index"], int), f"calls: args {a}"
                check_av(a["value"], f"calls {c['caller']}>{c['callee']}.args")
        if "loops" in c:
            assert not c["indirect"] and (c["callee"] in names or "args" in c), \
                f"calls: loops on {c['caller']}>{c['callee']}"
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
    def test_recorded_calls_list_arguments_guards_and_loops(self):
        # design.md 3.14: a call of a function of apis.json recorded_calls is listed with the values of the given
        # arguments and its guards and loops; the call stays an ordinary external call (no API id, no write)
        d = build_facts("zf_fcncode.c", "zf")
        check_facts(d, "zf")
        sets = [c for c in d["calls"] if c["callee"] == "CFE_MSG_SetFcnCode"]
        self.assertEqual([(c["caller"], c["args"][1]["value"].get("v")) for c in sets],
                         [("SendTwo", 9), ("SendTwo", 11), ("SendEach", None)])
        self.assertEqual(sets[0]["args"][0]["value"], {"k": "addr", "loc": {"base": "local:SendTwo:Cmd", "path": []}})
        self.assertEqual([c["loops"] != [] for c in sets], [False, False, True])
        self.assertNotIn("guards", sets[0])
        self.assertEqual([g["op"] for g in sets[1]["guards"]], ["ne"])
        self.assertEqual(sets[2]["args"][1]["value"]["k"], "load")
        self.assertFalse([c for c in d["api_calls"] if c["api"] == "CFE_MSG_SetFcnCode"])
        # without the section the facts are the same apart from those three records
        with open(APIS) as fh:
            apis = json.load(fh)
        del apis["recorded_calls"]
        plain = os.path.join(WORK, "apis-without-recorded-calls.json")
        with open(plain, "w") as fh:
            json.dump(apis, fh)
        src, bc, out = os.path.join(HERE, "fixtures", "zf_fcncode.c"), os.path.join(WORK, "zf.bc"), \
            os.path.join(WORK, "zf-plain.json")
        subprocess.run([EXTRACT, "--module", "zf", "--apis", plain, "--in", bc, "--out", out], check=True)
        with open(out) as fh:
            p = json.load(fh)
        for c in d["calls"]:
            if c["callee"] == "CFE_MSG_SetFcnCode":
                for k in ("args", "guards", "loops"):
                    c.pop(k, None)
        self.assertEqual(d, p)

    def test_depth_cuts_outside_api_calls_are_counted(self):
        # design.md 3.10, 3.14, 8: bound_hits counts the depth cuts of the API calls and the globals. The cuts met in
        # the arguments and guards of recorded calls, in the guards of calls of functions of the module and in the
        # guards of the stores those guards read are counted apart (recorded_call_cuts, call_guard_cuts,
        # store_guard_cuts). zg_fcncode_chain passes values down chains of three wrappers.
        full = build_facts("zg_fcncode_chain.c", "zg", ["--max-depth", "8", "--guard-depth", "8"], tag="-full")
        names = ("recorded_call_cuts", "call_guard_cuts", "store_guard_cuts")
        for n in names:
            self.assertEqual(full["params"][n], {b: 0 for b in BOUNDS}, n)
        cut = build_facts("zg_fcncode_chain.c", "zg", ["--max-depth", "2", "--guard-depth", "1"], tag="-cut")
        check_facts(cut, "zg")
        rec = [c for c in cut["calls"] if c["callee"] == "CFE_MSG_SetFcnCode"]
        other = [c.get("guards") for c in cut["calls"] if c["callee"] != "CFE_MSG_SetFcnCode"]
        for n, part in zip(names, (rec, other, cut["stores"])):
            for b in BOUNDS:
                self.assertEqual(cut["params"][n][b], json.dumps(part).count(f'"cut": "{b}"'), f"{n} {b}")
            self.assertGreater(sum(cut["params"][n].values()), 0, n)
        # bound_hits is not changed by them: this module makes no API call
        self.assertEqual(cut["params"]["bound_hits"], {b: 0 for b in BOUNDS})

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

    def test_receiver_from_another_module_is_not_bound(self):
        # x_receiver_outside: the dispatcher has external linkage, so its receiver may come from a caller in
        # another module (a table reached through a pointer the module does not see). Under "exact" the call is
        # not resolved; under "module" that alternative is set aside, but the call then passes the table to
        # targets that are not all known, so the handlers' addresses escape: nothing is bound and nothing is
        # pinned under either rule (design.md 3.12).
        for rule, why in (("exact", "callers_in_other_modules"),
                          ("module", "own_argument_written_and_not_every_target_bound")):
            d = build_facts("x_receiver_outside.c", "xout", ["--indirect-target-rule", rule], tag="-" + rule)
            check_facts(d, "xout")
            ic = d["params"]["indirect_calls"]
            self.assertEqual((ic["indirect_sites_bound"], ic["unresolved_by_reason"][why], ic["receiver_selected"],
                              ic["receiver_pinned"], ic["receiver_not_pinned"]), (0, 1, 0, 0, 0), rule)
            call = [c for c in d["calls"] if c["indirect"]][0]
            self.assertNotIn("bound", call)
            keys = {c["caller"]: [a["value"] for a in c["args"] if a["index"] == 1][0] for c in d["api_calls"]}
            self.assertEqual(keys["OutA"]["loc"]["base"], {"k": "param", "func": "OutA", "index": 0}, rule)

    def test_closed_world(self):
        # y_closed_*: the build's own symbol list decides whether an external symbol counts as internal
        # (design.md 3.12). The extraction of module y with and without the list, and with other modules.
        a = ("y_closed_a.c", "y")
        handlers = {"bound": ["HandA", "HandB"],
                    "pinned": [{"fn": "HandA", "arg": 0, "at": [{"k": "addr", "loc": {"base": "@TBL", "path": []}}]},
                               {"fn": "HandB", "arg": 0,
                                "at": [{"k": "addr", "loc": {"base": "@TBL", "path": [{"index": 1}]}}]}]}

        def run(tag, others):
            extra = ["--build-symbols", build_symbols([a] + others, tag)] if others is not None else []
            d = build_facts("y_closed_a.c", "y", extra, tag="-" + tag)
            check_facts(d, "y")
            call = [c for c in d["calls"] if c["indirect"]][0]
            keys = {c["caller"]: [x["value"] for x in c["args"] if x["index"] == 1][0] for c in d["api_calls"]}
            return d["params"], call, keys

        # no list: today's rule; the dispatcher's parameter stands for callers in other modules
        p, call, _ = run("none", None)
        self.assertEqual(p["closed_world"], {"known": False, "why": "no build symbol list given"})
        self.assertEqual(p["indirect_calls"]["unresolved_by_reason"]["callers_in_other_modules"], 1)
        self.assertNotIn("bound", call)
        # a list without module y: the module set of the build is not known, today's rule
        path = build_symbols([("y_closed_other.c", "other")], "without")
        d = build_facts("y_closed_a.c", "y", ["--build-symbols", path], tag="-without")
        self.assertEqual(d["params"]["closed_world"], {"known": False, "why": "module not in the build's symbol list"})
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])
        # no other module references the table or the dispatcher: bound and pinned
        p, call, keys = run("other", [("y_closed_other.c", "other")])
        cw = p["closed_world"]
        self.assertEqual((cw["known"], cw["build_modules"], cw["decided_by_it"]), (True, 2, ["Dispatch", "TBL"]))
        self.assertEqual((cw["external_definitions"], cw["treated_as_internal"]), (3, 3))
        self.assertEqual(p["indirect_calls"]["closed_world_alternatives"], 1)
        self.assertTrue(matches(handlers, call), json.dumps(call))
        self.assertEqual(keys["HandA"]["from"][0]["args"][0]["from"][1]["copy_from"], {"k": "str", "v": "OWNER.A"})
        # another module calls the dispatcher: its parameter stands for callers in other modules
        p, call, _ = run("user", [("y_closed_user.c", "user")])
        self.assertEqual(p["closed_world"]["decided_by_it"], ["TBL"])
        self.assertEqual(p["indirect_calls"]["unresolved_by_reason"]["callers_in_other_modules"], 1)
        self.assertNotIn("bound", call)
        # another module references the table: the copy puts the handlers into memory it sees
        p, call, _ = run("peek", [("y_closed_peek.c", "peek")])
        self.assertEqual(p["closed_world"]["decided_by_it"], ["Dispatch"])
        self.assertEqual(p["indirect_calls"]["address_escapes"], 2)
        self.assertNotIn("bound", call)

    def test_member_extent(self):
        # z_member_*: the member-extent assumption (design.md 5). Module z and the module that defines the
        # functions it calls (z_member_callee.c) form the build; z's variable is referenced by no other module.
        callee = ("z_member_callee.c", "zcallee")

        def run(fixture, tag):
            path = build_symbols([(fixture, "z"), callee], tag)
            d = build_facts(fixture, "z", ["--build-symbols", path], tag="-" + tag)
            check_facts(d, "z")
            return d["params"], [c for c in d["calls"] if c["indirect"]][0], d

        # members only: each call reaches its member; bound and pinned
        p, call, d = run("z_member_a.c", "member")
        me = p["member_extent"]
        self.assertEqual((me["applied"], me["violated"], me["not_applied"]), (3, 0, {}))
        uses = {(c["callee"], c["use"]): c for c in me["calls"]}
        self.assertEqual(sorted(uses), [("MsgInit", "escape"), ("MsgInit", "writes"), ("Touch", "escape")])
        # the header is folded into the variable's address; the callee's parameter type makes it the first member
        self.assertEqual((uses[("MsgInit", "writes")]["member"], uses[("MsgInit", "writes")]["member_bytes"],
                          uses[("MsgInit", "writes")]["callee_in_build"]),
                         ({"k": "addr", "loc": {"base": "@AppData", "path": []}}, 24, True))
        self.assertEqual(uses[("Touch", "escape")]["member"], {"k": "addr", "loc": {"base": "@AppData", "path": [{"field": 1}]}})
        self.assertEqual(call["bound"], ["HandA", "HandB"])
        self.assertEqual([x["fn"] for x in call["pinned"]], ["HandA", "HandB"])
        # the header's writer does not reach the table: it is not a writer of the callee field
        self.assertFalse([s for a in [call["target"]] for s in a.get("from", []) if s.get("passed_to") == "MsgInit"])
        self.assertEqual(p["indirect_calls"]["unresolved_by_reason"]["writers_of_unknown_extent"], 0)
        # the whole variable is passed: not applied; the call's write has an extent that is not known and
        # covers the table, so the call through the table is not resolved
        p, call, _ = run("z_member_whole.c", "whole")
        self.assertEqual(p["member_extent"]["not_applied"], {"the whole variable is passed": 1})
        self.assertNotIn("bound", call)
        self.assertEqual(p["indirect_calls"]["unresolved_by_reason"]["writers_of_unknown_extent"], 1)
        # the callee steps back from the member to the variable: violated, counted, not applied
        p, call, _ = run("z_member_grab.c", "grab")
        me = p["member_extent"]
        self.assertEqual((me["violated"], me["not_applied"]), (1, {"the callee reaches outside the member": 1}))
        self.assertEqual([(c["callee"], c["arg"], c["use"]) for c in me["violations"]], [("Grab", 0, "escape")])
        self.assertNotIn("bound", call)

    def test_closed_world_and_a_taken_address(self):
        # y_closed_taken: the dispatcher's address goes to another module (y_closed_keeper.c), which calls it with
        # a table of its own. No other module names the dispatcher, but its parameter still stands for callers
        # the module does not see: the call through the table is not bound (design.md 3.12).
        for fixture, tag in (("y_closed_taken.c", "taken"), ("y_closed_taken_static.c", "taken-static")):
            path = build_symbols([(fixture, "yt"), ("y_closed_keeper.c", "keeper")], tag)
            d = build_facts(fixture, "yt", ["--build-symbols", path], tag="-" + tag)
            check_facts(d, "yt")
            call = [c for c in d["calls"] if c["indirect"]][0]
            self.assertNotIn("bound", call, tag)
            ic = d["params"]["indirect_calls"]
            self.assertEqual((ic["indirect_sites_bound"], ic["receiver_pinned"]), (0, 0), tag)
            if tag == "taken":
                self.assertEqual(ic["unresolved_by_reason"]["callers_in_other_modules"], 1)
                self.assertEqual(ic["closed_world_alternatives"], 0)

    def test_closed_world_names_in_strings(self):
        # y_closed_named.c names the dispatcher in a string (a table of symbols looked up by name at run time):
        # it is not taken as internal; the call through the table is not bound (design.md 3.12)
        path = build_symbols([("y_closed_a.c", "y"), ("y_closed_named.c", "named")], "named")
        d = build_facts("y_closed_a.c", "y", ["--build-symbols", path], tag="-named")
        check_facts(d, "y")
        cw = d["params"]["closed_world"]
        self.assertEqual((cw["named_by_strings"], cw["decided_by_it"]), (["Dispatch"], ["TBL"]))
        self.assertEqual(d["params"]["indirect_calls"]["unresolved_by_reason"]["callers_in_other_modules"], 1)
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])
        # names outside the bitcode (the start-up script's entry symbols) count the same way
        with open(path) as f:
            syms = json.load(f)
        syms["modules"].pop("named")
        syms["names_outside_bitcode"] = ["Dispatch"]
        path2 = os.path.join(WORK, "build_symbols-outside.json")
        with open(path2, "w") as f:
            json.dump(syms, f)
        d = build_facts("y_closed_a.c", "y", ["--build-symbols", path2], tag="-outside")
        self.assertEqual(d["params"]["closed_world"]["named_by_strings"], ["Dispatch"])
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])

    def test_closed_world_names_in_function_name_strings(self):
        # every string of the build counts as a name, the compiler's own function-name strings (__func__) too
        # (design.md 3.12). y_closed_func.c passes __func__ of its own static Dispatch: the dispatcher of
        # y_closed_a.c is named, not internal, and the call is not bound.
        path = build_symbols([("y_closed_a.c", "y"), ("y_closed_func.c", "fn")], "func")
        d = build_facts("y_closed_a.c", "y", ["--build-symbols", path], tag="-func")
        check_facts(d, "y")
        self.assertEqual(d["params"]["closed_world"]["named_by_strings"], ["Dispatch"])
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])

    def test_closed_world_names_of_any_length(self):
        # a name written as a string counts whatever its length (C sets no maximum length of an identifier;
        # design.md 3.12): y_closed_long.c defines a function with a name of 300 characters and names it
        path = build_symbols([("y_closed_long.c", "ylong")], "long")
        d = build_facts("y_closed_long.c", "ylong", ["--build-symbols", path], tag="-long")
        check_facts(d, "ylong")
        cw = d["params"]["closed_world"]
        self.assertEqual([len(n) for n in cw["named_by_strings"]], [300])
        self.assertEqual((cw["external_definitions"], cw["treated_as_internal"]), (2, 1))  # (LongNames is internal)

    def test_closed_world_string_scan_cut(self):
        # y_closed_cut.c has an initializer of more constants than the string scan visits (its limit): the scan is
        # cut and counted, its strings may name any definition, so every definition of the build is named and none
        # is internal: the call of y_closed_a.c is not bound (design.md 3.12, 8)
        path = build_symbols([("y_closed_a.c", "y"), ("y_closed_cut.c", "cut")], "cut")
        with open(path) as f:
            lim = json.load(f)["modules"]["cut"]["limits"]
        self.assertEqual(lim["values"]["string_constants_per_initializer"], 65536)
        self.assertEqual(lim["hits"]["string_constants_per_initializer"], 1)
        d = build_facts("y_closed_a.c", "y", ["--build-symbols", path], tag="-cut")
        check_facts(d, "y")
        cw = d["params"]["closed_world"]
        self.assertEqual((cw["strings_cut_in"], cw["named_by_strings"], cw["treated_as_internal"]),
                         (["cut"], ["Dispatch", "Setup", "TBL"], 0))
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])

    def test_receiver_computed_apart(self):
        # v_receiver_same_row: T[i].Fn(&T[i]) computes the argument apart from the callee's address; it is the
        # receiver and each handler is pinned to its row (design.md 3.12)
        d = build_facts("v_receiver_same_row.c", "vs")
        check_facts(d, "vs")
        call = [c for c in d["calls"] if c["indirect"]][0]
        self.assertEqual(call["bound"], ["HandA", "HandB"])
        self.assertEqual([(x["fn"], x["at"]) for x in call["pinned"]],
                         [("HandA", [{"k": "addr", "loc": {"base": "@TBL", "path": []}}]),
                          ("HandB", [{"k": "addr", "loc": {"base": "@TBL", "path": [{"index": 1}]}}])])
        self.assertEqual(d["params"]["indirect_calls"]["receiver_pinned"], 2)
        # w_receiver_unshown: another row of the same table is passed: bound, not pinned, counted
        d = build_facts("w_receiver_unshown.c", "wu")
        check_facts(d, "wu")
        call = [c for c in d["calls"] if c["indirect"]][0]
        ic = d["params"]["indirect_calls"]
        self.assertEqual(call["bound"], ["HandA", "HandB"])
        self.assertNotIn("pinned", call)
        why = "argument in the callee's object not shown to be the receiver"
        self.assertEqual([x["why"] for x in call["not_pinned"]], [why, why])
        self.assertEqual((ic["receiver_selected"], ic["receiver_not_pinned_by_reason"]), (1, {why: 2}))

    def test_member_extent_callee_not_summarised(self):
        # z_reach_v1..v10: each callee can step back from the counter to the table of handlers in a way that the
        # summary of constant distances does not place (kept, as an integer, a distance given at run time,
        # through a function pointer, a byte loop, a third module, an index past the member, the pointer a C
        # library call returns, a distance from another pointer (v12: from a select that may be the parameter
        # or another pointer), a function with no code in the build). The
        # assumption is not applied (or violated, when the access is seen) and the call through the table is
        # not bound; under the rule "applied" only the seen accesses stop it (design.md 5). v11 is the control.
        mods = [("z_reach_callee.c", "zrcallee"), ("z_reach_third.c", "zrthird")]
        expect = {1: ("the callee hands the address on", "Keep: stored as a value"),
                  2: ("the callee's code is not summarised completely", "ViaInt: converted to an integer"),
                  3: ("the callee's code is not summarised completely", "VarOff: moved by a distance not known"),
                  4: ("the callee hands the address on", "ViaFnPtr: passed to a call through a pointer"),
                  5: ("the callee's code is not summarised completely", "Fill: moved by a distance not known"),
                  6: ("the callee reaches outside the member", None),
                  7: ("the callee's code is not summarised completely", "Loop: moved by a distance not known"),
                  8: ("the callee reaches outside the member", None),
                  9: ("the callee's code is not summarised completely",
                      "Rebase: its distance from another pointer is taken"),
                  10: ("the callee's code is not summarised completely", "ExtFill: no code in the build"),
                  12: ("the callee's code is not summarised completely",
                       "Mixed: its distance from another pointer is taken")}
        for v, (why, detail) in expect.items():
            fixture = f"z_reach_v{v}.c"
            path = build_symbols([(fixture, "zr")] + mods, f"reach{v}")
            d = build_facts(fixture, "zr", ["--build-symbols", path], tag=f"-reach{v}")
            check_facts(d, "zr")
            me = d["params"]["member_extent"]
            self.assertEqual((me["unsummarised_rule"], me["applied"]), ("not_applied", 0), v)
            self.assertEqual(me["not_applied"].get(why), 1, (v, me["not_applied"]))
            if detail:
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [detail], v)
            else:
                self.assertEqual(me["violated"], 1, v)
            self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0], v)
            d = build_facts(fixture, "zr", ["--build-symbols", path, "--member-extent-unsummarised", "applied"],
                            tag=f"-reach{v}-applied")
            me = d["params"]["member_extent"]
            bound = "bound" in [c for c in d["calls"] if c["indirect"]][0]
            self.assertEqual(bound, v not in (6, 8), v)
            # (variant 5 passes the start of the variable: the writes and the escape use both apply)
            self.assertEqual(me["applied_over_unsummarised"], {5: 2, 6: 0, 8: 0}.get(v, 1), v)
        # the control: a distance between two pointers from the parameter, written into the counter
        path = build_symbols([("z_reach_v11.c", "zr")] + mods, "reach11")
        d = build_facts("z_reach_v11.c", "zr", ["--build-symbols", path], tag="-reach11")
        check_facts(d, "zr")
        me = d["params"]["member_extent"]
        self.assertEqual((me["applied"], me["applied_callee_in_build"], me["violated"], me["not_applied"]),
                         (1, 1, 0, {}))
        self.assertEqual([c for c in d["calls"] if c["indirect"]][0].get("bound"), ["HandA", "HandB"])

    def test_member_extent_pointers_read_from_the_member(self):
        # z_load_v1..v35: member Self holds the address of member Count. The assumption covers what the callee
        # does through the address it receives, not through what it reads from the member (design.md 5): a
        # callee that follows a pointer read (1, 2, 11 reads through it, 12 makes an integer read a pointer
        # again, 13 passes it to a function of its module that writes, 15 returns it, 19 and 20 read it as an
        # element of a vector or a structure, 21 keeps the structure value whole), a callee with no code in the build given a member that may hold
        # pointers (4: a pointer type, 17: a structure with a pointer, 18: bytes the module put a pointer
        # into), a callee that copies the member's bytes out (6: memcpy, 16: strncpy) or keeps a value read
        # from them that is not a pointer (8: Self's value as an integer as wide as a pointer, which makes the
        # summary incomplete; 10: the bytes of the pointer in
        # Bytes; 22, 23: Bytes got the address by a copy out of a constant pointer or a constant table's row;
        # 24: the same from a row not known, to a callee with no code in the build; 28, 29, 31: Bytes got the
        # bytes of a local, a constant pointer or a static object's pointer member by a byte-wise copy): not
        # applied, counted, the call through the table is not bound. A byte of the local that keeps the address
        # given by the module to another module lets the address out (32: not bound), and so does a handler that
        # prints a byte read 8 bytes before its row, in Self (34: its parameter is placed by the calls through the
        # table); so does a byte-wise copy of that local into memory the other module sees (35). Controls: the
        # handler prints a byte of its own row (33); the row copied
        # holds no pointer (25); the bytes copied are another member of the static object (30); the pointer is only
        # compared (3), only printed as an integer (7), passed to a function of the callee's module that only
        # prints it (14: the printed conversion is recorded); a callee with no code in the build gets Count,
        # which holds no pointer (5); the callee keeps Count's value (9); the callee reads Self's bytes as an
        # integer and only prints it (26: recorded as a printed conversion the call relies on, since Self may
        # hold a pointer) or reads Count's value and only prints it (27: nothing recorded for the call):
        # applied, bound and pinned.
        # The handler's own address read as bytes, an integer or a floating value carries it as well as a pointer
        # read (design.md 3.12): copied into Bytes, which the callee keeps (36 byte by byte, 37 one integer, 38 out
        # of the constant table, 39 by memcpy into an integer local, 43 as a double; the assumption is applied but
        # the member may hold the address), its low half put into Count (40: converted), its bytes put into a
        # local buffer given to another module (41), the integer stored into the other module's Stash (42), its low
        # half copied byte by byte into Count at an index the analysis does not place (46: AppData may then hold
        # the address anywhere): not bound. Controls: the name pointer's bytes (44) or a counter (45) copied into
        # Bytes: applied, bound.
        mods = [("z_load_callee.c", "zlcallee"), ("z_load_ir.ll", "zlir")]
        why_ns = "the callee's code is not summarised completely"
        why_ptr = "the member may hold pointers and the callee's code is not in the build"
        kept = "a pointer into the object is kept in the member"
        hold = "the member's type may hold a pointer"
        followed = ": a pointer read from what it received is followed"
        handed = ": a pointer read from what it received is handed on"
        carried = ": hands on a value read from what it received, and "
        expect = {1: (why_ns, "Peek" + followed),
                  2: (why_ns, "Peek" + followed),
                  4: (why_ptr, hold),
                  6: (why_ns, "CopyOut: copies the bytes it received, and " + hold),
                  8: (why_ns, "StashInt: an integer as wide as a pointer read from what it received is handed on"),
                  10: (why_ns, "StashBytes" + carried + kept),
                  11: (why_ns, "ReadThrough" + followed),
                  12: (why_ns, "IntToPtrHere" + followed),
                  13: (why_ns, "ToHelper" + handed),
                  15: (why_ns, "GiveBack" + handed),
                  16: (why_ns, "LibCopy: copies the bytes it received, and " + hold),
                  17: (why_ptr, hold),
                  18: (why_ptr, kept),
                  19: (why_ns, "VecPeek" + followed),
                  20: (why_ns, "AggPeek" + followed),
                  21: (why_ns, "AggKeep" + handed),
                  22: (why_ns, "StashBytes" + carried + kept),
                  23: (why_ns, "StashBytes" + carried + kept),
                  24: (why_ptr, kept),
                  28: (why_ns, "StashBytes" + carried + kept),
                  29: (why_ns, "StashBytes" + carried + kept),
                  31: (why_ns, "StashBytes" + carried + kept)}
        # (the rows are copied at a variable row, so a read of row 0's handler may read either handler)
        both = lambda why: {f: why for f in ("HandA", "HandB")}
        member_holds = both("the member passed to another module may hold the address")
        fn_escapes = {36: (1, member_holds), 37: (1, member_holds), 38: (1, member_holds), 39: (1, member_holds),
                      40: (0, both("the address is returned, converted or used otherwise")),
                      41: (0, both("a pointer into a holding object is passed to another module without the member "
                                   "extent")),
                      42: (0, both("a pointer into a holding object may point into memory other modules see")),
                      43: (1, member_holds),
                      # (46: the byte store at an index not placed is a write the analysis does not place into
                      # AppData, so the call reading its target from AppData is not resolved first: G4, design.md 3.12)
                      46: (0, both("a pointer into a holding object is passed to a call through a pointer whose "
                                   "targets are not resolved"))}
        for v in range(1, 47):
            fixture = f"z_load_v{v}.c"
            path = build_symbols([(fixture, "zl")] + mods, f"load{v}")
            d = build_facts(fixture, "zl", ["--build-symbols", path], tag=f"-load{v}")
            check_facts(d, "zl")
            me = d["params"]["member_extent"]
            call = [c for c in d["calls"] if c["indirect"]][0]
            if v in fn_escapes:
                applied, esc = fn_escapes[v]
                self.assertEqual(me["applied"], applied, v)
                self.assertNotIn("bound", call, v)
                self.assertEqual(d["params"]["indirect_calls"]["functions_whose_address_escapes"], esc, v)
                self.assertEqual(d["params"]["indirect_calls"]["unresolved_by_reason"]["writes_not_placed"],
                                 int(v == 46), v)
                continue
            if v in (32, 34, 35):
                self.assertNotIn("bound", call, v)
                how = "stored into memory other modules see" if v == 35 else "used otherwise"
                self.assertEqual(d["params"]["indirect_calls"]["functions_whose_address_escapes"],
                                 {f: "the bytes of a pointer into a holding object may be read as an integer and " + how
                                  for f in ("HandA", "HandB")}, v)
                continue
            if v in expect:
                why, detail = expect[v]
                self.assertEqual((me["applied"], me["not_applied"]), (0, {why: 1}), v)
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [detail], v)
                self.assertNotIn("bound", call, v)
                self.assertEqual(d["params"]["indirect_calls"]["address_escapes"], 2, v)
            else:
                self.assertEqual((me["applied"], me["not_applied"]), (1, {}), v)
                self.assertEqual([x["fn"] for x in call.get("pinned", [])], ["HandA", "HandB"], v)
                # only the calls that rely on a printed conversion are counted as such
                self.assertEqual(me["applied_with_print_only_conversions"], int(v in (7, 14, 26)), v)
                if v in (14, 26):
                    self.assertEqual(me["calls"][0]["print_only"],
                                     [f"fixtures/z_load_callee.c:{ {14: 78, 26: 96}[v]} CFE_EVS_SendEvent"])
        # the summary records the pointer read and followed (it is not a hand-off), the bytes copied out and
        # the values read that are handed on
        with open(path) as f:
            reach = json.load(f)["modules"]["zlcallee"]["reach"]
        self.assertEqual((reach["Peek"]["0"]["complete"], reach["Peek"]["0"]["why"]),
                         (False, "a pointer read from what it received is followed"))
        self.assertEqual((reach["Look"]["0"]["complete"], reach["CopyOut"]["0"]["copies"]),
                         (True, "copies the bytes it received"))
        # (a byte read is a pointer's byte by C's type rule; a narrower integer is not, except through a union;
        # an integer as wide as a pointer read and kept makes the summary incomplete: G4, design.md 5)
        self.assertEqual((reach["StashBytes"]["0"]["complete"], reach["StashBytes"]["0"]["copies"]),
                         (True, "hands on a value read from what it received"))
        self.assertEqual((reach["StashCount"]["0"]["complete"], reach["StashCount"]["0"].get("copies"),
                          reach["StashCount"]["0"]["narrow"]),
                         (True, None, "hands on a value narrower than a pointer read from what it received"))
        self.assertEqual((reach["StashInt"]["0"]["complete"], reach["StashInt"]["0"]["why"]),
                         (False, "an integer as wide as a pointer read from what it received is handed on"))
        self.assertEqual(reach["ToPrinter"]["0"]["printed"], ["fixtures/z_load_callee.c:78 CFE_EVS_SendEvent"])
        # values read as integers and only printed are recorded apart (they are addresses only if the bytes hold
        # one; the call decides)
        for fn, line in (("ShowInt", 96), ("ShowCount", 100)):
            self.assertEqual((reach[fn]["0"]["complete"], reach[fn]["0"].get("printed"), reach[fn]["0"].get("copies")),
                             (True, None, None), fn)
            self.assertEqual(reach[fn]["0"]["printed_reads"], [f"fixtures/z_load_callee.c:{line} CFE_EVS_SendEvent"])

    def test_member_extent_type_depth(self):
        # z_member_deep: the member's type is nested deeper than the type depth (design.md 8): taken as holding
        # a pointer, counted in params.limits; a callee with no code in the build gets it: not applied, not bound
        path = build_symbols([("z_member_deep.c", "zd")], "deep")
        d = build_facts("z_member_deep.c", "zd", ["--build-symbols", path], tag="-deep")
        check_facts(d, "zd")
        me, lim = d["params"]["member_extent"], d["params"]["limits"]
        self.assertEqual(me["not_applied"], {"the member may hold pointers and the callee's code is not in the build": 1})
        self.assertEqual([c["detail"] for c in me["not_summarised"]], ["the member's type may hold a pointer"])
        self.assertEqual(lim["values"]["pointer_type_depth"], 32)
        self.assertGreater(lim["hits"]["pointer_type_depth"], 0)
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])

    def test_limits_are_recorded_with_hits(self):
        # every limit of the extractor is recorded with its value and how often it cut (design.md 8). The symbol
        # list: z_limits.c's Walk moves the pointer it receives by a distance that grows in a loop; its summary is
        # cut by reach_widen, marked so (its lo and hi depend on the limit) and counted; WalkFrom passes the
        # pointer to Walk: its summary takes in Walk's cut range and is marked too (not a cut of its own); Deep's
        # parameter type is below a chain of 35 typedefs, cut at the typedef depth.
        path = build_symbols([("z_limits.c", "zlim")], "limits")
        with open(path) as f:
            mod = json.load(f)["modules"]["zlim"]
        walk = mod["reach"]["Walk"]["0"]
        self.assertEqual((walk["complete"], walk["limit"], walk["lo_hi_partial"]), (False, "reach_widen", True))
        walk_from = mod["reach"]["WalkFrom"]["0"]
        self.assertEqual((walk_from["complete"], walk_from["limit"], walk_from.get("lo_hi_partial")),
                         (False, "reach_widen", True))
        self.assertNotIn("limit", mod["reach"]["Deep"]["0"])
        self.assertNotIn("lo_hi_partial", mod["reach"]["Deep"]["0"])
        hits = mod["limits"]["hits"]
        self.assertEqual((hits["reach_widen"], hits["reach_values"], hits["reach_calls"]), (1, 0, 0))
        self.assertGreater(hits["typedef_depth"], 0)
        self.assertEqual(set(hits), set(mod["limits"]["values"]))
        self.assertEqual(RunTargetTests.load().reach_limits({"zlim": mod})["summaries_at_a_limit"], 2)
        # the facts: every limit has a value and a hit count, distance_side_values its own value
        d = build_facts("z_limits.c", "zlim", ["--build-symbols", path], tag="-limits")
        lim = d["params"]["limits"]
        self.assertEqual(set(lim["values"]), {
            "callee_value_depth", "constant_depth_for_function_address", "function_address_places_per_constant",
            "escape_pointer_values", "receiver_rows", "row_copy_depth", "member_call_depth", "kept_address_values",
            "distance_side_values", "pointer_type_depth", "index_passes", "function_mention_depth",
            "holder_mention_depth", "same_address_depth", "offset_zero_depth", "member_path_rounds", "typedef_depth",
            # type and value walks that were numbers in the code (verification of the H7 answer)
            "first_member_view_depth", "byte_array_search_depth", "first_member_chars_depth", "string_type_depth",
            "initializer_pointer_depth", "plain_base_reads", "store_gap_blocks"})
        self.assertEqual(set(lim["hits"]), set(lim["values"]))
        self.assertEqual((lim["values"]["distance_side_values"], lim["values"]["index_passes"]), (4096, 4))
        self.assertEqual([lim["values"][k] for k in ("first_member_view_depth", "byte_array_search_depth",
                                                    "first_member_chars_depth", "string_type_depth",
                                                    "initializer_pointer_depth", "plain_base_reads",
                                                    "store_gap_blocks")], [32, 32, 32, 64, 16, 8, 16])

    def test_member_extent_print_only_conversion(self):
        # z_print_v1..v17: the callee converts the address it receives to an integer (design.md 5). An integer
        # used only as a formatted argument of a printing function of the model (apis_fixture.json
        # print_functions), formatted by an integer conversion, touches no memory: the summary stays complete,
        # the conversion's site is recorded, the assumption is applied and the call through the table is bound
        # (1, 2: after a cast, 10: after a width argument, 12: in a function of the callee's module). Any other use keeps "converted to an integer": also
        # compared (3), passed before the format (4), formatted into a buffer by a function that is not a
        # printing function (5), moved by arithmetic (6), given to a function of the callee's module that has
        # the printing function's name (11). A conversion that reads or writes through the value (%s, %n) or a
        # format that is not read (not a constant, a positional argument, no conversion for the value) is not
        # taken either, and the refusal is recorded (7, 8, 9, 13, 14). The format's arguments must each be of the
        # kind their conversion takes, and every conversion must be one of C, so that the value is formatted by
        # its own conversion: %m before it (15) and a double for %n before it (16) are refused, a double for %f
        # before it (17) is accepted. A long double conversion takes only the target's long double: a __float128
        # for %Lf before the value is refused (18), a long double is accepted (19).
        mods = {v: [("z_print_callee.c", "zpcallee")] for v in range(1, 20)}
        mods[11] = [("z_print_shadow.c", "zpshadow")]
        lines = {1: 10, 2: 14, 10: 56, 12: 60, 17: 84, 19: 94}
        not_read = "a format that is not read"
        refused = {7: ("PrintPercN", 43, "%n"), 8: ("PrintPercS", 47, "%s"), 9: ("PrintFmtVar", 52, not_read),
                   13: ("PrintPositional", 68, not_read), 14: ("PrintUnformatted", 72, not_read),
                   15: ("PrintAfterM", 76, not_read),
                   16: ("PrintAfterDouble", 80, "a format that does not match its arguments"),
                   18: ("PrintAfterQuad", 90, "a format that does not match its arguments")}
        for v in range(1, 20):
            fixture = f"z_print_v{v}.c"
            path = build_symbols([(fixture, "zp")] + mods[v], f"print{v}")
            d = build_facts(fixture, "zp", ["--build-symbols", path], tag=f"-print{v}")
            check_facts(d, "zp")
            me = d["params"]["member_extent"]
            call = [c for c in d["calls"] if c["indirect"]][0]
            if v in lines:
                self.assertEqual((me["applied"], me["applied_with_print_only_conversions"], me["not_applied"]),
                                 (1, 1, {}), v)
                self.assertEqual(me["calls"][0]["print_only"],
                                 [f"fixtures/z_print_callee.c:{lines[v]} CFE_EVS_SendEvent"], v)
                self.assertEqual([x["fn"] for x in call.get("pinned", [])], ["HandA", "HandB"], v)
                continue
            self.assertEqual(me["not_applied"], {"the callee's code is not summarised completely": 1}, v)
            self.assertNotIn("bound", call, v)
            if v in refused:
                fn, line, why = refused[v]
                self.assertEqual([c["detail"] for c in me["not_summarised"]],
                                 [f"{fn}: converted to an integer printed with {why}"], v)
                with open(path) as f:
                    r = json.load(f)["modules"]["zpcallee"]["reach"][fn]["0"]
                self.assertEqual(r["print_refused"], [f"fixtures/z_print_callee.c:{line} CFE_EVS_SendEvent: {why}"])
                self.assertNotIn("printed", r)
            elif v == 5:
                # snprintf into a global buffer: not a stack object of the function that formats (G3)
                self.assertEqual([c["detail"] for c in me["not_summarised"]],
                                 ["FormatIt: converted to an integer formatted into a buffer that is not a stack "
                                  "object of the function"], v)
            else:
                self.assertEqual([c["detail"] for c in me["not_summarised"]],
                                 [{3: "PrintCompared", 4: "PrintAsId", 6: "PrintMoved",
                                   11: "PrintShadow"}[v] + ": converted to an integer"], v)
        # without the model's printing functions the conversion is not accepted
        path = build_symbols([("z_print_v1.c", "zp")] + mods[1], "print1")
        with open(path) as f:
            syms = json.load(f)
        self.assertEqual(syms["modules"]["zpcallee"]["reach"]["PrintIt"]["0"]["printed"],
                         ["fixtures/z_print_callee.c:10 CFE_EVS_SendEvent"])
        # the summaries' limits are recorded with the list (design.md 8)
        self.assertEqual(syms["modules"]["zpcallee"]["limits"],
                         {"values": {"reach_values": 4096, "reach_widen": 2, "reach_calls": 128,
                                     "pointer_type_depth": 32, "string_constants_per_initializer": 65536,
                                     "typedef_depth": 32},
                          "hits": {"pointer_type_depth": 0, "reach_values": 0, "reach_widen": 0, "reach_calls": 0,
                                   "string_constants_per_initializer": 0, "typedef_depth": 0}})
        bc = os.path.join(WORK, "zpcallee.bc")
        out = os.path.join(WORK, "zpcallee.noprint.json")
        subprocess.run([EXTRACT, "--list-symbols", "--module", "zpcallee", "--in", bc, "--out", out], check=True)
        with open(out) as f:
            r = json.load(f)["reach"]["PrintIt"]["0"]
        self.assertEqual((r["complete"], r["why"], "printed" in r), (False, "converted to an integer", False))

    def test_member_extent_kept_addresses(self):
        # z_member_kept: the call that receives the message header is narrowed to the message, but the member
        # whose address is kept in a local array keeps it as a writer of unknown extent; each of the call's two
        # addresses is recorded (design.md 5)
        path = build_symbols([("z_member_kept.c", "zk"), ("z_member_callee.c", "zcallee")], "kept")
        d = build_facts("z_member_kept.c", "zk", ["--build-symbols", path], tag="-kept")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        writes = [c for c in me["calls"] if c["callee"] == "MsgInit"]
        self.assertEqual([(c["address"]["loc"]["base"], c["member_fields"], c["member_offset"], c["member_bytes"])
                          for c in writes], [("@AppData", [0], 0, 24), ("@Second", [0], 0, 24)])
        # the address of Handle (member 2) is also one past the end of Count (member 1), which ends where Handle
        # starts: both are kept (design.md 3.12)
        self.assertEqual([c.get("kept_members") for c in writes], [[1, 2], None])

        def writers(caller_api, var, field):
            for c in d["api_calls"]:
                if c["api"] != "CFE_TBL_GetAddress":
                    continue
                v = [a["value"] for a in c["args"] if a["index"] == 1][0]
                if v["loc"]["base"] == var and v["loc"]["path"] == [{"field": field}]:
                    return sorted(s.get("passed_to", "api_out" if "api_out" in s else "other") for s in v.get("from", []))
            raise AssertionError((var, field))

        self.assertIn("MsgInit", writers("Use", "@AppData", 2))
        self.assertNotIn("MsgInit", writers("Use", "@AppData", 3))
        self.assertNotIn("MsgInit", writers("Use", "@Second", 2))
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 0)
        self.assertEqual(me.get("applied_kept_rest_moved_by_bytes", 0), 0)
        # z_member_kept_moved: a pointer read back from memory moved by a byte distance is written through
        # (container_of): it may be anywhere in AppData, whose addresses are kept, so the narrowed call stays a
        # writer of unknown extent on all of AppData past the message, Other too (verification of the H1 answer);
        # Second, whose addresses are not kept, is narrowed as before
        path = build_symbols([("z_member_kept_moved.c", "zk"), ("z_member_callee.c", "zcallee")], "kept-moved")
        d = build_facts("z_member_kept_moved.c", "zk", ["--build-symbols", path], tag="-kept-moved")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        self.assertIn("MsgInit", writers("Use", "@AppData", 2))
        self.assertIn("MsgInit", writers("Use", "@AppData", 3))
        self.assertNotIn("MsgInit", writers("Use", "@Second", 2))
        writes = [c for c in me["calls"] if c["callee"] == "MsgInit"]
        self.assertEqual([(c["address"]["loc"]["base"], c.get("kept_members"), c.get("kept_rest_moved_by_bytes"))
                          for c in writes], [("@AppData", [1, 2], True), ("@Second", None, None)])
        self.assertEqual(me["applied_kept_rest_moved_by_bytes"], 1)
        # the module has no call through a pointer: its writes not placed are counted all the same
        uw = d["params"]["indirect_calls"]["unplaced_writes"]
        self.assertEqual((uw["moved_by_bytes"], uw["moved_write_sites"]), (1, ["fixtures/z_member_kept.c:102"]))
        # z_member_kept_distance: Second's distance from another global is kept; Second's address can be
        # rebuilt from it, so the call is not narrowed for Second (counted)
        path = build_symbols([("z_member_kept_distance.c", "zk"), ("z_member_callee.c", "zcallee")], "kept-distance")
        d = build_facts("z_member_kept_distance.c", "zk", ["--build-symbols", path], tag="-kept-distance")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 1)
        self.assertEqual(me["not_applied"], {"addresses into the variable are kept in memory": 1})
        self.assertIn("MsgInit", writers("Use", "@Second", 2))
        self.assertIn("MsgInit", writers("Use", "@AppData", 2))
        self.assertNotIn("MsgInit", writers("Use", "@AppData", 3))
        # z_member_kept_mixed: the other side of the distance is a select of a member of Second and another
        # global; it may be the global, so the same holds
        path = build_symbols([("z_member_kept_mixed.c", "zk"), ("z_member_callee.c", "zcallee")], "kept-mixed")
        d = build_facts("z_member_kept_mixed.c", "zk", ["--build-symbols", path], tag="-kept-mixed")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 1)
        self.assertEqual(me["not_applied"], {"addresses into the variable are kept in memory": 1})
        self.assertIn("MsgInit", writers("Use", "@Second", 2))
        # z_member_kept_param: the distance is taken in a function whose second parameter receives a member of
        # Second at one call and another global at another; the parameter may be that global: the same
        path = build_symbols([("z_member_kept_param.c", "zk"), ("z_member_callee.c", "zcallee")], "kept-param")
        d = build_facts("z_member_kept_param.c", "zk", ["--build-symbols", path], tag="-kept-param")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 1)
        self.assertIn("MsgInit", writers("Use", "@Second", 2))
        # z_member_kept_handler: the other side is the parameter of a function whose address leaves the module;
        # it is not bound, so the index is built again without taking the parameter as a pointer into Second
        path = build_symbols([("z_member_kept_handler.c", "zk"), ("z_member_callee.c", "zcallee")], "kept-handler")
        d = build_facts("z_member_kept_handler.c", "zk", ["--build-symbols", path], tag="-kept-handler")
        check_facts(d, "zk")
        me = d["params"]["member_extent"]
        self.assertEqual(me["kept_unplaced_by_pointer_distance"], 1)
        self.assertEqual(d["params"]["indirect_calls"]["pointer_distance_decided_again"], 1)
        self.assertIn("MsgInit", writers("Use", "@Second", 2))

    def test_escape_through_kept_and_returned_pointers(self):
        # z_member_refine1..5: pointers into the holding object kept in memory, returned, or subtracted from
        # another pointer (design.md 3.12)
        def run(case, others):
            fixture = f"z_member_refine{case}.c"
            path = build_symbols([(fixture, "zf"), ("z_member_callee.c", "zcallee")] + others, f"refine{case}")
            d = build_facts(fixture, "zf", ["--build-symbols", path], tag=f"-refine{case}")
            check_facts(d, "zf")
            return [c for c in d["calls"] if c["indirect"]][0], d["params"]["indirect_calls"]

        call, ic = run(1, [])
        self.assertEqual(call.get("bound"), ["HandA", "HandB"])
        # z_member_refine2: the table's address kept in a static is read back and given to another module's
        # function, which may write through it: a write through a pointer read from memory, which may hit the
        # table (design.md 3.12; the call is not resolved, so its targets' escapes are not counted)
        call, ic = run(2, [])
        self.assertNotIn("bound", call)
        self.assertEqual((ic["address_escapes"], ic["unresolved_by_reason"]["writes_not_placed"]), (0, 1))
        self.assertEqual((ic["unplaced_writes"]["by_calls"], ic["unplaced_writes"]["through_loaded_pointers"]), (1, 1))
        call, ic = run(3, [("z_member_caller.c", "zcaller")])
        self.assertNotIn("bound", call)
        self.assertEqual(ic["address_escapes"], 2)
        # z_member_refine4: the table's distance from a global another module sees goes to that module, which
        # can rebuild the table's address from it: an escape, counted
        call, ic = run(4, [("z_member_rebuild.c", "zrebuild")])
        self.assertNotIn("bound", call)
        self.assertEqual((ic["address_escapes"], ic["escapes_by_pointer_distance"]), (2, 2))
        # z_member_refine5: the distance of a row from the start of the table carries no address
        call, ic = run(5, [("z_member_rebuild.c", "zrebuild")])
        self.assertEqual(call.get("bound"), ["HandA", "HandB"])
        self.assertEqual((ic["address_escapes"], ic["escapes_by_pointer_distance"]), (0, 0))
        # z_member_refine6, 7, 8: the other side is a select (6), a static cell holding one (7), or a parameter
        # whose arguments are the table and that global (8): it may be that global: an escape, counted
        for case in (6, 7, 8):
            call, ic = run(case, [("z_member_rebuild.c", "zrebuild")])
            self.assertNotIn("bound", call, case)
            self.assertEqual((ic["address_escapes"], ic["escapes_by_pointer_distance"]), (2, 2), case)
        # z_member_refine9: each handler gives that module its row's distance from the start of the table; the
        # row is the handler's parameter, followed through the call that binds it (the control)
        call, ic = run(9, [("z_member_rebuild.c", "zrebuild")])
        self.assertEqual([x["fn"] for x in call.get("pinned", [])], ["HandA", "HandB"])
        self.assertEqual((ic["escapes_by_pointer_distance"], ic["pointer_distance_decided_again"]), (0, 0))
        # z_member_refine10: one handler's address also leaves the module: not bound, and the bindings are
        # decided again without taking the handlers' parameters as rows
        call, ic = run(10, [("z_member_rebuild.c", "zrebuild")])
        self.assertNotIn("bound", call)
        self.assertEqual((ic["escapes_by_pointer_distance"], ic["pointer_distance_decided_again"]), (1, 1))
        self.assertEqual(ic["functions_whose_address_escapes"],
                         {"HandA": "the address is passed as an argument",
                          "HandB": "a distance from a pointer outside the holding objects is taken"})
        # z_member_refine11: as 9, and the counter goes to a callee whose code is not summarised completely. On
        # the index that takes the handlers' parameters as rows the handlers escape through that call; that
        # index is set aside, and on the one that is used they escape through the distance first, so the
        # refusal is seen only in member_extent.discarded_pass (design.md 3.12)
        path = build_symbols([("z_member_refine11.c", "zf"), ("z_member_callee.c", "zcallee"),
                              ("z_member_rebuild.c", "zrebuild")], "refine11")
        d = build_facts("z_member_refine11.c", "zf", ["--build-symbols", path], tag="-refine11")
        check_facts(d, "zf")
        ic, me = d["params"]["indirect_calls"], d["params"]["member_extent"]
        self.assertNotIn("bound", [c for c in d["calls"] if c["indirect"]][0])
        dist = "a distance from a pointer outside the holding objects is taken"
        no_extent = "a pointer into a holding object is passed to another module without the member extent"
        self.assertEqual((ic["pointer_distance_decided_again"], ic["functions_whose_address_escapes"]),
                         (1, {"HandA": dist, "HandB": dist}))
        self.assertEqual((me["not_applied"], me["not_summarised"]), ({}, []))
        dp = me["discarded_pass"]
        self.assertEqual((dp["address_escapes"], dp["not_applied"]),
                         ({"HandA": no_extent, "HandB": no_extent},
                          {"the callee's code is not summarised completely": 1}))
        self.assertEqual([(c["callee"], c["use"], c["detail"]) for c in dp["not_summarised"]],
                         [("TouchSome", "escape", "TouchSome: a copy or fill of a length not known")])

    # ---- zc_*.c: the rules of the CS follow-up (design.md 3.12 and 5); module zcb with zc_callee.c (zcc) and
    # zc_strong.c (zcs)
    ZC_MODULES = [("zc_callee.c", "zcc"), ("zc_strong.c", "zcs"), ("zc_sb.c", "zcsb")]

    def zc_facts(self, v, extra=None, modules=None):
        fixture = f"zc_v{v}.c"
        path = build_symbols([(fixture, "zcb")] + (self.ZC_MODULES if modules is None else modules), f"zc{v}")
        d = build_facts(fixture, "zcb", ["--build-symbols", path] + (extra or []), tag=f"-zc{v}")
        check_facts(d, "zcb")
        call = [c for c in d["calls"] if c["indirect"]][0]
        return d, call, path

    @staticmethod
    def fixture_line(fixture, text, nth=0):
        """The line number of the nth line of a fixture that contains text."""
        with open(os.path.join(HERE, "fixtures", fixture)) as f:
            return [i + 1 for i, line in enumerate(f) if text in line][nth]

    def assert_zc_bound(self, call, v):
        self.assertEqual(call.get("bound"), ["HandA", "HandB"], v)
        self.assertEqual([(x["fn"], len(x["at"])) for x in call.get("pinned", [])], [("HandA", 1), ("HandB", 1)], v)

    def test_nested_callee_replaceable(self):
        # zc_v1..v4: the callee hands what it got to a helper of its module. A helper whose definition the
        # linker may replace (weak: 1 the pointer read from Self, 2 the address received) or that another module
        # of the build also defines (3) is not the code shown to run: the summary is not complete, the
        # assumption is not applied and the call through the table is not bound. Control: a static helper that
        # does nothing (4).
        details = {1: "PeekW: UseW: a definition that can be replaced at link time",
                   2: "TouchW: UseC: a definition that can be replaced at link time",
                   3: "UseS: defined by more than one module"}
        for v in (1, 2, 3, 4):
            d, call, path = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v in details:
                self.assertEqual(me["not_applied"], {"the callee's code is not summarised completely": 1}, v)
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)
                self.assertNotIn("bound", call, v)
            else:
                self.assertEqual((me["applied"], me["not_applied"]), (1, {}), v)
                self.assert_zc_bound(call, v)
        # the summary lists the external functions of its module whose code it used
        with open(path) as f:
            reach = json.load(f)["modules"]["zcc"]["reach"]
        self.assertEqual(reach["TouchS"]["0"]["follows"], ["UseS"])
        self.assertNotIn("follows", reach["TouchN"]["0"])  # a static helper cannot be defined elsewhere

    def test_parameter_cut_not_placed(self):
        # zc_v5: a row goes down a chain of functions longer than the value depth; the last one reads a byte of
        # the handler into a global of another module. The parameter alternative cut at the
        # depth bound stands for the module's own callers: the read is not placed and may read the handler.
        d, call, _ = self.zc_facts(5)
        self.assertNotIn("bound", call)
        self.assertEqual(d["params"]["indirect_calls"]["functions_whose_address_escapes"],
                         {f: "the address is returned, converted or used otherwise" for f in ("HandA", "HandB")})

    def test_print_argument_in_memory(self):
        # zc_v6: the callee prints the address it received after a structure passed by value in memory (byval):
        # the arguments after it are not read where their conversions say. Not applied, not bound. Control
        # (7): a structure passed in two registers.
        d, call, _ = self.zc_facts(6)
        me = d["params"]["member_extent"]
        self.assertEqual([c["detail"] for c in me["not_summarised"]],
                         ["ShowByval: converted to an integer printed with an argument passed in memory"])
        self.assertNotIn("bound", call)
        d, call, _ = self.zc_facts(7)
        self.assertEqual(d["params"]["member_extent"]["applied_with_print_only_conversions"], 1)
        self.assert_zc_bound(call, 7)

    def test_pointer_wide_integers(self):
        # zc_v8..v10 (G4, design.md 5): a value the callee reads from the member and keeps. An integer as wide as a
        # pointer may be an address held as an integer: the summary is not complete, as for a pointer read (8:
        # not applied, not bound). A narrower integer holds no pointer's bytes by C's type rule (9: applied,
        # bound), except through a union whose other member holds a pointer (10: not applied, not bound).
        details = {8: "KeepWide: an integer as wide as a pointer read from what it received is handed on",
                   10: "KeepUnionWord: hands on a value narrower than a pointer read from what it received, and the "
                       "member may hold a pointer in a union"}
        for v in (8, 9, 10):
            d, call, path = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v in details:
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)
                self.assertNotIn("bound", call, v)
            else:
                self.assertEqual((me["applied"], me["not_applied"]), (1, {}), v)
                self.assert_zc_bound(call, v)
        with open(path) as f:
            reach = json.load(f)["modules"]["zcc"]["reach"]
        self.assertEqual((reach["KeepHalf"]["0"]["complete"], reach["KeepHalf"]["0"].get("copies"),
                          reach["KeepHalf"]["0"]["narrow"]),
                         (True, None, "hands on a value narrower than a pointer read from what it received"))

    def test_writes_not_placed(self):
        # zc_v12..v16 (G4, item 4 of the known gaps in design.md 3.10): a write whose place in the object the
        # analysis does not determine is not seen by the reads of the table: a call reading its target from an
        # object such a write may hit is not bound (unresolved_by_reason.writes_not_placed). Bytes of row 1's
        # handler at an index not placed (12: constants, 13: row 0's handler byte by byte): not bound. The same
        # write into another object (14), or a store through a pointer made from an integer while no address of
        # the table is kept (16): bound. With the address of a row kept in a static pointer, that store may hit
        # the table (15): not bound.
        for v in (12, 13, 14, 15, 16):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            uw = ic["unplaced_writes"]
            if v in (12, 13, 15):
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)
                self.assertNotIn("bound", call, v)
            else:
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 0, v)
                self.assert_zc_bound(call, v)
            if v in (12, 13):
                self.assertEqual((uw["writes"], uw["objects"], uw["through_pointers_not_known"]), (1, {"AppData": 1}, 0), v)
            elif v == 14:
                self.assertEqual((uw["writes"], uw["objects"]), (1, {"Other": 1}), v)
            else:
                self.assertEqual((uw["writes"], uw["objects"], uw["through_pointers_not_known"]), (1, {}, 1), v)

    def test_model_extent_size(self):
        # zc_v17..v19, v46, v47 (G5, design.md 5): a callee with no code in the build whose extent the model gives
        # by a size argument (CFE_MSG_Init: extent_arg 2 in apis_fixture.json) gets member Bytes. A size within
        # Bytes (17) is under the assumption. A size larger than Bytes (18), a size that is negative as a signed
        # value (46: compared as an unsigned size), a size larger than what Bytes has from an address at a variable
        # index (47: the address may be at the last byte) show the call reaching outside it; a size not known at
        # the call (19) does not show it staying inside. Not applied, not bound.
        larger = {"the size the callee touches is larger than the member": 1}
        refused = {18: larger, 46: larger, 47: larger, 19: {"the size the callee touches is not known at the call": 1}}
        for v in (18, 17, 19, 46, 47):
            d, call, _ = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v in refused:
                self.assertEqual((me["applied"], me["not_applied"]), (0, refused[v]), v)
                self.assertNotIn("bound", call, v)
            else:
                self.assertEqual((me["applied"], me["not_applied"]), (1, {}), v)
                self.assert_zc_bound(call, v)

    def test_type_rule_reads_not_placed(self):
        # zc_v20..v23 (G1, design.md 5, C11 6.5p7): a read through a pointer kept in AppData whose value is not
        # placed, kept in another module's Stash. A 16-bit read does not read the bytes of the handlers (declared
        # as pointers: 20) nor of Self holding the address of Count (22): bound, the read recorded. An 8-bit read
        # may (21), and so may a 16-bit read of Bytes, which holds the address of Count but is not declared as a
        # pointer (23): not bound.
        for v in (20, 21, 22, 23):
            d, call, _ = self.zc_facts(v)
            tr = d["params"]["type_rule"]
            if v in (20, 22):
                self.assert_zc_bound(call, v)
                line = self.fixture_line("zc_base.c", "Stash          = *AppData.Cursor;", {20: 0, 22: 1}[v])
                self.assertEqual((tr["reads"], tr["sites"]), (1, [f"fixtures/zc_base.c:{line}"]), v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(tr["reads"], int(v == 23), v)  # 23: the handlers' cells relied on it, Bytes did not

    def test_message_size(self):
        # zc_v24..v29 (G2, design.md 5): CFE_SB_TransmitMsg of zc_sb.c copies as many bytes of the message as its
        # header gives (copies_by_size in apis_fixture.json, the memcpy at zc_sb.c:33) and keeps the message
        # address in a stack object of its own, from which it only prints it. With the size field of member Tlm
        # set only by CFE_MSG_Init with sizeof(Tlm) (24): applied with the message size 28, bound. Not shown: a raw
        # store into the size field (25), another module's function given the message (27), no size set (28); a
        # size larger than Tlm makes the copy reach outside it (26). A callee whose stack object keeping the
        # address has its own address kept in it hands the address on (29). None is applied or bound.
        not_shown = "CFE_SB_TransmitMsg: a copy or fill of a length not known (the message size is not shown: "
        line = lambda text, nth=0: self.fixture_line("zc_base.c", text, nth)
        details = {25: not_shown + f"the size field has another writer (fixtures/zc_base.c:{line('Tlm.Hdr[5] = 0xFF')}))",
                   27: not_shown + "the size field has another writer "
                                   f"(fixtures/zc_base.c:{line('StampMsg(&AppData.Tlm)')} StampMsg))",
                   28: not_shown + "no set_by call sets the size field)",
                   29: "SendKeep: stored as a value in a stack object that is passed to TxnInitSelf, which stores "
                       "it"}
        for v in (24, 25, 26, 27, 28, 29):
            d, call, path = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v == 24:
                self.assert_zc_bound(call, v)
                sent = [c for c in me["calls"] if c["callee"] == "CFE_SB_TransmitMsg"]
                init = line("CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));")
                self.assertEqual([(c["message_size"], c["message_size_set_by"]) for c in sent],
                                 [(28, f"fixtures/zc_base.c:{init} CFE_MSG_Init")])
                self.assertEqual(me["applied_with_message_size"], 1)
                # the address read back from the stack object is only printed: the call relies on that conversion
                self.assertEqual(sent[0]["print_only"],
                                 [f"fixtures/zc_sb.c:{self.fixture_line('zc_sb.c', 'bad message')} CFE_EVS_SendEvent"])
                continue
            self.assertNotIn("bound", call, v)
            if v == 26:
                self.assertEqual(me["not_applied"], {"the callee reaches outside the member": 1})
            elif v == 29:  # the stack object does not stay in the callee: the address is handed on, as before G2
                self.assertEqual(me["not_applied"], {"the callee hands the address on": 1})
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)
            else:
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)
        with open(path) as f:
            reach = json.load(f)["modules"]["zcsb"]["reach"]
        r = reach["CFE_SB_TransmitMsg"]["0"]
        copy = self.fixture_line("zc_sb.c", "memcpy(Out, MsgPtr, Size)")
        self.assertEqual((r["complete"], r["complete_but_lengths"], r["lengths_not_known"], r["kept_in_locals"]),
                         (False, True, [[f"fixtures/zc_sb.c:{copy}", 0, 0]], 1))

    def test_print_into_buffer(self):
        # zc_v30..v34 (G3, design.md 5): the callee formats the address it received as an integer with snprintf
        # (a format function of the model) into a buffer. A stack object of the callee that is only printed with
        # %s and read by strlen (30): applied, bound, the conversion recorded apart from the printed ones. Not
        # applied, not bound: the text is copied out (31), the buffer is the caller's (32: not a stack object of
        # the function that formats), the text is read (33), the integer is made a pointer again for %s (34).
        details = {31: "ShowAddrKept: converted to an integer formatted into a buffer that is given to strncpy",
                   32: "ShowAddrParam: converted to an integer formatted into a buffer that is not a stack object "
                       "of the function",
                   33: "ShowAddrRead: converted to an integer formatted into a buffer that is read otherwise",
                   34: "ShowAddrString: converted to an integer"}
        for v in (30, 31, 32, 33, 34):
            d, call, path = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v == 30:
                self.assert_zc_bound(call, v)
                self.assertEqual((me["applied_with_formatted_conversions"], me["applied_with_print_only_conversions"]),
                                 (1, 0))
                line = self.fixture_line("zc_sb.c", 'snprintf(Buf, sizeof(Buf), "at 0x%lx", (unsigned long)C);')
                self.assertEqual(me["calls"][0]["format_only"], [f"fixtures/zc_sb.c:{line} snprintf"])
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)

    def test_row_pin_callee_field_first(self):
        # zc_fnfirst: the callee field is the first field of a row, so the cell of row 0's handler is at the
        # start of the row; the row is read from the cell's offset and each handler is pinned to its own row
        d = build_facts("zc_fnfirst.c", "zcf")
        call = [c for c in d["calls"] if c["indirect"]][0]
        self.assertEqual(call.get("bound"), ["HandA", "HandB"])
        self.assertEqual([(x["fn"], len(x["at"])) for x in call.get("pinned", [])], [("HandA", 1), ("HandB", 1)])
        self.assertNotIn("not_pinned", call)

    def test_copies_are_not_reads(self):
        # zc_v35..v40 (G1, G4, design.md 5): bytes a copy moves carry an address whatever their width. The passes
        # turn a memcpy into an integer (35) or a structure copy (36) into loads of the copied bytes; clang passes
        # a structure of characters to another module in a register (37). None is a read of C: the type rule does
        # not cover them (recorded as copies), they may read the handlers, and the call is not bound. A callee
        # that copies the halves of Self with memcpy (38) or as a structure (39) hands on bytes of it; one that
        # keeps the address in a stack object that is a union whose halves a helper hands on (40) hands the
        # address on. Not applied, not bound.
        for v in (35, 36, 37):
            d, call, _ = self.zc_facts(v)
            tr = d["params"]["type_rule"]
            self.assertNotIn("bound", call, v)
            line = self.fixture_line("zc_base.c", {35: "memcpy(&w, AppData.Cursor8", 36: "s               = *(TwoWords_t",
                                                   37: "KeepChars(*(Chars8_t *)"}[v])
            self.assertEqual((tr["reads"], tr["copies"], tr["copy_sites"]), (0, 1, [f"fixtures/zc_base.c:{line}"]), v)
        details = {38: ("the callee's code is not summarised completely",
                        "CopyHalves: hands on a value read from what it received, and the member's type may hold a "
                        "pointer"),
                   39: ("the callee's code is not summarised completely",
                        "CopyPair: hands on a value read from what it received, and the member's type may hold a pointer"),
                   40: ("the callee hands the address on",
                        "KeepInUnion: stored as a value in a stack object that is passed to Halves, which hands on a "
                        "value narrower than a pointer read from what it received, and the object may hold it in a "
                        "union")}
        for v, (why, detail) in details.items():
            d, call, path = self.zc_facts(v)
            me = d["params"]["member_extent"]
            self.assertEqual((me["applied"], me["not_applied"]), (0, {why: 1}), v)
            self.assertEqual([c["detail"] for c in me["not_summarised"]], [detail], v)
            self.assertNotIn("bound", call, v)
        with open(path) as f:
            reach = json.load(f)["modules"]["zcc"]["reach"]
        self.assertEqual((reach["CopyHalves"]["0"]["complete"], reach["CopyHalves"]["0"].get("narrow")), (True, None))

    def test_writes_not_placed_found(self):
        # zc_v41..v45 (G4, item 4 of the known gaps, design.md 3.10): the objects a write not placed may hit are
        # followed back through the module's calls. A helper writes a byte at an index not placed through its
        # parameter (41), a chain longer than the depth bound writes a constant place (42), a byte index steps over
        # the whole AppData (43: Pass 4 places it in the first array of bytes), another module's function is given
        # a pointer made from an integer while a row's address is kept (44). Not bound. Control: the same call with
        # no address of AppData kept (45: bound).
        want = {41: ({"AppData": 1}, 0, 0, 1), 42: ({"AppData": 1}, 0, 0, 0), 43: ({"AppData": 1}, 0, 0, 1),
                44: ({}, 1, 1, 0), 45: ({}, 1, 1, 0)}
        for v, (objects, anywhere, calls, steps) in want.items():
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v == 45:
                self.assert_zc_bound(call, v)
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 0)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)
            uw = ic["unplaced_writes"]
            self.assertEqual((uw["writes"], uw["objects"], uw["through_pointers_not_known"], uw["by_calls"],
                              uw["byte_steps_over_objects"]), (1, objects, anywhere, calls, steps), v)

    def test_escape_through_code_not_shown(self):
        # zc_v48..v51 (design.md 3.12): a row passed to a helper of the module whose definition is weak (48) or that
        # another module of the build defines too (49): the code that runs is not shown, the address escapes. A row
        # passed down a chain of external functions longer than the depth bound to a function with no code in the
        # build (51): the parameter cut at the bound stands for the module's own callers, so the pointer that
        # function gets is not placed. Not bound. Control: a static helper (50: bound).
        why = {48: "a pointer into a holding object is passed to a function whose definition can be replaced at "
                   "link time",
               49: "a pointer into a holding object is passed to a function that another module of the build "
                   "defines too",
               51: "a pointer passed to another module is not placed"}
        for v in (48, 49, 50, 51):
            d, call, _ = self.zc_facts(v)
            esc = d["params"]["indirect_calls"]["functions_whose_address_escapes"]
            if v in why:
                self.assertEqual(esc, {"HandA": why[v], "HandB": why[v]}, v)
                self.assertNotIn("bound", call, v)
            else:
                self.assertEqual(esc, {}, v)
                self.assert_zc_bound(call, v)

    def test_message_size_not_shown(self):
        # zc_v53..v58, and v24 with zc_sb2.c (G2, design.md 5): the message size is not shown when an address into
        # Tlm is kept in memory (53), a second CFE_MSG_Init sets a size at another place of Tlm (54), the size set
        # is below the header's (55), or the copy is not at a site the model gives (zc_sb2.c); the initial size
        # field (256 + 7) makes the copy reach outside Tlm (56). The callee's stack object that keeps the address
        # leaves its sight when it stores the object's address itself (57) or gives it to a helper that copies its
        # bytes out (58). Not applied, not bound.
        not_shown = "CFE_SB_TransmitMsg: a copy or fill of a length not known (the message size is not shown: "
        line = lambda text: self.fixture_line("zc_base.c", text)
        summarised = "the callee's code is not summarised completely"
        want = {53: (summarised, not_shown + "addresses into the message's member are kept in memory (writes "
                                             "through them are not placed))"),
                54: (summarised, not_shown + "a size is set for a message whose place may cover the size field "
                                             f"(fixtures/zc_base.c:{line('CFE_MSG_Init(&AppData.Tlm.Hdr[2]')}))"),
                55: (summarised, not_shown + "the size is set to a value not constant or out of range "
                                             f"(fixtures/zc_base.c:{line('CFE_SB_ValueToMsgId(1), 3);')}))"),
                56: ("the callee reaches outside the member", None),
                57: ("the callee hands the address on",
                     "SendKeepDirect: stored as a value in a stack object that has its address stored"),
                58: ("the callee hands the address on",
                     "SendCopyOut: stored as a value in a stack object that is passed to CopyTxn, which copies the "
                     "bytes it received"),
                "sb2": (summarised, not_shown + "copies not given by the model)")}
        for v, (why, detail) in want.items():
            if v == "sb2":
                d, call, _ = self.zc_facts(24, modules=[("zc_callee.c", "zcc"), ("zc_strong.c", "zcs"),
                                                        ("zc_sb2.c", "zcsb")])
            else:
                d, call, _ = self.zc_facts(v)
            me = d["params"]["member_extent"]
            self.assertEqual(me["not_applied"].get(why), 1, v)
            self.assertEqual(me["applied_with_message_size"], 0, v)
            if detail:
                self.assertIn(detail, [c["detail"] for c in me["not_summarised"]], v)
            self.assertNotIn("bound", call, v)

    def test_type_rule_union(self):
        # zc_union_v1..v3 (G1, design.md 5): handlers held in a union with an array of pointer-wide integers; a
        # 16-bit read the analysis does not place may read them (a union member read gives the bytes another
        # member stored). Whether the cell is in a union is read from the debug type: the IR type has no name when
        # the global is initialized through the second member (1), and is a named union otherwise (2). Not bound,
        # the rule not used. Control: no union (3: bound, the read recorded).
        for v in (1, 2, 3):
            fixture = f"zc_union_v{v}.c"
            path = build_symbols([(fixture, "zcu"), ("zc_callee.c", "zcc")], f"zcu{v}")
            d = build_facts(fixture, "zcu", ["--build-symbols", path], tag=f"-zcu{v}")
            check_facts(d, "zcu")
            call = [c for c in d["calls"] if c["indirect"]][0]
            tr = d["params"]["type_rule"]
            if v == 3:
                self.assert_zc_bound(call, v)
                line = self.fixture_line("zc_union.c", "Stash       = *UApp.Cursor;")
                self.assertEqual((tr["reads"], tr["sites"]), (1, [f"fixtures/zc_union.c:{line}"]))
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(tr["reads"], 0, v)

    def test_writes_through_loaded_pointers(self):
        # zc_v59..v61 (G4, item 4 of the known gaps, design.md 3.10 and 3.12): Pass 4 indexes a write through a
        # pointer read from memory under the cell the pointer was read from, not under the object it points
        # into, so such a write may hit any object whose address is kept in memory. With row 1's address kept in
        # Saved: a byte of its handler written through Saved (59), a third handler stored through Saved (60): not
        # bound (writes_not_placed). Control: a write through a pointer kept to another object while no address
        # of AppData is kept (61: bound). Each write is counted in through_loaded_pointers.
        for v in (59, 60, 61):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            uw = ic["unplaced_writes"]
            self.assertEqual((uw["writes"], uw["objects"], uw["through_pointers_not_known"],
                              uw["through_loaded_pointers"]), (1, {}, 1, 1), v)
            if v == 61:
                self.assert_zc_bound(call, v)
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 0)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)

    def test_byte_steps_through_calls(self):
        # zc_v62, v63, v73 (G4, design.md 3.12): a byte step over the whole AppData is found through the module's
        # calls: returned by a function of the module (62), made by the caller of a helper that writes through
        # its parameter (63); and a byte pointer a loop advances from AppData's start (73: the constant step
        # repeated). Pass 4 places each in AppData's first array of bytes. Not bound.
        for v in (62, 63, 73):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            uw = ic["unplaced_writes"]
            self.assertNotIn("bound", call, v)
            self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)
            self.assertEqual((uw["writes"], uw["objects"], uw["byte_steps_over_objects"]), (1, {"AppData": 1}, 1), v)

    def test_byte_step_reads(self):
        # zc_v64..v67, v74, v77 (design.md 3.12, G1 in 5): a read by a byte step over the whole AppData may read
        # any of its cells, the handlers' among them (Pass 4 places it in AppData's first array of bytes). 8-bit
        # reads kept in another module's memory (64, and 74 through a byte pointer a loop advances) and a pointer
        # read that way (65): the handlers' addresses escape, not bound. A 32-byte read from Self, past it over
        # row 0's handler (77: the comparison of paths does not match it; its bytes are compared as a range):
        # not bound. Controls: a byte at a constant place (66: bound); a 16-bit read, which by C's type rule does
        # not read the handlers' bytes (67: bound, the read recorded).
        esc = "a pointer into a holding object may point into memory other modules see"
        line = self.fixture_line("zc_base.c", "Stash = *(uint16 *)((uint8 *)&AppData + Row);")
        for v in (64, 65, 66, 67, 74, 77):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            tr = d["params"]["type_rule"]
            if v in (64, 65, 74, 77):
                self.assertNotIn("bound", call, v)
                self.assertEqual(ic["functions_whose_address_escapes"], {"HandA": esc, "HandB": esc}, v)
            else:
                self.assert_zc_bound(call, v)
                self.assertEqual(ic["functions_whose_address_escapes"], {}, v)
            self.assertEqual((tr["reads"], tr["sites"]), (1, [f"fixtures/zc_base.c:{line}"]) if v == 67 else (0, []), v)

    def test_writes_past_the_member(self):
        # zc_v75, v76, v78, v79 (G4, design.md 3.12): Pass 4 compares a write's path with a read's step by step when
        # either has a variable index, so the bytes of a write past the member it starts in are not matched with
        # the cells they reach. A memset of 64 bytes from Count over Self and the table (75: past_member) and a copy
        # of a length not known into Count (78: length_not_known): not bound. Controls: a copy of the whole table
        # through its first row stays in the table (76: bound); a copy of a length not known into a member of
        # another object (79: bound, counted).
        want = {75: (1, {"AppData": 1}, 1, 0), 76: (0, {}, 0, 0), 78: (1, {"AppData": 1}, 0, 1),
                79: (1, {"OtherS": 1}, 0, 1)}
        for v, counts in want.items():
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            uw = ic["unplaced_writes"]
            self.assertEqual((uw["writes"], uw["objects"], uw["past_member"], uw["length_not_known"]), counts, v)
            if v in (75, 78):
                self.assertNotIn("bound", call, v)
                self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)
            else:
                self.assert_zc_bound(call, v)

    def test_pieces_of_pointer_wide_integers(self):
        # zc_v68..v72 (G4, design.md 5): the callee reads Self (the address of Count) as a pointer-wide integer.
        # Read back as another type through a union, its bits stay: the passes make a cast to a double (68), a
        # vector of its halves (69), its bytes by shifts and truncations (70), none of them a conversion of C
        # (cOp, engine.h). A double as wide as a pointer makes the summary incomplete (68); halves and bytes are
        # pieces of it, handed on (69, 70). Not applied, not bound. C's own conversions: halves made by a shift
        # and truncations carry no address (71: applied, bound); a conversion to a double as wide as a pointer
        # may keep it (72: not applied, not bound).
        summarised = "the callee's code is not summarised completely"
        wide = "an integer as wide as a pointer read from what it received is handed on"
        pieces = "hands on a value read from what it received, and the member's type may hold a pointer"
        details = {68: f"PunDouble: {wide}", 69: f"PunHalves: {pieces}", 70: f"PunBytes: {pieces}",
                   72: f"ToDouble: {wide}"}
        for v in (68, 69, 70, 71, 72):
            d, call, _ = self.zc_facts(v)
            me = d["params"]["member_extent"]
            if v == 71:
                self.assertEqual((me["applied"], me["not_applied"]), (1, {}), v)
                self.assert_zc_bound(call, v)
            else:
                self.assertEqual((me["applied"], me["not_applied"]), (0, {summarised: 1}), v)
                self.assertEqual([c["detail"] for c in me["not_summarised"]], [details[v]], v)
                self.assertNotIn("bound", call, v)

    def test_constant_byte_distances_past_the_first_array(self):
        # zc_v80..v85 (design.md 3.12): a constant distance in bytes from the start of AppData past its first array
        # of bytes (Pkt.Hdr) designates the byte it gives, not an element of that array. A byte of row 1's handler
        # written (80) or read into another module's memory (81): not bound. A third handler stored over row 1's:
        # bound to the three, each pinned to row 1 (82). A negative constant subscript of Bytes lands in row 1's
        # handler (83: not bound). The address of row 1 in a static initializer (a byte distance from AppData in
        # the IR) is kept: a write through it may hit the table (84: not bound, through a loaded pointer). A kept
        # address that steps over AppData by a byte index not constant may be in any member (85: not bound).
        reasons = {80: "value_not_a_function", 81: "own_argument_written_and_not_every_target_bound",
                   83: "value_not_a_function", 84: "writes_not_placed", 85: "writes_not_placed"}
        for v in (80, 81, 82, 83, 84, 85):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v == 82:
                self.assertEqual(call.get("bound"), ["HandA", "HandB", "HandC"], v)
                self.assertEqual([(x["fn"], len(x["at"])) for x in call.get("pinned", [])],
                                 [("HandA", 1), ("HandB", 1), ("HandC", 1)], v)
                continue
            self.assertNotIn("bound", call, v)
            self.assertEqual(ic["unresolved_by_reason"][reasons[v]], 1, v)
            if v == 81:
                self.assertEqual(set(ic["functions_whose_address_escapes"]), {"HandA", "HandB"}, v)
            if v in (84, 85):
                self.assertEqual(ic["unplaced_writes"]["through_loaded_pointers"], 1, v)
        # the address of row 1 in the initializer is written in the facts at the table, not in Pkt.Hdr
        d, _, _ = self.zc_facts(84)
        init = [g for g in d["globals"] if g["name"] == "RowInit"][0]
        self.assertEqual(init["init"]["loc"]["path"], [{"field": 4}, {"index": 1}])

    def test_index_outside_its_array(self):
        # zc_v86, v87 (design.md 3.12): a constant subscript outside a one-element view of row Row's Name, after
        # the variable row, is not placed by its bytes (the path is not constant): a write there is counted as
        # not placed (86: index_outside_array, not bound), and a call whose target is read there is not bound
        # (87: target_read_outside_array).
        d, call, _ = self.zc_facts(86)
        ic = d["params"]["indirect_calls"]
        self.assertNotIn("bound", call)
        self.assertEqual((ic["unplaced_writes"]["index_outside_array"], ic["unresolved_by_reason"]["writes_not_placed"]),
                         (1, 1))
        d, _, _ = self.zc_facts(87)
        ic = d["params"]["indirect_calls"]
        self.assertEqual(ic["unresolved_by_reason"]["target_read_outside_array"], 1)
        line = self.fixture_line("zc_base.c", "row Row's Fn, outside the view")
        site = [c for c in d["calls"] if c["indirect"] and c["site"]["line"] == line]
        self.assertEqual(len(site), 1)
        self.assertNotIn("bound", site[0])

    def test_pointer_read_where_held_not_placed(self):
        # zc_v90..v93 (zc_held.c, design.md 3.12): the address of HandC kept in a cell of AppData that is not placed
        # (90: a byte step inside a member, 91: a constant subscript outside a one-element view) is not indexed
        # where a pointer read of AppData's table is, so that read's value does not show it; the read may still
        # read it, and kept in another module's memory, the address leaves the module: the call through Other is
        # not bound. Controls: a placed cell (92: not bound, the read shows it); nothing read back (93: bound).
        for v in (90, 91, 92, 93):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v == 93:
                self.assertEqual(call.get("bound"), ["HandC"], v)
                self.assertEqual(ic["functions_whose_address_escapes"], {}, v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertIn("HandC", ic["functions_whose_address_escapes"], v)

    def test_views_not_reconciled(self):
        # zc_v100..v105 (zc_close.c, design.md 3.12): a structure laid over a cell of another type is placed by its
        # byte distance from AppData when the path is constant. Row 1's handler written through such a view (100:
        # element 1 of a {pad; row} view of Count, 101: the same view at a byte distance from AppData, 102: a view
        # of three pointers over row 0's handler cell) is seen as the direct write is (105): bound to the three,
        # the third pinned to row 1. Read through the view into another module's memory (103): HandB's address
        # leaves the module, not bound. The view over a variable row's cell is not placed (104: counted, the write
        # is not placed, not bound).
        rows = [("HandA", [[{"field": 4}]]), ("HandB", [[{"field": 4}, {"index": 1}]]),
                ("HandC", [[{"field": 4}, {"index": 1}]])]
        for v in (100, 101, 102, 103, 104, 105):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v in (100, 101, 102, 105):
                self.assertEqual(call.get("bound"), ["HandA", "HandB", "HandC"], v)
                self.assertEqual([(x["fn"], [a["loc"]["path"] for a in x["at"]]) for x in call["pinned"]], rows, v)
            else:
                self.assertNotIn("bound", call, v)
                if v == 103:
                    self.assertIn("HandB", ic["functions_whose_address_escapes"], v)
                else:
                    self.assertEqual(ic["unresolved_by_reason"]["writes_not_placed"], 1, v)
            self.assertEqual(d["params"]["views_not_reconciled"],
                             {"placed_by_distance": 0 if v in (104, 105) else 1, "not_placed": 1 if v == 104 else 0}, v)

    def test_view_read_not_placed_relies_on_type_rule(self):
        # zc_v106, v107 (zc_close.c, design.md 3.12 and 5): a read through a view the declared type does not
        # reconcile, at a variable index, is not placed, so C's type rule applies to it: a 64-bit integer read is
        # taken not to read the handlers' addresses in the table's pointer cells, and kept in another module's
        # memory it does not take them out (106: bound, the read relies on the rule). Before the views were
        # checked it was placed on a row and the call was not bound. The same read at a constant index is placed
        # by its byte distance on row 0's handler cell (the rows are copied in a loop, so the cell may hold either
        # handler) and the rule is not used (107: the handlers leave, not bound): a case of the open precision
        # question of the rule (it is applied only to reads that are not placed).
        line = self.fixture_line("zc_close.c", "a view of eight integers over the table")
        for v in (106, 107):
            d, call, _ = self.zc_facts(v)
            ic, tr = d["params"]["indirect_calls"], d["params"]["type_rule"]
            if v == 106:
                self.assert_zc_bound(call, v)
                self.assertEqual(ic["functions_whose_address_escapes"], {}, v)
                self.assertEqual((tr["reads"], tr["sites"]), (1, [f"fixtures/zc_close.c:{line}"]), v)
                self.assertEqual(d["params"]["views_not_reconciled"], {"placed_by_distance": 0, "not_placed": 1}, v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(set(ic["functions_whose_address_escapes"]), {"HandA", "HandB"}, v)
                self.assertEqual(tr["reads"], 0, v)
                self.assertEqual(d["params"]["views_not_reconciled"], {"placed_by_distance": 1, "not_placed": 0}, v)

    def test_kept_address_one_past_the_end(self):
        # zc_v110..v115 (zc_close.c, design.md 3.12): an address one past the end of the table is placed by its byte
        # distance at the start of the next member; kept in memory, it is an address of the table too. A write
        # through it stepped back to row 1 (110: kept in an initializer, 111: by a store, 112: made by pointer
        # arithmetic, 113: through a local) may hit the table: not bound. Controls: one past the end of Raw kept and
        # Count written through it (114: bound); one past the end of the table not kept (115: bound to the three,
        # the third pinned to row 1).
        for v in (110, 111, 112, 113, 114, 115):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v == 114:
                self.assert_zc_bound(call, v)
            elif v == 115:
                self.assertEqual(call.get("bound"), ["HandA", "HandB", "HandC"], v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual((ic["unresolved_by_reason"]["writes_not_placed"],
                                  ic["unplaced_writes"]["through_loaded_pointers"]), (1, 1), v)

    def test_pointer_read_through_loaded_pointer(self):
        # zc_v120..v124 (zc_close.c, design.md 3.12): a pointer read through a pointer read back from memory (a kept
        # address of the table) is a read the analysis does not place; Pass 4 indexes it under the cell the
        # pointer came from, so its value does not show the handlers. By C's type rule a read of a pointer may
        # still read them: kept in another module's memory (120..123), the handlers' addresses leave the module,
        # not bound. Control: kept in the module only (124: bound).
        for v in (120, 121, 122, 123, 124):
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            if v == 124:
                self.assert_zc_bound(call, v)
                self.assertEqual(ic["functions_whose_address_escapes"], {}, v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual(set(ic["functions_whose_address_escapes"]), {"HandA", "HandB"}, v)

    def test_bit_field_reads_are_character_reads(self):
        # zc_v130..v134 (zc_close.c, design.md 5, C's type rule): a bit-field read, found from the debug type of the
        # pointer it reads through, loads the field's storage unit; it is taken as a character read whatever the
        # unit's width. At a place not placed (130: 8-bit fields of a character type through a 64-bit unit, 131:
        # 16-bit fields) it may read the handlers: not bound, and no read relies on the rule. Control: a 16-bit
        # integer read there (132: bound, the read relies on the rule). In another module's summary, a bit-field of
        # a character type read from Self (which holds the address of Count) and kept is bytes of the pointer (133:
        # not applied, not bound); control: a 16-bit integer read of Self kept (134: applied, bound).
        mods = self.ZC_MODULES + [("zc_bits_callee.c", "zcbits")]
        for v in (130, 131, 132, 133, 134):
            d, call, _ = self.zc_facts(v, modules=mods if v in (133, 134) else None)
            if v in (132, 134):
                self.assert_zc_bound(call, v)
            else:
                self.assertNotIn("bound", call, v)
            if v in (130, 131, 132):
                self.assertEqual(d["params"]["type_rule"]["reads"], 1 if v == 132 else 0, v)
            else:
                self.assertEqual(d["params"]["member_extent"]["applied"], 1 if v == 134 else 0, v)

    def test_kept_address_moved_by_bytes(self):
        # zc_v140..v144 (zc_close.c, design.md 3.12): a kept address of a member read back from memory and moved by
        # a byte distance may be anywhere in the variable, not only in the kept member. Stepped back to the start of
        # AppData by a character pointer (140) or by integer arithmetic (142, container_of), or forward out of
        # Count (141), and row 1's handler written through it: not bound. Controls: the kept address written inside
        # its member only (143: bound); the same step back from an address that is not kept (144: bound to the
        # three, the third pinned to row 1). The integer of a member's address moved by a variable distance and
        # made a pointer again (145): not bound, for the same reason. The moved pointer stored in a static and read
        # back before the write (146), or its integer stored and read back (147): the write's own address shows no
        # step, but a moved pointer is in memory (moved_pointers_stored): not bound (verification of the H1 answer).
        # The integer of a member's address stored, read back as an integer, moved and stored again (148): an
        # integer as wide as a pointer read from memory may be a pointer's integer: not bound; the 32-bit counter
        # incremented there is not counted. Pointer bytes that reach an integer with no conversion in the module's
        # code (a union member, 149; a memcpy into an integer, 150; a conversion in a static initializer, 151) are
        # counted the same way: not bound, the moved integer's store counted (the tool before the pointer-integer
        # gate was dropped bound 149 and 150 and counted none of the three stores).
        stored = (146, 147, 148, 149, 150, 151)
        for v in (140, 141, 142, 143, 144, 145) + stored:
            d, call, _ = self.zc_facts(v)
            ic = d["params"]["indirect_calls"]
            uw = ic["unplaced_writes"]
            if v in stored:
                self.assertNotIn("bound", call, v)
            self.assertEqual(uw.get("moved_pointers_stored", 0), 1 if v in stored else 0, v)
            if v == 143:
                self.assert_zc_bound(call, v)
                self.assertEqual(uw["moved_by_bytes"], 0, v)
            elif v == 144:
                self.assertEqual(call.get("bound"), ["HandA", "HandB", "HandC"], v)
                self.assertEqual(uw["moved_by_bytes"], 0, v)
            else:
                self.assertNotIn("bound", call, v)
                self.assertEqual((ic["unresolved_by_reason"]["writes_not_placed"], uw["moved_by_bytes"]), (1, 1), v)
        for v, text in ((146, "StashA            ="), (149, "Pun.I -"), (150, "CopyI -"), (151, "InitI -")):
            uw = self.zc_facts(v)[0]["params"]["indirect_calls"]["unplaced_writes"]
            site = f"fixtures/zc_close.c:{self.fixture_line('zc_close.c', text)}"
            self.assertEqual((uw["moved_pointer_store_sites"], uw["moved_write_sites"]), ([site], []), v)
        uw = self.zc_facts(140)[0]["params"]["indirect_calls"]["unplaced_writes"]
        site = f"fixtures/zc_close.c:{self.fixture_line('zc_close.c', 'A->Tbl[1].Fn = HandC;')}"  # variant 140
        self.assertEqual((uw["moved_pointer_store_sites"], uw["moved_write_sites"]), ([], [site]))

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


class KeyAtTests(unittest.TestCase):
    def test_handle_of_a_pinned_row(self):
        # v_receiver_key: each handler is pinned to its row and reads the row's handle; the handle's writer is a
        # registration in a function that serves every row. The writer carries the key of the call that wrote
        # that row (key_at), and passes 4-5 take the table of that row only (design.md 3.12).
        sys.path.insert(0, os.path.join(HERE, "..", "resdep"))
        import fixture as fx

        facts = build_facts("v_receiver_key.c", "vk")
        check_facts(facts, "vk")
        self.assertEqual(facts["params"]["api_out_key_at"], 2)
        handle = {c["caller"]: [a["value"] for a in c["args"] if a["index"] == 1][0]
                  for c in facts["api_calls"] if c["api"] == "CFE_TBL_GetAddress"}
        reg = [s for s in handle["HandA"]["from"] if "api_out" in s]
        self.assertEqual(len(reg), 1)
        self.assertEqual(reg[0]["key_at"][0]["index"], 1)
        self.assertIn({"copy_from": {"k": "str", "v": "TblA"}}, [
            {k: v for k, v in s.items() if k == "copy_from"} for s in reg[0]["key_at"][0]["value"]["from"]])

        class Raw(fx.Mod):
            def to_json(self):
                return facts

        case = fx.Case()
        case.add(Raw("vk"))
        case.app("vk", "Setup", "OWNER")
        out = case.run(infer=False)
        got = {}
        for e in out["events"]:
            if e.get("api") == "CFE_TBL_GetAddress" and e["effect"] == "api":
                got.setdefault(e["loc"]["line"], set()).add(e["resource"]["key"])
        self.assertEqual(sorted(got.values(), key=sorted), [{"OWNER.TblA"}, {"OWNER.TblB"}])


class ShapeLimitTests(unittest.TestCase):
    """Shapes of a table of handlers that the current rules bind without pinning, or do not bind (design.md 3.12,
    open limits; found by the audit's synthetic cases). The tests pin the behaviour as it is now."""

    @staticmethod
    def shape(v):
        mods = [(f"zs_v{v}.c", "zs")] + ([("zs_table.c", "zst")] if v == 6 else [])
        path = build_symbols(mods, f"zs{v}")
        d = build_facts(f"zs_v{v}.c", "zs", ["--build-symbols", path], tag=f"-zs{v}")
        check_facts(d, "zs")
        return d, [c for c in d["calls"] if c["indirect"]][0]

    @staticmethod
    def share_keys(facts):
        # passes 4-5 over the facts, with OWNER registering TblA and TblB: the keys of each share call
        sys.path.insert(0, os.path.join(HERE, "..", "resdep"))
        import fixture as fx

        class Raw(fx.Mod):
            def to_json(self):
                return facts

        case = fx.Case()
        case.add(Raw("zs"))
        case.app("zs", "ShapeMain", "SHAPE")
        owner = case.add(fx.Mod("owner"))
        owner.fn("Owner")
        for n in ("TblA", "TblB"):
            owner.api("Owner", "CFE_TBL_Register", {0: fx.ADDR("@Handle_" + n), 1: fx.S(n)}, id="owner#" + n)
        case.app("owner", "Owner", "OWNER")
        out = case.run(infer=False)
        keys = {}
        for e in out["events"]:
            if e.get("api") == "CFE_TBL_Share" and e["effect"] == "api":
                keys.setdefault(e["loc"]["line"], set()).add((e["resource"]["key"], e["resource"]["resolution"]))
        return [keys[line] for line in sorted(keys)]

    def test_pinned_rows_and_the_zero_key(self):
        # 1: the name is a pointer and whole rows are copied with the same index: bound, each handler pinned to its
        # row; through strncpy the name also carries the key '0' (may) from the zero initializer of the static rows
        d, call = self.shape(1)
        self.assertEqual(call.get("bound"), ["HandA", "HandB"])
        self.assertEqual([(x["fn"], len(x["at"])) for x in call["pinned"]], [("HandA", 1), ("HandB", 1)])
        self.assertEqual(self.share_keys(d), [{("0", "may"), ("OWNER.TblA", "may")},
                                              {("0", "may"), ("OWNER.TblB", "may")}])

    def test_name_array_in_the_row_is_not_bound(self):
        # 2: char Name[24] in the row passed to a function of another module: not bound
        d, call = self.shape(2)
        self.assertNotIn("bound", call)
        self.assertEqual(d["params"]["indirect_calls"]["functions_whose_address_escapes"],
                         {"HandA": "a pointer passed to another module is not placed",
                          "HandB": "a pointer passed to another module is not placed"})

    def test_rows_not_pinned_give_every_name(self):
        # 3: a loop that advances a row pointer only; 4: field-wise copies from rows of another type; 5: the row
        # number passed instead of the row. Bound, not pinned: each handler gets every row's name (may)
        why = {3: {"a copy whose source row is not shown to be the destination row": 2},
               4: {"a store of the function at a row that is not known": 2}, 5: {}}
        every = {("0", "may"), ("OWNER.TblA", "may"), ("OWNER.TblB", "may")}
        for v in (3, 4, 5):
            d, call = self.shape(v)
            self.assertEqual(call.get("bound"), ["HandA", "HandB"], v)
            self.assertEqual(call.get("pinned", []), [], v)
            self.assertEqual(d["params"]["indirect_calls"].get("receiver_not_pinned_by_reason", {}), why[v], v)
            self.assertEqual(self.share_keys(d), [every, every], v)

    def test_table_filled_in_another_module_is_not_bound(self):
        # 6: the call through the table is in a module other than the one that fills it: not bound
        d, call = self.shape(6)
        self.assertNotIn("bound", call)
        self.assertEqual(d["params"]["indirect_calls"]["unresolved_by_reason"]["value_not_a_function"], 1)


class RunTargetTests(unittest.TestCase):
    """What run_target.py gives the step that lists the build's symbols and what it sums from the list
    (design.md 3.12, 5, 8); no extractor run."""

    @staticmethod
    def load():
        spec = importlib.util.spec_from_file_location("resdep_run_target", os.path.join(HERE, "run_target.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_symbol_list_gets_the_printing_functions(self):
        rt = self.load()
        seen = []

        class Done:
            returncode, stderr = 0, ""

        def fake(cmd, **kw):
            seen.append(cmd)
            return Done()

        run = subprocess.run  # the same module object: restored below
        subprocess.run = fake
        try:
            rt.list_one("resdep-extract", {"name": "m", "bitcode": "m.bc"}, "t", "s", "apis.json")
            rt.list_one("resdep-extract", {"name": "m", "bitcode": "m.bc"}, "t", "s")
        finally:
            subprocess.run = run
        self.assertEqual(seen[0][-2:], ["--apis", "apis.json"])
        self.assertNotIn("--apis", seen[1])

    def test_sums_over_the_summaries(self):
        rt = self.load()
        lim = {"values": {"pointer_type_depth": 32}}
        merged = {"a": {"reach": {"F": {"0": {"printed": ["a.c:1 P"], "print_refused": ["a.c:2 P: %n"]},
                                        "1": {"why": "summary limit reached", "limit": "reach_values"},
                                        "2": {"why": "a pointer moved by a distance that grows (a loop)",
                                              "limit": "reach_widen", "lo_hi_partial": True}}},
                        "limits": dict(lim, hits={"pointer_type_depth": 1})},
                  "b": {"reach": {"G": {"0": {"printed": ["a.c:1 P"]}}}, "limits": dict(lim, hits={"pointer_type_depth": 2})}}
        self.assertEqual(rt.print_only_conversions(merged),
                         {"count": 1, "sites": ["a.c:1 P"], "formatted": {"count": 0, "sites": []},
                          "refused": {"count": 1, "sites": ["a.c:2 P: %n"]}})
        self.assertEqual(rt.reach_limits(merged), {"values": {"pointer_type_depth": 32},
                                                   "hits": {"pointer_type_depth": 3}, "summaries_at_a_limit": 2})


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
