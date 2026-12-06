#!/usr/bin/env python3
"""API string search baseline.

Text search over the flight source files of every module (the 'sources' of
modules.json and the headers they include from the same component
directory) for call sites of the name-based API families below. The name
argument of a call is taken as text and resolved only when it is
  * a string literal (adjacent literals are joined), or
  * a macro defined as a string literal in the C file itself or in the
    component headers it includes (one textual lookup: a macro whose value is
    another macro or an expression is not followed; no preprocessing).
Provider and consumer sites with equal names are paired. For tables and CDS
the provider name is also tried in the documented "APP.Name" form, with APP
the application name of the module in the startup script (or, for a core
module, the name in its CFE_*_ModuleEntry initializer).
Application and library names (es_app, es_lib) have no provider call: their
providers are the startup script entries and the core module entries.

Outputs (in --out):
  apistring.jsonl          one relation per (provider site, consumer site, key)
  apistring_sites.jsonl    every call site found, with its resolution
  apistring_summary.json   counts per resource type, unresolved arguments by
                           reason with examples, run time
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blcommon as bl  # noqa: E402

# (resource type, API, role, index of the name argument, also try "APP.name")
# The argument positions are those of the prototypes in the cFE/OSAL headers
# of the target (cfe_tbl.h, cfe_es.h, cfe_sb.h, osapi-*.h).
FAMILIES = [
    ("table", "CFE_TBL_Register", "provider", 1, True),
    ("table", "CFE_TBL_Share", "consumer", 1, False),
    ("table", "CFE_TBL_GetInfo", "consumer", 1, False),
    ("cds", "CFE_ES_RegisterCDS", "provider", 2, True),
    ("cds", "CFE_ES_GetCDSBlockIDByName", "consumer", 1, False),
    ("osal_queue", "OS_QueueCreate", "provider", 1, False),
    ("osal_queue", "OS_QueueGetIdByName", "consumer", 1, False),
    ("osal_binsem", "OS_BinSemCreate", "provider", 1, False),
    ("osal_binsem", "OS_BinSemGetIdByName", "consumer", 1, False),
    ("osal_countsem", "OS_CountSemCreate", "provider", 1, False),
    ("osal_countsem", "OS_CountSemGetIdByName", "consumer", 1, False),
    ("osal_mutex", "OS_MutSemCreate", "provider", 1, False),
    ("osal_mutex", "OS_MutSemGetIdByName", "consumer", 1, False),
    ("osal_task", "OS_TaskCreate", "provider", 1, False),
    ("osal_task", "CFE_ES_CreateChildTask", "provider", 1, False),
    ("osal_task", "OS_TaskGetIdByName", "consumer", 1, False),
    ("osal_task", "CFE_ES_GetTaskIDByName", "consumer", 1, False),
    # timebases and timers have the same create / get-id-by-name pattern
    ("osal_timebase", "OS_TimeBaseCreate", "provider", 1, False),
    ("osal_timebase", "OS_TimeBaseGetIdByName", "consumer", 1, False),
    ("osal_timer", "OS_TimerCreate", "provider", 1, False),
    ("osal_timer", "OS_TimerAdd", "provider", 1, False),
    ("osal_timer", "OS_TimerGetIdByName", "consumer", 1, False),
    ("sb_pipe", "CFE_SB_CreatePipe", "provider", 2, False),
    ("sb_pipe", "CFE_SB_GetPipeIdByName", "consumer", 1, False),
    ("es_app", "CFE_ES_GetAppIDByName", "consumer", 1, False),
    ("es_lib", "CFE_ES_GetLibIDByName", "consumer", 1, False),
]
BY_API = {f[1]: f for f in FAMILIES}
STARTUP_TYPES = {"CFE_APP": "es_app", "CFE_LIB": "es_lib"}

REASONS = {
    "expression": "argument is an expression (member, index, call, cast, arithmetic)",
    "variable_or_parameter": "identifier with no macro definition in the component (variable or parameter)",
    "macro_not_in_component": "upper-case identifier with no definition in the component headers",
    "macro_not_string_literal": "macro value is not a string literal (another macro or an expression)",
    "macro_conflicting_values": "macro defined more than once with different values",
    "missing_argument": "the call has fewer arguments than the name position",
}


def resolve_name(arg: str, macros: dict):
    """(value, how, reason): value is None when unresolved."""
    t = bl.strip_outer_parens(arg)
    lit = bl.string_literal_value(t)
    if lit is not None:
        return lit, "literal", None
    if not re.fullmatch(r"[A-Za-z_]\w*", t):
        return None, None, "expression"
    defs = macros.get(t)
    if not defs:
        if re.fullmatch(r"[A-Z_][A-Z0-9_]*", t):
            return None, None, "macro_not_in_component"
        return None, None, "variable_or_parameter"
    values = set()
    for value, _f, _l in defs:
        v = bl.string_literal_value(value) if value else None
        values.add(("lit", v) if v is not None else ("text", value))
    if len(values) > 1:
        return None, None, "macro_conflicting_values"
    kind, v = next(iter(values))
    if kind != "lit":
        return None, None, "macro_not_string_literal"
    return v, "macro " + t, None


def core_app_names(target: bl.Target) -> dict:
    """core module -> (name, file, line) from its CFE_*_ModuleEntry initializer.

    Only entries with a task entry function (.TaskMain not NULL) name an
    application; the others are library modules of the core.
    """
    out = {}
    for m in target.modules:
        if m["kind"] != "core":
            continue
        for src in m.get("sources", []):
            path = target.abs(src)
            if not os.path.exists(path):
                continue
            st = bl.SourceText.load(path)
            for mm in re.finditer(r"\b\w+_ModuleEntry\s*=\s*\{", st.text):
                body_end = st.text.find("};", mm.end())
                body = st.text[mm.end():body_end if body_end > 0 else len(st.text)]
                nm = re.search(r'\.Name\s*=\s*("(?:\\.|[^"\\\n])*")', body)
                task = re.search(r"\.TaskMain\s*=\s*([A-Za-z_]\w*)", body)
                if nm and task and task.group(1) != "NULL":
                    off = mm.end() + nm.start(1)
                    out[m["name"]] = (bl.string_literal_value(nm.group(1)), src, st.line_of(off))
    return out


def collect_sites(target: bl.Target, families=FAMILIES, stats=None):
    """Every call site of the families, resolved where the rules allow."""
    by_api = {f[1]: f for f in families}
    sites = []
    stats = stats if stats is not None else defaultdict(int)
    for m in target.modules:
        if m["kind"] == "table":
            continue
        fs = bl.FileSet(target, m)
        macro_cache = {}
        for rel in fs.files():
            stats["files_searched"] += 1
            st = bl.SourceText.load(target.abs(rel))
            for call in bl.find_calls(st, rel, by_api.keys(), stats):
                rtype, api, role, idx, app_form = by_api[call.api]
                rec = {"module": m["name"], "file": rel, "line": call.line, "line_end": call.line_end,
                       "api": api, "type": rtype, "role": role}
                if idx >= len(call.args):
                    rec.update(arg=None, key=None, how=None, reason="missing_argument")
                    sites.append(rec)
                    continue
                arg = " ".join(call.args[idx][0].split())
                owners = fs.owner_units(rel)
                mkey = tuple(owners)
                if mkey not in macro_cache:
                    merged = defaultdict(list)
                    for o in owners:
                        for k, v in fs.macros_for(o).items():
                            merged[k].extend(v)
                    macro_cache[mkey] = merged
                value, how, reason = resolve_name(arg, macro_cache[mkey])
                rec.update(arg=arg, key=value, how=how, reason=reason)
                sites.append(rec)
    # de-duplicate (a header can be reached from several C files)
    seen = set()
    uniq = []
    for s in sites:
        k = (s["module"], s["file"], s["line"], s["api"], s["arg"])
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq


def startup_providers(target: bl.Target, core_names: dict):
    """Provider sites of application and library names."""
    out = []
    script = target.startup_script
    if script:
        sp = os.path.abspath(script)
        rel = target.rel(sp)
        if os.path.isabs(rel):
            rel = os.path.basename(sp)
        for e in target.startup:
            rtype = STARTUP_TYPES.get(e["type"])
            if rtype:
                out.append({"module": e["object"], "file": rel, "line": e["line"], "line_end": e["line"],
                            "api": "startup:" + e["type"], "type": rtype, "role": "provider",
                            "arg": e["name"], "key": e["name"], "how": "startup script entry", "reason": None})
    for mod, (name, f, line) in sorted(core_names.items()):
        out.append({"module": mod, "file": f, "line": line, "line_end": line,
                    "api": "core-module-entry", "type": "es_app", "role": "provider",
                    "arg": name, "key": name, "how": "core module entry", "reason": None})
    return out


def pair(target: bl.Target, sites: list, app_names: dict):
    """Relations between provider and consumer sites with equal names."""
    providers = defaultdict(list)   # (type, key) -> [(site, form)]
    for s in sites:
        if s["role"] != "provider" or s["key"] is None:
            continue
        providers[(s["type"], s["key"])].append((s, "name"))
        fam = BY_API.get(s["api"])
        if fam and fam[4] and s["module"] in app_names:
            providers[(s["type"], app_names[s["module"]] + "." + s["key"])].append((s, "APP.name"))
    rels = []
    for c in sites:
        if c["role"] != "consumer" or c["key"] is None:
            continue
        for p, form in providers.get((c["type"], c["key"]), []):
            note = "provider %s (%s); consumer %s" % (p["how"], form, c["how"])
            if p["module"] == c["module"]:
                note += "; same module"
            rels.append(bl.relation(
                "apistring",
                bl.site(p["module"], p["file"], p["line"], p["line_end"], api=p["api"]),
                bl.site(c["module"], c["file"], c["line"], c["line_end"], api=c["api"]),
                c["type"], c["key"], note))
    return rels


def summarize(sites: list, rels: list, stats: dict, examples: int, elapsed: float):
    types = sorted({f[0] for f in FAMILIES})
    per_type = {}
    for t in types:
        ss = [s for s in sites if s["type"] == t]
        rr = [r for r in rels if r["resource"]["type"] == t]
        prov = [s for s in ss if s["role"] == "provider"]
        cons = [s for s in ss if s["role"] == "consumer"]
        pkeys = {s["key"] for s in prov if s["key"] is not None}
        paired_cons = {(r["consumer"]["file"], r["consumer"]["line"]) for r in rr}
        per_type[t] = {
            "provider_sites": len(prov),
            "provider_resolved": sum(1 for s in prov if s["key"] is not None),
            "consumer_sites": len(cons),
            "consumer_resolved": sum(1 for s in cons if s["key"] is not None),
            "pairs": len(rr),
            "pairs_cross_module": sum(1 for r in rr if r["provider"]["module"] != r["consumer"]["module"]),
            "consumers_resolved_without_provider": sorted(
                {s["key"] for s in cons if s["key"] is not None
                 and (s["file"], s["line"]) not in paired_cons}),
            "distinct_provider_names": len(pkeys),
        }
    unresolved = defaultdict(list)
    for s in sites:
        if s["reason"]:
            unresolved[s["reason"]].append(s)
    unres = {}
    for reason, ss in sorted(unresolved.items(), key=lambda kv: -len(kv[1])):
        by_type = defaultdict(int)
        for s in ss:
            by_type[s["type"]] += 1
        unres[reason] = {
            "count": len(ss),
            "meaning": REASONS.get(reason, reason),
            "by_type": dict(sorted(by_type.items())),
            "examples": [{"module": s["module"], "file": s["file"], "line": s["line"], "api": s["api"],
                          "arg": s["arg"]} for s in ss[:examples]],
        }
    call_sites = [s for s in sites if not s["api"].startswith(("startup:", "core-module-entry"))]
    return {
        "baseline": "apistring",
        "parameters": {"examples": examples, "families": [list(f) for f in FAMILIES]},
        "call_sites": len(call_sites),
        "call_sites_resolved": sum(1 for s in call_sites if s["key"] is not None),
        "call_sites_unresolved": sum(1 for s in call_sites if s["key"] is None),
        "startup_and_core_providers": len(sites) - len(call_sites),
        "relations": len(rels),
        "per_type": per_type,
        "unresolved": unres,
        "scan": dict(stats),
        "elapsed_s": elapsed,
    }


def build(target: bl.Target, examples: int = 5):
    timer = bl.Timer()
    stats = defaultdict(int)
    sites = collect_sites(target, FAMILIES, stats)
    core = core_app_names(target)
    app_names = target.app_name_of_module()
    for mod, (name, _f, _l) in core.items():
        app_names.setdefault(mod, name)
    sites.extend(startup_providers(target, core))
    rels = pair(target, sites, app_names)
    summary = summarize(sites, rels, stats, examples, timer.elapsed())
    summary["app_names"] = app_names
    return rels, sites, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-dir", default=bl.default_target_dir(), help="holds modules.json")
    ap.add_argument("--startup", default=bl.default_startup_script(), help="cfe_es_startup.scr of the target")
    ap.add_argument("--cfs-dir", default=None, help="bundle root (default: from modules.json)")
    ap.add_argument("--build-dir", default=None, help="build dir with compile_commands.json (default: from modules.json)")
    ap.add_argument("--out", default=bl.default_out_dir())
    ap.add_argument("--examples", type=int, default=5, help="examples kept per unresolved reason")
    args = ap.parse_args(argv)
    target = bl.Target(args.target_dir, args.startup, args.cfs_dir, args.build_dir)
    rels, sites, summary = build(target, args.examples)
    bl.write_jsonl(os.path.join(args.out, "apistring.jsonl"), rels)
    bl.write_jsonl(os.path.join(args.out, "apistring_sites.jsonl"), sites)
    bl.write_json(os.path.join(args.out, "apistring_summary.json"), summary)
    print_summary(summary)
    return 0


def print_summary(s: dict) -> None:
    print("apistring: %d call sites (%d resolved, %d unresolved), %d startup/core providers, %d relations, %.2fs" % (
        s["call_sites"], s["call_sites_resolved"], s["call_sites_unresolved"],
        s["startup_and_core_providers"], s["relations"], s["elapsed_s"]))
    print("  %-14s %5s %5s %5s %5s %6s %6s" % ("type", "prov", "p.res", "cons", "c.res", "pairs", "cross"))
    for t, v in s["per_type"].items():
        print("  %-14s %5d %5d %5d %5d %6d %6d" % (t, v["provider_sites"], v["provider_resolved"],
                                               v["consumer_sites"], v["consumer_resolved"], v["pairs"],
                                               v["pairs_cross_module"]))
    print("  unresolved name arguments by reason:")
    for r, v in s["unresolved"].items():
        ex = v["examples"][0] if v["examples"] else None
        print("    %-26s %4d  e.g. %s" % (r, v["count"],
                                         "%s:%d %s(%s)" % (ex["file"], ex["line"], ex["api"], ex["arg"]) if ex else "-"))


if __name__ == "__main__":
    sys.exit(main())
