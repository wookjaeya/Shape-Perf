"""Pass 5: resource dependency inference over events (design.md 3.8)."""

import os
import time

from . import VERSION
from .model import Model
from .util import ResdepError, read_jsonl, write_json, write_jsonl


class EventEffect:
    """An event with the model effect it stands for."""

    def __init__(self, ev, effect):
        self.ev = ev
        self.effect = effect
        self.id = ev["id"]
        self.actor = ev.get("actor")
        res = ev.get("resource") or {}
        self.type = res.get("type")
        self.key = res.get("key")
        self.resolution = res.get("resolution") or "unknown"
        self.provides = effect.provides() if effect else []
        self.pre = list(effect.pre) if effect else []
        self.removes = list(effect.removes) if effect else []


def find_effect(model, ev):
    label = ev.get("effect") or "api"
    idx = 0
    if label.startswith("also[") and label.endswith("]"):
        try:
            idx = int(label[5:-1]) + 1
        except ValueError:
            return None
    if ev.get("api"):
        effects = model.effects(ev["api"])
    elif ev.get("non_api_op"):
        effects = model.non_api_effects(ev["non_api_op"])
    else:
        return None
    return effects[idx] if idx < len(effects) else None


def consumer_on_failure(ev):
    """returns_error | retries | ignores | unknown, from the facts of the call's result."""
    r = ev.get("result")
    if not isinstance(r, dict):
        return "unknown"
    tests = r.get("tests") or []
    if ev.get("in_loop") and tests:
        return "retries"
    if tests or r.get("returned"):
        return "returns_error"
    if r.get("used") is False:
        return "ignores"
    return "unknown"


def _int_values(av):
    """Integer values of a result-test operand (the unsigned and the signed reading)."""
    if not isinstance(av, dict):
        return set()
    if av.get("k") == "int":
        v, bits = av.get("v"), av.get("bits")
        out = {v}
        if "s" in av:
            out.add(av["s"])
        elif isinstance(v, int) and isinstance(bits, int) and bits > 1 and v >= 1 << (bits - 1):
            out.add(v - (1 << bits))
        return out
    if av.get("k") == "phi":
        out = set()
        for a in av.get("alts") or []:
            out |= _int_values(a)
        return out
    return set()


def unmet_codes_tested(model, ev, effect, state):
    """Status codes that the model gives for an unmet `state` of the consumer's effect and that the
    consumer compares its result with (the consumer tells this outcome apart from others)."""
    entry = effect.on_unmet_pre.get(state) if effect and isinstance(effect.on_unmet_pre, dict) else None
    if not isinstance(entry, dict):
        return []
    names = entry.get("returns")
    names = [names] if isinstance(names, str) else [n for n in (names or []) if isinstance(n, str)]
    # a code that the call also returns when the state holds does not tell the outcomes apart
    success = (effect.owner_spec or {}).get("success") if isinstance(effect.owner_spec, dict) else None
    success = [success] if isinstance(success, str) else list(success or [])
    names = [n for n in names if n not in success and n != "CFE_SUCCESS"]
    r = ev.get("result")
    tests = (r.get("tests") or []) if isinstance(r, dict) else []
    seen = set()
    for t in tests:
        if isinstance(t, dict) and t.get("op") in ("eq", "ne"):
            seen |= _int_values(t.get("rhs"))
    return sorted(n for n in names if n in model.codes and model.codes[n] in seen)


def provider_starts_consumer(p, c):
    """True when the provider operation starts the main task of the consumer's actor: the model operation
    has a function run in a new task (fn.runs_in) and its key is the consumer's actor. Every task of that
    actor runs after this operation."""
    if not p.effect or p.effect.index != 0 or not c.actor:
        return False
    fn = p.effect.owner_spec.get("fn") if isinstance(p.effect.owner_spec, dict) else None
    return isinstance(fn, dict) and fn.get("runs_in") == "new task" and str(p.key) == str(c.actor)


ACTIVITY_STATUSES = ("on", "off", "some", "undecided", "ungated")


def event_status(ev):
    """Activity status of an event (design.md 3.10); an event without the field is not gated."""
    a = ev.get("activity") if isinstance(ev, dict) else None
    st = a.get("status") if isinstance(a, dict) else None
    return st if st in ACTIVITY_STATUSES else "ungated"


def unevaluated_on_path(ev):
    """Guards on the call path of an event that were not evaluated (design.md 3.10): those of its own call
    and, when no caller path is free of guards, those of the caller path that its status was taken from."""
    a = ev.get("activity") if isinstance(ev, dict) else None
    if not isinstance(a, dict):
        return 0
    n = a.get("guards_not_evaluated") or 0
    c = a.get("callers")
    n += (c.get("guards_not_evaluated") or 0) if isinstance(c, dict) else 0
    return n if isinstance(n, int) else 0


