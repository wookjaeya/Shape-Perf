#!/usr/bin/env python3
"""Passes 4-5 over the variants of a case target and of its comparison build, and the small record files.

usage: run_c1.py [--main TARGET] [--pair TARGET] [--out DIR] [--records DIR]

  --main TARGET   target directory name under targets/ (default c1-bpxfer-pre-1df262a-tx)
  --pair TARGET   comparison build (default: `other_builds[0].target` of the main target description)
  --out DIR       output directory (default $RESDEP_WORK/run/c1)
  --records DIR   also write the summary files (TSV, counts.json, params.json, sha256.tsv, times.tsv) into DIR

Environment: RESDEP_WORK, the work directory outside the repository (default <repo>/../work/resdep).

Inputs, all made before by fetch_target_c1.sh, build_bitcode.py, the extractor and make_variants.py --facts:
  $RESDEP_WORK/variants/<target>/<variant>/{facts/, modules.json, cfe_es_startup.scr, variant.json}

For every variant of both targets: resdep resolve (with the `analysis_params` of the target description),
infer and report into <out>/<target>/<variant>/. Then, from those outputs only:
  - the rows of the `focus` of the target description (resource type, provider actor, consumer actor):
    consumer lookups, provider creates, relations by kind, same-actor rows, unprovided rows, rows without key;
  - one line per variant and row of the consumer's table (variants.tsv);
  - the comparison of the two builds, variant by variant, with `resdep crossbuild` (events and relations are
    matched by place and key, not by id or line);
  - the labels of the model entries that each count rests on (model_applicability.by_resource_type).

The variants other than V0 are experimental controls (targets/<target>/variants.yaml); every table says so.
The focus is a selection of rows for the record. It is not read by the analysis.
"""
import argparse
import collections
import hashlib
import json
import os
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SPACE = os.path.dirname(os.path.dirname(HERE))
REPO = os.path.dirname(os.path.dirname(SPACE))
TOOL = os.path.join(SPACE, "tool")
sys.path.insert(0, TOOL)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load(path):
    with open(path) as f:
        return json.load(f)


def jl(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def tsv(path, header, rows):
    with open(path, "w") as f:
        f.write("\t".join(header) + "\n")
        for r in rows:
            f.write("\t".join("" if v is None else str(v) for v in r) + "\n")


def loc(l):
    return f"{l.get('file')}:{l.get('line')}" if isinstance(l, dict) else ""


def resdep(args, log):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "resdep"] + args, cwd=TOOL, env=env, capture_output=True, text=True)
    with open(log, "w") as f:
        f.write(r.stdout)
        f.write(r.stderr)
    if r.returncode != 0:
        raise SystemExit(f"resdep {' '.join(args[:2])} failed ({r.returncode}); see {log}\n{r.stderr[-2000:]}")


def target_doc(name):
    import yaml
    with open(os.path.join(SPACE, "targets", name, "target.yaml")) as f:
        return yaml.safe_load(f)


def guards_text(event):
    """'file:line verdict lhs=[..] rhs=[..]' of the configuration guards of an event (own and callers')."""
    act = event.get("activity") or {}
    out = []
    for g in (act.get("guards") or []) + ((act.get("callers") or {}).get("guards") or []):
        out.append(f"{loc(g.get('site'))} {g.get('verdict')} lhs={g.get('lhs_values')} rhs={g.get('rhs_values')}")
    return "; ".join(out)


def rows_text(res, key="key_rows"):
    d = res.get(key) or {}
    return "; ".join(d.get("rows") or [])


def files_text(res):
    return "; ".join(f for img in res.get("source_images") or [] for f in img.get("files") or [])


def row_index(text):
    """Last index of 'source[i][j]' (the row of the table that the focus consumer goes over)."""
    return text[text.rindex("[") + 1:-1] if text.endswith("]") and "[" in text else text


