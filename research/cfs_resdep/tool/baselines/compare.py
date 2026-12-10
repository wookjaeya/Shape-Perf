#!/usr/bin/env python3
"""Compare the tool's relations with the baseline relations.

Inputs
  --relations  relations.jsonl of the tool (design.md 3.8). May be missing:
               then only the baseline tables are printed.
  --events     events.jsonl of the tool (locations, modules, APIs of the
               events named by the relations). Default: next to --relations.
  --baselines  directory with the baseline files (*.jsonl written by
               callgraph.py, apistring.py, sbgraph.py).

Matching unit: (provider site, resource key, consumer site) of one resource
type. Sites match when the file names are equal (leading "./" removed; the
startup script matches by the names "startup script" or *.scr) and the tool
line lies in the statement of the baseline site: from the line of the API
name to the line of the closing parenthesis of the call (site fields line and
line_end), widened by --line-slack lines on both sides (default 0).
Orientation is ignored (provider and consumer may be swapped), because the SB
graph writes publisher -> subscriber while the tool writes the state order.

Key spaces: the SB graph names message IDs by macro name and the tool by
value, so for the sbgraph baselines the key is not compared; the two sites
fix the message ID. The SB baselines are also compared by module pair
(publisher module, subscriber module). The tool's publisher is read from the
relation's state (published: the provider publishes; subscribed: the consumer
does), so relations without a state (association, unknown) give no pair; a
model operation without a module takes the module of its actor. A message
that an API sends inside the call (side-effect transmit) is published by the
module of the sending service (--attribution service, the unit the baselines
can express) or by the calling module (--attribution caller); both are
reported. --sb-direction api_name gives the earlier rule (the side that is
not a subscribe API publishes), which reverses such messages and leaves out
relations whose two sides are both or neither subscribe APIs.

Defaults: tool relations of layer 'same-app' and baseline relations whose
provider and consumer are in the same module are left out (--same-module to
keep them); tool relations without a provider or consumer event (level
'unknown' with candidate providers only) cannot be matched and are counted
apart.

Columns: tool = tool units; in_api = tool units that join a provider-side API
and a consumer-side API of the baseline (read from <baseline>_sites.jsonl:
the only units the baseline could find); base = baseline units; both_t /
both_b = units matched, counted on the tool / baseline side; only_t = tool
units with no match (only_t_api of them in_api); only_b = baseline units with
no match. Tool relations of types no baseline searches are listed apart.

The call graph is compared by module: a tool relation is 'visible' in the
call graph when its two modules are joined by a direct edge (either
direction).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blcommon as bl  # noqa: E402

STARTUP = "<startup script>"
MACRO_KEY_BASELINES = {"sbgraph", "sbgraph_tables"}
# baselines compared by module pair only, and why
MODULE_PAIR_ONLY = {"sbgraph_tables": "its sites are lines of table source files, where the tool has no events"}
SUBSCRIBE_APIS = {"CFE_SB_Subscribe", "CFE_SB_SubscribeEx", "CFE_SB_SubscribeLocal"}
SIDE_EFFECT_LABEL = re.compile(r"^side_effects\[(\d+)\]$")
# the states of sb_route whose provider is the publisher (published) or the subscriber (subscribed)
PUBLISHER_IS_PROVIDER = {"published": True, "subscribed": False}
SB_DIRECTIONS = ("state", "api_name")
ATTRIBUTIONS = ("service", "caller")


def norm_file(f):
    if not f:
        return None
    f = f.replace("\\", "/")
    while f.startswith("./"):
        f = f[2:]
    if f == "startup script" or f.endswith(".scr"):
        return STARTUP
    return os.path.normpath(f)


class Site:
    __slots__ = ("module", "file", "line", "line_end", "api")

    def __init__(self, module, file, line, line_end=None, api=None):
        self.module = module
        self.file = norm_file(file)
        self.line = line
        self.line_end = line_end if line_end is not None else line
        self.api = api

    def key(self):
        return (self.file, self.line, self.line_end)


def site_match(tool: Site, base: Site, slack: int) -> bool:
    if tool.file is None or base.file is None or tool.line is None or base.line is None:
        return False
    if tool.file != base.file:
        return False
    return base.line - slack <= tool.line <= base.line_end + slack


# ---------------------------------------------------------------------------
# loading


def actor_modules(events):
    """{actor: module} for events that name no module (operations of the model, start-up steps): the module of
    most of the actor's own API calls."""
    count = defaultdict(lambda: defaultdict(int))
    for e in events.values():
        if e.get("module") and e.get("call") and e.get("actor") and e.get("app") == e.get("actor"):
            count[e["actor"]][e["module"]] += 1
    return {a: max(sorted(c), key=lambda m: c[m]) for a, c in count.items()}


