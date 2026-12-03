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

A build whose shape differs from the bundle's own sample build is described
by data, not by code: --target-yaml names a target description whose
`bitcode:` mapping may hold

  cpus: [a, b]          cpu names that share this arch build directory
  cpu: a                the cpu whose image is analysed; units that belong to
                        another cpu (its table images, its core executable)
                        are skipped and counted
  table_target: REGEX   how this cFE names the build target of a table image.
                        {cpus} is replaced by the alternation of the cpu names
                        and {stem} by the source file name without extension;
                        the named group `cpu` gives the cpu of the image
                        and is required when cpus are listed. The cpu names
                        are tried longest first. Without table_target the
                        rule is the prefix "tblobj_".
  table_output: TEXT    a file that the table rule of this cFE writes for
                        every table image, relative to the build directory
                        of the unit; {target} and {stem} are replaced. With
                        it a unit is a table image only when the target name
                        matches table_target and that file exists, so an
                        application whose target name happens to match is
                        not taken for a table.
  source_roots: {NAME: text}
                        source trees outside the bundle root. Each is given
                        on the command line as --root NAME=DIR and is named
                        NAME/... inside the bitcode (-ffile-prefix-map), so
                        the bitcode does not depend on where the trees are.
                        A unit of such a tree is an "app" when the cFE build
                        placed it under apps/<name> of the arch build
                        directory, a "table" by the rule above, and
                        "generated" otherwise.
  module_members: {MODULE: [TARGET, ...]}
                        build targets whose objects the build links into one
                        loadable module. Checked against the link command the
                        build wrote (CMakeFiles/<MODULE>.dir/link.txt).
  prebuilt_modules: [{name: N, ...}]
                        modules the startup script loads that this build tree
                        does not compile. They must have no unit in the
                        compile database and are recorded as not analysed.

Without --target-yaml nothing of this applies and the output is the same as
before these options existed.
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
MODULE_SUFFIXES = (".so", ".o", ".obj", ".elf")
ROOT_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class DescriptionError(Exception):
    pass


def target_of(entry: dict) -> str:
    out = entry.get("output", "")
    if not out:
        m = re.search(r"\s-o\s+(\S+)", entry.get("command", ""))
        out = m.group(1) if m else ""
    m = re.search(r"CMakeFiles/([^/]+?)\.dir/", out)
    return m.group(1) if m else "?"


def table_cpu(target: str, rel_src: str, desc: dict | None, build: str | None = None, rel_dir: str | None = None):
    """(is_table, cpu or None) of a build target under the table rule of the description.

    With `table_output` in the description and the build directory given, the target name is not enough: the
    file that the table rule writes must exist under the build directory of the unit.
    """
    if not desc or not desc.get("table_target"):
        return (target.startswith("tblobj_"), None)
    stem = os.path.splitext(os.path.basename(rel_src))[0]
    # longest name first: with cpus a and a_b, the target a_b_x_tbl is of cpu a_b when it can be
    names = sorted(desc.get("cpus") or [], key=lambda c: (-len(c), c))
    cpus = "|".join(re.escape(c) for c in names) or r"[^_]+"
    pat = desc["table_target"].replace("{cpus}", cpus).replace("{stem}", re.escape(stem))
    m = re.match(pat, target)
    if not m:
        return (False, None)
    if desc.get("table_output") and build is not None and rel_dir is not None:
        made = desc["table_output"].replace("{target}", target).replace("{stem}", stem)
        if not os.path.isfile(os.path.join(build, rel_dir, made)):
            return (False, None)
    return (True, m.groupdict().get("cpu"))


def unit_cpu(target: str, rel_src: str, rel_dir: str, desc: dict | None, build: str | None = None):
    """The cpu a unit belongs to, or None when it is built once for every cpu of the arch directory.

    A table image belongs to the cpu its target names; the units of <arch>/<cpu> (the core
    executable of that cpu) belong to that cpu.
    """
    if not desc or not desc.get("cpus"):
        return None
    is_table, cpu = table_cpu(target, rel_src, desc, build, rel_dir)
    if is_table and cpu:
        return cpu
    top = rel_dir.split(os.sep)[0]
    return top if top in desc["cpus"] else None


