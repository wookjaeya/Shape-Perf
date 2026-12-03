"""Summary tables of an output directory, as Markdown and JSON."""

import os

from . import LEVELS
from .util import ResdepError, load_json, read_jsonl, write_json


def _count(rows, keyf):
    out = {}
    for r in rows:
        k = keyf(r)
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], str(kv[0]))))


def _cross(rows, f1, f2):
    out = {}
    for r in rows:
        a, b = str(f1(r)), str(f2(r))
        out.setdefault(a, {})
        out[a][b] = out[a].get(b, 0) + 1
    return dict(sorted(out.items()))


def _table(title, d, cols=("value", "count")):
    lines = [f"### {title}", "", f"| {cols[0]} | {cols[1]} |", "|---|---:|"]
    for k, v in d.items():
        lines.append(f"| {k} | {v} |")
    if not d:
        lines.append("| (none) | 0 |")
    return "\n".join(lines) + "\n"


def _cross_table(title, d, columns=None):
    cols = columns or sorted({c for row in d.values() for c in row})
    lines = [f"### {title}", "", "| | " + " | ".join(cols) + " | total |",
             "|---|" + "---:|" * (len(cols) + 1)]
    for k, row in d.items():
        lines.append(f"| {k} | " + " | ".join(str(row.get(c, 0)) for c in cols) + f" | {sum(row.values())} |")
    if not d:
        lines.append("| (none) |" + " |" * (len(cols) + 1))
    return "\n".join(lines) + "\n"


