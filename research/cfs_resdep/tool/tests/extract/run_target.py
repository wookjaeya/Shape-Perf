#!/usr/bin/env python3
"""Run resdep-extract over every module of a target and summarise the facts.

usage: run_target.py --extract <resdep-extract> --target <dir with modules.json>
                     --apis <apis.json> --out <facts dir> [--jobs N] [-- extra extractor args]

Writes <facts dir>/<module>.json for every module of modules.json and
<facts dir>/../extract_run.json with the run time of every module, the
parameters and a summary (API call sites per family, top-level kind of key
arguments, bound hits). Exits non-zero when a module fails.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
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
    ap.add_argument("extra", nargs="*")
    a = ap.parse_args()

    with open(os.path.join(a.target, "modules.json")) as f:
        mods = json.load(f)["modules"]
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = [ex.submit(run_one, a.extract, a.apis, m, a.target, a.out, a.extra) for m in mods]
        for fu in futs:
            results.append(fu.result())
    wall = time.monotonic() - t0
    failed = [r for r in results if r[1] != 0]
    for name, rc, _, err in failed:
        print(f"FAILED {name} rc={rc}\n{err}", file=sys.stderr)

    per_family = collections.Counter()
    kinds = collections.Counter()
    classes = collections.Counter()
    classes_by_family = collections.defaultdict(collections.Counter)
    hits = collections.Counter()
    args_cut = collections.Counter()
    rules = collections.Counter()
    n_args = 0
    params = None
    for m in mods:
        p = os.path.join(a.out, m["name"] + ".json")
        if not os.path.exists(p):
            continue
        with open(p) as f:
            d = json.load(f)
        params = {k: v for k, v in d["params"].items()
                  if k in ("max_depth", "guard_depth", "max_alts", "max_nodes", "zero_run", "passes",
                           "indirect_target_rule")}
        # counts of the copy and indirect-call rules (design.md 3.3), summed over the modules
        for k in ("copy_offset_lost", "deref_cells_generalised"):
            if k in d["params"]:
                rules[k] += d["params"][k]
        for k, v in d["params"].get("indirect_calls", {}).items():
            if isinstance(v, dict):
                for k2, v2 in v.items():
                    rules[f"indirect_calls.{k}.{k2}"] += v2
            elif k != "index_passes":
                rules[f"indirect_calls.{k}"] += v
        for k, v in d["params"]["bound_hits"].items():
            hits[k] += v
        for k, v in d["params"]["api_args_cut"].items():
            args_cut[k] += v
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
        "rule_counts": dict(sorted(rules.items())),
    }
    with open(os.path.join(os.path.dirname(os.path.abspath(a.out)), "extract_run.json"), "w") as f:
        json.dump(summary, f, indent=1)
        f.write("\n")
    json.dump(summary, sys.stdout, indent=1)
    print()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
