"""Comparison of the outputs of passes 4-5 for two builds of one system (two checkouts, two commits).

Event ids number the API calls of a module in the order of the bitcode, and a line number moves when lines are
added above it, so neither is stable between two checkouts. An event is matched here by where it is and what
it does: actor, module, file, function, API (or model operation), effect, resource type and key, and the
position of its call among the calls of the same API in the same function (in line order). The line itself is
reported for both sides and is not part of the match."""

import os

from .util import read_jsonl, write_json

# fields of the necessity checks that are compared (all that do not hold event ids)
CHECK_FIELDS = ("initial_state_satisfies", "other_providers", "other_provider_actors", "unmet_pre_tolerated",
                "consumer_on_failure", "consumer_tests_unmet_codes", "provider_starts_consumer",
                "provider_runs_before_consumer", "consumer_may_run_before_provider",
                "state_can_be_removed", "removed_by_non_api_ops", "not_required_because", "providers_off",
                "providers_without_actor", "candidate_providers", "candidate_providers_off",
                "candidate_providers_without_actor")


def _loc_text(ev):
    loc = ev.get("loc") or {}
    return f"{loc.get('file')}:{loc.get('line')}"


def call_ordinals(events):
    """{(module, call id): position of the call among the calls of the same API in the same function of the
    same file, by line}."""
    lines = {}
    for e in events:
        if e.get("call") is None:
            continue
        loc = e.get("loc") or {}
        k = (e.get("module"), loc.get("file"), e.get("function"), e.get("api"))
        lines.setdefault(k, {})[(e.get("module"), e["call"])] = loc.get("line") or 0
    out = {}
    for calls in lines.values():
        for i, (c, _l) in enumerate(sorted(calls.items(), key=lambda kv: (kv[1], str(kv[0])))):
            out[c] = i
    return out


def stable_key(ev, ordinals):
    """The match key of an event (a tuple of strings and numbers)."""
    res = ev.get("resource") or {}
    loc = ev.get("loc") or {}
    if ev.get("call") is None:
        # an operation of the model: its id names the startup line or the core service and the operation
        where = ("model", ev.get("id"))
    else:
        where = (ev.get("module"), loc.get("file"), ev.get("function"), ev.get("api"),
                 ordinals.get((ev.get("module"), ev["call"])))
    return (ev.get("actor"),) + where + (ev.get("effect"), res.get("type"), res.get("key"))


def key_text(k):
    return " | ".join("-" if x is None else str(x) for x in k)


def _loop_reading(checks):
    return ((checks or {}).get("consumer_loop") or {}).get("reading")


def relation_fields(r):
    checks = r.get("checks") or {}
    act = r.get("activity") or {}
    out = {"level": r.get("level"), "match": r.get("match"), "layer": r.get("layer"),
           "activity.status": act.get("status"), "activity.provider": act.get("provider"),
           "activity.consumer": act.get("consumer"), "activity.decided_by": act.get("decided_by"),
           "checks.consumer_loop.reading": _loop_reading(checks),
           "checks.consumer_call_paths.reading": (checks.get("consumer_call_paths") or {}).get("reading")}
    for f in CHECK_FIELDS:
        if f in checks:
            out["checks." + f] = checks[f]
    return out


def _counter_text(var):
    """A loop counter without its function and header block (both move between two builds): iv:<start>:<step>."""
    parts = str(var).split(":")
    return "iv:" + ":".join(parts[-2:]) if len(parts) >= 3 else str(var)


# The fields of an event that are compared. `cond`, `result.tests` and the guard records are not compared, so
# two matched events that are "same" here are not identical events.
EVENT_FIELDS = ("resolution", "source", "op", "in_loop", "activity.status", "why_unknown", "rows_without_key",
                "tasks", "loop.depth", "loop.counters")


def event_fields(e):
    res = e.get("resource") or {}
    act = e.get("activity") or {}
    lp = e.get("loop") or {}
    return {"resolution": res.get("resolution"), "source": res.get("source"), "op": e.get("op"),
            "in_loop": e.get("in_loop"), "activity.status": act.get("status"),
            "why_unknown": res.get("why_unknown"), "rows_without_key": (res.get("rows_without_key") or {}).get("count"),
            "tasks": e.get("tasks"),
            "loop.depth": len(lp["enclosing"]) if isinstance(lp.get("enclosing"), list) else None,
            "loop.counters": [[_counter_text(c.get("var")), c.get("op"), c.get("bound")]
                              for c in lp.get("counters") or []] or None}