def classify(rel_src: str, target: str, rel_dir: str, desc: dict | None = None, outside: bool = False,
             build: str | None = None):
    """Return (module_name, kind) or None when the unit is not flight code.

    rel_src is relative to the bundle root, or NAME/... for a unit of a declared source root
    (then outside is True). build is the arch build directory (for the table_output check).
    """
    probe = "/" + rel_src + "/"
    probe_dir = "/" + rel_dir + "/"
    if SKIP_TARGET_RE.search(target):
        return None
    for part in SKIP_PATH_PARTS:
        if part in probe or part in probe_dir:
            return None
    if table_cpu(target, rel_src, desc, build, rel_dir)[0]:
        stem = os.path.splitext(os.path.basename(rel_src))[0]
        return ("tables/" + stem, "table")
    if outside:
        # the cFE arch build puts every application and library module under apps/<name>
        if rel_dir.split(os.sep)[0] == "apps":
            return (target, "app")
        return (target, "generated")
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


def table_units_problems(units) -> list:
    """Problems of the table units: two units that would be one table module. `units` is the mapping
    (module, unit name) -> (entry, kind, path); one table image has one source."""
    by_module = {}
    for (module, name), (_e, kind, _rel) in units.items():
        if kind == "table":
            by_module.setdefault(module, []).append(name)
    return [f"table module {m}: {len(names)} units map to it ({sorted(names)}); a table image has one source "
            f"(tables of several cpus are kept apart by the cpu of table_target)"
            for m, names in sorted(by_module.items()) if len(names) > 1]


def clang_command(entry: dict, clang: str, out_bc: str, cfs: str, extra_maps=()):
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
    maps = ["-ffile-prefix-map=" + cfs + "=."]
    maps += ["-ffile-prefix-map=" + d + "=./" + name for (d, name) in extra_maps]
    return [clang] + kept + [
        "-w", "-c", "-emit-llvm", "-g", "-O0", "-Xclang", "-disable-O0-optnone",
    ] + maps + ["-o", out_bc]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def under(path: str, root: str) -> bool:
    return path == root or path.startswith(root + os.sep)


def check_table_rule(desc: dict, path: str = "target description") -> None:
    """The table rule of a description is usable: a regular expression that names the cpu of an image when
    several cpus share the build directory."""
    if desc.get("table_output") is not None and not desc.get("table_target"):
        raise DescriptionError(f"{path}: table_output needs table_target")
    if desc.get("table_output") is not None and (not isinstance(desc["table_output"], str)
                                                  or os.path.isabs(desc["table_output"])):
        raise DescriptionError(f"{path}: table_output is a path relative to the build directory of the unit")
    if not desc.get("table_target"):
        return
    try:
        pat = re.compile(desc["table_target"].replace("{cpus}", "x").replace("{stem}", "x"))
    except re.error as e:
        raise DescriptionError(f"{path}: table_target is not a regular expression: {e}")
    if desc.get("cpus") and "cpu" not in pat.groupindex:
        raise DescriptionError(f"{path}: table_target has no named group `cpu`, and cpus {desc['cpus']} are "
                               f"listed: the table images of the cpus could not be kept apart")


def load_description(path: str) -> dict:
    """The `bitcode:` mapping of a target description, with the path of the startup script copy."""
    import yaml
    with open(path) as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("bitcode"), dict):
        raise DescriptionError(f"{path}: no 'bitcode' mapping")
    b = doc["bitcode"]
    desc = {
        "name": doc.get("name"),
        "cpus": list(b.get("cpus") or []),
        "cpu": b.get("cpu"),
        "table_target": b.get("table_target"),
        "table_output": b.get("table_output"),
        "source_roots": dict(b.get("source_roots") or {}),
        "module_members": {k: list(v) for k, v in (b.get("module_members") or {}).items()},
        "prebuilt_modules": list(b.get("prebuilt_modules") or []),
        "startup": None,
    }
    for name in desc["source_roots"]:
        if not ROOT_NAME_RE.match(name):
            raise DescriptionError(f"{path}: source root name {name!r} is not an identifier")
    check_table_rule(desc, path)
    for p in desc["prebuilt_modules"]:
        if not isinstance(p, dict) or not p.get("name"):
            raise DescriptionError(f"{path}: every prebuilt_modules item needs a name")
    seen = {}
    for module, members in desc["module_members"].items():
        for t in members:
            if t in seen:
                raise DescriptionError(f"{path}: build target {t!r} is a member of {seen[t]!r} and {module!r}")
            seen[t] = module
    s = doc.get("startup_script")
    if isinstance(s, dict) and s.get("copy"):
        desc["startup"] = os.path.join(os.path.dirname(os.path.abspath(path)), s["copy"])
    return desc


