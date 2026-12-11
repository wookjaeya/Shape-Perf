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


GATED = ("on", "off", "some", "undecided")
DECIDING_VERDICT = {"off": "fails", "on": "holds", "some": "some", "undecided": "undecided"}
DEPENDENCY_LEVELS = ("resource_dependency", "required_candidate")
NO_RULE = "(no counted rule)"
ANY_RULE = "(one or more counted rules)"
ENTRY_FUNCTION = "the function is an entry function"
NO_FUNCTION = "no calling function (operation of the model)"
NO_EVENT = "(no event)"   # the side of a relation that has no event: the provider of an unknown row
WHOLE_PATHS = "none on any caller path (every path was followed to an entry function)"


def _status(x):
    return (x.get("activity") or {}).get("status") or "ungated"


def _where(site):
    site = site or {}
    return f"{site.get('file')}:{site.get('line')}"


def _config_guards(ev):
    """(guard record, where it stands) of the configuration guards of an event: its own and those of the call
    sites of its function."""
    a = ev.get("activity") or {}
    out = [(g, _where(g.get("site"))) for g in a.get("guards") or []]
    out += [(g, f"{_where(g.get('site'))} [call site in {g.get('caller')}]")
            for g in (a.get("callers") or {}).get("guards") or []]
    return out


def deciding_guards(ev):
    """Where the status of a gated event comes from: the guards whose verdict gives the status (fails for off,
    holds for on, ...), or the count of the guards that were not evaluated when that is the reason."""
    a = ev.get("activity") or {}
    st = _status(ev)
    want = DECIDING_VERDICT.get(st)
    sites = sorted({w for g, w in _config_guards(ev) if g.get("verdict") == want})
    if a.get("status_reason"):
        sites.append(f"not evaluated: {a['status_reason']}")
    if not sites:
        sites = sorted({f"{w} ({g.get('verdict')})" for g, w in _config_guards(ev)})
    return sites


def _call_of(ev):
    """(call id, module, API, file:line) that the rows of the deciding-call tables are grouped by."""
    return (ev.get("call") or ev.get("id"), ev.get("module"), ev.get("api") or ev.get("non_api_op"),
            _where(ev.get("loc")))


def _unevaluated_class(ev):
    """(own, callers) for the table of the ungated events: whether guards of the call itself were not evaluated,
    and what is known of the guards on the call paths above its function (design.md 3.10)."""
    a = ev.get("activity") or {}
    own = "yes" if a.get("guards_not_evaluated") else "no"
    cp = a.get("caller_paths") or {}
    # from the list of the paths when the event carries it (the paths are not all alike), else from the path
    # that the status was taken from (every path is like it)
    if cp.get("with_guards_not_evaluated") and cp["with_guards_not_evaluated"] < (cp.get("paths") or 0):
        callers = "some caller path has a guard that was not evaluated"
    elif (a.get("callers") or {}).get("guards_not_evaluated"):
        callers = "every caller path has a guard that was not evaluated"
    elif cp.get("with_guards_not_evaluated"):
        callers = "some caller path has a guard that was not evaluated"
    elif not ev.get("function"):
        callers = NO_FUNCTION
    elif a.get("callers_unknown") and a["callers_unknown"] != ENTRY_FUNCTION:   # (older events name the entry here)
        callers = "callers not seen: " + a["callers_unknown"]
    elif a.get("caller_paths_not_followed"):
        callers = "none on the part of the caller paths that was followed (a path does not end at an entry function)"
    else:
        # the function is an entry function, or every chain of call sites above it ends at one
        callers = WHOLE_PATHS
    return own, callers


