#!/usr/bin/env python3
"""Run the three baselines on one target and write a run record.

  run_baselines.py [--target-dir T] [--startup S] [--out O]

Writes the outputs of callgraph.py, apistring.py and sbgraph.py into --out,
plus baselines_run.json (inputs with sha256, parameters, counts, run times).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apistring  # noqa: E402
import blcommon as bl  # noqa: E402
import callgraph  # noqa: E402
import sbgraph  # noqa: E402


def sha256(path: str) -> str | None:
    if not path or not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tool_version(cmd: str) -> str:
    try:
        out = subprocess.run([cmd, "--version"], capture_output=True, text=True).stdout
        return " ".join(out.split()[:6])
    except OSError:
        return "not found"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-dir", default=bl.default_target_dir())
    ap.add_argument("--startup", default=bl.default_startup_script())
    ap.add_argument("--cfs-dir", default=None)
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--out", default=bl.default_out_dir())
    ap.add_argument("--nm", default="llvm-nm-18")
    ap.add_argument("--examples", type=int, default=5)
    args = ap.parse_args(argv)

    timer = bl.Timer()
    target = bl.Target(args.target_dir, args.startup, args.cfs_dir, args.build_dir)
    out = args.out

    cg_rels, cg_sum = callgraph.build(target, args.nm, max(args.examples, 10))
    bl.write_jsonl(os.path.join(out, "callgraph.jsonl"), cg_rels)
    bl.write_json(os.path.join(out, "callgraph_summary.json"), cg_sum)
    callgraph.print_summary(cg_sum)

    as_rels, as_sites, as_sum = apistring.build(target, args.examples)
    bl.write_jsonl(os.path.join(out, "apistring.jsonl"), as_rels)
    bl.write_jsonl(os.path.join(out, "apistring_sites.jsonl"), as_sites)
    bl.write_json(os.path.join(out, "apistring_summary.json"), as_sum)
    apistring.print_summary(as_sum)

    sb_rels, sb_trels, sb_sites, sb_sum = sbgraph.build(target, args.examples)
    bl.write_jsonl(os.path.join(out, "sbgraph.jsonl"), sb_rels)
    bl.write_jsonl(os.path.join(out, "sbgraph_tables.jsonl"), sb_trels)
    bl.write_jsonl(os.path.join(out, "sbgraph_sites.jsonl"), sb_sites)
    bl.write_json(os.path.join(out, "sbgraph_summary.json"), sb_sum)
    sbgraph.print_summary(sb_sum)

    compile_db = os.path.join(target.build_dir, "compile_commands.json")
    record = {
        "inputs": {
            "modules_json": {"path": os.path.join(target.target_dir, "modules.json"),
                             "sha256": sha256(os.path.join(target.target_dir, "modules.json"))},
            "compile_db": {"path": compile_db, "sha256": sha256(compile_db)},
            "startup_script": {"path": args.startup, "sha256": sha256(args.startup)},
            "cfs_dir": target.cfs_dir,
        },
        "tools": {"nm": tool_version(args.nm), "python": sys.version.split()[0]},
        "parameters": {"examples": args.examples},
        "counts": {
            "callgraph": {"relations": cg_sum["relations"], "edges": cg_sum["edges"],
                          "app_app_edges": len(cg_sum["app_app_edges"])},
            "apistring": {"relations": as_sum["relations"], "call_sites": as_sum["call_sites"],
                          "unresolved": as_sum["call_sites_unresolved"]},
            "sbgraph": {"relations": sb_sum["calls"]["relations"], "table_relations": sb_sum["tables"]["relations"],
                        "unresolved": sb_sum["sites_unresolved"]},
        },
        "seconds": {"callgraph": cg_sum["elapsed_s"], "apistring": as_sum["elapsed_s"],
                    "sbgraph": sb_sum["elapsed_s"], "total": timer.elapsed()},
    }
    bl.write_json(os.path.join(out, "baselines_run.json"), record)
    print("total %.2fs; outputs in %s" % (record["seconds"]["total"], out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