def run_report(outdir):
    ev_path = os.path.join(outdir, "events.jsonl")
    if not os.path.exists(ev_path):
        raise ResdepError(f"{outdir}: no events.jsonl (run 'resdep resolve' with -o {outdir})")
    events = read_jsonl(ev_path)
    rel_path = os.path.join(outdir, "relations.jsonl")
    relations = read_jsonl(rel_path) if os.path.exists(rel_path) else None
    same = read_jsonl(os.path.join(outdir, "same_actor.jsonl")) if os.path.exists(
        os.path.join(outdir, "same_actor.jsonl")) else []
    unprov = read_jsonl(os.path.join(outdir, "unprovided.jsonl")) if os.path.exists(
        os.path.join(outdir, "unprovided.jsonl")) else []
    unresolved = load_json(os.path.join(outdir, "unresolved.json")) if os.path.exists(
        os.path.join(outdir, "unresolved.json")) else {}
    run = load_json(os.path.join(outdir, "run.json")) if os.path.exists(os.path.join(outdir, "run.json")) else {}
    irun = load_json(os.path.join(outdir, "infer_run.json")) if os.path.exists(
        os.path.join(outdir, "infer_run.json")) else {}

    rt = lambda e: (e.get("resource") or {}).get("type")
    res = lambda e: (e.get("resource") or {}).get("resolution")
    data = {
        "events": {
            "total": len(events),
            "by_resource_type": _count(events, rt),
            "by_op": _count(events, lambda e: e.get("op")),
            "by_layer": _count(events, lambda e: e.get("layer")),
            "by_resolution": _count(events, res),
            "type_x_resolution": _cross(events, rt, res),
            "type_x_op": _cross(events, rt, lambda e: e.get("op")),
            "by_actor": _count(events, lambda e: e.get("actor")),
            "without_actor": sum(1 for e in events if not e.get("actor")),
            "without_tasks_by_reason": _count([e for e in events if not e.get("tasks")],
                                              lambda e: e.get("context_reason")),
            "by_source": _count([e for e in events if res(e) != "unknown"],
                                lambda e: (e.get("resource") or {}).get("source", "").split(" (")[0]
                                .split(" ")[0] if (e.get("resource") or {}).get("source") else None),
        },
        "unresolved": {
            "keys": unresolved.get("unresolved_keys"),
            "by_reason": unresolved.get("by_reason"),
            "by_reason_detail_top": {c: dict(list(d.items())[:10])
                                     for c, d in (unresolved.get("by_reason_detail") or {}).items()},
            "partially_resolved_parts": unresolved.get("partially_resolved_parts"),
            "apis_not_in_model": unresolved.get("apis_not_in_model"),
            "configuration_problems": unresolved.get("configuration_problems"),
        },
        "activity": {
            "events_by_status": _count(events, lambda e: (e.get("activity") or {}).get("status") or "ungated"),
            "events_status_x_layer": _cross(events, lambda e: (e.get("activity") or {}).get("status") or "ungated",
                                            lambda e: e.get("layer")),
            "guards": {k: v for k, v in (run.get("activity") or {}).items() if k != "evaluator"},
        },
        "bound_hits": (run.get("bound_hits") or {}),
        "params": run.get("params"),
        "extractor_params": run.get("extractor_params"),
    }
    if relations is not None:
        lev = lambda r: r.get("level")
        data["relations"] = {
            "total": len(relations),
            "by_level": {l: sum(1 for r in relations if r.get("level") == l) for l in LEVELS},
            "level_x_type": _cross(relations, lev, lambda r: (r.get("resource") or {}).get("type")),
            "level_x_layer": _cross(relations, lev, lambda r: r.get("layer")),
            "level_x_match": _cross(relations, lev, lambda r: r.get("match")),
            "by_state": _count([r for r in relations if r.get("state")], lambda r: f"{(r.get('resource') or {}).get('type')}.{r.get('state')}"),
            "not_required_because": _count(
                [x for r in relations if r.get("level") == "resource_dependency"
                 for x in ((r.get("checks") or {}).get("not_required_because") or ["(none)"])], lambda x: x),
            "with_removals": sum(1 for r in relations if r.get("removals")),
            "actor_pairs": len({(r.get("provider_actor"), r.get("consumer_actor")) for r in relations
                                if r.get("level") in ("resource_dependency", "required_candidate")}),
        }
        act = lambda r: (r.get("activity") or {}).get("status") or "ungated"
        slv = {}
        for r in relations:
            d = slv.setdefault(act(r), {}).setdefault(str(r.get("level")), {})
            d[str(r.get("layer"))] = d.get(str(r.get("layer")), 0) + 1
        ev_by_id = {e.get("id"): e for e in events}

        def off_row(r):
            a = r.get("activity") or {}
            sites = []
            for side in a.get("decided_by") or []:
                e = ev_by_id.get(r.get(side)) or {}
                ea = e.get("activity") or {}
                for g in (ea.get("guards") or []) + ((ea.get("callers") or {}).get("guards") or []):
                    if g.get("verdict") == "fails":
                        sites.append(f"{(g.get('site') or {}).get('file')}:{(g.get('site') or {}).get('line')}")
            return {"provider": r.get("provider"), "consumer": r.get("consumer"),
                    "resource": r.get("resource"), "level": r.get("level"), "layer": r.get("layer"),
                    "decided_by": a.get("decided_by"), "basis": a.get("basis"),
                    "failing_guards": sorted(set(sites)), "other_writers": a.get("other_writers")}

        data["relations"]["activity"] = {
            "by_status": _count(relations, act),
            "status_x_level": _cross(relations, act, lev),
            "status_x_layer": _cross(relations, act, lambda r: r.get("layer")),
            "status_level_layer": {st: slv[st] for st in sorted(slv)},
            "off": [off_row(r) for r in relations if act(r) == "off"],
            "same_actor_by_status": _count(same, act),
            "unprovided_by_status": _count(unprov, act),
        }
        data["same_actor"] = {
            "rows": len(same),
            "counts": (irun.get("counts") or {}).get("same_actor_pairs"),
            "same_task_rows": sum(1 for r in same if r.get("same_task")),
            "by_type": _count(same, lambda r: (r.get("resource") or {}).get("type")),
        }
        data["unprovided"] = {
            "total": len(unprov),
            "by_type_state": _count(unprov, lambda r: f"{(r.get('resource') or {}).get('type')}.{r.get('state')}"),
            "tolerated": sum(1 for r in unprov if r.get("unmet_pre_tolerated") is True),
            "with_unresolved_providers": sum(1 for r in unprov if r.get("providers_with_unresolved_key")),
        }

    md = ["# resdep report", "", f"Output directory: `{os.path.abspath(outdir)}`", ""]
    e = data["events"]
    md.append(f"## Events ({e['total']}; without actor: {e['without_actor']})\n")
    md.append(_cross_table("Events by resource type and resolution", e["type_x_resolution"],
                           ["must", "may", "unknown"]))
    md.append(_cross_table("Events by resource type and operation", e["type_x_op"]))
    md.append(_table("Events by layer", e["by_layer"]))
    md.append(_table("Events by actor", e["by_actor"]))
    md.append(_table("Events without execution context, by reason", e["without_tasks_by_reason"]))
    md.append(_table("Resolved keys by source kind", e["by_source"]))
    a = data["activity"]
    md.append("## Activity with the default configuration\n")
    md.append("Status of an event from the guards of its call that test configuration values (default table "
              "images, non-zero initializers). `on` and `off` say nothing about run-time guards, and nothing "
              "about tables loaded later.\n")
    md.append(_table("Events by activity status", a["events_by_status"]))
    md.append(_cross_table("Events by activity status and layer", a["events_status_x_layer"]))
    g = a["guards"]
    if g:
        md.append(_table("Guards by kind (one count per call)", g.get("guards_by_kind") or {}))
        md.append(_table("Configuration guards by verdict", g.get("configuration_guards_by_verdict") or {}))
        md.append(_table("Undecided configuration guards by reason", g.get("undecided_by_reason") or {}))
        md.append(_table("Guards not evaluated, by reason", g.get("not_evaluated_guards_by_reason") or {}))
        top = dict(sorted((g.get("run_time_guards_by_reason") or {}).items(), key=lambda kv: -kv[1])[:25])
        md.append(_table("Run-time guards by reason (25 most frequent)", top))
        md.append(_table("Row correlation", {k: v for k, v in (g.get("correlation") or {}).items()
                                             if not isinstance(v, dict)}))
        md.append(_table("Not correlated, by reason (one count per effect of a call)",
                         (g.get("correlation") or {}).get("not_correlated_by_reason") or {}))
        md.append(f"Guards whose operands the extractor cut at guard_depth: {g.get('guards_cut_by_guard_depth')} "
                  f"in {g.get('calls_with_guard_cut_by_guard_depth')} calls. Initial zeros left out of verdicts "
                  f"(the copy is proven to run for the row): {g.get('initial_zero_sources_dropped')}; kept as a "
                  f"possible value: {g.get('initial_zero_sources_kept')}. Bound hits: {g.get('bound_hits')}.\n")
        md.append(_table("Events with a guard that rests on a counted rule", g.get("events_by_counted_rule") or {}))
        c = g.get("callers") or {}
        if c:
            md.append("### Guards in the callers\n")
            md.append("The guards of the call sites of the function that holds an API call, when all its callers "
                      "are direct calls inside the module. One count per call site.\n")
            md.append(_table("Guards of call sites by kind", c.get("guards_by_kind") or {}))
            md.append(_table("Configuration guards of call sites by verdict",
                             c.get("configuration_guards_by_verdict") or {}))
            md.append(_table("Events whose status the callers changed", c.get("events_changed") or {}))
            md.append(_table("Effects whose function has callers that are not all known, by reason",
                             c.get("effects_without_known_callers_by_reason") or {}))
            md.append(f"Effects with guards in the callers: {c.get('effects_with_caller_guards')}. "
                      f"Bound hits: {c.get('bound_hits')}.\n")
    u = data["unresolved"]
    md.append(f"## Unresolved keys ({u.get('keys')})\n")
    md.append(_table("By reason (first reason of each key)", u.get("by_reason") or {}))
    for c, d in (u.get("by_reason_detail_top") or {}).items():
        md.append(_table(f"Details: {c}", d))
    md.append(_table("Unresolved parts of partially resolved keys", u.get("partially_resolved_parts") or {}))
    md.append(_table("API calls in the facts that the model does not describe", u.get("apis_not_in_model") or {}))
    if relations is not None:
        r = data["relations"]
        md.append(f"## Relations ({r['total']})\n")
        md.append(_table("By level", r["by_level"]))
        md.append(_cross_table("Level by resource type", r["level_x_type"]))
        md.append(_cross_table("Level by layer", r["level_x_layer"]))
        md.append(_cross_table("Level by match", r["level_x_match"]))
        md.append(_table("Connecting states", r["by_state"]))
        md.append(_table("Why a resource dependency is not a required candidate", r["not_required_because"]))
        md.append(f"Relations with removals attached: {r['with_removals']}. "
                  f"Actor pairs with a resource dependency: {r['actor_pairs']}.\n")
        ra = r["activity"]
        md.append("### Relations by activity status\n")
        md.append("A relation is `off` when the event of one side is off with the default configuration. "
                  "Off relations stay in relations.jsonl and keep their level.\n")
        md.append(_cross_table("Activity status by level", ra["status_x_level"]))
        md.append(_cross_table("Activity status by layer", ra["status_x_layer"]))
        lines = ["### Activity status by level and layer", "", "| status | level | layer | count |", "|---|---|---|---:|"]
        for st, lv in ra["status_level_layer"].items():
            for l, layers in sorted(lv.items()):
                for layer, n in sorted(layers.items()):
                    lines.append(f"| {st} | {l} | {layer} | {n} |")
        md.append("\n".join(lines) + "\n")
        lines = [f"### Off relations ({len(ra['off'])})", "",
                 "| provider | consumer | resource | level | layer | off side | failing guard | basis | run-time writers |",
                 "|---|---|---|---|---|---|---|---|---:|"]
        for o in ra["off"]:
            res_ = o.get("resource") or {}
            lines.append(f"| {o['provider']} | {o['consumer']} | {res_.get('type')} {res_.get('key')} | {o['level']} "
                         f"| {o['layer']} | {', '.join(o.get('decided_by') or [])} "
                         f"| {', '.join(o.get('failing_guards') or [])} | {o.get('basis')} | {o.get('other_writers')} |")
        if not ra["off"]:
            lines.append("| (none) | | | | | | | | |")
        md.append("\n".join(lines) + "\n")
        md.append(f"Pairs inside one actor by activity status: {ra['same_actor_by_status']}. "
                  f"Consumers without a provider by activity status: {ra['unprovided_by_status']}.\n")
        s = data["same_actor"]
        md.append("## Pairs inside one actor (by-product, not results)\n")
        md.append(f"Rows in same_actor.jsonl: {s['rows']} (same task: {s['same_task_rows']}). "
                  f"Pair counts: {s['counts']}.\n")
        md.append(_table("By resource type", s["by_type"]))
        p = data["unprovided"]
        md.append(f"## Consumers without a provider in the configuration ({p['total']})\n")
        md.append(f"Tolerated by the API: {p['tolerated']}. With providers whose key is unresolved: "
                  f"{p['with_unresolved_providers']}.\n")
        md.append(_table("By resource type and state", p["by_type_state"]))
    bh = data["bound_hits"]
    md.append("## Bounds\n")
    md.append(_table("Pass 4 bound hits", bh.get("pass4") or {}))
    md.append(_table("Extractor bound hits (sum over modules)", bh.get("extractor_total") or {}))
    md.append(_table("Extractor bound hits per module (non-zero)",
                     {m: ", ".join(f"{k} {v}" for k, v in d.items()) for m, d in
                      (bh.get("extractor_per_module") or {}).items()}, ("module", "hits")))
    md.append("## Parameters\n")
    md.append("```\n" + "\n".join(f"{k} = {v}" for k, v in (data.get("params") or {}).items()) + "\n```\n")

    mdp = os.path.join(outdir, "report.md")
    with open(mdp, "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    jp = os.path.join(outdir, "report.json")
    write_json(jp, data)
    return {"markdown": mdp, "json": jp}