def activity_tables(events, relations):
    """Tables that show what the activity statuses rest on (design.md 3.10, "what the tables show").

    Every table is counted from events.jsonl and relations.jsonl as they are; nothing is estimated."""
    ev_by_id = {e.get("id"): e for e in events}
    out = {}

    # events by deciding call
    rows = {}
    for e in events:
        st = _status(e)
        if st not in GATED:
            continue
        k = (st,) + _call_of(e) + ("; ".join(deciding_guards(e)),)
        rows[k] = rows.get(k, 0) + 1
    out["events_by_deciding_call"] = [
        {"status": k[0], "call": k[1], "module": k[2], "api": k[3], "loc": k[4], "guards": k[5], "events": n}
        for k, n in sorted(rows.items(), key=lambda kv: (GATED.index(kv[0][0]), -kv[1], str(kv[0])))]

    # ungated events by the guards that were not evaluated
    rows = {}
    for e in events:
        if _status(e) == "ungated":
            k = _unevaluated_class(e)
            rows[k] = rows.get(k, 0) + 1
    out["ungated_events_by_unevaluated_guards"] = [
        {"own_guards_not_evaluated": k[0], "callers": k[1], "events": n} for k, n in sorted(rows.items())]
    def total(pred):
        return sum(n for k, n in rows.items() if pred(*k))

    on_path = ("every", "some")
    out["ungated_events"] = {
        "total": sum(rows.values()),
        "with_a_guard_not_evaluated": total(lambda own, c: own == "yes" or c.startswith(on_path)),
        "with_own_guard_not_evaluated": total(lambda own, c: own == "yes"),
        "with_guard_not_evaluated_on_every_caller_path": total(lambda own, c: c.startswith("every")),
        "with_guard_not_evaluated_on_some_caller_path": total(lambda own, c: c.startswith("some")),
        "no_guard_not_evaluated_and_every_path_followed_to_an_entry_function":
            total(lambda own, c: own == "no" and c == WHOLE_PATHS),
        "no_guard_not_evaluated_on_the_part_seen_and_callers_not_all_seen":
            total(lambda own, c: own == "no" and not c.startswith(on_path) and c not in (WHOLE_PATHS, NO_FUNCTION)),
        "operations_of_the_model_without_a_call": total(lambda own, c: c == NO_FUNCTION),
    }

    # gated events by the counted rules that their configuration guards rest on
    rules = {}
    for e in events:
        st = _status(e)
        if st not in GATED:
            continue
        names = set()
        for g, _w in _config_guards(e):
            names |= set(g.get("counts") or {})
        for name in sorted(names) or [NO_RULE]:
            rules.setdefault(name, {}).setdefault(st, 0)
            rules[name][st] += 1
        if names:
            rules.setdefault(ANY_RULE, {}).setdefault(st, 0)
            rules[ANY_RULE][st] += 1
    out["gated_events_by_counted_rule"] = {k: rules[k] for k in sorted(rules)}

    if relations is None:
        return out

    # relations by the status of each side
    rows = {}
    for r in relations:
        a = r.get("activity") or {}
        k = tuple(NO_EVENT if a.get(side) is None else str(a[side]) for side in ("provider", "consumer")) + (_status(r),)
        rows[k] = rows.get(k, 0) + 1
    out["relations_by_side_status"] = [
        {"provider": k[0], "consumer": k[1], "status": k[2], "relations": n}
        for k, n in sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))]
    on = [k for k in rows if k[2] == "on"]
    out["on_relations"] = {
        "total": sum(rows[k] for k in on),
        "both_sides_on": sum(rows[k] for k in on if k[0] == "on" and k[1] == "on"),
        "one_side_on_other_without_configuration_guards": sum(rows[k] for k in on if "ungated" in k[:2]),
        "one_side_on_no_provider_event": sum(rows[k] for k in on if k[0] == NO_EVENT),
    }

    # relations by deciding call
    rows, by_module = {}, {}
    for r in relations:
        st = _status(r)
        if st not in GATED:
            continue
        a = r.get("activity") or {}
        sides = a.get("decided_by") or []
        calls, mods, apis, locs, guards = [], [], [], [], []
        for side in sides:
            e = ev_by_id.get(r.get(side)) or {}
            c = _call_of(e)
            calls.append(str(c[0])); mods.append(str(c[1])); apis.append(str(c[2])); locs.append(c[3])
            if a.get("status_reason"):
                n = (a.get("guards_not_evaluated") or {}).get(side)
                guards.append(f"no configuration guard; not evaluated: {n} guard(s) on the call path")
            else:
                guards.append("; ".join(deciding_guards(e)))
        k = (st, "+".join(sides), " + ".join(calls), " + ".join(mods), " + ".join(apis), " + ".join(locs),
             " | ".join(guards))
        rows[k] = rows.get(k, 0) + 1
        m = by_module.setdefault(st, {})
        m[k[3]] = m.get(k[3], 0) + 1
    out["relations_by_deciding_call"] = [
        {"status": k[0], "decided_by": k[1], "call": k[2], "module": k[3], "api": k[4], "loc": k[5], "guards": k[6],
         "relations": n}
        for k, n in sorted(rows.items(), key=lambda kv: (GATED.index(kv[0][0]), -kv[1], str(kv[0])))]
    out["relations_by_deciding_module"] = {
        st: dict(sorted(by_module[st].items(), key=lambda kv: (-kv[1], kv[0]))) for st in GATED if st in by_module}

    # app-app dependency rows as connections: one per unordered pair of actors, resource type and key
    conns = {}
    dep = [r for r in relations if r.get("level") in DEPENDENCY_LEVELS and r.get("layer") == "app-app"]
    for r in dep:
        pair = tuple(sorted((str(r.get("provider_actor")), str(r.get("consumer_actor")))))
        res = r.get("resource") or {}
        c = conns.setdefault((pair, str(res.get("type")), str(res.get("key"))),
                             {"rows": 0, "states": set(), "directions": set(), "statuses": {}})
        c["rows"] += 1
        c["states"].add(str(r.get("state")))
        c["directions"].add(f"{r.get('provider_actor')}>{r.get('consumer_actor')}")
        c["statuses"][_status(r)] = c["statuses"].get(_status(r), 0) + 1
    out["app_app_dependencies"] = {
        "rows": len(dep),
        "connections": len(conns),
        "unordered_actor_pairs": len({k[0] for k in conns}),
        "ordered_actor_pairs": len({(r.get("provider_actor"), r.get("consumer_actor")) for r in dep}),
        "connections_by_type": _count(conns, lambda k: k[1]),
        "rows_by_status": _count(dep, _status),
        "list": [{"actors": list(k[0]), "type": k[1], "key": k[2], "rows": c["rows"], "states": sorted(c["states"]),
                  "directions": sorted(c["directions"]), "statuses": dict(sorted(c["statuses"].items()))}
                 for k, c in sorted(conns.items())],
    }
    return out


