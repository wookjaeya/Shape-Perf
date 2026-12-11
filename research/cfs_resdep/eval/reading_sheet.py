#!/usr/bin/env python3
"""Reading sheet of the tool's dependencies: units to read, a stratified sample, and the score of a read sample.

  reading_sheet.py units PIPELINE --model DIR -o units.jsonl [--summary units_summary.json]
  reading_sheet.py sample units.jsonl --seed N --per-stratum K [--all-below M] -o sample.jsonl
  reading_sheet.py score sample.jsonl --units units.jsonl [-o score.json]

Unit. One directed dependency: (provider point, resource type, key, consumer point) over the tool's
relations of the levels resource_dependency and required_candidate. A point is (actor, file, line) when the event
has a source line; an event of the model that has none (an operation of a service, a start-up step, a row of the
core object table) is (actor, operation, effect) and carries the cFE evidence ranges of the model entry that made
it (the operation's `performed_in` and `evidence`, the step's evidence and that of its precondition, the
parameters' evidence of the core object table). A message that an API sends inside the call (side-effect transmit)
keeps the call's line and also gets the evidence of the model's side effect. Relations that repeat a unit (other
tasks, alternatives of one call, other states of the same resource that the provider gives and the consumer
needs) are counted in `rows` of the unit; the states are listed.

Stratum. Layer and the source of the unit: the model operation of a point that has no line, else
`side_transmit` when a point is a message sent inside an API call, else the resource type.

Reading. A reader sets `verdict` (dependency, no_dependency, undecided), `reason` and `reader` from the source
and the evidence. `case` may say which case study the unit belongs to.

Score. Per stratum: true and false positives, undecided, precision of the decided units, the bounds with every
undecided unit false (lower) or true (upper), and the Wilson 95% interval of the decided units. Overall: the
estimate weighted by the number of units of each stratum in the population (strata read in part are weighted by
their population, not by the sample), with its bounds; strata without a read unit are listed and left out of
the weights.
"""
import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict

sys.dont_write_bytecode = True
TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool")
sys.path.insert(0, TOOL)
from resdep.model import Model  # noqa: E402
from resdep.params import DEFAULTS  # noqa: E402

DEPENDENCY_LEVELS = ("resource_dependency", "required_candidate")
VERDICTS = ("dependency", "no_dependency", "undecided")
SIDE_EFFECT = re.compile(r"^side_effects\[(\d+)\]$")
STEP_PRE = re.compile(r"^steps\[(.+)\]\.pre$")
ALSO = re.compile(r"^also\[(\d+)\]$")