def paths_text(ch):
    """'reading (task entry without a loop a, loop of a caller b, callback c, not followed d, loops not listed e
    of n paths)' of checks.consumer_call_paths."""
    cp = (ch or {}).get("consumer_call_paths") or {}
    if not cp:
        return ""
    if "paths" not in cp:
        return cp.get("reading")
    return (f"{cp.get('reading')} (task entry without a loop {cp.get('from_a_task_entry_without_a_loop')}, loop of a "
            f"caller {cp.get('through_a_loop_of_a_caller')}, callback {cp.get('from_a_callback')}, not followed "
            f"{cp.get('not_followed')}, loops not listed {cp.get('loops_not_listed')} of {cp.get('paths')} paths)")


def relation_kind(r):
    return f"{r.get('provider_op')}->{r.get('consumer_op')}"


class Run:
    def __init__(self, target, variant, vdir, outdir, doc):
        self.target, self.variant, self.vdir, self.dir = target, variant, vdir, outdir
        self.doc = doc
        self.record = load(os.path.join(vdir, "variant.json"))
        self.is_control = bool(self.record.get("is_control"))
        self.seconds = {}

    def analyse(self, model):
        os.makedirs(self.dir, exist_ok=True)
        params = []
        for k, v in sorted((self.doc.get("analysis_params") or {}).items()):
            params += ["--param", f"{k}={json.dumps(v, sort_keys=True)}"]
        t0 = time.time()
        resdep(["resolve", "--model", model, "--facts", os.path.join(self.vdir, "facts"),
                "--modules", os.path.join(self.vdir, "modules.json"),
                "--startup", os.path.join(self.vdir, "cfe_es_startup.scr"), "-o", self.dir] + params,
               os.path.join(self.dir, "resolve.txt"))
        t1 = time.time()
        resdep(["infer", "--model", model, "--events", os.path.join(self.dir, "events.jsonl"), "-o", self.dir],
               os.path.join(self.dir, "infer.txt"))
        t2 = time.time()
        resdep(["report", self.dir], os.path.join(self.dir, "report.txt"))
        self.seconds = {"resolve": round(t1 - t0, 2), "infer": round(t2 - t1, 2), "report": round(time.time() - t2, 2)}

    def read(self):
        self.events = jl(os.path.join(self.dir, "events.jsonl"))
        self.relations = jl(os.path.join(self.dir, "relations.jsonl"))
        self.same_actor = jl(os.path.join(self.dir, "same_actor.jsonl"))
        self.unprovided = jl(os.path.join(self.dir, "unprovided.jsonl"))
        self.keyless = jl(os.path.join(self.dir, "rows_without_key.jsonl"))
        self.run = load(os.path.join(self.dir, "run.json"))
        self.infer_run = load(os.path.join(self.dir, "infer_run.json"))
        self.unresolved = load(os.path.join(self.dir, "unresolved.json"))
        self.contexts = load(os.path.join(self.dir, "contexts.json"))
        self.by_id = {e["id"]: e for e in self.events}
        return self

    @property
    def label(self):
        return [self.target, self.variant, "control" if self.is_control else "as built"]


