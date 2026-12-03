#!/usr/bin/env python3
"""Small summary files of a development run (written by run_dev.sh --records DIR).

usage: dev_summary.py --out <run output dir> --records <dir>

Reads the run outputs (pipeline/, variant_indirect/, extract_run.json, baselines/, compare.json,
times.tsv, sha256.txt) and writes into <dir>: counts.json, params.json and TSV tables
(events, relations, unresolved keys, bounds, baselines, times, sha256). Every file is small text.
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


def run_counts(d):
    ev = list(jl(os.path.join(d, "events.jsonl")))
    rel = list(jl(os.path.join(d, "relations.jsonl")))
    rep = load(os.path.join(d, "report.json"))
    return ev, rel, rep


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
    guards = (rep["activity"]["guards"] or {})
    rows = [["kind", k, v] for k, v in (guards.get("guards_by_kind") or {}).items()]
    rows += [["verdict", k, v] for k, v in (guards.get("configuration_guards_by_verdict") or {}).items()]
    rows += [["run-time", k, v] for k, v in sorted((guards.get("run_time_guards_by_reason") or {}).items(),
                                                     key=lambda kv: (-kv[1], kv[0]))]
    rows += [["not evaluated", k, v] for k, v in (guards.get("not_evaluated_guards_by_reason") or {}).items()]
    rows += [["undecided", k, v] for k, v in (guards.get("undecided_by_reason") or {}).items()]
    tsv(os.path.join(rec, "guards.tsv"), ["kind", "reason", "count"], rows)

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

    shutil.copyfile(os.path.join(out, "times.tsv"), os.path.join(rec, "times.tsv"))
    with open(os.path.join(out, "sha256.txt")) as f:
        lines = [ln.split() for ln in f if ln.strip()]
    tsv(os.path.join(rec, "sha256.tsv"), ["sha256", "file"], [[h, p] for h, p in lines])

    params = {"pass4": run["params"], "extractor": ext["params"], "inputs": run["inputs"],
              "tool": run["tool"]}
    with open(os.path.join(rec, "params.json"), "w") as f:
        json.dump(params, f, indent=1, sort_keys=True)
        f.write("\n")

    vev, vrel, vrep = run_counts(os.path.join(out, "variant_indirect"))
    lvl = lambda rs: dict(collections.Counter(r["level"] for r in rs))
    counts = {
        "extractor": {"modules": ext["modules"], "failed": ext["failed"], "wall_seconds": ext["wall_seconds"],
                      "api_args": ext["api_args"], "api_args_cut": ext["api_args_cut"],
                      "bound_hits": ext["bound_hits"]},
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
        "activity": {"events_by_status": rep["activity"]["events_by_status"],
                     "guards": {k: v for k, v in rep["activity"]["guards"].items()
                                if k != "run_time_guards_by_reason"},
                     "relations_by_status": rep["relations"]["activity"]["by_status"],
                     "relations_status_level_layer": rep["relations"]["activity"]["status_level_layer"]},
        "variant_follow_resolved_indirect_calls": {
            "events": len(vev), "without_actor": vrep["events"]["without_actor"],
            "relations": len(vrel), "by_level": lvl(vrel)},
        "baselines_compared_tool_relations": cmp_["tool"],
    }
    with open(os.path.join(rec, "counts.json"), "w") as f:
        json.dump(counts, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"wrote summary files to {rec}")


if __name__ == "__main__":
    main()
