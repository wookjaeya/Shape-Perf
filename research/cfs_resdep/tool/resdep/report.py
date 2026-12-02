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