def focus_rows(run, focus):
    """Everything of one run that the focus selects, as plain rows."""
    rtype, prov, cons = focus["resource_type"], focus["provider_actor"], focus["consumer_actor"]
    typed = [e for e in run.events if (e.get("resource") or {}).get("type") == rtype]
    out = {"events": [], "relations": [], "same_actor": [], "unprovided": [], "keyless": [], "table": []}
    for e in typed:
        if e.get("actor") not in (prov, cons):
            continue
        res, act = e["resource"], e.get("activity") or {}
        out["events"].append(run.label + [
            e.get("actor"), e["id"], e.get("api"), e.get("op"), loc(e.get("loc")), e.get("function"), res.get("key"),
            res.get("resolution"), res.get("source"), rows_text(res), files_text(res),
            rows_text(res, "rows_without_key"), act.get("status"), guards_text(e), act.get("status_reason"),
            e.get("in_loop"), res.get("why_unknown")])

    def rel_row(r, kind_of_row):
        ch, act, ev = r.get("checks") or {}, r.get("activity") or {}, r.get("evidence") or {}
        p, c = ev.get("provider") or {}, ev.get("consumer") or {}
        po = ch.get("providers_off") or {}
        cl = ch.get("consumer_loop") or {}
        return run.label + [
            kind_of_row, relation_kind(r), r.get("provider"), r.get("provider_api"), loc(p.get("loc")),
            rows_text(p), r.get("consumer"), r.get("consumer_api"), loc(c.get("loc")), rows_text(c), files_text(c),
            (r.get("resource") or {}).get("key"), r.get("state"), r.get("level"), r.get("match"),
            act.get("status"), act.get("provider"), act.get("consumer"), "+".join(act.get("decided_by") or []),
            act.get("status_reason"),
            "; ".join(f"{loc(g.get('site'))} {g.get('verdict')} lhs={g.get('lhs_values')}"
                      for g in c.get("configuration_guards") or []),
            ch.get("initial_state_satisfies"), ch.get("other_providers"), ch.get("unmet_pre_tolerated"),
            ch.get("consumer_on_failure"), ",".join(ch.get("consumer_tests_unmet_codes") or []),
            cl.get("reading"), paths_text(ch),
            "; ".join(f"loop {x.get('header')}: " + (", ".join(
                f"{c.get('var')} {c.get('op')} {c.get('bound')} at {loc(c.get('site'))}" for c in x.get("counters") or [])
                or "no tested counter") for x in cl.get("loops_that_do_not_index_the_key") or []),
            "; ".join(f"{loc(g.get('site'))} {g.get('lhs')} {g.get('op')} {g.get('rhs')} taken={g.get('taken')}"
                      for g in p.get("other_guards") or []),
            ",".join(ch.get("not_required_because") or []),
            f"{po.get('off')}/{po.get('of')}" if po else "", po.get("all") if po else "",
            ch.get("providers_without_actor"), rows_text(c, "rows_without_key")]

    for r in run.relations:
        if (r.get("resource") or {}).get("type") != rtype:
            continue
        if r.get("provider_actor") == prov and r.get("consumer_actor") == cons:
            out["relations"].append(rel_row(r, "provider->consumer"))
        elif r.get("provider_actor") == cons and r.get("consumer_actor") == prov:
            out["relations"].append(rel_row(r, "consumer->provider"))
        elif r.get("level") == "unknown" and r.get("consumer_actor") in (prov, cons):
            out["relations"].append(rel_row(r, "key unknown"))
    for r in run.same_actor:
        if (r.get("resource") or {}).get("type") == rtype and r.get("provider_actor") in (prov, cons):
            out["same_actor"].append(rel_row(r, "same actor " + str(r.get("provider_actor"))))
    for u in run.unprovided:
        if (u.get("resource") or {}).get("type") == rtype and u.get("consumer_actor") in (prov, cons):
            c = (u.get("evidence") or {}).get("consumer") or {}
            out["unprovided"].append(run.label + [
                u.get("kind"), u.get("consumer"), u.get("consumer_actor"), u.get("api"), loc(u.get("loc")),
                (u.get("resource") or {}).get("key"), u.get("state"), rows_text(c), files_text(c),
                ",".join(u.get("providers") or []), u.get("providers_without_actor"), u.get("providers_off"),
                (u.get("activity") or {}).get("status"), u.get("reason")])
    for k in run.keyless:
        if (k.get("resource") or {}).get("type") == rtype and k.get("actor") in (prov, cons):
            ewk = k.get("event_without_key") or {}
            out["keyless"].append(run.label + [
                k.get("call"), k.get("actor"), k.get("api"), loc(k.get("loc")), "; ".join(k["rows"]["rows"]),
                "; ".join(f for img in k.get("source_images") or [] for f in img.get("files") or []),
                json.dumps(k.get("own_status_on_rows"), sort_keys=True) if k.get("own_status_on_rows") else "",
                ",".join(k.get("keys_of_other_rows") or []), k.get("relations"), ewk.get("id"), ewk.get("status")])

    # one line per row of the consumer's key source: the lookups of the consumer actor (op query)
    lookups = [e for e in typed if e.get("actor") == cons and e.get("op") == "query"]
    rows = collections.OrderedDict()
    for e in lookups:
        res = e["resource"]
        for t in (res.get("key_rows") or {}).get("rows") or []:
            rows.setdefault(t, {"events": [], "empty": False})["events"].append(e)
        for t in (res.get("rows_without_key") or {}).get("rows") or []:
            rows.setdefault(t, {"events": [], "empty": False})["empty"] = True
    creates = {(e["resource"].get("key")): e for e in typed if e.get("actor") == prov and e.get("op") == "create"}
    for t in sorted(rows):
        info = rows[t]
        ev = info["events"][0] if info["events"] else None
        key = ev["resource"]["key"] if ev else None
        rel = [r for r in run.relations if ev and r.get("consumer") == ev["id"] and r.get("provider_actor") == prov
               and r.get("provider_op") == "create"]
        r = rel[0] if rel else {}
        act, ch = r.get("activity") or {}, r.get("checks") or {}
        unp = [u for u in run.unprovided if ev and u.get("consumer") == ev["id"]]
        keyless = [k for k in run.keyless if k.get("actor") == cons and t in k["rows"]["rows"]]
        if ev is None:
            # the row has no name: what is known is the lookup's own guard on that row and, when every row is
            # empty, the one event without a key
            k0 = keyless[0] if keyless else {}
            ewk = k0.get("event_without_key") or {}
            status = ewk.get("status") or ("off" if set(k0.get("own_status_on_rows") or {}) == {"off"} else
                                          json.dumps(k0.get("own_status_on_rows"), sort_keys=True))
            lookup_loc = loc(k0.get("loc"))
            lookup_id = ewk.get("id") or k0.get("call")
            gtext = guards_text(run.by_id[ewk["id"]]) if ewk.get("id") in run.by_id else \
                "own guard on this row: " + json.dumps(k0.get("own_status_on_rows"), sort_keys=True)
        else:
            status, lookup_loc, lookup_id, gtext = (ev.get("activity") or {}).get("status"), loc(ev.get("loc")), \
                ev["id"], guards_text(ev)
        po = ch.get("providers_off") or {}
        out["table"].append(run.label + [
            t, row_index(t), "(empty)" if ev is None else key, lookup_id, lookup_loc, status, gtext,
            "yes" if rel else "no", r.get("provider"), loc(((r.get("evidence") or {}).get("provider") or {}).get("loc")),
            r.get("level"), r.get("state"), act.get("status"), "+".join(act.get("decided_by") or []),
            ",".join(ch.get("not_required_because") or []), ch.get("consumer_on_failure"),
            (ch.get("consumer_loop") or {}).get("reading"), paths_text(ch),
            unp[0]["kind"] if unp else "no", "yes" if po.get("all") else ("no" if po else ""),
            "yes" if keyless else "no",
            "yes" if key in creates else ("no" if ev is not None else "")])
    return out


