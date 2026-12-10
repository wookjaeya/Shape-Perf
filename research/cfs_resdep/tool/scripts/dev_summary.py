#!/usr/bin/env python3
"""Small summary files of a development run (written by run_dev.sh --records DIR).

usage: dev_summary.py --out <run output dir> --records <dir>

Reads the run outputs (pipeline/, variant_indirect/, extract_run.json, baselines/, compare.json,
times.tsv, tests.tsv, sha256.txt) and writes into <dir>: counts.json, params.json and TSV tables
(events, relations, unresolved keys, bounds, baselines, times, tests, sha256). Every file is small text.

Tables of the activity statuses (docs/design.md 3.10), all taken from report.json:
  relations_side_status.tsv              relations by the status of the provider side and of the consumer side
  events_deciding_calls.tsv              gated events by the call and the guards that give the status
  relations_deciding_calls.tsv           gated relations by the call of the side that gives the status
  events_ungated_unevaluated.tsv         ungated events by the guards of the call path that were not evaluated
  events_gated_rules.tsv                 gated events by the counted rules that their guards rest on
  dependencies_app_app_connections.tsv   app-app dependency rows as (unordered pair, type, key) connections
  relations_start_order.tsv              relations by consumer_may_run_before_provider and level/layer (design 3.13)
"""
import argparse
import collections
import json
import os
import shutil


def jl(path):
    with open(path) as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def load(path):
    with open(path) as f:
        return json.load(f)


def tsv(path, header, rows):
    with open(path, "w") as f:
        f.write("\t".join(header) + "\n")
        for r in rows:
            f.write("\t".join("" if v is None else str(v) for v in r) + "\n")


def cross(rows, a, b):
    t = collections.defaultdict(collections.Counter)
    for r in rows:
        t[a(r)][b(r)] += 1
    return t


def table(path, first, t, cols=None):
    cols = cols or sorted({c for v in t.values() for c in v}, key=str)
    rows = [[k] + [t[k].get(c, 0) for c in cols] + [sum(t[k].values())] for k in sorted(t, key=str)]
    rows.append(["total"] + [sum(t[k].get(c, 0) for k in t) for c in cols] + [sum(sum(v.values()) for v in t.values())])
    tsv(path, [first] + [str(c) for c in cols] + ["total"], rows)


LEVELS = ["association", "resource_dependency", "required_candidate", "unknown"]

SPACE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the research space


