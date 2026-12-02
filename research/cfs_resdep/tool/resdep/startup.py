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


def map_entry(entry, modules):
    """Map the file field of an entry to a module name. Returns (module or None, how)."""
    f = entry.get("file")
    if not f:
        return None, "entry has no file field"
    if f in modules:
        return f, "name"
    base = os.path.basename(f)
    stem = base
    for s in MODULE_SUFFIXES:
        if stem.endswith(s):
            stem = stem[: -len(s)]
            break
    if stem in modules:
        return stem, "file name without directory and suffix"
    for name, m in modules.items():
        bc = os.path.basename(str(m.get("bitcode") or ""))
        if bc and os.path.splitext(bc)[0] == stem:
            return name, "bitcode file name"
    return None, f"no module named {stem!r} in modules.json"