EVENT_HEADER = ["target", "variant", "variant_kind", "actor", "event", "api", "op", "loc", "function", "key",
                "resolution", "key_source", "key_rows", "table_source_files", "rows_without_key", "activity",
                "configuration_guards", "status_reason", "in_loop", "why_unknown"]
REL_HEADER = ["target", "variant", "variant_kind", "row_kind", "ops", "provider", "provider_api", "provider_loc",
              "provider_key_rows", "consumer", "consumer_api", "consumer_loc", "consumer_key_rows",
              "consumer_table_source_files", "key", "state", "level", "match", "activity", "provider_side",
              "consumer_side", "decided_by", "status_reason", "consumer_guards", "initial_state_satisfies",
              "other_providers", "unmet_pre_tolerated", "consumer_on_failure", "consumer_tests_unmet_codes",
              "consumer_loop", "consumer_call_paths", "loops_that_do_not_index_the_key", "provider_other_guards",
              "not_required_because",
              "providers_off",
              "all_providers_off", "providers_without_actor", "consumer_rows_without_key"]
UNP_HEADER = ["target", "variant", "variant_kind", "kind", "consumer", "consumer_actor", "api", "loc", "key", "state",
              "key_rows", "table_source_files", "providers", "providers_without_actor", "providers_off", "activity",
              "reason"]
