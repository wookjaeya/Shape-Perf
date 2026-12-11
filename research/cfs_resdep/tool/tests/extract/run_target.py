#!/usr/bin/env python3
"""Run resdep-extract over every module of a target and summarise the facts.

usage: run_target.py --extract <resdep-extract> --target <dir with modules.json>
                     --apis <apis.json> --out <facts dir> [--jobs N] [--no-closed-world]
                     [-- extra extractor args]

First lists the external definitions and references of every module of modules.json
(resdep-extract --list-symbols) into <facts dir>/../build_symbols.json: the build's own
symbol information, from which each module's extraction knows the external symbols that
no other module defines or references (the closed world, design.md 3.12). The list
step also gets --apis: its print_functions (the model's printing functions) let the
reach summaries take an address converted to an integer that is only printed as
touching no memory (design.md 5). With --no-closed-world the list is not made and
not given.

Writes <facts dir>/<module>.json for every module of modules.json and
<facts dir>/../extract_run.json with the run time of every module, the
parameters and a summary (API call sites per family, top-level kind of key
arguments, bound hits, the closed world, the print-only conversions the summaries
accepted, the reads that relied on C's type rule, the writes the analysis does not
place). Exits non-zero when a module fails.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import time


def family(api: str) -> str:
    """CFE_<service> for cFE APIs, OS_<object kind> for OSAL APIs."""
    parts = api.split("_")
    if api.startswith("OS_"):
        return "OS_" + re.sub(r"(Create|Delete|GetIdByName|Add)$", "", parts[1])
    return "_".join(parts[:2])


def key_kind(v: dict) -> str:
    """Top-level kind of a value; phi lists the kinds of its alternatives."""
    k = v["k"]
    if k == "phi":
        kinds = {key_kind(a) for a in v["alts"]}
        return "phi(" + ",".join(sorted(kinds)) + ")"
    if k == "addr" and v.get("from"):
        return "addr+from"
    return k


def key_class(v: dict) -> str:
    """Coarse class of a key value for the run summary.

    const        int or str (every alternative)
    location     addr without writers (the address is the key)
    buffer       addr with writers of its bytes (fmt, strncpy, stores)
    load:api_out read of a location some API call wrote through an out argument
    load:const   read of a location whose writers are all constant
    load:none    read through a pointer with no writer in the module (table contents)
    load:other   other reads
    param, ret, binop, unknown
    mixed        phi whose alternatives fall in different classes
    """
    k = v["k"]
    if k == "phi":
        classes = {key_class(a) for a in v["alts"]}
        return classes.pop() if len(classes) == 1 else "mixed"
    if k in ("int", "str"):
        return "const"
    if k == "addr":
        return "buffer" if v.get("from") else "location"
    if k == "load":
        src = v.get("from", [])
        if has_api_out(v):
            return "load:api_out"
        if not src:
            return "load:none"
        vals = [s.get("init", s.get("store", s.get("copy_from"))) for s in src]
        if all(x is not None and const_like(x) for x in vals):
            return "load:const"
        return "load:other"
    return k


def const_like(v: dict) -> bool:
    if v["k"] == "phi":
        return all(const_like(a) for a in v["alts"])
    return v["k"] in ("int", "str")


def has_api_out(v: dict, depth: int = 0) -> bool:
    """A read whose writers include an API out argument, directly or through
    stored or copied values (not through location bases)."""
    if depth > 8:
        return False
    if v["k"] == "phi":
        return any(has_api_out(a, depth + 1) for a in v["alts"])
    if v["k"] != "load":
        return False
    for s in v.get("from", []):
        if "api_out" in s:
            return True
        x = s.get("store", s.get("copy_from"))
        if x is not None and has_api_out(x, depth + 1):
            return True
    return False


def list_one(extract: str, mod: dict, target: str, sym_dir: str, apis: str | None = None):
    out = os.path.join(sym_dir, mod["name"] + ".json")
    cmd = [extract, "--list-symbols", "--module", mod["name"], "--in", os.path.join(target, mod["bitcode"]),
           "--out", out]
    if apis:
        cmd += ["--apis", apis]  # the model's printing functions, for the reach summaries (design.md 5)
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, text=True)
    return mod["name"], r.returncode, time.monotonic() - t0, r.stderr[-2000:]


def startup_names(path: str) -> list[str]:
    """The entry symbols a cFE start-up script names (third field of each entry line): ES looks them up by
    name at run time, so the build's closed world must not take them as unreferenced (design.md 3.12)."""
    names = set()
    with open(path) as f:
        for line in f:
            line = line.split("!", 1)[0].strip()
            fields = [x.strip() for x in line.rstrip(";").split(",")]
            if len(fields) >= 3 and fields[2] and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", fields[2]):
                names.add(fields[2])
    return sorted(names)