def endpoint_modules(e, events, by_actor):
    """(module of the caller, module of the code that sends) of one event. They differ for a message that an API
    sends inside the call (a side-effect transmit, design.md 3.14): the call is in the caller's module, the send in
    the service's module (the module of the model's transmit call)."""
    caller = e.get("module") or by_actor.get(e.get("actor"))
    code = caller
    tx = e.get("transmit")
    if SIDE_EFFECT_LABEL.match(str(e.get("effect") or "")) and isinstance(tx, dict):
        for cid in tx.get("transmit_calls") or []:
            t = events.get(cid)
            if t is not None and t.get("module"):
                code = t["module"]
                break
    return caller, code


def load_tool(relations_path, events_path, same_module: bool, levels=None):
    """Tool relations as dicts with Site endpoints; plus counts of what was left out."""
    events = {}
    with open(events_path) as f:
        for line in f:
            line = line.strip()
            if line:
                e = json.loads(line)
                events[e["id"]] = e
    by_actor = actor_modules(events)
    out = []
    skipped = defaultdict(int)
    with open(relations_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if levels and r.get("level") not in levels:
                skipped["level_not_selected"] += 1
                continue
            if not same_module and r.get("layer") == "same-app":
                skipped["same_app"] += 1
                continue
            if not r.get("provider") or not r.get("consumer"):
                skipped["no_provider_or_consumer"] += 1
                continue
            pe = events.get(r["provider"])
            ce = events.get(r["consumer"])
            if pe is None or ce is None:
                skipped["event_not_found"] += 1
                continue
            out.append({
                "type": r["resource"]["type"], "key": r["resource"].get("key"),
                "level": r.get("level"), "layer": r.get("layer"), "state": r.get("state"),
                "p": _event_site(pe, r.get("provider_api")), "c": _event_site(ce, r.get("consumer_api")),
                "pm": endpoint_modules(pe, events, by_actor), "cm": endpoint_modules(ce, events, by_actor),
                "id": (r["provider"], r["consumer"]),
            })
    return out, dict(skipped)


def _event_site(e, api=None):
    loc = e.get("loc") or {}
    return Site(e.get("module"), loc.get("file"), loc.get("line"), None, api or e.get("api"))


def load_baselines(directory, same_module: bool):
    """{baseline name: [relation dict]} with Site endpoints, and left-out counts.

    Every *.jsonl file except *_sites.jsonl is a baseline; an empty file is a
    baseline with no relations.
    """
    out = {}
    skipped = defaultdict(int)
    if not os.path.isdir(directory):
        return out, dict(skipped)
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".jsonl") or name.endswith("_sites.jsonl"):
            continue
        stem = name[:-len(".jsonl")]
        out.setdefault(stem, [])
        for r in bl.read_jsonl(os.path.join(directory, name)):
            if "provider" not in r or "consumer" not in r:
                continue
            p, c = r["provider"], r["consumer"]
            bname = r.get("baseline", stem)
            out.setdefault(bname, [])
            if not same_module and p.get("module") is not None and p.get("module") == c.get("module"):
                skipped[bname] += 1
                continue
            out[bname].append({
                "type": r["resource"]["type"], "key": r["resource"].get("key"), "note": r.get("note", ""),
                "p": Site(p.get("module"), p.get("file"), p.get("line"), p.get("line_end"), p.get("api")),
                "c": Site(c.get("module"), c.get("file"), c.get("line"), c.get("line_end"), c.get("api")),
            })
    return out, dict(skipped)