KEYLESS_HEADER = ["target", "variant", "variant_kind", "call", "actor", "api", "loc", "rows", "table_source_files",
                  "own_status_on_rows", "keys_of_other_rows", "relations_of_the_call", "event_without_key",
                  "event_status"]
TABLE_HEADER = ["target", "variant", "variant_kind", "table_row", "row", "lookup_key", "lookup_event", "lookup_loc",
                "lookup_status", "lookup_guards", "create_to_lookup_row", "provider_event", "provider_loc", "level",
                "state", "relation_activity", "decided_by", "not_required_because", "consumer_on_failure",
                "consumer_loop", "consumer_call_paths", "unprovided_row", "all_providers_off", "row_without_key_record", "provider_creates_this_key"]


NOT_COMPARED = "not compared"


def compared_entries(doc):
    """(APIs, model operations) whose model entries were compared with the source of this build
    (model_applicability.entries of the target description)."""
    apis, ops = set(), set()
    for d in ((doc.get("model_applicability") or {}).get("entries") or {}).values():
        apis |= set(d.get("apis") or [])
        ops |= {str(x).split(".", 1)[-1] for x in d.get("non_api_ops") or []}
    return apis, ops


def event_label(e, labels, compared):
    """Label of the model entry an event rests on: the label of its resource type when the entry of its API (or
    of its model operation) was compared, else "not compared". The label of a type alone is not enough: an API
    of a compared type whose own entry was not compared is not verified."""
    lab = labels.get((e.get("resource") or {}).get("type")) or {}
    entry = e.get("api") or e.get("non_api_op")
    if lab.get("label") and (entry in compared[0] or entry in compared[1]):
        return lab["label"]
    return NOT_COMPARED


def relation_label(r, by_id, labels, compared):
    """Label of a relation: that of its two sides when they agree; "not compared" when a side is not compared;
    otherwise the labels that are not "same"."""
    sides = [event_label(by_id[i], labels, compared) for i in (r.get("provider"), r.get("consumer")) if i in by_id]
    if not sides or NOT_COMPARED in sides:
        return NOT_COMPARED
    rest = sorted({x for x in sides if x != "same"})
    return ", ".join(rest) if rest else "same"


def counts_of(run, labels, compared):
    """Whole-output counts of one run, with the label of the model entries each event and relation rests on."""
    by_type_events = collections.Counter((e.get("resource") or {}).get("type") for e in run.events)
    by_type_rel = collections.defaultdict(collections.Counter)
    for r in run.relations:
        by_type_rel[(r.get("resource") or {}).get("type")][r.get("level")] += 1
    cfg = run.contexts["configuration"]
    irun = run.infer_run
    ev_label = {e["id"]: event_label(e, labels, compared) for e in run.events}
    types = {}
    for t in sorted(set(by_type_events) | set(by_type_rel), key=str):
        lab = labels.get(t) or {}
        of_type = [e for e in run.events if (e.get("resource") or {}).get("type") == t]
        types[str(t)] = {"events": by_type_events.get(t, 0), "relations_by_level": dict(by_type_rel.get(t, {})),
                         "model_type_vs_this_build": lab.get("label", NOT_COMPARED),
                         "events_of_compared_entries": sum(1 for e in of_type if ev_label[e["id"]] != NOT_COMPARED),
                         "entries_not_compared": sorted({str(e.get("api") or e.get("non_api_op")) for e in of_type
                                                         if ev_label[e["id"]] == NOT_COMPARED}) if lab else None}
    by_label = collections.defaultdict(lambda: {"events": 0, "relations": 0,
                                                "relations_with_a_check_on_an_operation_not_compared": 0})
    for e in run.events:
        by_label[ev_label[e["id"]]]["events"] += 1
    for r in run.relations:
        lab = relation_label(r, run.by_id, labels, compared)
        by_label[lab]["relations"] += 1
        # a necessity check that names a model operation whose entry was not compared (the label is of the two
        # sides; this is counted beside it)
        named = (r.get("checks") or {}).get("removed_by_non_api_ops") or []
        if any(n not in compared[1] for n in named):
            by_label[lab]["relations_with_a_check_on_an_operation_not_compared"] += 1
    unp_actor = irun["counts"].get("unprovided_by_consumer_actor") or {}
    return {
        "variant_kind": "control" if run.is_control else "as built",
        "what": run.record.get("what"),
        "configuration": {"apps": len(cfg["apps"]), "core_services": len(cfg["core_services"]),
                          "libraries": len(cfg["libraries"]), "not_analysed": cfg.get("not_analysed"),
                          "core_object_table": cfg.get("core_object_table"), "problems": cfg["problems"],
                          "context_problems": run.unresolved.get("context_problems")},
        "events": len(run.events), "events_by_status": run.run["activity"].get("events_by_status"),
        "unresolved_keys": run.unresolved.get("unresolved_keys"),
        "unresolved_by_reason": run.unresolved.get("by_reason"),
        "relations": len(run.relations), "relations_by_level": irun["counts"].get("relations_by_level"),
        "relations_by_status": irun["activity"].get("relations_by_status"),
        "same_actor_rows": irun["counts"].get("same_actor_rows"),
        "unprovided": len(run.unprovided),
        "unprovided_by_kind": irun["counts"].get("unprovided_by_kind"),
        # a consumer without an actor is in code that the tool could not attribute to an actor
        "unprovided_by_consumer_actor": {k: {"rows": sum(d.values()), "by_kind": d} for k, d in sorted(unp_actor.items())},
        "rows_without_key": irun["counts"].get("rows_without_key"),
        "consumer_loop_readings": irun["counts"].get("consumer_loop_readings"),
        "bound_hits": run.run.get("bound_hits", {}).get("pass4"),
        "extractor_bound_hits": run.run.get("bound_hits", {}).get("extractor_total"),
        "by_resource_type": types,
        "by_model_label": {k: dict(v) for k, v in sorted(by_label.items())},
        "seconds": run.seconds,
    }


