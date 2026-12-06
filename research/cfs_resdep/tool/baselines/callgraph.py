#!/usr/bin/env python3
"""Call graph baseline: module-level static dependency graph.

For every module of modules.json, llvm-nm lists the global symbols the
module's bitcode defines and the symbols it leaves undefined. Every undefined
symbol is resolved to the module(s) that define it. The result is the graph a
structural dependency analysis sees: edges referencing module -> defining
module, labelled with the symbols, split into function and data symbols.

Symbol letters (llvm-nm on bitcode): T/W defined function, D/B/R/C/V/G/S
defined data, lower case = local (not linkable), U/w/v undefined.

Outputs (in --out):
  callgraph.jsonl          one relation per (referencing module, defining module, symbol)
                           provider = defining module, consumer = referencing module,
                           resource.type = function | data, resource.key = symbol
  callgraph_summary.json   aggregated module edges, application-to-application edges,
                           symbols without a defining module, symbols with several
                           defining modules, run time
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections import defaultdict

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blcommon as bl  # noqa: E402

FUNCTION_DEF = set("TW")
DATA_DEF = set("DBRCVGS")
UNDEF = set("Uwv")


def parse_nm(text: str):
    """(defined {name: letter}, undefined {name}) from llvm-nm default output."""
    defined = {}
    undefined = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            letter, name = parts[1], parts[2]
        elif len(parts) == 2:
            letter, name = parts[0], parts[1]
        else:
            continue
        if len(letter) != 1:
            continue
        if letter in UNDEF:
            undefined.add(name)
        elif letter in FUNCTION_DEF or letter in DATA_DEF:
            defined[name] = letter
        # lower-case letters other than w/v are local symbols: not linkable
    return defined, undefined


def run_nm(nm: str, path: str) -> str:
    return subprocess.run([nm, path], check=True, capture_output=True, text=True).stdout


def build(target: bl.Target, nm: str = "llvm-nm-18", examples: int = 10):
    timer = bl.Timer()
    defs = {}          # module -> {symbol: letter}
    undefs = {}        # module -> set(symbol)
    missing_bitcode = []
    for m in target.modules:
        path = os.path.join(target.target_dir, m["bitcode"])
        if not os.path.exists(path):
            missing_bitcode.append(m["name"])
            continue
        d, u = parse_nm(run_nm(nm, path))
        defs[m["name"]] = d
        undefs[m["name"]] = u

    definers = defaultdict(list)    # symbol -> [module]
    for mod, d in defs.items():
        for sym, letter in d.items():
            definers[sym].append(mod)

    relations = []
    edges = {}                       # (from, to) -> {"function": set, "data": set}
    external = defaultdict(list)     # symbol -> [referencing modules]
    ambiguous = {}                   # symbol -> [defining modules]
    for mod in sorted(undefs):
        for sym in sorted(undefs[mod]):
            ds = [x for x in definers.get(sym, []) if x != mod]
            if not ds:
                external[sym].append(mod)
                continue
            if len(ds) > 1:
                ambiguous[sym] = sorted(ds)
            for p in sorted(ds):
                letter = defs[p][sym]
                kind = "function" if letter in FUNCTION_DEF else "data"
                note = "" if len(ds) == 1 else "symbol defined in %d modules: %s" % (len(ds), ",".join(sorted(ds)))
                relations.append(bl.relation(
                    "callgraph",
                    bl.site(p, None, None, kind=bl.kind_of(target, p)),
                    bl.site(mod, None, None, kind=bl.kind_of(target, mod)),
                    kind, sym, note))
                e = edges.setdefault((mod, p), {"function": set(), "data": set()})
                e[kind].add(sym)

    edge_list = []
    for (a, b), e in sorted(edges.items()):
        edge_list.append({"from": a, "to": b,
                          "from_kind": bl.kind_of(target, a), "to_kind": bl.kind_of(target, b),
                          "functions": sorted(e["function"]), "data": sorted(e["data"])})
    by_kind = defaultdict(int)
    for e in edge_list:
        by_kind["%s->%s" % (e["from_kind"], e["to_kind"])] += 1
    app_app = [e for e in edge_list if e["from_kind"] == "app" and e["to_kind"] == "app"]
    ext_sorted = sorted(external.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    summary = {
        "baseline": "callgraph",
        "tool": nm,
        "parameters": {"examples": examples},
        "modules": len(target.modules),
        "modules_without_bitcode": missing_bitcode,
        "defined_global_symbols": sum(len(d) for d in defs.values()),
        "undefined_references": sum(len(u) for u in undefs.values()),
        "relations": len(relations),
        "relations_by_type": {
            "function": sum(1 for r in relations if r["resource"]["type"] == "function"),
            "data": sum(1 for r in relations if r["resource"]["type"] == "data"),
        },
        "edges": len(edge_list),
        "edges_by_kind": dict(sorted(by_kind.items())),
        "app_app_edges": [{"from": e["from"], "to": e["to"], "functions": e["functions"],
                           "data": e["data"]} for e in app_app],
        "external_symbols": {
            "count": len(external),
            "references": sum(len(v) for v in external.values()),
            "examples": [{"symbol": s, "modules": len(v)} for s, v in ext_sorted[:examples]],
        },
        "ambiguous_symbols": {
            "count": len(ambiguous),
            "examples": [{"symbol": s, "modules": v} for s, v in sorted(ambiguous.items())[:examples]],
        },
        "elapsed_s": timer.elapsed(),
        "edge_list": edge_list,
    }
    return relations, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-dir", default=bl.default_target_dir(), help="holds modules.json and bc/")
    ap.add_argument("--out", default=bl.default_out_dir())
    ap.add_argument("--nm", default="llvm-nm-18")
    ap.add_argument("--examples", type=int, default=10, help="examples kept per summary list")
    args = ap.parse_args(argv)
    target = bl.Target(args.target_dir)
    relations, summary = build(target, args.nm, args.examples)
    bl.write_jsonl(os.path.join(args.out, "callgraph.jsonl"), relations)
    bl.write_json(os.path.join(args.out, "callgraph_summary.json"), summary)
    print_summary(summary)
    return 0


def print_summary(s: dict) -> None:
    print("callgraph: %d modules, %d relations (function %d, data %d), %d module edges, %.2fs" % (
        s["modules"], s["relations"], s["relations_by_type"]["function"], s["relations_by_type"]["data"],
        s["edges"], s["elapsed_s"]))
    for k, v in s["edges_by_kind"].items():
        print("  edges %-16s %d" % (k, v))
    print("  application-to-application edges: %d" % len(s["app_app_edges"]))
    for e in s["app_app_edges"]:
        print("    %s -> %s  functions=%d data=%d" % (e["from"], e["to"], len(e["functions"]), len(e["data"])))
    print("  symbols without a defining module: %d (%d references)" % (
        s["external_symbols"]["count"], s["external_symbols"]["references"]))
    print("  symbols with several defining modules: %d" % s["ambiguous_symbols"]["count"])


if __name__ == "__main__":
    sys.exit(main())