def print_only_conversions(merged: dict) -> dict:
    """The conversions of an address to an integer that the reach summaries of the build accepted because the
    integer is only formatted by a printing function of the model (design.md 5): their count and sites. Also
    the conversions a printing function gets that were not accepted because of the format (a conversion that
    is not an integer one, a format that is not read, a buffer that is not only printed): `refused`, sites with
    the reason. Conversions formatted into a buffer that is only printed (a format function of the model, G3)
    are counted apart: `formatted`."""
    sites, refused, formatted = set(), set(), set()
    for mod, d in merged.items():
        for fn, params in (d.get("reach") or {}).items():
            for j, r in params.items():
                sites.update(r.get("printed") or [])
                refused.update(r.get("print_refused") or [])
                formatted.update(r.get("formatted") or [])
    return {"count": len(sites), "sites": sorted(sites),
            "formatted": {"count": len(formatted), "sites": sorted(formatted)},
            "refused": {"count": len(refused), "sites": sorted(refused)}}


def reach_limits(merged: dict) -> dict:
    """The limits of the build's symbol list (design.md 8): their values and, summed over the modules, how often
    each cut (summaries cut directly by reach_values, reach_widen, reach_calls; types cut at the type depth;
    initializers whose string scan was cut; typedef chains cut); and how many summaries are incomplete because of
    a limit, their own or a callee's (the summary's `limit`), or have lo and hi that depend on one
    (`lo_hi_partial`)."""
    values, hits = {}, collections.Counter()
    met = 0
    for mod, d in merged.items():
        lim = d.get("limits") or {}
        values.update(lim.get("values") or {})
        hits.update(lim.get("hits") or {})
        for fn, params in (d.get("reach") or {}).items():
            met += sum(1 for r in params.values() if r.get("limit") or r.get("lo_hi_partial"))
    return {"values": dict(sorted(values.items())), "hits": dict(sorted(hits.items())),
            "summaries_at_a_limit": met}