def rel_path(path, work):
    """A path for a record: relative to the work directory or to the research space, never absolute."""
    if not isinstance(path, str):
        return path
    for base, name in ((work, "$RESDEP_WORK"), (SPACE, "")):
        b = os.path.normpath(base)
        if path == b or path.startswith(b + os.sep):
            rest = path[len(b):].lstrip(os.sep)
            return (name + "/" + rest) if name else rest
    return path


def scrub(obj, work):
    if isinstance(obj, dict):
        return {k: scrub(v, work) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v, work) for v in obj]
    return rel_path(obj, work)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--main", default="c1-bpxfer-pre-1df262a-tx")
    ap.add_argument("--pair")
    ap.add_argument("--out")
    ap.add_argument("--records")
    a = ap.parse_args()
    work = os.environ.get("RESDEP_WORK") or os.path.join(os.path.dirname(REPO), "work", "resdep")
    out = a.out or os.path.join(work, "run", "c1")
    main_doc = target_doc(a.main)
    pair = a.pair or next((b["target"] for b in main_doc.get("other_builds") or [] if b.get("target")), None)
    focus = main_doc["focus"]
    model_rel = (main_doc.get("model_applicability") or {}).get("model") or "model/cfs-v7.0.1"
    model = os.path.join(SPACE, model_rel)
    labels = (main_doc.get("model_applicability") or {}).get("by_resource_type") or {}
    compared = compared_entries(main_doc)
    os.makedirs(out, exist_ok=True)
    t_all = time.time()

    resdep(["model", "apis", model, "-o", os.path.join(out, "apis.json")], os.path.join(out, "apis.txt"))
    apis_sha = sha256(os.path.join(out, "apis.json"))

    runs, times = [], []
    for target in [t for t in (a.main, pair) if t]:
        doc = target_doc(target)
        vroot = os.path.join(work, "variants", target)
        if not os.path.isdir(vroot):
            raise SystemExit(f"no variants of {target} under {vroot}: run make_variants.py --facts first")
        for v in sorted(d for d in os.listdir(vroot) if os.path.isfile(os.path.join(vroot, d, "variant.json"))):
            run = Run(target, v, os.path.join(vroot, v), os.path.join(out, target, v), doc)
            facts_apis = (run.record.get("facts") or {}).get("apis_sha256")
            if facts_apis != apis_sha:
                raise SystemExit(f"{target}/{v}: the facts were extracted with another API list "
                                 f"({facts_apis}) than the model gives now ({apis_sha})")
            run.analyse(model)
            runs.append(run.read())
            for step, s in run.seconds.items():
                times.append([target, v, step, s])
            print(f"{target} {v}: events {len(run.events)}, relations {len(run.relations)}, "
                  f"unprovided {len(run.unprovided)}, rows without key {len(run.keyless)} "
                  f"({sum(run.seconds.values()):.1f} s)")

    tables = {k: [] for k in ("events", "relations", "same_actor", "unprovided", "keyless", "table")}
    for run in runs:
        for k, rows in focus_rows(run, focus).items():
            tables[k] += rows

    # the two builds, variant by variant
    from resdep.crossbuild import compare
    cross, cross_rows, cross_focus = {}, [], []
    by_tv = {(r.target, r.variant): r for r in runs}
    if pair:
        for v in sorted({r.variant for r in runs if r.target == a.main}):
            if (pair, v) not in by_tv:
                continue
            t0 = time.time()
            res = compare(by_tv[(a.main, v)].dir, by_tv[(pair, v)].dir)
            res["a"], res["b"] = f"{a.main}/{v}", f"{pair}/{v}"   # no path of this machine in the file
            times.append([a.main + " vs " + pair, v, "crossbuild", round(time.time() - t0, 2)])
            with open(os.path.join(out, f"crossbuild_{v}.json"), "w") as f:
                json.dump(res, f, indent=1, sort_keys=True)
                f.write("\n")
            cross[v] = {part: {k: (len(x) if isinstance(x, list) else x) for k, x in res[part].items()}
                        for part in ("events", "relations", "unprovided")}
            for part in ("events", "relations", "unprovided"):
                p = res[part]
                cross_rows.append([v, part, p["a"], p["b"], p["matched"], p["same"], len(p["different"]),
                                   len(p["only_a"]), len(p["only_b"])])
            ft = focus["resource_type"]
            for part in ("relations", "unprovided"):
                for d in res[part]["different"]:
                    if f"| {ft} |" not in (d.get("consumer") or ""):
                        continue
                    for field, (va, vb) in sorted(d["fields"].items()):
                        cross_focus.append([v, part, "different", d.get("provider"), d.get("provider_loc"),
                                            d.get("consumer"), d.get("consumer_loc"), d.get("b_consumer_loc"),
                                            d.get("state"), field, json.dumps(va), json.dumps(vb)])
                for side in ("only_a", "only_b"):
                    for d in res[part][side]:
                        if f"| {ft} |" in (d.get("consumer") or ""):
                            cross_focus.append([v, part, side, d.get("provider"), d.get("provider_loc"),
                                                d.get("consumer"), d.get("consumer_loc"), "", d.get("state"),
                                                "level", d.get("level"), ""])
            for side in ("only_a", "only_b", "different"):
                for d in res["events"][side]:
                    if f"| {ft} |" in d.get("key", ""):
                        cross_focus.append([v, "events", side, "", "", d["key"],
                                            (d.get("a") or d).get("loc"), (d.get("b") or {}).get("loc", ""), "",
                                            ",".join(sorted(d.get("fields") or [])) or "event",
                                            json.dumps({k: x[0] for k, x in (d.get("fields") or {}).items()}),
                                            json.dumps({k: x[1] for k, x in (d.get("fields") or {}).items()})])

    counts = {"main": a.main, "pair": pair, "focus": focus, "model": model_rel,
              "model_labels": {t: d for t, d in labels.items()},
              "model_label_of_other_types": NOT_COMPARED,
              "model_entries_compared": {"apis": sorted(compared[0]), "non_api_ops": sorted(compared[1])},
              "model_label_rule": "an event has the label of its resource type when the entry of its API or model "
                                  "operation was compared, else 'not compared'; a relation has the label of its two "
                                  "sides, and 'not compared' when a side is not compared",
              "apis_sha256": apis_sha,
              "runs": {f"{r.target}/{r.variant}": counts_of(r, labels, compared) for r in runs},
              "crossbuild": cross}
    with open(os.path.join(out, "counts.json"), "w") as f:
        json.dump(counts, f, indent=1, sort_keys=True)
        f.write("\n")
    files = {"focus_events.tsv": (EVENT_HEADER, tables["events"]),
             "focus_relations.tsv": (REL_HEADER, tables["relations"]),
             "focus_same_actor.tsv": (REL_HEADER, tables["same_actor"]),
             "focus_unprovided.tsv": (UNP_HEADER, tables["unprovided"]),
             "focus_rows_without_key.tsv": (KEYLESS_HEADER, tables["keyless"]),
             "variants.tsv": (TABLE_HEADER, tables["table"]),
             "crossbuild.tsv": (["variant", "part", "a", "b", "matched", "same", "different", "only_a", "only_b"],
                                cross_rows),
             "crossbuild_focus.tsv": (["variant", "part", "what", "provider", "provider_loc", "consumer",
                                       "consumer_loc_a", "consumer_loc_b", "state", "field", "a", "b"], cross_focus)}
    for name, (header, rows) in files.items():
        tsv(os.path.join(out, name), header, rows)
    times.append(["all", "", "total", round(time.time() - t_all, 2)])
    tsv(os.path.join(out, "times.tsv"), ["target", "variant", "step", "seconds"], times)

    shas = []
    for root, _dirs, names in os.walk(out):
        for n in names:
            p = os.path.join(root, n)
            rel = os.path.relpath(p, out)
            if rel in ("sha256.tsv", "times.tsv") or n.endswith(".txt") or \
                    n in ("run.json", "infer_run.json", "report.md", "report.json", "counts.json"):
                continue  # files that hold times or absolute paths of this machine
            shas.append([sha256(p), rel])
    shas.sort(key=lambda x: x[1])
    tsv(os.path.join(out, "sha256.tsv"), ["sha256", "file"], shas)

    if a.records:
        os.makedirs(a.records, exist_ok=True)
        for name in list(files) + ["times.tsv", "sha256.tsv"]:
            with open(os.path.join(out, name)) as src, open(os.path.join(a.records, name), "w") as dst:
                dst.write(src.read())
        with open(os.path.join(a.records, "counts.json"), "w") as f:
            json.dump(scrub(counts, work), f, indent=1, sort_keys=True)
            f.write("\n")
        first = by_tv[(a.main, sorted(v for (t, v) in by_tv if t == a.main)[0])]
        inputs = {}
        for r in runs:
            inputs[f"{r.target}/{r.variant}"] = {
                "modules_json_sha256": r.run["inputs"]["modules_json"]["sha256"],
                "startup_sha256": r.run["inputs"]["startup"]["sha256"],
                "modules_sha256_list": r.record.get("modules_sha256_list"),
                "facts": {"modules": r.run["inputs"]["facts"]["modules"], "tables": r.run["inputs"]["facts"]["tables"],
                          "extracted_for_the_variant": (r.record.get("facts") or {}).get("extracted")},
                "variant_changes": [{k: c.get(k) for k in ("source", "name_in_bitcode", "lines", "pinned_sha256",
                                                           "changed_sha256", "startup_remove_entry", "remove_module")
                                     if c.get(k) is not None} for c in r.record.get("changes") or []],
                "dir": rel_path(r.vdir, work)}
        params = {"pass4": first.run["params"], "pass5": first.infer_run.get("options"),
                  "extractor": first.run.get("extractor_params"),
                  "analysis_params_of_the_target": main_doc.get("analysis_params"),
                  "model": {"dir": model_rel, "files": first.run["inputs"]["model"]["files"]},
                  "tool": first.run.get("tool"), "apis_sha256": apis_sha, "inputs": inputs,
                  "outputs": rel_path(out, work)}
        with open(os.path.join(a.records, "params.json"), "w") as f:
            json.dump(scrub(params, work), f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"wrote summary files to {a.records}")
    print(f"outputs in {out} ({time.time() - t_all:.1f} s)")


if __name__ == "__main__":
    main()