def startup_modules(path: str):
    """[(line, type, module name)] of a startup script.

    The reader of cFE skips characters up to ' ', separates fields by ',', ends an entry at ';'
    and the file at '!'. The second field is the module file.
    """
    out, tokens, buf, line, start = [], [], [], 1, None
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    for c in text:
        if c == "!":
            break
        if c == "\n":
            line += 1
        if c <= " ":
            continue
        if start is None:
            start = line
        if c == ",":
            tokens.append("".join(buf))
            buf = []
        elif c == ";":
            tokens.append("".join(buf))
            if len(tokens) >= 2:
                stem = os.path.basename(tokens[1])
                for s in MODULE_SUFFIXES:
                    if stem.endswith(s):
                        stem = stem[: -len(s)]
                        break
                out.append((start, tokens[0], stem))
            tokens, buf, start = [], [], None
        else:
            buf.append(c)
    return out


def link_members(build: str, module: str):
    """(link.txt path relative to build, build targets whose objects the module links) or (None, None)."""
    for dirpath, _dirs, files in os.walk(build):
        if "link.txt" in files and os.path.basename(dirpath) == module + ".dir":
            p = os.path.join(dirpath, "link.txt")
            with open(p) as f:
                text = f.read()
            return (os.path.relpath(p, build), sorted(set(re.findall(r"CMakeFiles/([^/\s]+?)\.dir/", text))))
    return (None, None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cfs-dir", required=True, help="root of the cFS bundle checkout")
    ap.add_argument("--build-dir", required=True, help="arch build dir holding compile_commands.json")
    ap.add_argument("--out", required=True, help="output directory (outside the repository)")
    ap.add_argument("--clang", default="clang-18")
    ap.add_argument("--llvm-link", default="llvm-link-18")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--target-yaml", help="target description with a 'bitcode' mapping (see above)")
    ap.add_argument("--root", action="append", default=[], metavar="NAME=DIR",
                    help="location of a source root the target description declares (repeatable)")
    ap.add_argument("--cpu", help="cpu to analyse (default: bitcode.cpu of the target description)")
    ap.add_argument("--sha256-list", metavar="FILE",
                    help="also write '<sha256>  <kind>  <name>  <number of sources>' per module to FILE")
    a = ap.parse_args()

    cfs = os.path.realpath(a.cfs_dir)
    build = os.path.realpath(a.build_dir)
    out = os.path.realpath(a.out)

    desc = None
    roots = []      # (realpath, name), longest path first
    try:
        if a.target_yaml:
            desc = load_description(a.target_yaml)
        given = {}
        for item in a.root:
            name, sep, d = item.partition("=")
            if not sep or not d:
                raise DescriptionError(f"--root needs NAME=DIR, got {item!r}")
            given[name] = os.path.realpath(d)
        declared = set(desc["source_roots"]) if desc else set()
        if set(given) != declared:
            raise DescriptionError(f"source roots given {sorted(given)} but the target description declares "
                                   f"{sorted(declared)}")
        for name, d in given.items():
            if not os.path.isdir(d):
                raise DescriptionError(f"source root {name}: {d} is not a directory")
            if os.path.exists(os.path.join(cfs, name)):
                raise DescriptionError(f"source root name {name!r} is also an entry of the bundle root")
            for other in [cfs] + [x for n, x in given.items() if n != name]:
                if under(d, other) or under(other, d):
                    raise DescriptionError(f"source root {name} ({d}) and {other} are nested; file names "
                                           f"would depend on the order of the prefix maps")
        roots = sorted(((d, n) for n, d in given.items()), key=lambda x: -len(x[0]))
        cpu = a.cpu or (desc or {}).get("cpu")
        if cpu and (not desc or cpu not in desc["cpus"]):
            raise DescriptionError(f"cpu {cpu!r} is not one of the cpus of the target description "
                                   f"{(desc or {}).get('cpus')}")
        if desc and desc["cpus"] and not cpu:
            raise DescriptionError("the target description lists cpus; name one with bitcode.cpu or --cpu")
    except DescriptionError as e:
        print("error:", e, file=sys.stderr)
        return 2

    with open(os.path.join(build, "compile_commands.json")) as f:
        db = json.load(f)

    def name_of(path: str):
        """(name used for the unit, True when it lies in a declared source root)."""
        for d, name in roots:
            if under(path, d):
                return (os.path.join(name, os.path.relpath(path, d)), True)
        return (os.path.relpath(path, cfs), False)

    member_of = {}
    for module, members in (desc["module_members"] if desc else {}).items():
        for t in members:
            member_of[t] = module

    units = {}      # (module, name) -> (entry, kind, path relative to the bundle root)
    skipped = 0
    other_cpu = {}  # build target -> units skipped because they belong to another cpu
    seen_targets = set()
    for e in db:
        src = os.path.realpath(e["file"])
        rel_src = os.path.relpath(src, cfs) if src.startswith(cfs + os.sep) else src
        if rel_src.startswith("build") or not src.startswith(cfs + os.sep):
            rel_src = os.path.relpath(src, cfs)
        name, outside = name_of(src) if roots else (rel_src, False)
        rel_dir = os.path.relpath(os.path.realpath(e["directory"]), build)
        target = target_of(e)
        seen_targets.add(target)
        c = classify(name, target, rel_dir, desc, outside, build)
        if c is None:
            skipped += 1
            continue
        if desc and cpu:
            ucpu = unit_cpu(target, name, rel_dir, desc, build)
            if ucpu is not None and ucpu != cpu:
                other_cpu[target] = other_cpu.get(target, 0) + 1
                continue
        module = member_of.get(c[0], c[0]) if c[1] != "table" else c[0]
        units.setdefault((module, name), (e, c[1], rel_src))

    problems = table_units_problems(units)
    not_analysed = []
    members_checked = {}
    if desc:
        built = {m for (m, _n) in units}
        for module, members in desc["module_members"].items():
            missing = [t for t in members if t not in seen_targets]
            if missing:
                problems.append(f"module_members.{module}: no unit of build target(s) {missing} in the compile database")
            where, linked = link_members(build, module)
            if linked is None:
                members_checked[module] = {"members": sorted(members), "link_command": None}
            else:
                members_checked[module] = {"members": sorted(members), "link_command": where}
                if linked != sorted(members):
                    problems.append(f"module_members.{module}: the build links objects of {linked} ({where}), "
                                    f"the description says {sorted(members)}")
        for p in desc["prebuilt_modules"]:
            if p["name"] in seen_targets:
                problems.append(f"prebuilt_modules: {p['name']} has units in the compile database")
        prebuilt = {p["name"]: p for p in desc["prebuilt_modules"]}
        if desc["startup"]:
            for line, etype, stem in startup_modules(desc["startup"]):
                if stem in built:
                    continue
                if stem in prebuilt:
                    not_analysed.append({"name": stem, "startup_line": line, "startup_type": etype,
                                         "reason": "prebuilt: no unit in the compile database",
                                         "description": {k: v for k, v in prebuilt[stem].items() if k != "name"}})
                else:
                    problems.append(f"startup script line {line}: module {stem!r} has no unit in the compile "
                                    f"database and is not declared in prebuilt_modules")
            listed = {n["name"] for n in not_analysed}
            for nme in prebuilt:
                if nme not in listed:
                    problems.append(f"prebuilt_modules: {nme} is not loaded by the startup script")
        else:
            for nme, p in prebuilt.items():
                not_analysed.append({"name": nme, "reason": "prebuilt: no unit in the compile database",
                                     "description": {k: v for k, v in p.items() if k != "name"}})
        if cpu and not any(unit_cpu(target_of(e), name_of(os.path.realpath(e["file"]))[0],
                                    os.path.relpath(os.path.realpath(e["directory"]), build), desc, build) == cpu
                           for e in db):
            problems.append(f"no unit of cpu {cpu!r} in the compile database")
    if problems:
        for p in problems:
            print("error:", p, file=sys.stderr)
        return 2

    os.makedirs(os.path.join(out, "obj"), exist_ok=True)
    os.makedirs(os.path.join(out, "bc", "tables"), exist_ok=True)

    def compile_one(item):
        (module, name), (entry, kind, rel_src) = item
        tag = hashlib.sha256((module + "\0" + name).encode()).hexdigest()[:16]
        obj = os.path.join(out, "obj", tag + ".bc")
        cmd = clang_command(entry, a.clang, obj, cfs, roots)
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

    policy = ("compiler replaced by clang; -W*/-pedantic dropped, -w added; "
              "output replaced by -c -emit-llvm -g -O0 -Xclang -disable-O0-optnone; "
              "-ffile-prefix-map=<cfs-dir>=. added")
    if roots:
        policy += "; -ffile-prefix-map=<root>=./<name> added for every source root"
    manifest = {
        "cfs_dir": cfs,
        "build_dir": build,
        "clang": subprocess.run([a.clang, "--version"], capture_output=True, text=True).stdout.splitlines()[0],
        "flag_policy": policy,
        "compile_db_entries": len(db),
        "units_skipped_as_non_flight": skipped,
        "units_compiled": len(results) - len(failed),
        "units_failed": [{"module": m, "source": s, "stderr_tail": err} for (m, s, err) in failed],
        "modules": [],
    }
    if desc:
        # paths of the recorded commands that no prefix map covers (they stay absolute inside the bitcode)
        covered = [cfs] + [d for d, _n in roots]
        loose = set()
        for (entry, _k, _s) in units.values():
            args = shlex.split(entry["command"]) if "command" in entry else list(entry["arguments"])
            for i, arg in enumerate(args):
                p = None
                if arg in ("-I", "-isystem", "-iquote", "-include") and i + 1 < len(args):
                    p = args[i + 1]
                elif arg.startswith("-I") and len(arg) > 2:
                    p = arg[2:]
                if p and os.path.isabs(p) and not any(under(os.path.realpath(p), c) for c in covered):
                    loose.add(os.path.realpath(p))
        manifest["target"] = desc["name"]
        manifest["cpu"] = cpu
        manifest["cpus"] = desc["cpus"]
        manifest["units_skipped_as_other_cpu"] = sum(other_cpu.values())
        manifest["targets_skipped_as_other_cpu"] = sorted(other_cpu)
        manifest["source_roots"] = [{"name": n, "dir": d, "in_bitcode": n + "/"} for d, n in sorted(roots, key=lambda x: x[1])]
        manifest["module_members"] = members_checked
        manifest["not_analysed"] = not_analysed
        manifest["include_dirs_outside_roots"] = sorted(loose)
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
    if a.sha256_list:
        with open(a.sha256_list, "w") as f:
            for m in manifest["modules"]:
                f.write(f"{m.get('sha256', 'link-error')}  {m['kind']}  {m['name']}  {len(m['sources'])}\n")

    kinds = {}
    for m in manifest["modules"]:
        kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
    print(f"compiled {manifest['units_compiled']} units, failed {len(failed)}, "
          f"skipped {skipped}; modules by kind: {kinds}")
    if desc:
        print(f"cpu {cpu}: skipped {sum(other_cpu.values())} units of other cpus {sorted(other_cpu)}; "
              f"not analysed: {[n['name'] for n in not_analysed]}")
    link_errors = [m["name"] for m in manifest["modules"] if "link_error" in m]
    if link_errors:
        print("link errors:", link_errors)
    return 1 if failed or link_errors else 0


if __name__ == "__main__":
    sys.exit(main())