def _rows_table(title, rows, cols, note=None):
    lines = [f"### {title}", ""]
    if note:
        lines += [note, ""]
    lines += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    def cell(v):
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        if isinstance(v, dict):
            return ", ".join(f"{k} {n}" for k, n in v.items())
        return str(v)

    for r in rows:
        lines.append("| " + " | ".join(cell(r.get(c)) for c in cols) + " |")
    if not rows:
        lines.append("| (none) |" + " |" * (len(cols) - 1))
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
            "events_with_rows_without_key": sum(1 for e in events if (e.get("resource") or {}).get("rows_without_key")),
        },
        "bound_hits": (run.get("bound_hits") or {}),
        "params": run.get("params"),
        "assumptions": run.get("assumptions"),
        "member_extent": {k: v for k, v in (run.get("member_extent") or {}).items()
                          if k not in ("calls", "violations", "not_summarised", "discarded_pass")},
        "type_rule": {k: v for k, v in (run.get("type_rule") or {}).items() if not k.endswith("sites")},
        "closed_world": dict({k: v for k, v in (run.get("closed_world") or {}).items()
                              if k not in ("decided_by_it", "named_by_strings")},
                             named_by_strings=len((run.get("closed_world") or {}).get("named_by_strings") or [])),
        "extractor_params": run.get("extractor_params"),
    }
    tables = activity_tables(events, relations)
    for k in ("events_by_deciding_call", "ungated_events", "ungated_events_by_unevaluated_guards",
              "gated_events_by_counted_rule"):
        data["activity"][k] = tables[k]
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
            "by_side_status": tables["relations_by_side_status"],
            "on_relations": tables["on_relations"],
            "by_deciding_call": tables["relations_by_deciding_call"],
            "by_deciding_module": tables["relations_by_deciding_module"],
            "undecided_by_unevaluated_guards_of_an_ungated_side":
                ((irun.get("activity") or {}).get("relations_undecided_by_unevaluated_guards_of_an_ungated_side")),
            "providers_all_off": sum(1 for r in relations
                                     if ((r.get("checks") or {}).get("providers_off") or {}).get("all")),
        }
        data["relations"]["app_app_dependencies"] = tables["app_app_dependencies"]
        data["same_actor"] = {
            "rows": len(same),
            "counts": (irun.get("counts") or {}).get("same_actor_pairs"),
            "same_task_rows": sum(1 for r in same if r.get("same_task")),
            "by_type": _count(same, lambda r: (r.get("resource") or {}).get("type")),
        }
        data["unprovided"] = {
            "total": len(unprov),
            "by_kind": _count(unprov, lambda r: r.get("kind")),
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
                         (g.get("correlation") or {}).get("effects_not_correlated_by_reason") or {}))
        md.append(_table("Not correlated, by reason (one count per event)",
                         (g.get("correlation") or {}).get("events_not_correlated_by_reason") or {}))
        up = g.get("unpinned_guard_reads") or {}
        md.append(f"Guards whose operands the extractor cut at guard_depth: {g.get('guards_cut_by_guard_depth')} "
                  f"in {g.get('calls_with_guard_cut_by_guard_depth')} calls. Counted while each guard is evaluated "
                  f"without pinned rows (sources, not events): initial zeros left out of verdicts (the copy is "
                  f"proven to run for the row) {up.get('initial_zero_sources_dropped')}; kept as a possible value "
                  f"{up.get('initial_zero_sources_kept')}. Bound hits: {g.get('bound_hits')}.\n")
        md.append(_table("Events with a guard that rests on a counted rule (all events)",
                         g.get("events_by_counted_rule") or {}))
        md.append(_cross_table("Gated events by the counted rules of their configuration guards (an event is in "
                               "every row whose rule one of its guards rests on)",
                               a["gated_events_by_counted_rule"], list(GATED)))
        md.append(f"`{NO_RULE}`: no configuration guard of the event reads a copied location or rests on an "
                  f"assumption that is counted; the guards read configuration objects where they are defined, or "
                  f"got no value. `{ANY_RULE}` and `{NO_RULE}` add up to the gated events.\n")
        md.append(_rows_table("Gated events by deciding call", a["events_by_deciding_call"],
                              ["status", "call", "api", "loc", "guards", "events"],
                              "The guards named are those whose verdict gives the status (fails for off, holds for "
                              "on). One row per call and set of guards; `events` counts key alternatives and actors."))
        ue = a["ungated_events"]
        md.append(_rows_table("Ungated events by the guards that were not evaluated",
                              a["ungated_events_by_unevaluated_guards"],
                              ["own_guards_not_evaluated", "callers", "events"],
                              f"Ungated events: {ue['total']}. With a guard that was not evaluated: "
                              f"{ue['with_a_guard_not_evaluated']} (own call {ue['with_own_guard_not_evaluated']}, "
                              f"every caller path {ue['with_guard_not_evaluated_on_every_caller_path']}, some caller "
                              f"path {ue['with_guard_not_evaluated_on_some_caller_path']}; an event can be in two of "
                              f"these). No such guard and every caller path followed to an entry function: "
                              f"{ue['no_guard_not_evaluated_and_every_path_followed_to_an_entry_function']}. No such "
                              f"guard on the part that was seen, callers not all seen: "
                              f"{ue['no_guard_not_evaluated_on_the_part_seen_and_callers_not_all_seen']}. Operations "
                              f"of the model (no call, no guard): {ue['operations_of_the_model_without_a_call']}."))
        c = g.get("callers") or {}
        if c:
            md.append("### Guards in the callers\n")
            md.append("The guards of the call sites of the function that holds an API call, when all its callers "
                      "are direct calls inside the module. One count per call site.\n")
            md.append(_table("Guards of call sites by kind", c.get("guards_by_kind") or {}))
            md.append(_table("Configuration guards of call sites by verdict",
                             c.get("configuration_guards_by_verdict") or {}))
            md.append(_table("Events whose status the callers changed", c.get("events_changed") or {}))
            md.append(f"In entry functions (nothing is above them): {c.get('functions_that_are_entry_functions')} "
                      f"functions, {c.get('effects_in_entry_functions')} effects, "
                      f"{c.get('events_in_entry_functions')} events.\n")
            for unit in ("functions", "effects", "events"):
                md.append(_table(f"{unit.capitalize()} whose callers are not all known, by reason "
                                 f"(one count per {unit[:-1]})",
                                 c.get(f"{unit}_without_known_callers_by_reason") or {}))
            md.append(f"With guards in the callers: {c.get('effects_with_caller_guards')} effects, "
                      f"{c.get('events_with_caller_guards')} events. With a guard that was not evaluated on some "
                      f"caller path, beside a path without guards: "
                      f"{c.get('effects_with_unevaluated_guard_on_some_caller_path')} effects, "
                      f"{c.get('events_with_unevaluated_guard_on_some_caller_path')} events. Below a call chain cut "
                      f"at caller_guard_depth: {c.get('effects_below_caller_guard_depth')} effects, "
                      f"{c.get('events_below_caller_guard_depth')} events. With a caller path that does not end at "
                      f"an entry function: {c.get('effects_with_caller_paths_not_followed')} effects, "
                      f"{c.get('events_with_caller_paths_not_followed')} events. Bound hits (one per function, "
                      f"actor and depth at which the walk stopped): {c.get('bound_hits')}.\n")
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
        aa = r["app_app_dependencies"]
        md.append(_rows_table("App-app dependencies as connections", aa["list"],
                              ["actors", "type", "key", "rows", "states", "directions", "statuses"],
                              f"Dependency rows between two applications: {aa['rows']}. One connection is one "
                              f"unordered pair of actors with one resource type and key: {aa['connections']} "
                              f"connections between {aa['unordered_actor_pairs']} unordered pairs of applications "
                              f"({aa['ordered_actor_pairs']} ordered pairs). A connection has one row for each state "
                              f"and direction."))
        ra = r["activity"]
        md.append("### Relations by activity status\n")
        md.append("A relation is `off` when the event of one side is off with the default configuration. "
                  "Off relations stay in relations.jsonl and keep their level. A relation is `on` when the sides "
                  "that have configuration guards are on; a side without configuration guards confirms nothing.\n")
        onr = ra["on_relations"]
        md.append(_rows_table("Relations by the status of each side", ra["by_side_status"],
                              ["provider", "consumer", "status", "relations"],
                              f"On relations: {onr['total']}. Both sides on: {onr['both_sides_on']}. One side on and "
                              f"the other without configuration guards: "
                              f"{onr['one_side_on_other_without_configuration_guards']}. Made undecided by guards "
                              f"that were not evaluated on the path of a side without configuration guards: "
                              f"{ra['undecided_by_unevaluated_guards_of_an_ungated_side'] or {}}."))
        md.append(_rows_table("Gated relations by deciding call", ra["by_deciding_call"],
                              ["status", "decided_by", "call", "api", "loc", "guards", "relations"],
                              "The call of the side that gives the status. A relation that both sides decide is one "
                              "row with both calls."))
        md.append(_cross_table("Gated relations by the module of the deciding call",
                               ra["by_deciding_module"]))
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
        md.append(_table("By kind (no_provider: no event provides the state; providers_without_actor: the "
                         "tool found no actor for the providing events, which does not say that their code is "
                         "not run; providers_off: every provider has an actor and is off with the default "
                         "configuration; providers_off_or_without_actor: the providers that have an actor are "
                         "off and others have no actor)", p["by_kind"]))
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
    if data.get("assumptions"):
        md.append("## Assumptions\n")
        md.extend(f"- `{a['name']}`: {a['text']}" for a in data["assumptions"])
        me = data.get("member_extent") or {}
        if me:
            md.append(f"\n`member_extent_of_calls_to_other_modules` (run.json `member_extent`, rule "
                      f"`{me.get('unsummarised_rule')}` for callees not summarised completely): applied to "
                      f"{me.get('applied', 0)} call arguments ({me.get('applied_callee_in_build', 0)} with the callee's "
                      f"code in the build, {me.get('applied_over_unsummarised', 0)} over a gap in its summary, "
                      f"{me.get('applied_with_print_only_conversions', 0)} with a callee that converts the address "
                      f"to an integer it only prints: "
                      f"{(me.get('print_only_conversions') or {}).get('sites', [])}), "
                      f"violated {me.get('violated', 0)}, not applied "
                      f"{sum((me.get('not_applied') or {}).values())} {me.get('not_applied') or {}}.")
            dp = (run.get("member_extent") or {}).get("discarded_pass") or {}
            if dp.get("modules"):
                md.append(f"\nIndexes set aside when the bindings were decided again (run.json "
                          f"`member_extent.discarded_pass`, modules {dp['modules']}): not applied "
                          f"{dp.get('not_applied') or {}} at "
                          f"{[c['module'] + ' ' + c['site']['file'] + ':' + str(c['site']['line']) + ' ' + c['callee'] for c in dp.get('not_summarised') or []]}.")
        tr = run.get("type_rule") or {}
        if tr:
            md.append(f"\n`c_type_rule_for_reads_not_placed` (run.json `type_rule`): {tr.get('reads', 0)} reads on the "
                      f"indexes used {tr.get('sites') or []}, {tr.get('discarded_pass_reads', 0)} on the indexes set "
                      f"aside; copies the rule does not cover: {tr.get('copies', 0)} on the indexes used, "
                      f"{tr.get('discarded_pass_copies', 0)} on the indexes set aside.")
        cw = data.get("closed_world") or {}
        if cw:
            md.append(f"\nClosed world of the build (run.json `closed_world`): {cw.get('modules_known', 0)} modules "
                      f"with the build's symbol list, {cw.get('treated_as_internal', 0)} of "
                      f"{cw.get('external_definitions', 0)} external definitions referenced by no other module; "
                      f"{cw.get('named_by_strings', 0)} more kept open because the build names them in a string.")
        md.append("")

    mdp = os.path.join(outdir, "report.md")
    with open(mdp, "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    jp = os.path.join(outdir, "report.json")
    write_json(jp, data)
    return {"markdown": mdp, "json": jp}
