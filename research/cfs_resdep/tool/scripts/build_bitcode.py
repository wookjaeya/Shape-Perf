#!/usr/bin/env python3
"""Build per-module LLVM bitcode for a pinned cFS build tree.

Input : the compile database that the cFS build itself writes
        (<build>/native/default_<cpu>/compile_commands.json).
Output: <out>/bc/<module>.bc            one linked module per build target
        <out>/bc/tables/<table>.bc      one module per table image source
        <out>/modules.json              manifest (sources, kind, sha256)

Every flight translation unit is recompiled with clang using the flags
recorded in the compile database. Only four kinds of change are made to a
recorded command, and all four are written to the manifest:
  * the compiler is replaced by clang;
  * warning options (-W..., -pedantic) are dropped and -w is added;
  * the output options are replaced by: -c -emit-llvm -g -O0
    -Xclang -disable-O0-optnone;
  * -ffile-prefix-map=<cfs-dir>=. is added, so that file names inside the
    bitcode are relative to the bundle root and the bitcode does not depend
    on where the bundle was checked out.
Test code, stubs and header checks are not flight code and are skipped by
the path rules in classify().

Nothing is written inside the cFS tree.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

SKIP_PATH_PARTS = (
    "/unit-test/", "/unit-tests/", "/unit-test-coverage/", "/ut-coverage/",
    "/ut-stubs/", "/ut_assert/", "/tests/", "/cfe_testcase/", "/cfe_assert/",
    "/ut-adaptor", "/ut_", "/eds/", "/tools/",
)
SKIP_TARGET_RE = re.compile(
    r"(_headercheck$|^MODULE\d+$|-test$|^ut[-_]|coverage|testrunner|_UT$|^psp-ut-)"
)


def target_of(entry: dict) -> str:
    out = entry.get("output", "")
    if not out:
        m = re.search(r"\s-o\s+(\S+)", entry.get("command", ""))
        out = m.group(1) if m else ""
    m = re.search(r"CMakeFiles/([^/]+?)\.dir/", out)
    return m.group(1) if m else "?"


def classify(rel_src: str, target: str, rel_dir: str):
    """Return (module_name, kind) or None when the unit is not flight code."""
    probe = "/" + rel_src + "/"
    probe_dir = "/" + rel_dir + "/"
    if SKIP_TARGET_RE.search(target):
        return None
    for part in SKIP_PATH_PARTS:
        if part in probe or part in probe_dir:
            return None
    if target.startswith("tblobj_"):
        stem = os.path.splitext(os.path.basename(rel_src))[0]
        return ("tables/" + stem, "table")
    if rel_src.startswith("apps/"):
        return (target, "app")
    if rel_src.startswith("libs/"):
        return (target, "lib")
    if rel_src.startswith("cfe/modules/"):
        return (target, "core")
    if rel_src.startswith("osal/"):
        return (target, "osal")
    if rel_src.startswith("psp/"):
        return (target, "psp")
    # generated sources of the build tree (configuration tables, version tables)
    return (target, "generated")


def clang_command(entry: dict, clang: str, out_bc: str, cfs: str):
    args = shlex.split(entry["command"]) if "command" in entry else list(entry["arguments"])
    kept = []
    skip = False
    for a in args[1:]:
        if skip:
            skip = False
            continue
        if a == "-o":
            skip = True
            continue
        if a == "-c" or a.startswith("-W") or a in ("-pedantic", "-pedantic-errors"):
            continue
        kept.append(a)
    return [clang] + kept + [
        "-w", "-c", "-emit-llvm", "-g", "-O0", "-Xclang", "-disable-O0-optnone",
        "-ffile-prefix-map=" + cfs + "=.", "-o", out_bc,
    ]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cfs-dir", required=True, help="root of the cFS bundle checkout")
    ap.add_argument("--build-dir", required=True, help="arch build dir holding compile_commands.json")
    ap.add_argument("--out", required=True, help="output directory (outside the repository)")
    ap.add_argument("--clang", default="clang-18")
    ap.add_argument("--llvm-link", default="llvm-link-18")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()

    cfs = os.path.realpath(a.cfs_dir)
    build = os.path.realpath(a.build_dir)
    out = os.path.realpath(a.out)
    with open(os.path.join(build, "compile_commands.json")) as f:
        db = json.load(f)

    units = {}      # (module, src) -> (entry, kind)
    skipped = 0
    for e in db:
        src = os.path.realpath(e["file"])
        rel_src = os.path.relpath(src, cfs) if src.startswith(cfs + os.sep) else src
        if rel_src.startswith("build") or not src.startswith(cfs + os.sep):
            rel_src = os.path.relpath(src, cfs)
        rel_dir = os.path.relpath(os.path.realpath(e["directory"]), build)
        c = classify(rel_src, target_of(e), rel_dir)
        if c is None:
            skipped += 1
            continue
        units.setdefault((c[0], rel_src), (e, c[1]))

    os.makedirs(os.path.join(out, "obj"), exist_ok=True)
    os.makedirs(os.path.join(out, "bc", "tables"), exist_ok=True)

    def compile_one(item):
        (module, rel_src), (entry, kind) = item
        tag = hashlib.sha256((module + "\0" + rel_src).encode()).hexdigest()[:16]
        obj = os.path.join(out, "obj", tag + ".bc")
        cmd = clang_command(entry, a.clang, obj, cfs)
        r = subprocess.run(cmd, cwd=entry["directory"], capture_output=True, text=True)
        return module, rel_src, kind, obj, r.returncode, r.stderr[-2000:]

    results = []
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        for res in ex.map(compile_one, sorted(units.items())):
            results.append(res)

    failed = [(m, s, err) for (m, s, k, o, rc, err) in results if rc != 0]
    modules = {}
    for (m, s, k, o, rc, err) in results:
        if rc != 0:
            continue
        mod = modules.setdefault(m, {"name": m, "kind": k, "sources": [], "objs": []})
        mod["sources"].append(s)
        mod["objs"].append(o)

    manifest = {
        "cfs_dir": cfs,
        "build_dir": build,
        "clang": subprocess.run([a.clang, "--version"], capture_output=True, text=True).stdout.splitlines()[0],
        "flag_policy": "compiler replaced by clang; -W*/-pedantic dropped, -w added; "
                       "output replaced by -c -emit-llvm -g -O0 -Xclang -disable-O0-optnone; "
                       "-ffile-prefix-map=<cfs-dir>=. added",
        "compile_db_entries": len(db),
        "units_skipped_as_non_flight": skipped,
        "units_compiled": len(results) - len(failed),
        "units_failed": [{"module": m, "source": s, "stderr_tail": err} for (m, s, err) in failed],
        "modules": [],
    }
    for name in sorted(modules):
        mod = modules[name]
        dst = os.path.join(out, "bc", name + ".bc")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        r = subprocess.run([a.llvm_link, "-o", dst] + sorted(mod["objs"]), capture_output=True, text=True)
        entry = {"name": name, "kind": mod["kind"], "sources": sorted(mod["sources"])}
        if r.returncode != 0:
            entry["link_error"] = r.stderr[-2000:]
        else:
            entry["bitcode"] = os.path.relpath(dst, out)
            entry["sha256"] = sha256(dst)
        manifest["modules"].append(entry)

    with open(os.path.join(out, "modules.json"), "w") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
        f.write("\n")

    kinds = {}
    for m in manifest["modules"]:
        kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
    print(f"compiled {manifest['units_compiled']} units, failed {len(failed)}, "
          f"skipped {skipped}; modules by kind: {kinds}")
    link_errors = [m["name"] for m in manifest["modules"] if "link_error" in m]
    if link_errors:
        print("link errors:", link_errors)
    return 1 if failed or link_errors else 0


if __name__ == "__main__":
    sys.exit(main())