def record_path(path, work, space=SPACE):
    """A path for a record file: `$RESDEP_WORK/...` under the work directory, relative under the research
    space; any other absolute path keeps its last component only. A record never holds an absolute path of
    the machine it was written on."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return path
    for base, name in ((work, "$RESDEP_WORK"), (space, "")):
        if not base:
            continue
        b = os.path.normpath(base)
        if path == b or path.startswith(b + os.sep):
            rest = path[len(b):].lstrip(os.sep)
            return (name + "/" + rest).rstrip("/") if name else (rest or ".")
    return "(outside the work directory)/" + os.path.basename(path)


def scrub_paths(obj, work, space=SPACE):
    if isinstance(obj, dict):
        return {k: scrub_paths(v, work, space) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_paths(v, work, space) for v in obj]
    return record_path(obj, work, space)


def write_params(path, run, ext, work, space=SPACE):
    """params.json of the records: the parameters and the inputs of the run, with the paths of the inputs
    written relative to $RESDEP_WORK or to the research space."""
    params = scrub_paths({"pass4": run["params"], "extractor": ext["params"], "inputs": run["inputs"],
                          "tool": run["tool"]}, work, space)
    with open(path, "w") as f:
        json.dump(params, f, indent=1, sort_keys=True)
        f.write("\n")
    return params


def run_counts(d):
    ev = list(jl(os.path.join(d, "events.jsonl")))
    rel = list(jl(os.path.join(d, "relations.jsonl")))
    rep = load(os.path.join(d, "report.json"))
    return ev, rel, rep


def stage2_counts(ev, rel, run, infer_counts):
    """The uses of the rules of docs/design.md 3.14 in one run: the events of the step that needs its instances, of
    the messages sent inside API calls and of the messages that trigger operations; the command codes of the sends;
    the relations those events form; the coverage record of the side-effect transmits."""
    eff = lambda e: str(e.get("effect") or "")
    kinds = {"step_pre": lambda e: eff(e).startswith("steps["), "side_effect_transmit": lambda e: eff(e).startswith(
        "side_effects["), "trigger": lambda e: eff(e) == "trigger_message"}
    ids = {k: {e["id"] for e in ev if f(e)} for k, f in kinds.items()}
    out = {}
    for k, s in ids.items():
        rows = [r for r in rel if r.get("provider") in s or r.get("consumer") in s]
        out[k] = {"events": len(s), "relations": len(rows),
                  "relations_by_level": dict(collections.Counter(r["level"] for r in rows))}
    st = run.get("start_order") or {}
    out["step_pre"]["pass4"] = st.get("step_pre")
    tx = run.get("side_effect_transmits") or {}
    out["side_effect_transmit"]["pass4"] = {k: v for k, v in tx.items() if k != "coverage"}
    out["side_effect_transmit"]["coverage"] = {k: v for k, v in (tx.get("coverage") or {}).items()
                                               if k not in ("by_transmitting_function",)}
    out["side_effect_transmit"]["associations_dropped"] = infer_counts.get("side_effect_associations_dropped")
    out["side_effect_transmit"]["never_enabled"] = infer_counts.get("side_transmits_never_enabled")
    out["side_effect_transmit"]["never_enabled_by_task_order"] = infer_counts.get(
        "side_transmits_never_enabled_by_task_order")
    out["side_effect_transmit"]["requires_without_provider"] = infer_counts.get(
        "side_transmits_requires_without_provider")
    out["command_codes"] = dict(run.get("command_codes") or {},
                                excluded_pairs=infer_counts.get("command_code_excluded_pairs"),
                                relations_with_code_check=sum(1 for r in rel if (r.get("checks") or {}).get(
                                    "command_code")))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--records", required=True)
    a = ap.parse_args()
    out, rec = a.out, a.records
    os.makedirs(rec, exist_ok=True)
    P = os.path.join(out, "pipeline")
    ev, rel, rep = run_counts(P)
    rtype = lambda r: r["resource"]["type"]

    table(os.path.join(rec, "events_type_op.tsv"), "type", cross(ev, rtype, lambda e: e["op"]))
    table(os.path.join(rec, "events_type_resolution.tsv"), "type",
          cross(ev, rtype, lambda e: e["resource"]["resolution"]), ["must", "may", "unknown"])
    table(os.path.join(rec, "events_layer_resolution.tsv"), "layer",
          cross(ev, lambda e: e["layer"], lambda e: e["resource"]["resolution"]), ["must", "may", "unknown"])
    table(os.path.join(rec, "relations_type_level.tsv"), "type", cross(rel, rtype, lambda r: r["level"]), LEVELS)
    table(os.path.join(rec, "relations_layer_level.tsv"), "layer",
          cross(rel, lambda r: r.get("layer"), lambda r: r["level"]), LEVELS)
    table(os.path.join(rec, "relations_ops_level.tsv"), "provider_op>consumer_op",
          cross(rel, lambda r: f"{r.get('provider_op')}>{r.get('consumer_op')}", lambda r: r["level"]), LEVELS)
    table(os.path.join(rec, "relations_match_level.tsv"), "match",
          cross(rel, lambda r: r.get("match"), lambda r: r["level"]), LEVELS)
    dep = [r for r in rel if r["level"] in ("resource_dependency", "required_candidate")]
    table(os.path.join(rec, "dependencies_type_state_layer.tsv"), "type.state",
          cross(dep, lambda r: f"{r['resource']['type']}.{r['state']}", lambda r: r.get("layer")))
    pairs = collections.Counter((r.get("provider_actor"), r.get("consumer_actor"), r["resource"]["type"])
                                for r in dep if r.get("layer") == "app-app")
    tsv(os.path.join(rec, "dependencies_app_app_pairs.tsv"), ["provider", "consumer", "type", "relations"],
        [[p, c, t, n] for (p, c, t), n in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))])

    act = lambda r: (r.get("activity") or {}).get("status") or "ungated"
    statuses = ["on", "off", "some", "undecided", "ungated"]
    table(os.path.join(rec, "events_layer_activity.tsv"), "layer", cross(ev, lambda e: e["layer"], act), statuses)
    table(os.path.join(rec, "relations_level_layer_activity.tsv"), "level/layer",
          cross(rel, lambda r: f"{r['level']}/{r.get('layer')}", act), statuses)
    # start-up order (docs/design.md 3.13): the value of consumer_may_run_before_provider by level and layer
    order = lambda r: (r.get("checks") or {}).get("consumer_may_run_before_provider") or "(no check)"
    table(os.path.join(rec, "relations_start_order.tsv"), "start order",
          cross(rel, order, lambda r: f"{r['level']}/{r.get('layer')}"))
    guards = (rep["activity"]["guards"] or {})
    rows = [["kind", k, v] for k, v in (guards.get("guards_by_kind") or {}).items()]
    rows += [["verdict", k, v] for k, v in (guards.get("configuration_guards_by_verdict") or {}).items()]
    rows += [["run-time", k, v] for k, v in sorted((guards.get("run_time_guards_by_reason") or {}).items(),
                                                     key=lambda kv: (-kv[1], kv[0]))]
    rows += [["not evaluated", k, v] for k, v in (guards.get("not_evaluated_guards_by_reason") or {}).items()]
    rows += [["undecided", k, v] for k, v in (guards.get("undecided_by_reason") or {}).items()]
    tsv(os.path.join(rec, "guards.tsv"), ["kind", "reason", "count"], rows)

    def cell(v):
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        if isinstance(v, dict):
            return ", ".join(f"{k} {n}" for k, n in v.items())
        return v

    def rows_tsv(name, rows, cols):
        tsv(os.path.join(rec, name), cols, [[cell(r.get(c)) for c in cols] for r in rows])

    ra = rep["relations"]["activity"]
    rows_tsv("relations_side_status.tsv", ra["by_side_status"], ["provider", "consumer", "status", "relations"])
    rows_tsv("events_deciding_calls.tsv", rep["activity"]["events_by_deciding_call"],
             ["status", "call", "module", "api", "loc", "guards", "events"])
    rows_tsv("relations_deciding_calls.tsv", ra["by_deciding_call"],
             ["status", "decided_by", "call", "module", "api", "loc", "guards", "relations"])
    rows_tsv("events_ungated_unevaluated.tsv", rep["activity"]["ungated_events_by_unevaluated_guards"],
             ["own_guards_not_evaluated", "callers", "events"])
    rules = rep["activity"]["gated_events_by_counted_rule"]
    gated = ["on", "off", "some", "undecided"]
    tsv(os.path.join(rec, "events_gated_rules.tsv"), ["rule"] + gated + ["total"],
        [[k] + [v.get(st, 0) for st in gated] + [sum(v.values())] for k, v in rules.items()])
    aa = rep["relations"]["app_app_dependencies"]
    rows_tsv("dependencies_app_app_connections.tsv", aa["list"],
             ["actors", "type", "key", "rows", "states", "directions", "statuses"])

    un = rep["unresolved"]
    rows = [["first_reason", k, v] for k, v in un["by_reason"].items()]
    for cat, det in un["by_reason_detail_top"].items():
        rows += [[f"detail:{cat}", k, v] for k, v in det.items()]
    rows += [["unresolved_part", k, v] for k, v in un["partially_resolved_parts"].items()]
    tsv(os.path.join(rec, "unresolved.tsv"), ["kind", "reason", "count"], rows)

    run = load(os.path.join(P, "run.json"))
    ext = load(os.path.join(out, "extract_run.json"))
    bh = run["bound_hits"]
    rows = [["pass4", k, run["params"].get(k), v] for k, v in bh["pass4"].items()]
    rows += [["extractor", k, ext["params"].get(k.split(".")[-1]), v] for k, v in bh["extractor_total"].items()]
    # depth cuts outside API calls and globals (design.md 3.10, 3.14): counted apart by the extractor
    for part in ("recorded_call_cuts", "call_guard_cuts", "store_guard_cuts"):
        rows += [["extractor", f"{part}.{k}", ext["params"].get(k), v] for k, v in (ext.get(part) or {}).items()]
    rows += [["pass4", "weak_sources_dropped", run["params"].get("weak_sources"),
              run["stats"].get("weak_sources_dropped", 0)]]
    tsv(os.path.join(rec, "bounds.tsv"), ["stage", "bound", "value", "hits"], rows)

    cmp_ = load(os.path.join(out, "compare.json"))
    rows = []
    for b, types in cmp_["baselines"].items():
        for t, v in types.items():
            rows.append([b, t, v.get("relations"), v.get("cross_module"), v.get("module_pairs"), v.get("app_app")])
    tsv(os.path.join(rec, "baselines.tsv"), ["baseline", "type", "relations", "cross_module", "module_pairs",
                                             "app_app"], rows)
    rows = []
    for b, c in cmp_["compare"].items():
        for t, v in (c.get("table") or {}).items():
            if isinstance(v, dict) and "tool" in v:
                rows.append([b, t] + [v.get(k) for k in ("tool", "in_api", "base", "both_t", "both_b", "only_t",
                                                         "only_t_api", "only_b")])
        mp = c.get("module_pairs")
        if isinstance(mp, dict):
            rows.append([b, "sb_route module pairs"] + [mp.get(k) for k in ("tool", None, "base", "both", "both",
                                                                              "only_t", None, "only_b")])
    tsv(os.path.join(rec, "compare.tsv"), ["baseline", "type", "tool", "in_api", "base", "both_t", "both_b",
                                           "only_t", "only_t_api", "only_b"], rows)
    # the SB module pairs by form of the comparison (compare.py): earlier rule, levels only, state direction with
    # the two attributions of a message sent inside an API call; and the pairs found by one side only
    rows, lists = [], []
    for form, name in (("earlier", "compare_earlier.json"), ("level_only", "compare_level_only.json"),
                       ("state", "compare.json")):
        path = os.path.join(out, name)
        if not os.path.exists(path):
            continue
        c = load(path)
        for b, e in c["compare"].items():
            for mp in (e.get("module_pairs"), e.get("module_pairs_other_attribution")):
                if not isinstance(mp, dict):
                    continue
                rows.append([form, b, ",".join(c["parameters"].get("levels") or ["all"]), mp.get("direction"),
                             mp.get("attribution"), mp["tool"], mp["base"], mp["both"], mp["only_t"], mp["only_b"],
                             mp["tool_unaligned_relations"]])
                if form == "state" and b == "sbgraph_tables":
                    keys = mp.get("tool_pair_keys") or {}
                    lists += [[mp["attribution"], "only_tool", p, ",".join(keys.get(p, []))]
                              for p in mp["only_tool_pairs"]]
                    lists += [[mp["attribution"], "only_baseline", p, ""] for p in mp["only_baseline_pairs"]]
    tsv(os.path.join(rec, "compare_module_pairs.tsv"), ["form", "baseline", "levels", "direction", "attribution",
                                                        "tool", "base", "both", "only_t", "only_b",
                                                        "tool_relations_not_decided"], rows)
    tsv(os.path.join(rec, "compare_module_pairs_lists.tsv"), ["attribution", "side", "pair", "tool_keys"], lists)

    shutil.copyfile(os.path.join(out, "times.tsv"), os.path.join(rec, "times.tsv"))
    tests = {}
    tests_tsv = os.path.join(out, "tests.tsv")
    if os.path.exists(tests_tsv):
        shutil.copyfile(tests_tsv, os.path.join(rec, "tests.tsv"))
        with open(tests_tsv) as f:
            head = f.readline().rstrip("\n").split("\t")
            for ln in f:
                r = dict(zip(head, ln.rstrip("\n").split("\t")))
                tests[r["suite"]] = {"executed": int(r["executed"]), "skipped": int(r["skipped"]),
                                     "result": r["result"], "detail": r.get("detail") or None}
        tests["total"] = {"executed": sum(t["executed"] for t in tests.values()),
                          "skipped": sum(t["skipped"] for t in tests.values())}
    with open(os.path.join(out, "sha256.txt")) as f:
        lines = [ln.split() for ln in f if ln.strip()]
    tsv(os.path.join(rec, "sha256.tsv"), ["sha256", "file"], [[h, p] for h, p in lines])

    work = os.environ.get("RESDEP_WORK") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(SPACE))),
                                                         "work", "resdep")
    write_params(os.path.join(rec, "params.json"), run, ext, work)

    vev, vrel, vrep = run_counts(os.path.join(out, "variant_indirect"))
    lvl = lambda rs: dict(collections.Counter(r["level"] for r in rs))
    counts = {
        "extractor": {"modules": ext["modules"], "failed": ext["failed"], "wall_seconds": ext["wall_seconds"],
                      "api_args": ext["api_args"], "api_args_cut": ext["api_args_cut"],
                      "bound_hits": ext["bound_hits"],
                      "cuts_outside_api_calls": {k: ext.get(k) for k in ("recorded_call_cuts", "call_guard_cuts",
                                                                          "store_guard_cuts")}},
        "events": {"total": len(ev), "without_actor": rep["events"]["without_actor"],
                   "by_resolution": rep["events"]["by_resolution"], "by_layer": rep["events"]["by_layer"],
                   "without_tasks_by_reason": rep["events"]["without_tasks_by_reason"],
                   "by_source": rep["events"]["by_source"]},
        "unresolved_keys": un["keys"],
        "relations": {"total": len(rel), "by_level": lvl(rel),
                      "not_required_because": rep["relations"]["not_required_because"],
                      "actor_pairs_with_dependency": rep["relations"]["actor_pairs"],
                      "with_removals": rep["relations"]["with_removals"]},
        "same_actor": rep["same_actor"]["counts"],
        "unprovided": rep["unprovided"],
        "tests": tests,
        "app_app_dependencies": {k: v for k, v in aa.items() if k != "list"},
        "activity": {"events_by_status": rep["activity"]["events_by_status"],
                     "guards": {k: v for k, v in rep["activity"]["guards"].items()
                                if k != "run_time_guards_by_reason"},
                     "ungated_events": rep["activity"]["ungated_events"],
                     "gated_events_by_counted_rule": rules,
                     "events_with_rows_without_key": rep["activity"]["events_with_rows_without_key"],
                     "relations_by_status": ra["by_status"],
                     "relations_by_side_status": ra["by_side_status"],
                     "on_relations": ra["on_relations"],
                     "relations_by_deciding_module": ra["by_deciding_module"],
                     "relations_undecided_by_unevaluated_guards_of_an_ungated_side":
                         ra["undecided_by_unevaluated_guards_of_an_ungated_side"],
                     "relations_whose_providers_are_all_off": ra["providers_all_off"],
                     "relations_status_level_layer": ra["status_level_layer"]},
        "variant_follow_resolved_indirect_calls": {
            "events": len(vev), "without_actor": vrep["events"]["without_actor"],
            "relations": len(vrel), "by_level": lvl(vrel)},
        "baselines_compared_tool_relations": cmp_["tool"],
        "start_order": {"pass4": run.get("start_order"),
                        "pass5": load(os.path.join(P, "infer_run.json"))["counts"].get("start_order")},
        # model extension stage 2 (docs/design.md 3.14): how often each new rule was used
        "stage2": stage2_counts(ev, rel, run, load(os.path.join(P, "infer_run.json"))["counts"]),
    }
    with open(os.path.join(rec, "counts.json"), "w") as f:
        json.dump(counts, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"wrote summary files to {rec}")


if __name__ == "__main__":
    main()