PROVIDER_ROLES = {"provider", "publisher"}
CONSUMER_ROLES = {"consumer", "subscriber"}


def norm_api(api, file=None):
    if (api is None and norm_file(file) == STARTUP) or (api or "").startswith("startup:"):
        return "<startup>"
    return api


def load_vocabulary(directory, baseline, rels):
    """{type: {"provider": apis, "consumer": apis}} the baseline searches.

    Read from <baseline>_sites.jsonl (or <prefix>_sites.jsonl), else from its
    relations. Sites without a type are message routes (SB graph).
    """
    voc = defaultdict(lambda: {"provider": set(), "consumer": set()})
    cands = [baseline + "_sites.jsonl", baseline.split("_")[0] + "_sites.jsonl"]
    for c in cands:
        path = os.path.join(directory, c)
        if os.path.exists(path):
            for s in bl.read_jsonl(path):
                t = s.get("type", "sb_route")
                api = norm_api(s.get("api"), s.get("file"))
                if s.get("role") in PROVIDER_ROLES:
                    voc[t]["provider"].add(api)
                elif s.get("role") in CONSUMER_ROLES:
                    voc[t]["consumer"].add(api)
            break
    else:
        for r in rels:
            voc[r["type"]]["provider"].add(norm_api(r["p"].api, r["p"].file))
            voc[r["type"]]["consumer"].add(norm_api(r["c"].api, r["c"].file))
    return dict(voc)


# ---------------------------------------------------------------------------
# matching


def _units(rels, with_key: bool):
    """De-duplicate relations into units: frozenset of the two sites (+ key)."""
    units = {}
    for r in rels:
        k = (frozenset([r["p"].key(), r["c"].key()]), r["key"] if with_key else None)
        units.setdefault(k, r)
    return list(units.values())


def _rel_match(t, b, with_key: bool, slack: int) -> bool:
    if with_key and str(t["key"]) != str(b["key"]):
        return False
    return ((site_match(t["p"], b["p"], slack) and site_match(t["c"], b["c"], slack)) or
            (site_match(t["p"], b["c"], slack) and site_match(t["c"], b["p"], slack)))


def compare_sites(tool_rels, base_rels, baseline: str, vocab: dict, slack: int, examples: int):
    """Site-level comparison of one baseline with the tool, per resource type it searches."""
    with_key = baseline not in MACRO_KEY_BASELINES
    table = {}
    for t in sorted(set(vocab) | {r["type"] for r in base_rels}):
        voc = vocab.get(t, {"provider": set(), "consumer": set()})
        tu = _units([r for r in tool_rels if r["type"] == t], with_key)
        bu = _units([r for r in base_rels if r["type"] == t], with_key)
        by_file = defaultdict(list)
        for i, b in enumerate(bu):
            by_file[b["p"].file].append(i)
            if b["c"].file != b["p"].file:
                by_file[b["c"].file].append(i)
        matched_b = set()
        both_t = 0
        only_t = []
        in_api = 0
        only_t_api = 0
        for r in tu:
            comparable = _in_api(r, voc)
            in_api += comparable
            hit = False
            for i in set(by_file.get(r["p"].file, [])) | set(by_file.get(r["c"].file, [])):
                if _rel_match(r, bu[i], with_key, slack):
                    matched_b.add(i)
                    hit = True
            if hit:
                both_t += 1
            else:
                only_t.append(r)
                only_t_api += comparable
        only_b = [bu[i] for i in range(len(bu)) if i not in matched_b]
        table[t] = {
            "tool": len(tu), "in_api": in_api, "base": len(bu),
            "both_t": both_t, "both_b": len(matched_b),
            "only_t": len(only_t), "only_t_api": only_t_api, "only_b": len(only_b),
            "examples_only_tool": [_show(r) for r in only_t if _in_api(r, voc)][:examples],
            "examples_only_baseline": [_show(r) for r in only_b][:examples],
        }
    return {"key_compared": with_key, "table": table}


