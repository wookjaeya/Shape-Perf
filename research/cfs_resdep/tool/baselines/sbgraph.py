#!/usr/bin/env python3
"""SB graph baseline: publisher/subscriber graph from source text.

Subscriber sites are calls of the subscribe family (message ID argument 0),
publisher sites are calls of the message-init family (message ID argument 1),
found in the same file set as the API string baseline (C files of a module and
the headers they include from its component). The key of a site is the
message-ID macro name written in the argument: an upper-case identifier that
is not applied to arguments and not a member name, e.g. CS_CMD_MID in
CFE_SB_ValueToMsgId(CS_CMD_MID). Nothing is preprocessed: the numeric value of
the macro is not computed, and pairs are made by identical macro name.

Variant "sbgraph" (calls): publisher call site x subscriber call site.
Variant "sbgraph_tables" (labelled separately): the macro names seen at call
sites are also searched in the table source files under tables/ directories
(modules of kind 'table'). A table mention belongs to the application that
owns the table image (from its compile target). It is paired with subscriber
calls (the table owner as publisher) and with publisher calls (the table owner
as subscriber); the text does not say which way the table uses the ID.

Relations: provider = publisher, consumer = subscriber (message flow);
every site carries "role" and "api".

Outputs (in --out): sbgraph.jsonl, sbgraph_tables.jsonl, sbgraph_sites.jsonl,
sbgraph_summary.json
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

# API -> index of the message ID argument (cfe_sb.h, cfe_msg.h of the target)
SUBSCRIBE = {"CFE_SB_Subscribe": 0, "CFE_SB_SubscribeEx": 0, "CFE_SB_SubscribeLocal": 0}
PUBLISH = {"CFE_MSG_Init": 1, "CFE_MSG_SetMsgId": 1}

REASONS = {
    "expression": "argument reads data (member access or index): no macro name",
    "no_macro_name": "no upper-case macro name in the argument (variable or parameter)",
    "numeric_literal": "the argument is a number, not a macro name",
    "several_macro_names": "more than one macro name in the argument",
    "missing_argument": "the call has fewer arguments than the message ID position",
}


def mid_macro(arg: str):
    """(macro name, reason) of a message ID argument."""
    if re.search(r"\.|->|\[", arg):
        return None, "expression"
    names = []
    for m in bl.IDENT_RE.finditer(arg):
        name = m.group(0)
        if arg[m.end():].lstrip().startswith("("):
            continue
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name):
            continue
        if m.start() > 0 and (arg[m.start() - 1].isdigit()):
            continue
        names.append(name)
    names = sorted(set(names))
    if len(names) == 1:
        return names[0], None
    if len(names) > 1:
        return None, "several_macro_names"
    if re.search(r"\b(0[xX][0-9A-Fa-f]+|\d+)[uUlL]*\b", arg):
        return None, "numeric_literal"
    return None, "no_macro_name"


def collect_call_sites(target: bl.Target, stats):
    apis = dict(SUBSCRIBE)
    apis.update(PUBLISH)
    sites = []
    seen = set()
    for m in target.modules:
        if m["kind"] == "table":
            continue
        fs = bl.FileSet(target, m)
        for rel in fs.files():
            stats["files_searched"] += 1
            st = bl.SourceText.load(target.abs(rel))
            for call in bl.find_calls(st, rel, apis.keys(), stats):
                k = (m["name"], rel, call.line, call.col)
                if k in seen:
                    continue
                seen.add(k)
                idx = apis[call.api]
                role = "subscriber" if call.api in SUBSCRIBE else "publisher"
                rec = {"module": m["name"], "file": rel, "line": call.line, "line_end": call.line_end,
                       "api": call.api, "role": role}
                if idx >= len(call.args):
                    rec.update(arg=None, key=None, reason="missing_argument")
                else:
                    arg = " ".join(call.args[idx][0].split())
                    key, reason = mid_macro(arg)
                    rec.update(arg=arg, key=key, reason=reason)
                sites.append(rec)
    return sites


def collect_table_mentions(target: bl.Target, names: set, stats):
    out = []
    for m in target.modules:
        if m["kind"] != "table":
            continue
        owner = target.table_owner(m) or m["name"]
        for rel in m.get("sources", []):
            path = target.abs(rel)
            if not os.path.exists(path):
                continue
            stats["table_files_searched"] += 1
            st = bl.SourceText.load(path)
            seen = set()
            for tok in bl.IDENT_RE.finditer(st.text):
                name = tok.group(0)
                if name not in names or st.in_directive(tok.start()):
                    continue
                line = st.line_of(tok.start())
                if (line, name) in seen:
                    continue
                seen.add((line, name))
                out.append({"module": owner, "file": rel, "line": line, "line_end": line,
                            "api": "table:" + m["name"], "role": "table", "arg": name, "key": name,
                            "reason": None, "table": m["name"]})
    return out


def _site(s, role=None):
    return bl.site(s["module"], s["file"], s["line"], s["line_end"], api=s["api"],
                   role=role or s["role"], table=s.get("table"))


def pair_calls(sites):
    pubs = defaultdict(list)
    subs = defaultdict(list)
    for s in sites:
        if s["key"] is None:
            continue
        (subs if s["role"] == "subscriber" else pubs)[s["key"]].append(s)
    rels = []
    for key in sorted(set(pubs) & set(subs)):
        for p in pubs[key]:
            for c in subs[key]:
                note = "publisher %s; subscriber %s" % (p["api"], c["api"])
                if p["module"] == c["module"]:
                    note += "; same module"
                rels.append(bl.relation("sbgraph", _site(p), _site(c), "sb_route", key, note))
    return rels


def pair_tables(sites, mentions):
    pubs = defaultdict(list)
    subs = defaultdict(list)
    for s in sites:
        if s["key"] is None:
            continue
        (subs if s["role"] == "subscriber" else pubs)[s["key"]].append(s)
    rels = []
    for t in mentions:
        for c in subs.get(t["key"], []):
            note = "table mention taken as publisher (%s); subscriber %s" % (t["table"], c["api"])
            if t["module"] == c["module"]:
                note += "; same module"
            rels.append(bl.relation("sbgraph_tables", _site(t, "publisher"), _site(c), "sb_route", t["key"], note))
        for p in pubs.get(t["key"], []):
            note = "publisher %s; table mention taken as subscriber (%s)" % (p["api"], t["table"])
            if t["module"] == p["module"]:
                note += "; same module"
            rels.append(bl.relation("sbgraph_tables", _site(p), _site(t, "subscriber"), "sb_route", t["key"], note))
    return rels


def triples(rels):
    """(publisher module, subscriber module, macro) -> number of site pairs."""
    out = defaultdict(int)
    for r in rels:
        out[(r["provider"]["module"], r["consumer"]["module"], r["resource"]["key"])] += 1
    return out


def summarize(target, sites, mentions, rels, trels, stats, examples, elapsed):
    unresolved = defaultdict(list)
    for s in sites:
        if s["reason"]:
            unresolved[s["reason"]].append(s)
    unres = {}
    for reason, ss in sorted(unresolved.items(), key=lambda kv: -len(kv[1])):
        by_role = defaultdict(int)
        for s in ss:
            by_role[s["role"]] += 1
        unres[reason] = {"count": len(ss), "meaning": REASONS.get(reason, reason), "by_role": dict(by_role),
                         "examples": [{"module": s["module"], "file": s["file"], "line": s["line"],
                                       "api": s["api"], "arg": s["arg"]} for s in ss[:examples]]}
    pub_keys = {s["key"] for s in sites if s["role"] == "publisher" and s["key"]}
    sub_keys = {s["key"] for s in sites if s["role"] == "subscriber" and s["key"]}

    def layer(a, b):
        return "%s->%s" % (bl.kind_of(target, a), bl.kind_of(target, b))

    def describe(rr):
        tr = triples(rr)
        mp = defaultdict(int)
        by_layer = defaultdict(int)
        for (a, b, _k), n in tr.items():
            mp[(a, b)] += n
        for (a, b) in mp:
            by_layer[layer(a, b)] += 1
        return {
            "relations": len(rr),
            "relations_cross_module": sum(1 for r in rr if r["provider"]["module"] != r["consumer"]["module"]),
            "triples": len(tr),
            "module_pairs": len(mp),
            "module_pairs_cross_module": sum(1 for (a, b) in mp if a != b),
            "module_pairs_by_kind": dict(sorted(by_layer.items())),
            "triple_list": [{"publisher": a, "subscriber": b, "macro": k, "site_pairs": n}
                            for (a, b, k), n in sorted(tr.items())],
        }

    return {
        "baseline": "sbgraph",
        "parameters": {"examples": examples, "subscribe": SUBSCRIBE, "publish": PUBLISH},
        "subscriber_sites": sum(1 for s in sites if s["role"] == "subscriber"),
        "publisher_sites": sum(1 for s in sites if s["role"] == "publisher"),
        "sites_resolved": sum(1 for s in sites if s["key"]),
        "sites_unresolved": sum(1 for s in sites if not s["key"]),
        "macros_published": len(pub_keys),
        "macros_subscribed": len(sub_keys),
        "macros_both": len(pub_keys & sub_keys),
        "macros_subscribed_without_publisher_call": sorted(sub_keys - pub_keys),
        "macros_published_without_subscriber_call": sorted(pub_keys - sub_keys),
        "table_mentions": len(mentions),
        "table_relations_by_direction": {
            "table_as_publisher": sum(1 for r in trels if r["provider"].get("table")),
            "table_as_subscriber": sum(1 for r in trels if r["consumer"].get("table")),
        },
        "unresolved": unres,
        "calls": describe(rels),
        "tables": describe(trels),
        "scan": dict(stats),
        "elapsed_s": elapsed,
    }


def build(target: bl.Target, examples: int = 5):
    timer = bl.Timer()
    stats = defaultdict(int)
    sites = collect_call_sites(target, stats)
    names = {s["key"] for s in sites if s["key"]}
    mentions = collect_table_mentions(target, names, stats)
    rels = pair_calls(sites)
    trels = pair_tables(sites, mentions)
    summary = summarize(target, sites, mentions, rels, trels, stats, examples, timer.elapsed())
    return rels, trels, sites + mentions, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-dir", default=bl.default_target_dir(), help="holds modules.json")
    ap.add_argument("--startup", default=bl.default_startup_script())
    ap.add_argument("--cfs-dir", default=None)
    ap.add_argument("--build-dir", default=None)
    ap.add_argument("--out", default=bl.default_out_dir())
    ap.add_argument("--examples", type=int, default=5)
    args = ap.parse_args(argv)
    target = bl.Target(args.target_dir, args.startup, args.cfs_dir, args.build_dir)
    rels, trels, sites, summary = build(target, args.examples)
    bl.write_jsonl(os.path.join(args.out, "sbgraph.jsonl"), rels)
    bl.write_jsonl(os.path.join(args.out, "sbgraph_tables.jsonl"), trels)
    bl.write_jsonl(os.path.join(args.out, "sbgraph_sites.jsonl"), sites)
    bl.write_json(os.path.join(args.out, "sbgraph_summary.json"), summary)
    print_summary(summary)
    return 0


def print_summary(s: dict) -> None:
    print("sbgraph: %d subscriber sites, %d publisher sites (%d resolved, %d unresolved), %d table mentions, %.2fs" % (
        s["subscriber_sites"], s["publisher_sites"], s["sites_resolved"], s["sites_unresolved"],
        s["table_mentions"], s["elapsed_s"]))
    for v in ("calls", "tables"):
        d = s[v]
        print("  %-6s relations %d (cross-module %d), (publisher, subscriber, macro) %d, module pairs %d (cross %d)" % (
            v, d["relations"], d["relations_cross_module"], d["triples"], d["module_pairs"],
            d["module_pairs_cross_module"]))
        for k, n in d["module_pairs_by_kind"].items():
            print("      module pairs %-16s %d" % (k, n))
    print("  macros: published %d, subscribed %d, both %d" % (s["macros_published"], s["macros_subscribed"],
                                                             s["macros_both"]))
    print("  unresolved message ID arguments by reason:")
    for r, v in s["unresolved"].items():
        ex = v["examples"][0] if v["examples"] else None
        print("    %-20s %4d  e.g. %s" % (r, v["count"], "%s:%d %s(%s)" % (ex["file"], ex["line"], ex["api"], ex["arg"])
                                         if ex else "-"))


if __name__ == "__main__":
    sys.exit(main())