def relation_activity(provider, consumer):
    """Activity of a relation from the events of its two sides (None: the side has no event).

    off: a side is off. ungated: no side is gated by a configuration guard. on: the sides that have
    configuration guards are on (a side without such guards confirms nothing). Otherwise undecided when a side
    is undecided, else some. As for an event, `on` and `some` need every guard of the call paths evaluated:
    when a side without configuration guards has guards that were not evaluated on its path, the relation is
    undecided, with the side in `decided_by` and the reason in `status_reason`.
    `decided_by` names the sides that give the status."""
    sides = {"provider": event_status(provider) if provider is not None else None,
             "consumer": event_status(consumer) if consumer is not None else None}
    present = {k: v for k, v in sides.items() if v is not None}
    vals = list(present.values())
    if "off" in vals:
        status = "off"
    elif all(v == "ungated" for v in vals):
        status = "ungated"
    elif "undecided" in vals:
        status = "undecided"
    elif "some" in vals:
        status = "some"
    else:
        status = "on"
    decided = [k for k in ("provider", "consumer") if present.get(k) == status]
    uneval = {k: unevaluated_on_path(ev) for k, ev in (("provider", provider), ("consumer", consumer))
              if ev is not None}
    open_sides = [k for k in ("provider", "consumer") if present.get(k) == "ungated" and uneval.get(k)]
    reason = None
    if status in ("on", "some") and open_sides:
        reason = "; ".join(f"the {k} has no configuration guard and {uneval[k]} guard(s) on its call path "
                           f"were not evaluated" for k in open_sides)
        status, decided = "undecided", open_sides
    out = {"status": status, "provider": sides["provider"], "consumer": sides["consumer"],
           "decided_by": decided}
    if reason:
        out["status_reason"] = reason
    if any(uneval.values()):
        out["guards_not_evaluated"] = {k: n for k, n in uneval.items() if n}
    basis = []
    for ev in (provider, consumer):
        b = ((ev or {}).get("activity") or {}).get("basis")
        if b and b not in basis:
            basis.append(b)
    out["basis"] = "; ".join(basis) if basis else None
    writers = sum(len(((ev or {}).get("activity") or {}).get("other_writers") or []) for ev in (provider, consumer))
    out["other_writers"] = writers
    return out


def activity_counts(rows):
    """{status: {level: {layer: count}}} of relation rows."""
    out = {}
    for r in rows:
        st = (r.get("activity") or {}).get("status") or "ungated"
        d = out.setdefault(st, {}).setdefault(str(r.get("level")), {})
        d[str(r.get("layer"))] = d.get(str(r.get("layer")), 0) + 1
    return out


def relation_layer(k1, k2):
    kinds = {k1, k2}
    if kinds == {"app"}:
        return "app-app"
    if kinds == {"core"}:
        return "core-core"
    if kinds == {"app", "core"}:
        return "core-app"
    return "other"


def key_matches(inst_key, key):
    return str(inst_key) == str(key)


DEFAULT_OPTIONS = {
    # Pairs of events on a resource type with a single instance (its model key is a constant: the state of a
    # service itself) that have no post/pre connection are every pair of callers of that service. They are
    # counted ("drop") or written as associations ("keep").
    "singleton_associations": "drop",
}