def _in_api(r, voc) -> bool:
    """The tool relation joins a provider-side API and a consumer-side API of the baseline."""
    pa = norm_api(r["p"].api, r["p"].file)
    ca = norm_api(r["c"].api, r["c"].file)
    P, C = voc["provider"], voc["consumer"]
    return (pa in P and ca in C) or (pa in C and ca in P)


def _show(r):
    def s(x):
        return "%s %s:%s%s" % (x.module, x.file, x.line, "" if x.line_end == x.line else "-%s" % x.line_end)
    return {"key": r["key"], "provider": s(r["p"]), "consumer": s(r["c"]),
            "apis": [r["p"].api, r["c"].api]}


def _tool_sb_pairs(tool_rels, direction, attribution):
    """{(publisher module, subscriber module): set of keys} of the tool's sb_route relations, and the number of
    relations whose direction is not decided.

    direction "state": the relation's state says which side publishes (published: the provider; subscribed: the
    consumer). Relations without such a state (association, unknown) are not decided.
    direction "api_name" (the earlier rule): the side that is not a subscribe API publishes; relations where both
    or neither side is a subscribe API are not decided. It reverses a message sent inside a subscribe call.
    attribution "service": the publisher of a message sent inside an API call is the module of the code that sends
    it (the service); "caller": the module of the call. Same-module pairs are left out."""
    tp = defaultdict(set)
    undecided = 0
    for r in tool_rels:
        if r["type"] != "sb_route":
            continue
        i = 1 if attribution == "service" else 0
        if direction == "api_name" or "pm" not in r:
            pm, cm = r["p"].module, r["c"].module     # the earlier rule: the modules of the two events
        else:
            pm, cm = r["pm"][i], r["cm"][i]
        if direction == "state":
            pub_is_p = PUBLISHER_IS_PROVIDER.get(r.get("state"))
        elif r["p"].api in SUBSCRIBE_APIS and r["c"].api not in SUBSCRIBE_APIS:
            pub_is_p = False
        elif r["c"].api in SUBSCRIBE_APIS and r["p"].api not in SUBSCRIBE_APIS:
            pub_is_p = True
        else:
            pub_is_p = None
        if pub_is_p is None:
            undecided += 1
            continue
        pair = (pm, cm) if pub_is_p else (cm, pm)
        if pair[0] == pair[1]:
            continue
        tp[pair].add(str(r["key"]))
    return tp, undecided


def sb_module_pairs(tool_rels, base_rels, direction="state", attribution="service"):
    """(publisher module, subscriber module) sets of the tool and one SB baseline."""
    tp, undecided = _tool_sb_pairs(tool_rels, direction, attribution)
    bp = {(b["p"].module, b["c"].module) for b in base_rels if b["type"] == "sb_route"}
    t = set(tp)
    return {"direction": direction, "attribution": attribution if direction == "state" else "event_modules",
            "tool": len(t), "base": len(bp), "both": len(t & bp), "only_t": len(t - bp),
            "only_b": len(bp - t), "tool_unaligned_relations": undecided,
            "only_baseline_pairs": sorted("%s->%s" % x for x in bp - t),
            "only_tool_pairs": sorted("%s->%s" % x for x in t - bp),
            "tool_pair_keys": {"%s->%s" % x: sorted(tp[x]) for x in sorted(t, key=str)}}


def callgraph_visibility(tool_rels, cg_rels, kinds: dict):
    edges = {(b["c"].module, b["p"].module) for b in cg_rels}
    per = defaultdict(lambda: defaultdict(int))
    for r in tool_rels:
        a, b = r["p"].module, r["c"].module
        row = per[r["type"]]
        row["relations"] += 1
        if a is None or b is None:
            row["no_module"] += 1
            continue
        if a == b:
            row["same_module"] += 1
            continue
        vis = (a, b) in edges or (b, a) in edges
        row["visible" if vis else "not_visible"] += 1
        if kinds.get(a) == "app" and kinds.get(b) == "app":
            row["app_app"] += 1
            row["app_app_visible"] += vis
    return {t: dict(v) for t, v in sorted(per.items())}


