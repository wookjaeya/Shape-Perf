#!/usr/bin/env python3
"""Per-module LLVM bitcode of an old cFE build made with its own make files (cFE 6.x).

  build_bitcode_make.py --target-yaml targets/<name>/target.yaml --cfs DIR --compile-db FILE --out DIR

The compile database lists the compile lines that the make build ran (one entry per translation unit, with
`directory`, `file` and `command`). Every unit is recompiled with clang by the same rule as build_bitcode.py
(clang_command: compiler replaced by clang; -W*/-pedantic dropped, -w added; output replaced by -c -emit-llvm -g
-O0 -Xclang -disable-O0-optnone; -ffile-prefix-map=<cfs>=. added), so file names inside the bitcode are relative
to the source tree. A make build has no CMake target names: the module of a unit is given by its build directory
in the target description:

  make_modules:
    build/cpu1/cfe/es: {name: es, kind: core}
    ...

A unit whose build directory is not listed is an error. The units of one module are linked with llvm-link.
`clang_extra_flags` in the description (a list) is added to every compile line and written to the manifest; it is
for diagnostics that clang makes errors and the release compiler only warns about (e.g. incompatible function
pointer types in cFE 6.4.1, which gcc 13 builds).
Writes <out>/bc/<module>.bc and <out>/modules.json (same form as build_bitcode.py). Nothing is written inside
the source tree.
"""
import argparse
import concurrent.futures as cf
import json
import os
import subprocess
import sys

import yaml

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_bitcode import clang_command, sha256  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-yaml", required=True)
    ap.add_argument("--cfs", required=True, help="root of the source tree the compile lines name")
    ap.add_argument("--compile-db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clang", default="clang-18")
    ap.add_argument("--llvm-link", default="llvm-link-18")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = ap.parse_args(argv)
    with open(a.target_yaml) as f:
        desc = yaml.safe_load(f)
    mods_desc = desc.get("make_modules") or {}
    extra = [str(x) for x in desc.get("clang_extra_flags") or []]
    cfs = os.path.realpath(a.cfs)
    with open(a.compile_db) as f:
        entries = json.load(f)
    out = os.path.realpath(a.out)
    os.makedirs(os.path.join(out, "obj"), exist_ok=True)
    modules, work, unknown = {}, [], []
    for i, e in enumerate(entries):
        rel_dir = os.path.relpath(os.path.realpath(e["directory"]), cfs)
        m = mods_desc.get(rel_dir)
        if m is None:
            unknown.append(rel_dir)
            continue
        src = os.path.relpath(os.path.realpath(os.path.join(e["directory"], e["file"])), cfs)
        bc = os.path.join(out, "obj", m["name"], "%03d_%s.bc" % (i, os.path.splitext(os.path.basename(src))[0]))
        os.makedirs(os.path.dirname(bc), exist_ok=True)
        mod = modules.setdefault(m["name"], {"name": m["name"], "kind": m["kind"], "sources": [], "objs": []})
        mod["sources"].append(src)
        mod["objs"].append(bc)
        work.append((e, bc))
    if unknown:
        print("build directories not in make_modules:", sorted(set(unknown)), file=sys.stderr)
        return 2

    def compile_one(item):
        e, bc = item
        cmd = clang_command(e, a.clang, bc, cfs)
        cmd = cmd[:-2] + extra + cmd[-2:]
        r = subprocess.run(cmd, cwd=e["directory"], capture_output=True, text=True)
        return e["file"], r.returncode, r.stderr[-2000:]

    failed = []
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for src, rc, err in ex.map(compile_one, work):
            if rc != 0:
                failed.append({"file": os.path.relpath(src, cfs) if os.path.isabs(src) else src, "stderr": err})
    manifest = {
        "target": desc.get("name"), "cfs_dir": cfs, "build_dir": cfs, "compile_db_entries": len(entries),
        "units_compiled": len(work) - len(failed), "units_failed": failed,
        "clang": subprocess.run([a.clang, "--version"], capture_output=True, text=True).stdout.splitlines()[0],
        "flag_policy": "compiler replaced by clang; -W*/-pedantic dropped, -w added; output replaced by -c "
                       "-emit-llvm -g -O0 -Xclang -disable-O0-optnone; -ffile-prefix-map=<cfs-dir>=. added"
                       + ("; added: " + " ".join(extra) if extra else ""),
        "build_system": "make (module of a unit from its build directory, target description make_modules)",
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
    print(f"compiled {manifest['units_compiled']} units, failed {len(failed)}; modules by kind: {kinds}")
    for fl in failed:
        print("FAILED", fl["file"], fl["stderr"][-300:], file=sys.stderr)
    link_errors = [m["name"] for m in manifest["modules"] if "link_error" in m]
    if link_errors:
        print("link errors:", link_errors)
    return 1 if failed or link_errors else 0


if __name__ == "__main__":
    sys.exit(main())