class Inference:
    def __init__(self, model, events, options=None):
        self.model = model
        self.options = dict(DEFAULT_OPTIONS, **(options or {}))
        self.items = []
        self.no_effect = []
        for ev in events:
            for f in ("id", "resource", "op"):
                if f not in ev:
                    raise ResdepError(f"event {ev.get('id', '?')}: missing field '{f}'")
            eff = find_effect(model, ev)
            if eff is None:
                self.no_effect.append(ev["id"])
            self.items.append(EventEffect(ev, eff))
        self.relations = []
        self.same_actor = []
        self.unprovided = []
        self.counts = {"events": len(events), "events_without_actor": 0, "events_unresolved": 0,
                       "events_without_model_effect": len(self.no_effect),
                       "same_actor_pairs": {"association": 0, "resource_dependency": 0, "required_candidate": 0},
                       "same_actor_same_task_pairs": 0,
                       "scope_excluded_pairs": 0,
                       "singleton_associations_dropped": 0}
        # keys of every resource type that each call names (model scoped_by compares them)
        self.call_keys = {}
        for it in self.items:
            call = it.ev.get("call")
            if call is None:
                continue
            ck = self.call_keys.setdefault(call, {})
            ent = ck.setdefault(it.type, {"keys": set(), "unresolved": False})
            if it.key is None or it.resolution == "unknown":
                ent["unresolved"] = True
            else:
                ent["keys"].add(str(it.key))

    def groups(self):
        g = {}
        for it in self.items:
            if it.key is None or it.resolution == "unknown":
                continue
            g.setdefault((it.type, it.key), []).append(it)
        return g

    def initial_satisfies(self, rtype, key, state):
        """True or False as the model's initial_state says; None when the type declares none."""
        if not self.model.initial_state_declared(rtype):
            return None
        for k, states in self.model.initial_instances(rtype):
            if key_matches(k, key) and state in states:
                return True
        return False

    def scope_ok(self, p, c, s):
        """False when the model scopes state s by another resource type and the provider's call and the
        consumer's call name different instances of it (both resolved). A side that names no instance of
        that type (a transmit names no pipe) is not restricted."""
        sc = self.model.scoped_by(c.type)
        if not sc or s not in sc[1]:
            return True
        stype = sc[0]
        pk = (self.call_keys.get(p.ev.get("call")) or {}).get(stype)
        ck = (self.call_keys.get(c.ev.get("call")) or {}).get(stype)
        if not pk or not ck or not pk["keys"] or not ck["keys"]:
            return True
        return bool(pk["keys"] & ck["keys"])

    def dependency(self, p, s, cond, c, group, same_actor):
        provider_actors = {}
        for it in group:
            for st, _c in it.provides:
                if st == s and it.actor and self.scope_ok(it, c, s):
                    provider_actors.setdefault(it.actor, []).append(it.id)
        others = sorted(a for a in provider_actors if a != p.actor)
        init_ok = self.initial_satisfies(c.type, c.key, s)
        tolerated = c.effect.tolerated(s) if c.effect else None
        on_fail = consumer_on_failure(c.ev)
        removals = [it.id for it in group if s in it.removes]
        removed_by_model = [n for n in self.model.removed_by(c.type, s) if n in self.model.non_api_ops]
        tested = unmet_codes_tested(self.model, c.ev, c.effect, s)
        starts = provider_starts_consumer(p, c)
        required = (init_ok is False and not others and tolerated is not True and on_fail != "retries"
                    and not tested and not starts)
        level = "required_candidate" if required else "resource_dependency"
        # How the providers of the state stand with the default configuration. This is recorded beside the
        # necessity checks and is not one of them: other_providers and the level do not look at activity.
        provs = [it for it in group if it is not c and it.actor and self.scope_ok(it, c, s)
                 and any(st == s for st, _c in it.provides)]
        n_off = sum(1 for it in provs if event_status(it.ev) == "off")
        no_actor = sum(1 for it in group if it is not c and not it.actor and self.scope_ok(it, c, s)
                       and any(st == s for st, _c in it.provides))
        checks = {
            "initial_state_satisfies": init_ok,
            "providers_off": {"off": n_off, "of": len(provs), "all": bool(provs) and n_off == len(provs)},
            "providers_without_actor": no_actor,
            "other_providers": len(others),
            "other_provider_actors": others,
            "unmet_pre_tolerated": tolerated,
            "consumer_on_failure": on_fail,
            "consumer_tests_unmet_codes": tested,
            "provider_starts_consumer": starts,
            "state_can_be_removed": bool(removals),
            "removed_by_non_api_ops": removed_by_model,
        }
        if not required:
            demoted_by = []
            if init_ok:
                demoted_by.append("initial_state_satisfies")
            elif init_ok is None:
                demoted_by.append("initial_state_not_in_model")
            if others:
                demoted_by.append("other_providers")
            if tolerated is True:
                demoted_by.append("unmet_pre_tolerated")
            if on_fail == "retries":
                demoted_by.append("consumer_retries")
            if tested:
                demoted_by.append("consumer_tests_unmet_code")
            if starts:
                demoted_by.append("provider_starts_consumer")
            checks["not_required_because"] = demoted_by
        rel = {
            "provider": p.id, "consumer": c.id,
            "resource": {"type": c.type, "key": c.key},
            "match": "must" if p.resolution == "must" and c.resolution == "must" else "may",
            "level": level, "state": s,
            "layer": "same-app" if same_actor else relation_layer(p.ev.get("actor_kind"), c.ev.get("actor_kind")),
            "provider_actor": p.actor, "consumer_actor": c.actor,
            "provider_op": p.ev.get("op"), "consumer_op": c.ev.get("op"),
            "provider_api": p.ev.get("api") or p.ev.get("non_api_op"),
            "consumer_api": c.ev.get("api") or c.ev.get("non_api_op"),
            "provider_condition": cond, "provider_when": p.ev.get("when"), "consumer_when": c.ev.get("when"),
            "checks": checks,
            "removals": removals,
            "why_unknown": None,
            "activity": relation_activity(p.ev, c.ev),
        }
        if same_actor:
            rel["same_task"] = bool(set(p.ev.get("tasks") or []) & set(c.ev.get("tasks") or []))
        return rel

    def run(self):
        for it in self.items:
            if not it.actor:
                self.counts["events_without_actor"] += 1
            if it.key is None or it.resolution == "unknown":
                self.counts["events_unresolved"] += 1
        groups = self.groups()
        for (rtype, key), group in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
            actors = [it for it in group if it.actor]
            for i, a in enumerate(actors):
                for b in actors[i + 1:]:
                    if a.ev.get("call") is not None and a.ev.get("call") == b.ev.get("call") and \
                            a.actor == b.actor:
                        continue  # alternatives of one call
                    same = a.actor == b.actor
                    found = False
                    for p, c in ((a, b), (b, a)):
                        for s, cond in p.provides:
                            if s in c.pre:
                                if not self.scope_ok(p, c, s):
                                    self.counts["scope_excluded_pairs"] += 1
                                    continue
                                found = True
                                rel = self.dependency(p, s, cond, c, group, same)
                                if same:
                                    self.same_actor.append(rel)
                                    self.counts["same_actor_pairs"][rel["level"]] += 1
                                    if rel["same_task"]:
                                        self.counts["same_actor_same_task_pairs"] += 1
                                else:
                                    self.relations.append(rel)
                    if not found:
                        if same:
                            self.counts["same_actor_pairs"]["association"] += 1
                        elif self.model.is_singleton(rtype) and self.options["singleton_associations"] == "drop":
                            self.counts["singleton_associations_dropped"] += 1
                        else:
                            self.relations.append({
                                "provider": a.id, "consumer": b.id,
                                "resource": {"type": rtype, "key": key},
                                "match": "must" if a.resolution == "must" and b.resolution == "must" else "may",
                                "level": "association", "state": None,
                                "layer": relation_layer(a.ev.get("actor_kind"), b.ev.get("actor_kind")),
                                "provider_actor": a.actor, "consumer_actor": b.actor,
                                "provider_op": a.ev.get("op"), "consumer_op": b.ev.get("op"),
                                "provider_api": a.ev.get("api") or a.ev.get("non_api_op"),
                                "consumer_api": b.ev.get("api") or b.ev.get("non_api_op"),
                                "checks": None, "removals": [], "why_unknown": None,
                                "activity": relation_activity(a.ev, b.ev),
                                "note": "no post/pre connection; provider and consumer are the two events in the order of events.jsonl",
                            })
            # consumers without any provider in the configuration
            # Consumers that no relation of this configuration provides for. Three kinds of rows, kept apart:
            # no_provider (no event provides the state), providers_without_actor (the providing events are in
            # code that no actor of the configuration runs, so they form no relation) and providers_off (every
            # provider is off with the default configuration; the relations stay as they are).
            for c in group:
                for s in c.pre:
                    provs = [it for it in group if it is not c and self.scope_ok(it, c, s)
                             and any(st == s for st, _ in it.provides)]
                    with_actor = [it for it in provs if it.actor]
                    off = [it for it in with_actor if event_status(it.ev) == "off"]
                    if not provs:
                        kind, reason = "no_provider", "no event of the configuration provides the state"
                    elif not with_actor:
                        kind, reason = "providers_without_actor", \
                            "the events that provide the state are in code that no actor of the configuration " \
                            "runs (a module that the startup script does not start, or a function that no " \
                            "execution context reaches); they form no relation"
                    elif len(off) == len(with_actor):
                        kind, reason = "providers_off", \
                            "every provider of the state is off with the default configuration"
                    else:
                        continue
                    init_ok = self.initial_satisfies(rtype, key, s)
                    if init_ok:
                        continue
                    unresolved_providers = sum(
                        1 for it in self.items if it.type == rtype and it.key is None and
                        any(st == s for st, _ in it.provides))
                    self.unprovided.append({
                        "kind": kind, "reason": reason,
                        "providers": [it.id for it in provs][:50],
                        "providers_without_actor": len(provs) - len(with_actor), "providers_off": len(off),
                        "consumer": c.id, "consumer_actor": c.actor, "resource": {"type": rtype, "key": key},
                        "resolution": c.resolution, "state": s, "api": c.ev.get("api") or c.ev.get("non_api_op"),
                        "unmet_pre_tolerated": c.effect.tolerated(s) if c.effect else None,
                        "consumer_on_failure": consumer_on_failure(c.ev),
                        "providers_with_unresolved_key": unresolved_providers,
                        "initial_state_in_model": init_ok is not None,
                        "activity": relation_activity(None, c.ev),
                        "loc": c.ev.get("loc"),
                    })
        # consumers whose key is not resolved
        for c in self.items:
            if not (c.key is None or c.resolution == "unknown") or not c.pre:
                continue
            for s in c.pre:
                cand = {it.id: it for it in self.items if it.type == c.type and it.key is not None
                        and it.actor and it.actor != c.actor and any(st == s for st, _ in it.provides)}
                candidates = sorted(cand)
                cand_off = sum(1 for it in cand.values() if event_status(it.ev) == "off")
                cand_no_actor = len({it.id for it in self.items if it.type == c.type and it.key is not None
                                     and not it.actor and any(st == s for st, _ in it.provides)})
                self.relations.append({
                    "provider": None, "consumer": c.id,
                    "resource": {"type": c.type, "key": None},
                    "match": None, "level": "unknown", "state": s, "layer": None,
                    "provider_actor": None, "consumer_actor": c.actor,
                    "provider_op": None, "consumer_op": c.ev.get("op"), "provider_api": None,
                    "consumer_api": c.ev.get("api") or c.ev.get("non_api_op"),
                    "checks": {"candidate_providers": len(candidates), "candidate_providers_off": cand_off,
                               "candidate_providers_without_actor": cand_no_actor},
                    "candidate_providers": candidates[:50],
                    "removals": [],
                    "why_unknown": (c.ev.get("resource") or {}).get("why_unknown") or "key not resolved",
                    "activity": relation_activity(None, c.ev),
                })
        return self