def baseline_only(base, kinds: dict):
    out = {}
    for name, rels in sorted(base.items()):
        per = defaultdict(lambda: {"relations": 0, "cross_module": 0, "module_pairs": set(), "app_app": 0})
        for r in rels:
            row = per[r["type"]]
            row["relations"] += 1
            a, b = r["p"].module, r["c"].module
            row["cross_module"] += a != b
            row["module_pairs"].add((a, b))
            row["app_app"] += kinds.get(a) == "app" and kinds.get(b) == "app"
        out[name] = {t: {"relations": v["relations"], "cross_module": v["cross_module"],
                         "module_pairs": len(v["module_pairs"]), "app_app": v["app_app"]}
                     for t, v in sorted(per.items())}
    return out


# ---------------------------------------------------------------------------


def run(relations, events, baselines_dir, line_slack=0, same_module=False, levels=None,
        examples=5, modules_json=None, sb_direction="state", attribution="service"):
    base, base_skipped = load_baselines(baselines_dir, same_module)
    kinds = {}
    if modules_json and os.path.exists(modules_json):
        with open(modules_json) as f:
            kinds = {m["name"]: m["kind"] for m in json.load(f)["modules"]}
    result = {
        "parameters": {"line_slack": line_slack, "same_module": same_module, "levels": levels,
                       "sb_direction": sb_direction, "attribution": attribution,
                       "relations": relations, "events": events, "baselines": baselines_dir},
        "baseline_left_out_same_module": base_skipped,
        "baselines": baseline_only(base, kinds),
        "tool": None,
    }
    if relations and os.path.exists(relations) and events and os.path.exists(events):
        tool, skipped = load_tool(relations, events, same_module, levels)
        by_type = defaultdict(int)
        by_level = defaultdict(int)
        for r in tool:
            by_type[r["type"]] += 1
            by_level[r["level"]] += 1
        result["tool"] = {"relations": len(tool), "left_out": skipped,
                          "by_type": dict(sorted(by_type.items())), "by_level": dict(sorted(by_level.items()))}
        result["compare"] = {}
        covered = set()
        for name, rels in sorted(base.items()):
            if name == "callgraph":
                continue
            vocab = load_vocabulary(baselines_dir, name, rels)
            covered |= set(vocab) | {r["type"] for r in rels}
            if name in MODULE_PAIR_ONLY:
                entry = {"key_compared": False, "table": None, "why_no_site_table": MODULE_PAIR_ONLY[name]}
            else:
                entry = compare_sites(tool, rels, name, vocab, line_slack, examples)
            if name in MACRO_KEY_BASELINES:
                entry["module_pairs"] = sb_module_pairs(tool, rels, sb_direction, attribution)
                if sb_direction == "state":
                    entry["module_pairs_other_attribution"] = sb_module_pairs(
                        tool, rels, sb_direction, [a for a in ATTRIBUTIONS if a != attribution][0])
            result["compare"][name] = entry
        # The SB graph baselines are two files: sbgraph (pairs of calls) and sbgraph_tables (only the pairs with a
        # table mention). The SB graph as a whole is their union; compare by module pair against it too.
        if all(n in base for n in MACRO_KEY_BASELINES):
            union = [r for n in sorted(MACRO_KEY_BASELINES) for r in base[n]]
            entry = {"key_compared": False, "table": None,
                     "why_no_site_table": "union of sbgraph and sbgraph_tables, compared by module pair only",
                     "module_pairs": sb_module_pairs(tool, union, sb_direction, attribution)}
            if sb_direction == "state":
                entry["module_pairs_other_attribution"] = sb_module_pairs(
                    tool, union, sb_direction, [a for a in ATTRIBUTIONS if a != attribution][0])
            result["compare"]["sbgraph_all"] = entry
        result["tool_types_no_baseline_searches"] = {t: n for t, n in sorted(by_type.items()) if t not in covered}
        if "callgraph" in base:
            result["callgraph_visibility"] = callgraph_visibility(tool, base["callgraph"], kinds)
    return result


