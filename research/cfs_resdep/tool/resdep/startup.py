"""Startup script (cfe_es_startup.scr) parsing and mapping of its entries to modules.

The reader follows CFE_ES_StartApplications (cfe/modules/es/fsw/src/cfe_es_apps.c:222-326):
characters up to ' ' are skipped, ',' separates fields, ';' ends an entry and '!' ends the file.
CFE_ES_ParseFileEntry (same file, 340-445) needs at least 8 fields.
"""

import os

from .util import ResdepError

FIELDS = ("type", "file", "entry", "name", "priority", "stack", "load_address", "exception_action")
ENTRY_TYPES = ("CFE_APP", "CFE_LIB")
MODULE_SUFFIXES = (".so", ".o", ".obj", ".elf", ".bc")


def _int(text):
    try:
        return int(text, 0)
    except (TypeError, ValueError):
        return None


def parse_startup_text(text):
    entries, tokens, buf, line, start_line = [], [], [], 1, None
    for c in text:
        if c == "!":
            break
        if c == "\n":
            line += 1
        if c <= " ":
            continue
        if start_line is None:
            start_line = line
        if c == ",":
            tokens.append("".join(buf))
            buf = []
        elif c == ";":
            tokens.append("".join(buf))
            entries.append(_entry(tokens, start_line))
            tokens, buf, start_line = [], [], None
        else:
            buf.append(c)
    return entries


def _entry(tokens, line):
    e = {"line": line, "tokens": tokens, "valid": True, "problem": None}
    for i, f in enumerate(FIELDS):
        e[f] = tokens[i] if i < len(tokens) else None
    for f in ("priority", "stack", "load_address", "exception_action"):
        e[f + "_value"] = _int(e[f]) if e[f] is not None else None
    if len(tokens) < len(FIELDS):
        e["valid"] = False
        e["problem"] = f"entry has {len(tokens)} fields, at least {len(FIELDS)} are needed"
    elif e["type"] not in ENTRY_TYPES:
        e["valid"] = False
        e["problem"] = f"unknown entry type {e['type']!r}"
    return e


def parse_startup(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        raise ResdepError(f"startup script not found: {path}")
    return parse_startup_text(text)


def load_modules_json(path):
    from .util import load_json
    d = load_json(path, "modules.json")
    mods = d.get("modules") if isinstance(d, dict) else d
    if not isinstance(mods, list):
        raise ResdepError(f"{path}: expected a list 'modules'")
    out = {}
    for i, m in enumerate(mods):
        if not isinstance(m, dict) or "name" not in m or "kind" not in m:
            raise ResdepError(f"{path}: modules[{i}] needs 'name' and 'kind'")
        out[m["name"]] = m
    return out


def load_manifest(path):
    """The whole modules.json document (a list of modules alone is read as {"modules": list})."""
    from .util import load_json
    d = load_json(path, "modules.json")
    return d if isinstance(d, dict) else {"modules": d}


def not_analysed_modules(manifest):
    """{name: record} of the modules that the manifest lists as not analysed (`not_analysed`: modules of the
    startup script that have no bitcode, each with a reason)."""
    out = {}
    for n in manifest.get("not_analysed") or []:
        if isinstance(n, dict) and isinstance(n.get("name"), str):
            out[n["name"]] = n
    return out


def source_names(manifest, module):
    """Names of a module's sources as they are inside the bitcode. The manifest lists sources relative to
    `cfs_dir`; a source under one of `source_roots` is named <in_bitcode><path below the root>, and an entry
    `sources_in_bitcode` of the module (a rebuilt unit of a variant) is taken as it is."""
    given = module.get("sources_in_bitcode")
    if isinstance(given, list) and given:
        return [str(x) for x in given]
    cfs = manifest.get("cfs_dir")
    roots = [r for r in manifest.get("source_roots") or []
             if isinstance(r, dict) and r.get("dir") and r.get("in_bitcode") is not None]
    out = []
    for s in module.get("sources") or []:
        name = str(s)
        if isinstance(cfs, str) and roots and not os.path.isabs(name):
            full = os.path.normpath(os.path.join(cfs, name))
            for r in roots:
                d = os.path.normpath(r["dir"])
                if full.startswith(d + os.sep):
                    name = str(r["in_bitcode"]) + full[len(d) + 1:]
                    break
        out.append(name)
    return out


def entry_stem(entry):
    """File field of a startup entry without directory and module suffix."""
    stem = os.path.basename(entry.get("file") or "")
    for s in MODULE_SUFFIXES:
        if stem.endswith(s):
            return stem[: -len(s)]
    return stem


def map_entry(entry, modules):
    """Map the file field of an entry to a module name. Returns (module or None, how)."""
    f = entry.get("file")
    if not f:
        return None, "entry has no file field"
    if f in modules:
        return f, "name"
    stem = entry_stem(entry)
    if stem in modules:
        return stem, "file name without directory and suffix"
    for name, m in modules.items():
        bc = os.path.basename(str(m.get("bitcode") or ""))
        if bc and os.path.splitext(bc)[0] == stem:
            return name, "bitcode file name"
    return None, f"no module named {stem!r} in modules.json"