def run_infer(model_dir, events_path, outdir, options=None):
    t0 = time.time()
    model = Model.load(model_dir)
    events = read_jsonl(events_path, "events file")
    inf = Inference(model, events, options).run()
    os.makedirs(outdir, exist_ok=True)
    write_jsonl(os.path.join(outdir, "relations.jsonl"), inf.relations)
    write_jsonl(os.path.join(outdir, "same_actor.jsonl"), inf.same_actor)
    write_jsonl(os.path.join(outdir, "unprovided.jsonl"), inf.unprovided)
    levels = {}
    for r in inf.relations:
        levels[r["level"]] = levels.get(r["level"], 0) + 1
    by_activity = {}
    for r in inf.relations:
        st = r["activity"]["status"]
        by_activity[st] = by_activity.get(st, 0) + 1
    by_kind = {}
    for u in inf.unprovided:
        by_kind[u["kind"]] = by_kind.get(u["kind"], 0) + 1
    all_off = sum(1 for r in inf.relations if ((r.get("checks") or {}).get("providers_off") or {}).get("all"))
    undecided_by_side = {}
    for r in inf.relations:
        if r["activity"].get("status_reason"):
            k = "+".join(r["activity"]["decided_by"])
            undecided_by_side[k] = undecided_by_side.get(k, 0) + 1
    run = {"pass": 5, "tool": {"name": "resdep", "version": VERSION},
           "inputs": {"model": os.path.abspath(model_dir), "events": os.path.abspath(events_path)},
           "options": inf.options,
           "counts": dict(inf.counts, relations=len(inf.relations), relations_by_level=levels,
                          unprovided=len(inf.unprovided), unprovided_by_kind=by_kind,
                          same_actor_rows=len(inf.same_actor)),
           "activity": {"relations_by_status": by_activity,
                        "relations_undecided_by_unevaluated_guards_of_an_ungated_side": undecided_by_side,
                        "relations_whose_providers_are_all_off": all_off,
                        "relations_status_level_layer": activity_counts(inf.relations),
                        "same_actor_status_level": {st: {lv: sum(d.values()) for lv, d in x.items()}
                                                    for st, x in activity_counts(inf.same_actor).items()},
                        "unprovided_by_status": {st: sum(sum(d.values()) for d in x.values())
                                                 for st, x in activity_counts(inf.unprovided).items()}},
           "events_without_model_effect": inf.no_effect[:100],
           "seconds": round(time.time() - t0, 2)}
    write_json(os.path.join(outdir, "infer_run.json"), run)
    return {"relations": len(inf.relations), "by_level": levels, "by_activity": by_activity,
            "same_actor_rows": len(inf.same_actor), "unprovided": len(inf.unprovided),
            "unprovided_by_kind": by_kind, "outdir": outdir}
