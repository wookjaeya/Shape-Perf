#!/usr/bin/env python3
"""Materialise the controlled variants of a target in the work directory.

A variant is an EXPERIMENTAL CONTROL: the pinned build with one described change. It is not a
configuration that anybody flew or shipped. The changes are data (targets/<target>/variants.yaml);
no changed copy of a third-party source is kept in the repository. The base bitcode must be of the
target: its manifest names the target, or, when build_bitcode.py ran without --target-yaml and the
manifest names none, its module list equals modules.sha256 next to the target description. This
script reads the pinned sources from the work directory, checks them against the sha256 the
description records, applies the change in the work directory and writes one complete target
directory per variant:

  <out>/<variant>/modules.json        the base manifest with the changed, rebuilt or removed modules; a rebuilt
                                      module also lists `sources_in_bitcode` (variant/<variant>/NAME/path)
  <out>/<variant>/modules.sha256      as build_bitcode.py --sha256-list
  <out>/<variant>/bc/...              bitcode of every module of the variant
  <out>/<variant>/cfe_es_startup.scr  the startup script of the variant
  <out>/<variant>/variant.json        what was changed, with the sha256 of every input and output
  <out>/<variant>/src/...             the changed sources (work directory only)
  <out>/<variant>/ir_diff/...         IR difference between the pinned and the changed unit
  <out>/<variant>/facts/...           with --facts/--extract/--apis: the facts of the variant

Kinds of change (items of `changes` of a variant):

  {source: NAME/path, sha256: H, lines: [{line: N, old: TEXT, new: TEXT}]}
        Replace whole lines of one source file. NAME/path is the name of the file inside the
        bitcode (a source root of the target description, or a path of the bundle). The pinned
        file must have sha256 H and line N must be exactly TEXT. The unit is recompiled with the
        command build_bitcode.py makes for it, with three recorded differences: the source
        argument is the changed copy; -iquote <directory of the pinned file> is added, so that
        quoted includes are found as before; -ffile-prefix-map names the copy
        variant/<variant>/NAME/path inside the bitcode, so that every location in the facts shows
        that it comes from a control. The pinned file is first compiled through the same path;
        its IR must equal the base module but for that name (variant.json: copy_equals_base).
  {startup_remove_entry: {type: T, name: N}}
        Remove one entry from the startup script. The entry must stand alone on its lines.
  {remove_module: M}
        Leave module M out of the module set. The startup script is not changed.

`controls` of the description lists the values that exist only as controls. A control with
`absent_from_base: true` must not occur in a string constant of any module of the base target;
the script checks this on the disassembled bitcode. Names that code makes at run time are not
covered by the check.

The list written with --sha256-list holds, per variant, the sha256 of every input and output
that the change touches (sources, IR difference, bitcode, startup script). With --check FILE the
list is compared with FILE. The sha256 of the facts depends on the extractor version and is
recorded in variant.json only.

Nothing is written inside the repository or inside the pinned trees.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_bitcode as bb  # noqa: E402


MARKER = ".resdep-variant"


class VariantError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise VariantError(f"command failed ({r.returncode}): {' '.join(cmd)}\n{r.stderr[-2000:]}")
    return r.stdout


def disassemble(llvm_dis: str, bc: str) -> str:
    """The IR text of a bitcode file without the line that names the file it was read from."""
    text = run([llvm_dis, "-o", "-", bc])
    return "\n".join(x for x in text.split("\n") if not x.startswith("; ModuleID = "))


def load_variants(path: str) -> dict:
    import yaml
    with open(path) as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("variants"), dict):
        raise VariantError(f"{path}: no 'variants' mapping")
    for vname, v in doc["variants"].items():
        if not bb.ROOT_NAME_RE.match(str(vname)):
            raise VariantError(f"{path}: variant name {vname!r} is not an identifier")
        if not isinstance(v, dict) or not isinstance(v.get("changes"), list):
            raise VariantError(f"{path}: variant {vname} needs a 'changes' list")
        for ch in v["changes"]:
            kinds = [k for k in ("source", "startup_remove_entry", "remove_module") if k in (ch or {})]
            if len(kinds) != 1:
                raise VariantError(f"{path}: variant {vname}: a change is exactly one of source, "
                                   f"startup_remove_entry, remove_module: {ch!r}")
    return doc


def variants_file(target_yaml: str) -> str:
    """The variant description a target description names (`variants: FILE`), else variants.yaml."""
    import yaml
    with open(target_yaml) as f:
        doc = yaml.safe_load(f)
    v = doc.get("variants") if isinstance(doc, dict) else None
    return v if isinstance(v, str) else "variants.yaml"


def startup_entries(text: str):
    """[(type, name, first char offset, offset after ';')] with the reader rules of cFE (see build_bitcode)."""
    out, tokens, buf, start = [], [], [], None
    for i, c in enumerate(text):
        if c == "!":
            break
        if c <= " ":
            continue
        if start is None:
            start = i
        if c == ",":
            tokens.append("".join(buf))
            buf = []
        elif c == ";":
            tokens.append("".join(buf))
            out.append((tokens[0] if tokens else "", tokens[3] if len(tokens) > 3 else "", start, i + 1))
            tokens, buf, start = [], [], None
        else:
            buf.append(c)
    return out


def remove_startup_entry(text: str, etype: str, name: str):
    """(new text, record) with the one entry of that type and name removed."""
    hits = [e for e in startup_entries(text) if e[0] == etype and e[1] == name]
    if len(hits) != 1:
        raise VariantError(f"startup script: {len(hits)} entries of type {etype} named {name} (need exactly 1)")
    _t, _n, a, b = hits[0]
    line_a = text.rfind("\n", 0, a) + 1
    line_b = text.find("\n", b)
    line_b = len(text) if line_b < 0 else line_b + 1
    if text[line_a:a].strip() or text[b:line_b].strip():
        raise VariantError(f"startup script: the entry {etype} {name} does not stand alone on its lines")
    first = text.count("\n", 0, line_a) + 1
    last = text.count("\n", 0, line_b - 1) + 1 if line_b > line_a else first
    return text[:line_a] + text[line_b:], {"type": etype, "name": name, "lines": [first, last],
                                           "removed_text": text[line_a:line_b]}


class Base:
    """The base target directory and the pinned trees it was built from."""

    def __init__(self, base_dir: str, desc: dict, cfs: str | None, build: str | None, roots: dict,
                 record: str | None = None):
        self.dir = os.path.realpath(base_dir)
        with open(os.path.join(self.dir, "modules.json")) as f:
            self.manifest = json.load(f)
        if self.manifest.get("target") is None and desc["name"]:
            # build_bitcode.py without --target-yaml names no target: the module list identifies the base
            if not (record and os.path.isfile(record)):
                raise VariantError(f"base manifest names no target and there is no module list {record} to compare")
            with open(record) as f:
                want = f.read()
            got = "".join(f"{m['sha256']}  {m['kind']}  {m['name']}  {len(m['sources'])}\n"
                          for m in self.manifest["modules"])
            if got != want:
                raise VariantError(f"base manifest names no target and its module list differs from {record}")
        elif desc["name"] and self.manifest.get("target") != desc["name"]:
            raise VariantError(f"base manifest is of target {self.manifest.get('target')!r}, the target "
                               f"description is {desc['name']!r}")
        self.desc = desc
        self.cfs = os.path.realpath(cfs or self.manifest["cfs_dir"])
        self.build = os.path.realpath(build or self.manifest["build_dir"])
        named = {r["name"]: r["dir"] for r in self.manifest.get("source_roots", [])}
        named.update(roots)
        if set(named) != set(desc["source_roots"]):
            raise VariantError(f"source roots {sorted(named)} but the target description declares "
                               f"{sorted(desc['source_roots'])}")
        self.roots = sorted(((os.path.realpath(d), n) for n, d in named.items()), key=lambda x: -len(x[0]))
        self.cpu = self.manifest.get("cpu")
        self.modules = {m["name"]: m for m in self.manifest["modules"]}
        with open(os.path.join(self.build, "compile_commands.json")) as f:
            self.db = json.load(f)

    def name_of(self, path: str):
        for d, name in self.roots:
            if bb.under(path, d):
                return (os.path.join(name, os.path.relpath(path, d)), True)
        return (os.path.relpath(path, self.cfs), False)

    def path_of(self, name: str) -> str:
        head = name.split("/", 1)[0]
        for d, n in self.roots:
            if n == head:
                return os.path.join(d, name.split("/", 1)[1])
        return os.path.join(self.cfs, name)

    def unit(self, name: str):
        """(module, compile database entry) of the unit of this cpu whose source has that name."""
        path = os.path.realpath(self.path_of(name))
        found = []
        for e in self.db:
            if os.path.realpath(e["file"]) != path:
                continue
            target = bb.target_of(e)
            uname, outside = self.name_of(path)
            rel_dir = os.path.relpath(os.path.realpath(e["directory"]), self.build)
            c = bb.classify(uname, target, rel_dir, self.desc, outside)
            if c is None:
                continue
            ucpu = bb.unit_cpu(target, uname, rel_dir, self.desc)
            if ucpu is not None and ucpu != self.cpu:
                continue
            members = {t: m for m, ts in self.desc["module_members"].items() for t in ts}
            module = members.get(c[0], c[0]) if c[1] != "table" else c[0]
            found.append((module, e))
        if len({m for m, _e in found}) != 1:
            raise VariantError(f"{name}: {len(found)} units of cpu {self.cpu} in the compile database "
                               f"(modules {sorted({m for m, _e in found})}); need exactly one module")
        return found[0]

    def obj_of(self, module: str, rel_src: str) -> str:
        """The object bitcode build_bitcode.py wrote for a source of a module."""
        name, _outside = self.name_of(os.path.realpath(os.path.join(self.cfs, rel_src)))
        tag = hashlib.sha256((module + "\0" + name).encode()).hexdigest()[:16]
        return os.path.join(self.dir, "obj", tag + ".bc")


def patch_source(base: Base, ch: dict):
    """(name, pinned bytes, changed bytes, record) of a `source` change."""
    name = ch["source"]
    path = base.path_of(name)
    if not os.path.isfile(path):
        raise VariantError(f"{name}: no such file in the pinned trees ({path})")
    with open(path, "rb") as f:
        pinned = f.read()
    if ch.get("sha256") != sha256_bytes(pinned):
        raise VariantError(f"{name}: sha256 of the pinned file is {sha256_bytes(pinned)}, the description "
                           f"records {ch.get('sha256')}")
    lines = pinned.decode("utf-8").split("\n")
    done = []
    for item in ch.get("lines") or []:
        n = item["line"]
        if not (1 <= n <= len(lines)) or lines[n - 1] != item["old"]:
            got = lines[n - 1] if 1 <= n <= len(lines) else None
            raise VariantError(f"{name}:{n}: the pinned line is {got!r}, the description expects {item['old']!r}")
        if "\n" in item["new"]:
            raise VariantError(f"{name}:{n}: the new text has a line break")
        lines[n - 1] = item["new"]
        done.append({"line": n, "old": item["old"], "new": item["new"]})
    if not done:
        raise VariantError(f"{name}: no line to change")
    changed = "\n".join(lines).encode("utf-8")
    return name, pinned, changed, {"source": name, "pinned_sha256": sha256_bytes(pinned),
                                   "changed_sha256": sha256_bytes(changed), "lines": done}


def compile_unit(base: Base, entry: dict, src: str, obj: str, vsrc_root: str, label: str, a) -> list:
    cmd = bb.clang_command(entry, a.clang, obj, base.cfs, base.roots)
    pinned_arg = [i for i, x in enumerate(cmd) if os.path.isabs(x) and os.path.realpath(x) == os.path.realpath(entry["file"])]
    if len(pinned_arg) != 1:
        raise VariantError(f"{entry['file']}: the source is argument {pinned_arg} of the recorded command "
                           f"(need exactly one)")
    cmd[pinned_arg[0]] = src
    out_at = cmd.index("-o")
    cmd[out_at:out_at] = ["-iquote", os.path.dirname(os.path.realpath(entry["file"])),
                          "-ffile-prefix-map=" + vsrc_root + "=./" + label]
    run(cmd, cwd=entry["directory"])
    return cmd


def make_variant(base: Base, vname: str, v: dict, controls: dict, out: str, startup_path: str | None, a) -> dict:
    vdir = os.path.join(out, vname)
    if os.path.exists(vdir):
        if not os.path.isfile(os.path.join(vdir, MARKER)) and os.listdir(vdir):
            raise VariantError(f"{vdir} exists and is not a variant directory of this script")
        shutil.rmtree(vdir)
    os.makedirs(os.path.join(vdir, "bc", "tables"))
    with open(os.path.join(vdir, MARKER), "w") as f:
        f.write("written by tool/scripts/make_variants.py; the directory is replaced on the next run\n")
    label = "variant/" + vname
    vsrc = os.path.join(vdir, "src")
    for other in [base.cfs] + [d for d, _n in base.roots]:
        if bb.under(vdir, other) or bb.under(other, vdir):
            raise VariantError(f"the output directory {vdir} and the pinned tree {other} are nested")

    record = {"variant": vname, "is_control": bool(v.get("control", True)), "what": v.get("what"),
              "base_target": base.manifest.get("target"), "cpu": base.cpu, "changes": []}
    removed, rebuilt = set(), {}     # module -> {source name: changed bytes}
    startup_text = None
    if startup_path:
        with open(startup_path, encoding="utf-8") as f:
            startup_text = f.read()
        record["startup_pinned_sha256"] = sha256_bytes(startup_text.encode("utf-8"))

    for ch in v["changes"]:
        if "source" in ch:
            name, pinned, changed, rec = patch_source(base, ch)
            module, entry = base.unit(name)
            rec["module"] = module
            rebuilt.setdefault(module, {})[name] = (pinned, changed, entry, rec)
            record["changes"].append(rec)
        elif "startup_remove_entry" in ch:
            if startup_text is None:
                raise VariantError(f"{vname}: the target description has no startup script copy")
            spec = ch["startup_remove_entry"]
            startup_text, rec = remove_startup_entry(startup_text, spec["type"], spec["name"])
            record["changes"].append({"startup_remove_entry": rec})
        else:
            m = ch["remove_module"]
            if m not in base.modules:
                raise VariantError(f"{vname}: module {m!r} is not a module of the base target")
            removed.add(m)
            record["changes"].append({"remove_module": m, "base_sha256": base.modules[m].get("sha256")})
    if removed & set(rebuilt):
        raise VariantError(f"{vname}: module(s) {sorted(removed & set(rebuilt))} are both removed and changed")

    manifest = json.loads(json.dumps(base.manifest))
    manifest["modules"] = []
    for mname in sorted(base.modules):
        m = json.loads(json.dumps(base.modules[mname]))
        if mname in removed:
            continue
        dst = os.path.join(vdir, m["bitcode"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        src_bc = os.path.join(base.dir, m["bitcode"])
        if bb.sha256(src_bc) != m["sha256"]:
            raise VariantError(f"base module {mname}: the bitcode does not have the sha256 of the manifest")
        if mname not in rebuilt:
            shutil.copyfile(src_bc, dst)
            manifest["modules"].append(m)
            continue
        # objects of the module, in the link order of build_bitcode.py (sorted object paths)
        objs, ref_objs, new_sources, names = [], [], [], {}
        os.makedirs(os.path.join(vdir, "obj"), exist_ok=True)
        for rel_src in m["sources"]:
            path = os.path.realpath(os.path.join(base.cfs, rel_src))
            uname, _o = base.name_of(path)
            base_obj = base.obj_of(mname, rel_src)
            if not os.path.isfile(base_obj):
                raise VariantError(f"base module {mname}: no object bitcode for {rel_src} ({base_obj})")
            tagname = os.path.basename(base_obj)
            if uname not in rebuilt[mname]:
                objs.append((tagname, base_obj))
                ref_objs.append((tagname, base_obj))
                new_sources.append(rel_src)
                names[rel_src] = uname
                continue
            pinned, changed, entry, rec = rebuilt[mname][uname]
            copy = os.path.join(vsrc, uname)
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            # the pinned bytes through the same path: the reference for the IR difference
            with open(copy, "wb") as f:
                f.write(pinned)
            ref_obj = os.path.join(vdir, "obj", "pinned-" + tagname)
            compile_unit(base, entry, copy, ref_obj, vsrc, label, a)
            with open(copy, "wb") as f:
                f.write(changed)
            new_obj = os.path.join(vdir, "obj", tagname)
            cmd = compile_unit(base, entry, copy, new_obj, vsrc, label, a)
            rec["command_differences"] = ["source argument replaced by the changed copy",
                                          "-iquote <directory of the pinned file> added",
                                          "-ffile-prefix-map=<variant src>=./" + label + " added"]
            rec["name_in_bitcode"] = label + "/" + uname
            rec["clang_arguments"] = len(cmd)
            objs.append((tagname, new_obj))
            ref_objs.append((tagname, ref_obj))
            new_sources.append(os.path.relpath(copy, base.cfs))
            names[new_sources[-1]] = rec["name_in_bitcode"]
        run([a.llvm_link, "-o", dst] + [p for _t, p in sorted(objs)])
        ref_bc = os.path.join(vdir, "obj", "pinned-module-" + mname.replace("/", "_") + ".bc")
        run([a.llvm_link, "-o", ref_bc] + [p for _t, p in sorted(ref_objs)])
        ir_base = disassemble(a.llvm_dis, src_bc)
        ir_ref = disassemble(a.llvm_dis, ref_bc)
        ir_new = disassemble(a.llvm_dis, dst)
        copy_equals_base = ir_ref.replace("./" + label + "/", "./") == ir_base
        diff = list(difflib.unified_diff(ir_ref.split("\n"), ir_new.split("\n"), "pinned", "changed", lineterm="", n=0))
        os.makedirs(os.path.join(vdir, "ir_diff"), exist_ok=True)
        diff_path = os.path.join(vdir, "ir_diff", mname.replace("/", "_") + ".diff")
        with open(diff_path, "w") as f:
            f.write("\n".join(diff) + "\n")
        body = [x for x in diff if x[:1] in "+-" and not x.startswith(("+++", "---"))]
        for (pinned, changed, entry, rec) in rebuilt[mname].values():
            rec["copy_equals_base"] = copy_equals_base
            rec["ir_lines_removed"] = sum(1 for x in body if x.startswith("-"))
            rec["ir_lines_added"] = sum(1 for x in body if x.startswith("+"))
            rec["ir_diff"] = os.path.relpath(diff_path, vdir)
            rec["ir_diff_sha256"] = bb.sha256(diff_path)
        if not copy_equals_base:
            raise VariantError(f"{vname}: module {mname}: the pinned source compiled through the variant path "
                               f"does not give the IR of the base module")
        for cname, c in controls.items():
            val = str(c.get("value"))
            for (pinned, changed, entry, rec) in rebuilt[mname].values():
                if val and any(val in x["new"] for x in rec["lines"]):
                    if ('c"' + val + "\\00") not in ir_new:
                        raise VariantError(f"{vname}: control {cname}: the value is not a complete string "
                                           f"constant of module {mname} (too long for its field?)")
                    rec.setdefault("controls_used", []).append(cname)
        m["sha256"] = bb.sha256(dst)
        m["base_sha256"] = base.modules[mname]["sha256"]
        m["sources"] = sorted(new_sources)
        # the same list as the files are named inside the bitcode: the changed copy shows that it is a control
        m["sources_in_bitcode"] = [names[x] for x in m["sources"]]
        manifest["modules"].append(m)

    if startup_text is not None:
        with open(os.path.join(vdir, "cfe_es_startup.scr"), "w", encoding="utf-8", newline="") as f:
            f.write(startup_text)
        record["startup_sha256"] = bb.sha256(os.path.join(vdir, "cfe_es_startup.scr"))
    record["modules_removed"] = sorted(removed)
    record["modules_rebuilt"] = {m: manifest_sha for m, manifest_sha in
                                 ((x["name"], x["sha256"]) for x in manifest["modules"] if x["name"] in rebuilt)}
    record["modules_unchanged"] = len(manifest["modules"]) - len(rebuilt)
    manifest["variant"] = {"name": vname, "is_control": record["is_control"], "what": record["what"],
                           "base_target_dir": base.dir, "record": "variant.json"}
    with open(os.path.join(vdir, "modules.json"), "w") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(vdir, "modules.sha256"), "w") as f:
        for m in manifest["modules"]:
            f.write(f"{m['sha256']}  {m['kind']}  {m['name']}  {len(m['sources'])}\n")
    record["modules_sha256_list"] = bb.sha256(os.path.join(vdir, "modules.sha256"))

    # no path of this machine inside the bitcode of the variant
    leaks = []
    for m in manifest["modules"]:
        if m["name"] in rebuilt:
            with open(os.path.join(vdir, m["bitcode"]), "rb") as f:
                data = f.read()
            for d in [out, base.cfs] + [d for d, _n in base.roots]:
                if d.encode() in data:
                    leaks.append([m["name"], d])
    record["absolute_paths_in_rebuilt_bitcode"] = leaks
    if leaks:
        raise VariantError(f"{vname}: absolute path inside the rebuilt bitcode: {leaks}")

    if a.facts:
        fdir = os.path.join(vdir, "facts")
        os.makedirs(os.path.join(fdir, "tables"))
        frec = {"copied": 0, "extracted": {}, "seconds": 0.0}
        t0 = time.monotonic()
        for m in manifest["modules"]:
            dst = os.path.join(fdir, m["name"] + ".json")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if m["name"] in rebuilt:
                run([a.extract, "--module", m["name"], "--apis", a.apis, "--in", os.path.join(vdir, m["bitcode"]),
                     "--out", dst])
                frec["extracted"][m["name"]] = bb.sha256(dst)
                continue
            src = os.path.join(a.facts, m["name"] + ".json")
            with open(src) as f:
                got = json.load(f).get("tool", {}).get("input_sha256")
            if got != m["sha256"]:
                raise VariantError(f"{vname}: base facts of {m['name']} were extracted from bitcode {got}, "
                                   f"the module is {m['sha256']}")
            shutil.copyfile(src, dst)
            frec["copied"] += 1
        frec["seconds"] = round(time.monotonic() - t0, 2)
        frec["apis_sha256"] = bb.sha256(a.apis)
        record["facts"] = frec

    with open(os.path.join(vdir, "variant.json"), "w") as f:
        json.dump(record, f, indent=1, sort_keys=True)
        f.write("\n")
    return record


def check_controls(base: Base, controls: dict, a) -> dict:
    """Every control with absent_from_base must not be in a string constant of a base module."""
    need = {n: str(c["value"]) for n, c in controls.items() if c.get("absent_from_base")}
    out = {n: {"value": v, "modules_searched": 0, "found_in": []} for n, v in need.items()}
    if not need:
        return out
    for mname in sorted(base.modules):
        text = disassemble(a.llvm_dis, os.path.join(base.dir, base.modules[mname]["bitcode"]))
        for n, v in need.items():
            out[n]["modules_searched"] += 1
            if v in text:
                out[n]["found_in"].append(mname)
    bad = {n: r["found_in"] for n, r in out.items() if r["found_in"]}
    if bad:
        raise VariantError(f"control value(s) occur in the base target: {bad}")
    return out


def summary_lines(vname: str, rec: dict) -> list:
    lines = []
    for ch in rec["changes"]:
        if "source" in ch:
            lines.append(f"{ch['pinned_sha256']}  {vname}  pinned-source  {ch['source']}")
            lines.append(f"{ch['changed_sha256']}  {vname}  changed-source  {ch['name_in_bitcode']}")
            lines.append(f"{ch['ir_diff_sha256']}  {vname}  ir-diff  {ch['module']}")
        elif "remove_module" in ch:
            lines.append(f"{ch['base_sha256']}  {vname}  removed-module  {ch['remove_module']}")
    for m, h in sorted(rec["modules_rebuilt"].items()):
        lines.append(f"{h}  {vname}  bitcode  {m}")
    if "startup_sha256" in rec:
        lines.append(f"{rec['startup_sha256']}  {vname}  startup-script  cfe_es_startup.scr")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-yaml", required=True, help="target description (bitcode mapping, startup script copy)")
    ap.add_argument("--variants", help="variant description (default: `variants` of the target description, "
                                       "else variants.yaml next to it); its `target` names one target or a list")
    ap.add_argument("--base", required=True, help="bitcode directory of the base target (build_bitcode.py --out)")
    ap.add_argument("--out", required=True, help="output directory (outside the repository)")
    ap.add_argument("--cfs-dir", help="bundle root (default: cfs_dir of the base manifest)")
    ap.add_argument("--build-dir", help="arch build dir (default: build_dir of the base manifest)")
    ap.add_argument("--root", action="append", default=[], metavar="NAME=DIR",
                    help="location of a source root (default: as in the base manifest)")
    ap.add_argument("--only", help="comma-separated variant names (default: all)")
    ap.add_argument("--clang", default="clang-18")
    ap.add_argument("--llvm-link", default="llvm-link-18")
    ap.add_argument("--llvm-dis", default="llvm-dis-18")
    ap.add_argument("--facts", metavar="DIR", help="facts of the base target; with --extract and --apis the "
                                                   "facts of every variant are written")
    ap.add_argument("--extract", help="resdep-extract binary")
    ap.add_argument("--apis", help="apis.json the base facts were extracted with")
    ap.add_argument("--sha256-list", metavar="FILE", help="write '<sha256>  <variant>  <kind>  <name>' lines to FILE")
    ap.add_argument("--check", metavar="FILE", help="compare the list with FILE; exit 1 when they differ")
    a = ap.parse_args()

    try:
        if a.facts and not (a.extract and a.apis):
            raise VariantError("--facts needs --extract and --apis")
        desc = bb.load_description(a.target_yaml)
        vpath = a.variants or os.path.join(os.path.dirname(os.path.abspath(a.target_yaml)),
                                           variants_file(a.target_yaml))
        doc = load_variants(vpath)
        for_targets = doc.get("target")
        for_targets = for_targets if isinstance(for_targets, list) else [for_targets]
        if desc["name"] not in for_targets:
            raise VariantError(f"{vpath} is for target(s) {for_targets}, the target description is {desc['name']!r}")
        roots = {}
        for item in a.root:
            name, sep, d = item.partition("=")
            if not sep or not d:
                raise VariantError(f"--root needs NAME=DIR, got {item!r}")
            roots[name] = d
        base = Base(a.base, desc, a.cfs_dir, a.build_dir, roots,
                    os.path.join(os.path.dirname(os.path.abspath(a.target_yaml)), "modules.sha256"))
        out = os.path.realpath(a.out)
        os.makedirs(out, exist_ok=True)
        controls = doc.get("controls") or {}
        names = list(doc["variants"])
        if a.only:
            names = [n for n in a.only.split(",") if n]
            unknown = [n for n in names if n not in doc["variants"]]
            if unknown:
                raise VariantError(f"unknown variant(s) {unknown}")
        t0 = time.monotonic()
        control_check = check_controls(base, controls, a)
        lines = []
        for cname, c in sorted(control_check.items()):
            print(f"control {cname} = {c['value']!r}: in no string constant of {c['modules_searched']} base modules")
        for vname in names:
            t1 = time.monotonic()
            rec = make_variant(base, vname, doc["variants"][vname], controls, out, desc["startup"], a)
            lines += summary_lines(vname, rec)
            print(f"{vname}: rebuilt {sorted(rec['modules_rebuilt'])}, removed {rec['modules_removed']}, "
                  f"unchanged {rec['modules_unchanged']}, startup {rec.get('startup_sha256', '-')[:12]} "
                  f"({time.monotonic() - t1:.2f} s)")
        with open(os.path.join(out, "controls.json"), "w") as f:
            json.dump(control_check, f, indent=1, sort_keys=True)
            f.write("\n")
        text = "".join(x + "\n" for x in lines)
        if a.sha256_list:
            with open(a.sha256_list, "w") as f:
                f.write(text)
        print(f"{len(names)} variants in {out} ({time.monotonic() - t0:.2f} s)")
        if a.check:
            with open(a.check) as f:
                want = f.read()
            want_sel = "".join(x + "\n" for x in want.split("\n") if x and x.split("  ")[1] in names)
            if want_sel != text:
                print(f"error: the list differs from {a.check}", file=sys.stderr)
                sys.stderr.writelines(difflib.unified_diff(want_sel.splitlines(True), text.splitlines(True),
                                                           a.check, "this run"))
                return 1
            print(f"the list equals {a.check}")
    except (VariantError, bb.DescriptionError) as e:
        print("error:", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