def build_symbols(extract: str, mods: list, target: str, work: str, jobs: int, startup: str | None = None,
                  apis: str | None = None):
    """The external definitions and references of every module, merged into one file
    {"modules": {name: {"defines", "references", "params", "reach", "varargs", "strings", "strings_cut", "limits"}},
     "names_outside_bitcode": [...]} (design.md 3.12, 5). Returns (path, per-module results)."""
    sym_dir = os.path.join(work, "symbols")
    os.makedirs(sym_dir, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(lambda m: list_one(extract, m, target, sym_dir, apis), mods))
    merged = {}
    for m in mods:
        p = os.path.join(sym_dir, m["name"] + ".json")
        if os.path.exists(p):
            with open(p) as f:
                d = json.load(f)
            merged[m["name"]] = {k: d[k] for k in ("defines", "references", "params", "reach", "varargs", "strings",
                                                   "strings_cut", "limits")
                                 if k in d}
    out = {"modules": merged}
    if startup:
        out["names_outside_bitcode"] = startup_names(startup)
    path = os.path.join(work, "build_symbols.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=0, sort_keys=True)
        f.write("\n")
    return path, results


def run_one(extract: str, apis: str, mod: dict, target: str, out_dir: str, extra: list[str]):
    out = os.path.join(out_dir, mod["name"] + ".json")
    cmd = [extract, "--module", mod["name"], "--apis", apis, "--in", os.path.join(target, mod["bitcode"]),
           "--out", out] + extra
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, text=True)
    return mod["name"], r.returncode, time.monotonic() - t0, r.stderr[-2000:]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extract", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--apis", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--no-closed-world", action="store_true",
                    help="do not list the build's symbols (each module keeps every external symbol open)")
    ap.add_argument("--startup", help="cFE start-up script whose entry symbols are looked up by name at run time")
    ap.add_argument("extra", nargs="*")
    a = ap.parse_args()

    with open(os.path.join(a.target, "modules.json")) as f:
        mods = json.load(f)["modules"]
    os.makedirs(a.out, exist_ok=True)
    work = os.path.dirname(os.path.abspath(a.out))
    t0 = time.monotonic()
    extra = list(a.extra)
    sym_results, sym_path = [], None
    if not a.no_closed_world:
        sym_path, sym_results = build_symbols(a.extract, mods, a.target, work, a.jobs, a.startup, a.apis)
        extra += ["--build-symbols", sym_path]
    sym_wall = time.monotonic() - t0
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = [ex.submit(run_one, a.extract, a.apis, m, a.target, a.out, extra) for m in mods]
        for fu in futs:
            results.append(fu.result())
    wall = time.monotonic() - t0
    failed = [r for r in results + sym_results if r[1] != 0]
    for name, rc, _, err in failed:
        print(f"FAILED {name} rc={rc}\n{err}", file=sys.stderr)

    per_family = collections.Counter()
    kinds = collections.Counter()
    classes = collections.Counter()
    classes_by_family = collections.defaultdict(collections.Counter)
    hits = collections.Counter()
    args_cut = collections.Counter()
    recorded_cuts = collections.Counter()
    call_guard_cuts = collections.Counter()
    store_guard_cuts = collections.Counter()
    rules = collections.Counter()
    type_rule = {"reads": 0, "sites": [], "copies": 0, "copy_sites": [], "discarded_pass_reads": 0,
                 "discarded_pass_sites": [], "discarded_pass_copies": 0, "discarded_pass_copy_sites": []}
    unplaced = {"writes": 0, "objects": [], "through_pointers_not_known": 0, "by_calls": 0,
                "byte_steps_over_objects": 0, "through_loaded_pointers": 0, "past_member": 0,
                "length_not_known": 0, "index_outside_array": 0, "moved_by_bytes": 0, "moved_pointers_stored": 0,
                "moved_pointer_store_sites": [], "moved_write_sites": []}
    n_args = 0
    params = None
    lim_values, lim_hits = {}, collections.Counter()  # the extractor's limits (params.limits), summed
    closed = {"modules_known": 0, "external_definitions": 0, "treated_as_internal": 0, "decided_by_it": [],
              "named_by_strings": []}
    for m in mods:
        p = os.path.join(a.out, m["name"] + ".json")
        if not os.path.exists(p):
            continue
        with open(p) as f:
            d = json.load(f)
        params = {k: v for k, v in d["params"].items()
                  if k in ("max_depth", "guard_depth", "max_alts", "max_nodes", "zero_run", "passes",
                           "indirect_target_rule")}
        params["member_extent_unsummarised"] = (d["params"].get("member_extent") or {}).get("unsummarised_rule")
        lim = d["params"].get("limits") or {}
        lim_values.update(lim.get("values") or {})
        lim_hits.update(lim.get("hits") or {})
        # counts of the copy and indirect-call rules (design.md 3.3), summed over the modules
        for k in ("copy_offset_lost", "deref_cells_generalised", "copy_rows_pinned", "api_out_key_at"):
            if k in d["params"]:
                rules[k] += d["params"][k]
        # views the declared type does not reconcile (design.md 3.12): placed by their byte distance, not placed
        for k2, v2 in (d["params"].get("views_not_reconciled") or {}).items():
            rules[f"views_not_reconciled.{k2}"] += v2
        for k, v in d["params"].get("indirect_calls", {}).items():
            if k == "unplaced_writes":
                # writes the analysis does not place (design.md 3.12): summed apart, with the objects they hit
                for k2 in ("writes", "through_pointers_not_known", "by_calls", "byte_steps_over_objects",
                           "through_loaded_pointers", "past_member", "length_not_known", "index_outside_array",
                           "moved_by_bytes", "moved_pointers_stored"):
                    unplaced[k2] += v.get(k2, 0)
                unplaced["objects"] += [f"{m['name']}:{o}" for o in sorted(v.get("objects") or {})]
                unplaced["moved_pointer_store_sites"] += v.get("moved_pointer_store_sites") or []
                unplaced["moved_write_sites"] += v.get("moved_write_sites") or []
                continue
            if isinstance(v, dict) and all(isinstance(v2, int) for v2 in v.values()):
                for k2, v2 in v.items():
                    rules[f"indirect_calls.{k}.{k2}"] += v2
            elif isinstance(v, (dict, list)):
                rules[f"indirect_calls.{k}"] += len(v)  # names (with their reasons): how many
            elif k != "index_passes":
                rules[f"indirect_calls.{k}"] += v
        tr = d["params"].get("type_rule") or {}
        for k2 in ("reads", "copies", "discarded_pass_reads", "discarded_pass_copies"):
            type_rule[k2] += tr.get(k2, 0)
        for k2 in ("sites", "copy_sites", "discarded_pass_sites", "discarded_pass_copy_sites"):
            type_rule[k2] += [f"{m['name']}:{s}" for s in tr.get(k2) or []]
        cw = d["params"].get("closed_world") or {}
        if cw.get("known"):
            closed["modules_known"] += 1
            closed["external_definitions"] += cw["external_definitions"]
            closed["treated_as_internal"] += cw["treated_as_internal"]
            closed["decided_by_it"] += [f"{m['name']}:{n}" for n in cw["decided_by_it"]]
            closed["named_by_strings"] += [f"{m['name']}:{n}" for n in cw.get("named_by_strings", [])]
        for k, v in d["params"]["bound_hits"].items():
            hits[k] += v
        for k, v in d["params"]["api_args_cut"].items():
            args_cut[k] += v
        # depth cuts in the arguments and guards of recorded calls (design.md 3.14)
        for k, v in (d["params"].get("recorded_call_cuts") or {}).items():
            recorded_cuts[k] += v
        # depth cuts in the guards of calls of functions of the module and of the stores they read (design.md 3.10)
        for k, v in (d["params"].get("call_guard_cuts") or {}).items():
            call_guard_cuts[k] += v
        for k, v in (d["params"].get("store_guard_cuts") or {}).items():
            store_guard_cuts[k] += v
        n_args += d["params"]["api_args"]
        for c in d["api_calls"]:
            fam = family(c["api"])
            per_family[fam] += 1
            for arg in c["args"]:
                if arg["role"] != "key":
                    continue
                kinds[key_kind(arg["value"])] += 1
                kc = key_class(arg["value"])
                classes[kc] += 1
                classes_by_family[fam][kc] += 1
    summary = {
        "modules": len(mods),
        "failed": [r[0] for r in failed],
        "wall_seconds": round(wall, 2),
        "cpu_seconds_sum": round(sum(r[2] for r in results), 2),
        "slowest": sorted(([r[0], round(r[2], 2)] for r in results), key=lambda x: -x[1])[:5],
        "params": params,
        "api_calls_per_family": dict(sorted(per_family.items())),
        "key_arg_top_kind": dict(kinds.most_common()),
        "key_arg_class": dict(classes.most_common()),
        "key_arg_class_per_family": {k: dict(v.most_common()) for k, v in sorted(classes_by_family.items())},
        "bound_hits": dict(hits),
        "api_args": n_args,
        "api_args_cut": dict(args_cut),
        "recorded_call_cuts": dict(recorded_cuts),
        "call_guard_cuts": dict(call_guard_cuts),
        "store_guard_cuts": dict(store_guard_cuts),
        "rule_counts": dict(sorted(rules.items())),
        # reads at addresses not placed taken, by C's type rule, not to read an address held as a pointer
        # (design.md 5): in the decisions on the indexes used, and on the indexes set aside
        "type_rule": type_rule,
        # writes the analysis does not place (design.md 3.12)
        "unplaced_writes": unplaced,
        # the build's own symbol information (design.md 3.12): where it came from and what it decided
        "closed_world": None if sym_path is None else dict(
            closed, build_modules=len(mods), list_seconds=round(sym_wall, 2),
            build_symbols_sha256=hashlib.sha256(open(sym_path, "rb").read()).hexdigest()),
        # conversions of an address to an integer that is only printed, accepted by the summaries (design.md 5)
        "print_only_conversions": None if sym_path is None else print_only_conversions(
            json.load(open(sym_path))["modules"]),
        # the limits of the extraction (params.limits of every module) and how often each cut, summed (design.md 8)
        "limits": {"values": dict(sorted(lim_values.items())),
                   "hits": {k: lim_hits.get(k, 0) for k in sorted(lim_values)}},
        # the limits of the build's symbol list (reach summaries, string scan) and how often they were met
        "reach_limits": None if sym_path is None else reach_limits(json.load(open(sym_path))["modules"]),
    }
    with open(os.path.join(os.path.dirname(os.path.abspath(a.out)), "extract_run.json"), "w") as f:
        json.dump(summary, f, indent=1)
        f.write("\n")
    json.dump(summary, sys.stdout, indent=1)
    print()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