class Output:
    def __init__(self, outdir):
        self.dir = outdir
        self.events = read_jsonl(os.path.join(outdir, "events.jsonl"), "events file")
        self.relations = read_jsonl(os.path.join(outdir, "relations.jsonl"), "relations file")
        path = os.path.join(outdir, "unprovided.jsonl")
        self.unprovided = read_jsonl(path, "unprovided file") if os.path.exists(path) else []
        self.ordinals = call_ordinals(self.events)
        self.by_id = {e["id"]: e for e in self.events}
        self.event_keys = {}
        self.ambiguous = 0
        for e in self.events:
            k = stable_key(e, self.ordinals)
            if k in self.event_keys:
                self.ambiguous += 1  # two events with one match key: only the first is compared
                continue
            self.event_keys[k] = e

    def side_key(self, event_id):
        e = self.by_id.get(event_id)
        return stable_key(e, self.ordinals) if e else None

    def relation_keys(self, rows):
        out, dup = {}, 0
        for r in rows:
            k = (self.side_key(r.get("provider")), self.side_key(r.get("consumer")), r.get("state"),
                 r.get("kind"))
            if k in out:
                dup += 1
                continue
            out[k] = r
        return out, dup


def _rel_text(k, out, r):
    p, c = out.by_id.get(r.get("provider")), out.by_id.get(r.get("consumer"))
    return {"provider": key_text(k[0]) if k[0] else None, "consumer": key_text(k[1]) if k[1] else None,
            "state": k[2], "provider_loc": _loc_text(p) if p else None, "consumer_loc": _loc_text(c) if c else None,
            "provider_id": r.get("provider"), "consumer_id": r.get("consumer")}


def compare(dir_a, dir_b):
    """Events and relations of two outputs by match key: those of one side only, and the fields that differ
    for those of both sides."""
    a, b = Output(dir_a), Output(dir_b)
    res = {"a": os.path.abspath(dir_a), "b": os.path.abspath(dir_b),
           "match": "actor, module, file, function, API, position of the call among the calls of that API in "
                    "the function, effect, resource type, key; lines are reported, not matched",
           "fields_compared": {"events": list(EVENT_FIELDS),
                               "relations": ["level", "match", "layer", "activity.status", "activity.provider",
                                             "activity.consumer", "activity.decided_by",
                                             "checks.consumer_loop.reading", "checks.consumer_call_paths.reading"]
                                            + ["checks." + f for f in CHECK_FIELDS],
                               "not_compared": "cond, result.tests and the guard records of an event; a matched "
                                               "event counted as same is not an identical event"},
           "events": {"a": len(a.events), "b": len(b.events), "matched": 0, "same": 0,
                      "events_with_a_match_key_used_twice": {"a": a.ambiguous, "b": b.ambiguous},
                      "only_a": [], "only_b": [], "different": [], "line_moved": 0}}
    for k, e in a.event_keys.items():
        o = b.event_keys.get(k)
        if o is None:
            res["events"]["only_a"].append({"key": key_text(k), "id": e["id"], "loc": _loc_text(e)})
            continue
        res["events"]["matched"] += 1
        if _loc_text(e) != _loc_text(o):
            res["events"]["line_moved"] += 1
        fa, fb = event_fields(e), event_fields(o)
        diff = {f: [fa[f], fb[f]] for f in fa if fa[f] != fb[f]}
        if diff:
            res["events"]["different"].append({"key": key_text(k), "a": {"id": e["id"], "loc": _loc_text(e)},
                                               "b": {"id": o["id"], "loc": _loc_text(o)}, "fields": diff})
        else:
            res["events"]["same"] += 1
    for k, e in b.event_keys.items():
        if k not in a.event_keys:
            res["events"]["only_b"].append({"key": key_text(k), "id": e["id"], "loc": _loc_text(e)})
    for name in ("relations", "unprovided"):
        ra, dup_a = a.relation_keys(getattr(a, name))
        rb, dup_b = b.relation_keys(getattr(b, name))
        part = {"a": len(getattr(a, name)), "b": len(getattr(b, name)), "matched": 0, "same": 0,
                "rows_with_a_match_key_used_twice": {"a": dup_a, "b": dup_b},
                "only_a": [], "only_b": [], "different": []}
        for k, r in ra.items():
            o = rb.get(k)
            if o is None:
                part["only_a"].append(dict(_rel_text(k, a, r), level=r.get("level"), kind=r.get("kind")))
                continue
            part["matched"] += 1
            fa, fb = relation_fields(r), relation_fields(o)
            diff = {f: [fa.get(f), fb.get(f)] for f in sorted(set(fa) | set(fb)) if fa.get(f) != fb.get(f)}
            if diff:
                part["different"].append(dict(_rel_text(k, a, r), b_provider_loc=_rel_text(k, b, o)["provider_loc"],
                                              b_consumer_loc=_rel_text(k, b, o)["consumer_loc"], fields=diff))
            else:
                part["same"] += 1
        for k, r in rb.items():
            if k not in ra:
                part["only_b"].append(dict(_rel_text(k, b, r), level=r.get("level"), kind=r.get("kind")))
        res[name] = part
    return res


def run_crossbuild(dir_a, dir_b, output=None):
    res = compare(dir_a, dir_b)
    if output:
        write_json(output, res)
    return res