def read_jsonl(path):
    with open(path) as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def write_jsonl(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def _ev_list(x):
    return [str(e) for e in (x or []) if isinstance(e, str)]


def model_evidence(model, ev):
    """cFE evidence ranges of the model entry that made an event without a source line."""
    name = ev.get("non_api_op")
    _t, op = model.non_api_ops.get(name, (None, None))
    if not isinstance(op, dict):
        return []
    out = []
    effect = str(ev.get("effect") or "")
    m = STEP_PRE.match(effect)
    if ev["id"].startswith("step:"):
        step = ev["id"].split(":")[1]
        for st in op.get("steps") or []:
            if isinstance(st, dict) and str(st.get("key")) == step:
                out += _ev_list(st.get("evidence"))
                if m and isinstance(st.get("pre"), dict):
                    out += _ev_list(st["pre"].get("evidence"))
    else:
        pin = op.get("performed_in")
        if isinstance(pin, dict):
            out += _ev_list(pin.get("evidence"))
        if effect == "trigger_message" and isinstance(op.get("trigger_message"), dict):
            out += _ev_list(op["trigger_message"].get("evidence"))
        a = ALSO.match(effect)
        if a:
            also = op.get("also") or []
            i = int(a.group(1))
            if i < len(also) and isinstance(also[i], dict):
                out += _ev_list(also[i].get("evidence"))
        out += _ev_list(op.get("evidence"))
    if ev["id"].startswith("core:"):
        out.append(DEFAULTS["core_entry_evidence"])
        out.append(DEFAULTS["core_start_function"]["evidence"])
    seen = []
    for e in out:
        if e not in seen:
            seen.append(e)
    return seen


def side_effect_evidence(model, ev):
    m = SIDE_EFFECT.match(str(ev.get("effect") or ""))
    spec = model.api(ev.get("api")) or {}
    if not m:
        return []
    ses = spec.get("side_effects") or []
    i = int(m.group(1))
    if i >= len(ses) or not isinstance(ses[i], dict):
        return []
    out = _ev_list(ses[i].get("evidence"))
    if isinstance(ses[i].get("sent_in"), dict):
        out += [e for e in _ev_list(ses[i]["sent_in"].get("evidence")) if e not in out]
    return out


def point(model, ev):
    """(identity of the point, description) of one event."""
    loc = ev.get("loc") or {}
    desc = {"event": ev["id"], "actor": ev.get("actor"), "module": ev.get("module"), "function": ev.get("function"),
            "api": ev.get("api"), "op": ev.get("non_api_op") or ev.get("op")}
    if loc.get("file") and isinstance(loc.get("line"), int):
        desc.update(file=str(loc["file"]).removeprefix("./"), line=loc["line"])
        ident = ("site", ev.get("actor"), desc["file"], loc["line"])
        se = side_effect_evidence(model, ev)
        if se:
            desc["side_transmit"] = True
            desc["evidence"] = se
            tx = ev.get("transmit") or {}
            desc["transmit"] = {k: tx.get(k) for k in ("message", "sent_in", "transmit_calls", "requires")}
            ident = ident + ("side_effect", str(ev.get("effect")))
        return ident, desc
    desc["evidence"] = model_evidence(model, ev)
    desc["file"] = desc["line"] = None
    return ("model", ev.get("actor"), ev.get("non_api_op"), str(ev.get("effect"))), desc


def stratum(layer, p, c, rtype):
    for d in (p, c):
        if d.get("line") is None:
            return f"{layer}/{d.get('op')}"
    if p.get("side_transmit") or c.get("side_transmit"):
        return f"{layer}/side_transmit"
    return f"{layer}/{rtype}"


def make_units(pipeline, model_dir):
    model = Model.load(model_dir)
    events = {e["id"]: e for e in read_jsonl(os.path.join(pipeline, "events.jsonl"))}
    units = {}
    for r in read_jsonl(os.path.join(pipeline, "relations.jsonl")):
        if r.get("level") not in DEPENDENCY_LEVELS:
            continue
        pe, ce = events[r["provider"]], events[r["consumer"]]
        pi, pd = point(model, pe)
        ci, cd = point(model, ce)
        res = r["resource"]
        key = (pi, res["type"], str(res.get("key")), ci)
        uid = hashlib.sha1(json.dumps(key, default=str).encode()).hexdigest()[:12]
        u = units.get(uid)
        if u is None:
            u = units[uid] = {
                "id": uid, "layer": r.get("layer"), "stratum": stratum(r.get("layer"), pd, cd, res["type"]),
                "resource": {"type": res["type"], "key": str(res.get("key"))}, "states": [],
                "provider": pd, "consumer": cd, "rows": 0, "relations": [], "levels": [], "activity": [],
                "start_order": [], "not_required_because": [], "provider_when": r.get("provider_when"),
                "consumer_when": r.get("consumer_when"),
                "case": None, "verdict": None, "reason": "", "reader": ""}
        u["rows"] += 1
        u["relations"].append([r["provider"], r["consumer"]])
        chk = r.get("checks") or {}
        for field, val in (("states", r.get("state")), ("levels", r.get("level")), ("activity", (r.get("activity") or {}).get("status")),
                           ("start_order", chk.get("consumer_may_run_before_provider"))):
            if val not in u[field]:
                u[field].append(val)
        for why in chk.get("not_required_because") or []:
            if why not in u["not_required_because"]:
                u["not_required_because"].append(why)
    out = sorted(units.values(), key=lambda u: (u["stratum"], u["id"]))
    summary = {"units": len(out), "rows": sum(u["rows"] for u in out),
               "by_layer": dict(sorted(Counter(u["layer"] for u in out).items())),
               "rows_by_layer": {}, "by_stratum": dict(sorted(Counter(u["stratum"] for u in out).items())),
               "units_without_line": sum(1 for u in out if u["provider"]["line"] is None
                                         or u["consumer"]["line"] is None),
               "units_without_evidence": sum(1 for u in out for d in (u["provider"], u["consumer"])
                                             if d["line"] is None and not d.get("evidence"))}
    rows = Counter()
    for u in out:
        rows[u["layer"]] += u["rows"]
    summary["rows_by_layer"] = dict(sorted(rows.items()))
    return out, summary


def sample_units(units, seed, per_stratum, all_below):
    """Every unit of a stratum with at most `all_below` units; else `per_stratum` units drawn without replacement
    with random.Random(seed) after sorting by id."""
    by = defaultdict(list)
    for u in units:
        by[u["stratum"]].append(u)
    rng = random.Random(seed)
    out, plan = [], {}
    for s in sorted(by):
        us = sorted(by[s], key=lambda u: u["id"])
        if len(us) <= max(all_below, per_stratum):
            pick = us
        else:
            pick = sorted(rng.sample(us, per_stratum), key=lambda u: u["id"])
        plan[s] = {"population": len(us), "sampled": len(pick)}
        out += pick
    return out, plan


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def score(sample, units):
    pop = Counter(u["stratum"] for u in units)
    per = {}
    for u in sample:
        v = u.get("verdict")
        if v is not None and v not in VERDICTS:
            raise SystemExit(f"unit {u['id']}: verdict {v!r} is not one of {VERDICTS}")
        s = per.setdefault(u["stratum"], {"population": pop.get(u["stratum"], 0), "read": 0, "dependency": 0,
                                          "no_dependency": 0, "undecided": 0, "not_read": 0})
        if v is None:
            s["not_read"] += 1
        else:
            s["read"] += 1
            s[v] += 1
    for s in per.values():
        dec = s["dependency"] + s["no_dependency"]
        s["precision"] = round(s["dependency"] / dec, 4) if dec else None
        s["lower"] = round(s["dependency"] / s["read"], 4) if s["read"] else None
        s["upper"] = round((s["dependency"] + s["undecided"]) / s["read"], 4) if s["read"] else None
        s["wilson95"] = wilson(s["dependency"], dec)
    read = {k: v for k, v in per.items() if v["read"]}
    w = sum(v["population"] for v in read.values())
    overall = None
    if w:
        def wavg(f):
            vals = [(v["population"], v[f]) for v in read.values() if v[f] is not None]
            ww = sum(p for p, _ in vals)
            return round(sum(p * x for p, x in vals) / ww, 4) if ww else None
        overall = {"weighted_precision": wavg("precision"), "weighted_lower": wavg("lower"),
                   "weighted_upper": wavg("upper"), "population_weighted": w,
                   "population_total": sum(pop.values())}
    return {"strata": dict(sorted(per.items())), "overall": overall,
            "strata_not_read": sorted(s for s in pop if s not in read),
            "decided_units": sum(v["dependency"] + v["no_dependency"] for v in per.values()),
            "undecided_units": sum(v["undecided"] for v in per.values())}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("units")
    a.add_argument("pipeline")
    a.add_argument("--model", required=True)
    a.add_argument("-o", "--out", required=True)
    a.add_argument("--summary")
    b = sub.add_parser("sample")
    b.add_argument("units")
    b.add_argument("--seed", type=int, required=True)
    b.add_argument("--per-stratum", type=int, required=True)
    b.add_argument("--all-below", type=int, default=0, help="read every unit of a stratum this small or smaller")
    b.add_argument("-o", "--out", required=True)
    c = sub.add_parser("score")
    c.add_argument("sample")
    c.add_argument("--units", required=True)
    c.add_argument("-o", "--out")
    args = ap.parse_args(argv)
    if args.cmd == "units":
        units, summary = make_units(args.pipeline, args.model)
        write_jsonl(args.out, units)
        text = json.dumps(summary, indent=1, sort_keys=True)
        if args.summary:
            with open(args.summary, "w") as f:
                f.write(text + "\n")
        print(text)
    elif args.cmd == "sample":
        units = read_jsonl(args.units)
        picked, plan = sample_units(units, args.seed, args.per_stratum, args.all_below)
        write_jsonl(args.out, picked)
        print(json.dumps({"seed": args.seed, "per_stratum": args.per_stratum, "all_below": args.all_below,
                          "sampled": len(picked), "strata": plan}, indent=1, sort_keys=True))
    else:
        res = score(read_jsonl(args.sample), read_jsonl(args.units))
        text = json.dumps(res, indent=1, sort_keys=True)
        if args.out:
            with open(args.out, "w") as f:
                f.write(text + "\n")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