def print_result(res) -> None:
    print("baselines (same-module relations left out: %s)" % (res["baseline_left_out_same_module"] or "none"))
    print("  %-15s %-14s %9s %7s %8s %7s" % ("baseline", "type", "relations", "cross", "mod.pairs", "app-app"))
    for name, per in res["baselines"].items():
        for t, v in per.items():
            print("  %-15s %-14s %9d %7d %8d %7d" % (name, t, v["relations"], v["cross_module"],
                                                    v["module_pairs"], v["app_app"]))
    if not res.get("tool"):
        print("tool relations: not available (baseline tables only)")
        return
    tl = res["tool"]
    print("tool: %d relations compared; left out %s" % (tl["relations"], tl["left_out"] or "none"))
    print("  by level: %s" % tl["by_level"])
    slack = res["parameters"]["line_slack"]
    for name, entry in res["compare"].items():
        print("\n%s vs tool (key %s; line window = call statement +/- %d)" % (
            name, "compared" if entry["key_compared"] else "not compared", slack))
        if entry["table"] is None:
            print("  no site table: %s" % entry["why_no_site_table"])
        else:
            print("  %-16s %6s %6s %6s %6s %6s %6s %10s %6s" % ("type", "tool", "in_api", "base", "both_t",
                                                            "both_b", "only_t", "only_t_api", "only_b"))
            for t, v in entry["table"].items():
                print("  %-16s %6d %6d %6d %6d %6d %6d %10d %6d" % (
                    t, v["tool"], v["in_api"], v["base"], v["both_t"], v["both_b"], v["only_t"],
                    v["only_t_api"], v["only_b"]))
        mp = entry.get("module_pairs")
        if mp:
            for m in (mp, entry.get("module_pairs_other_attribution")):
                if m:
                    print("  sb_route module pairs (publisher, subscriber; direction %s, attribution %s): tool %d, "
                          "baseline %d, both %d, only tool %d, only baseline %d, tool relations not decided %d" % (
                              m["direction"], m["attribution"], m["tool"], m["base"], m["both"], m["only_t"],
                              m["only_b"], m["tool_unaligned_relations"]))
    nb = res.get("tool_types_no_baseline_searches")
    if nb:
        print("\ntool relations of types no baseline searches: %s" % nb)
    cv = res.get("callgraph_visibility")
    if cv:
        print("\ncall graph: tool relations whose two modules share a direct edge")
        print("  %-16s %9s %7s %11s %9s %7s %11s" % ("type", "relations", "visible", "not_visible", "same_mod",
                                                   "app-app", "app-app vis"))
        for t, v in cv.items():
            print("  %-16s %9d %7d %11d %9d %7d %11d" % (t, v.get("relations", 0), v.get("visible", 0),
                                                        v.get("not_visible", 0), v.get("same_module", 0),
                                                        v.get("app_app", 0), v.get("app_app_visible", 0)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--relations", default=None, help="tool relations.jsonl (may be missing)")
    ap.add_argument("--events", default=None, help="tool events.jsonl (default: next to --relations)")
    ap.add_argument("--baselines", default=bl.default_out_dir())
    ap.add_argument("--modules-json", default=os.path.join(bl.default_target_dir(), "modules.json"),
                    help="module kinds for the app-app columns")
    ap.add_argument("--line-slack", type=int, default=0, help="lines added on both sides of a statement")
    ap.add_argument("--same-module", action="store_true", help="keep same-module / same-app relations")
    ap.add_argument("--level", action="append", default=None,
                    help="compare only tool relations of this level (repeatable)")
    ap.add_argument("--sb-direction", choices=SB_DIRECTIONS, default="state",
                    help="how the publisher of a tool sb_route relation is found: the relation's state (default) "
                         "or the earlier rule by API name")
    ap.add_argument("--attribution", choices=ATTRIBUTIONS, default="service",
                    help="module of a message sent inside an API call: the sending service (default) or the caller")
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--json", default=None, help="also write the result as JSON")
    args = ap.parse_args(argv)
    events = args.events
    if events is None and args.relations:
        events = os.path.join(os.path.dirname(os.path.abspath(args.relations)), "events.jsonl")
    res = run(args.relations, events, args.baselines, args.line_slack, args.same_module, args.level,
              args.examples, args.modules_json, args.sb_direction, args.attribution)
    print_result(res)
    if args.json:
        bl.write_json(args.json, res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
