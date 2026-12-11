"""Pass 5: resource dependency inference over events (design.md 3.8)."""

import os
import re
import time

from . import VERSION
from .config import CORE, PLATFORM
from .facts import clean_file
from .model import Model
from .order import compare as start_order_compare, task_order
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


STEP_PRE_LABEL = re.compile(r"^steps\[(.+)\]\.pre$")


def command_codes(ev):
    """The command codes a send or a trigger event names (design.md 3.14): a set, or None when the event carries no
    code or its code is not known (it may then be any code)."""
    cc = ((ev or {}).get("resource") or {}).get("command_code")
    if not isinstance(cc, dict) or cc.get("resolution") == "unknown" or not cc.get("values"):
        return None
    return set(cc["values"])


def codes_compatible(p, c):
    """False when both events name command codes and they have none in common: the message the provider sends is
    not the one the consumer needs. An unknown code may be any code (the message ID alone decides)."""
    a, b = command_codes(p), command_codes(c)
    return a is None or b is None or bool(a & b)


def code_check(p, c):
    """The record of the command codes of a relation whose two sides carry them (None otherwise)."""
    pc = ((p or {}).get("resource") or {}).get("command_code")
    cc = ((c or {}).get("resource") or {}).get("command_code")
    if not isinstance(pc, dict) or not isinstance(cc, dict):
        return None
    a, b = command_codes(p), command_codes(c)
    return {"provider": pc.get("values"), "provider_resolution": pc.get("resolution"),
            "consumer": cc.get("values"), "consumer_resolution": cc.get("resolution"),
            "match": "code_not_known" if a is None or b is None else ("same" if a == b and len(a) == 1 else "may")}


SIDE_EFFECT_LABEL = re.compile(r"^side_effects\[(\d+)\]$")


def is_side_transmit(ev):
    """True for the event of a message that an API sends inside the call (design.md 3.14)."""
    return bool(SIDE_EFFECT_LABEL.match(str((ev or {}).get("effect") or "")))


def add_transmits(rel, p, c):
    """The record of a message sent inside a call, on the side of a relation that is one (design.md 3.14)."""
    for side, ev in (("provider", p), ("consumer", c)):
        if is_side_transmit(ev) and isinstance(ev.get("transmit"), dict):
            rel[f"{side}_transmit"] = ev["transmit"]


def scope_call(ev):
    """The call whose keys of other resource types scope this event (model scoped_by). A message sent inside the
    call names no pipe, so the keys of the call's other effects (the pipe of a subscribe) do not scope it."""
    return ("side effect", ev.get("id")) if is_side_transmit(ev) else ev.get("call")


def find_effect(model, ev):
    label = ev.get("effect") or "api"
    m = STEP_PRE_LABEL.match(label)
    if m:
        # what a step of a start-up operation needs (design.md 3.14)
        return model.step_pre(ev.get("non_api_op"), m.group(1)) if ev.get("non_api_op") else None
    if label == "trigger_message":
        # the message that triggers a command-triggered operation (design.md 3.14)
        return model.trigger_effect(ev.get("non_api_op")) if ev.get("non_api_op") else None
    m = SIDE_EFFECT_LABEL.match(label)
    if m:
        # a message the API sends inside the call (design.md 3.14)
        return model.side_effect(ev.get("api"), int(m.group(1))) if ev.get("api") else None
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
    """returns_error | retries | ignores | unknown, from the facts of the call's result.

    retries: the result is tested and the call is repeated by a loop of its own function for one key
    expression: a loop around the call that has no counter on the path of the key argument (or the facts do
    not list the loops around the call, so that this cannot be told). A loop that goes over the rows of a
    table and looks each name up once is not a retry (design.md 3.11)."""
    r = ev.get("result")
    if not isinstance(r, dict):
        return "unknown"
    tests = r.get("tests") or []
    if ev.get("in_loop") and tests:
        loop = consumer_loop(ev)
        if loop is None or loop["reading"] != "every_loop_indexes_the_key":
            return "retries"
    if tests or r.get("returned"):
        return "returns_error"
    if r.get("used") is False:
        return "ignores"
    return "unknown"


def consumer_call_paths(ev):
    """Whether the consumer's call is seen to be made once per start of a task (design.md 3.11): None for an
    operation of the model (no call), else {"reading", ...the event's call_paths}.

    once_from_a_task_entry: a call path leads from the entry function of a task to the call without a call
                            site in a loop. On that path a failed call is not made again by a caller.
    called_again:           no such path, and a path goes through a loop of a caller or starts at a callback:
                            the call is made again whatever its result was.
    callers_not_seen:       no such path, and the other paths were not followed to an entry function or do not
                            list their loops.
    The loops of the call's own function are read by consumer_loop."""
    if ev.get("call") is None:
        return None
    cp = ev.get("call_paths")
    if not isinstance(cp, dict):
        return {"reading": "callers_not_seen", "note": "the event carries no call_paths"}
    if cp.get("from_a_task_entry_without_a_loop"):
        reading = "once_from_a_task_entry"
    elif cp.get("through_a_loop_of_a_caller") or cp.get("from_a_callback"):
        reading = "called_again"
    else:
        reading = "callers_not_seen"
    return dict({"reading": reading}, **{k: v for k, v in cp.items() if k != "ends"})


LOOP_COUNTER = re.compile(r"^(.+):iv(\d+):(-?\d+):(-?\d+)$")


def consumer_loop(ev):
    """What the event's `loop` record says about a consumer that is in a loop (design.md 3.11). The reading is
    taken from the loops that the facts list around the call, not from the guards of the call.

    every_loop_indexes_the_key:    each loop around the call has a counter with a step other than zero on the
                                   path of the key argument: each pass of each loop names another row. These
                                   loops do not repeat the call for one row.
    a_loop_does_not_index_the_key: a loop around the call has no counter on the path of the key argument. The
                                   call is repeated under that loop. Whether the key is the same on every pass
                                   is not shown: a key that is read through memory (a buffer the name was
                                   copied to, an id that an earlier call wrote) has no index variable at all.
    loops_not_listed:              the facts do not list the loops around the call.
    None: the call is not in a loop, or the event carries no record."""
    lp = ev.get("loop") if isinstance(ev, dict) else None
    if not ev.get("in_loop") or not isinstance(lp, dict):
        return None
    kvars = [v for v in lp.get("key_index_variables") or [] if isinstance(v, str)]
    counters = [c for c in lp.get("counters") or [] if isinstance(c, dict)]
    enclosing = lp.get("enclosing")

    def short(c):
        return {"var": c.get("var"), "op": c.get("op"), "taken": c.get("taken"), "bound": c.get("bound"),
                "site": c.get("site")}
    if not isinstance(enclosing, list) or not enclosing:
        return {"reading": "loops_not_listed", "key_index_variables": kvars,
                "counters_tested": [short(c) for c in counters]}
    by_header = {}
    for v in kvars:
        m = LOOP_COUNTER.match(v)
        if m and m.group(1) == ev.get("function") and int(m.group(4)) != 0:
            by_header.setdefault(int(m.group(2)), []).append(v)
    index = [{"header": b, "variables": by_header[b]} for b in enclosing if b in by_header]
    rest = [{"header": b, "counters": [short(c) for c in counters if c.get("header") == b]}
            for b in enclosing if b not in by_header]
    return {"reading": "a_loop_does_not_index_the_key" if rest else "every_loop_indexes_the_key",
            "loops": len(enclosing), "key_index_variables": kvars,
            "loops_that_index_the_key": index, "loops_that_do_not_index_the_key": rest}


OTHER_GUARDS_SHOWN = 8


def _tested(av):
    """One line on what an operand of a guard is, for a reader of the relation."""
    if not isinstance(av, dict):
        return None
    k = av.get("k")
    if k == "ret":
        call = f" ({av['api_call']})" if av.get("api_call") else ""
        return f"result of {av.get('callee')}{call}"
    if k == "int":
        return str(av.get("s", av.get("v")))
    if k == "load":
        loc = av.get("loc") or {}
        base = loc.get("base")
        return f"value read from {base}" if isinstance(base, str) else "value read through a pointer"
    if k == "param":
        return f"parameter {av.get('index')} of {av.get('func')}"
    if k == "phi":
        return "one of several values"
    return str(k)


def other_guards(ev, configuration_guards):
    """The guards of the call that are not configuration guards (run-time conditions and guards that were not
    evaluated): where they are, what they test and which way the call lies. A provider that creates only when
    its own lookup fails shows here."""
    left = [(_site_key(g.get("site")), g.get("op"), g.get("taken")) for g in configuration_guards]
    out = []
    for g in ev.get("cond") or []:
        if not isinstance(g, dict):
            continue
        k = (_site_key(g.get("site")), g.get("op"), g.get("taken"))
        if k in left:
            left.remove(k)   # this one is a configuration guard, shown with its values
            continue
        site = g.get("site") or {}
        rec = {"site": {"file": clean_file(site.get("file")), "line": site.get("line")}, "op": g.get("op"),
               "taken": g.get("taken"), "lhs": _tested(g.get("lhs")), "rhs": _tested(g.get("rhs"))}
        var = g.get("lvar") or g.get("rvar")
        if isinstance(var, str) and LOOP_COUNTER.match(var[:-2] if var.endswith((":z", ":s")) else var):
            rec["loop_counter"] = var
        out.append(rec)
    return out


def _site_key(site):
    site = site or {}
    return (clean_file(site.get("file")), site.get("line"))


def side_evidence(ev):
    """Where one side of a relation comes from, so that the relation can be traced without the events file:
    call site, function, source of the key with the rows and the table image files it was read from, the rows
    of the same call that have no key, and the configuration guards with the values that decided them."""
    if not isinstance(ev, dict):
        return None
    res = ev.get("resource") or {}
    out = {"event": ev.get("id"), "loc": ev.get("loc"), "function": ev.get("function"),
           "key_source": res.get("source")}
    for k in ("key_rows", "rows_without_key", "source_images", "other_load_paths"):
        if res.get(k):
            out[k] = res[k]
    act = ev.get("activity") or {}
    guards = []
    for where, gs in (("call", act.get("guards") or []), ("caller", (act.get("callers") or {}).get("guards") or [])):
        for g in gs:
            rec = {"at": where, "site": g.get("site"), "op": g.get("op"), "taken": g.get("taken"),
                   "verdict": g.get("verdict"), "lhs_values": g.get("lhs_values"),
                   "rhs_values": g.get("rhs_values"), "basis": g.get("basis")}
            if g.get("call_site"):
                rec["call_site"] = g["call_site"]
            guards.append(rec)
    if guards:
        out["configuration_guards"] = guards
    other = other_guards(ev, act.get("guards") or [])
    if other:
        out["other_guards"] = other[:OTHER_GUARDS_SHOWN]
        if len(other) > OTHER_GUARDS_SHOWN:
            out["other_guards_total"] = len(other)
    corr = act.get("correlation")
    if isinstance(corr, dict) and corr.get("proven"):
        out["guard_rows"] = corr.get("rows")
    return out


def relation_evidence(provider, consumer):
    return {"provider": side_evidence(provider), "consumer": side_evidence(consumer)}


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


def position_text(pos):
    """A short record of an event's start position for a relation (design.md 3.13)."""
    if not isinstance(pos, dict):
        return None
    if pos.get("from") is None:
        return {"from": None, "to": None, "why_unknown": pos.get("why_unknown")}
    return {"from": pos["from"], "to": pos["to"], "parts": pos.get("parts")}


def start_order_check(p, c):
    """consumer_may_run_before_provider (design.md 3.13): always_after (the start-up order ends the provider's
    event before the consumer's starts), always_before (the consumer's event ends before the provider's starts),
    may_run_before or unknown; and the record of the two positions."""
    value, reason = start_order_compare(p.ev.get("start_position"), c.ev.get("start_position"))
    return value, {"reason": reason, "provider": position_text(p.ev.get("start_position")),
                   "consumer": position_text(c.ev.get("start_position"))}


def initial_state_at(ev, holds):
    """Whether the initial state of the model holds where the consumer runs (model holds_from, design.md 3.13):
    after, before, partly (the consumer runs on both sides of the step), unknown. None: the type has no holds_from
    or the event carries no record."""
    pos = ev.get("start_position") if isinstance(ev, dict) else None
    frm = pos.get("initial_state_from") if isinstance(pos, dict) else None
    if not isinstance(frm, dict):
        return None
    at, lo, hi = frm.get("time"), pos.get("from"), pos.get("to")
    if at is None or lo is None:
        where = "unknown"
    elif lo > at:
        where = "after"
    elif hi is not None and hi < at:
        where = "before"
    else:
        where = "partly"
    return {"holds_from": f"{frm.get('op')} step {frm.get('step')}", "consumer": where,
            "instances_hold": holds}


def provider_runs_before_consumer(p, c):
    """True when the provider is platform start-up code that ends before the consumer's actor exists: pass 4
    sets `runs_before_actors` on a platform event whose tasks are all start-up tasks of the platform, when the
    configuration read that the PSP's start function calls the cFE main function after them (design.md 4.1). The
    consumer is a different actor that is not the platform. A platform task that goes on running (a child task, a
    callback) is not covered."""
    return bool(p.ev.get("runs_before_actors")) and p.ev.get("actor_kind") == PLATFORM and bool(c.actor) \
        and c.actor != p.actor and c.ev.get("actor_kind") not in (None, PLATFORM)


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
        # worded from the side's own record: its status is that of one call path (the most lenient one), and
        # the count is of the guards on that path
        reason = "; ".join(f"the {k} is ungated on the call path its status was taken from and {uneval[k]} "
                           f"guard(s) on that path were not evaluated" for k in open_sides)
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
        self.rows_without_key = []
        self.consumers_without_actor_provided = []
        self.counts = {"events": len(events), "events_without_actor": 0, "events_unresolved": 0,
                       "events_without_model_effect": len(self.no_effect),
                       "same_actor_pairs": {"association": 0, "resource_dependency": 0, "required_candidate": 0},
                       "same_actor_same_task_pairs": 0,
                       "scope_excluded_pairs": 0,
                       "singleton_associations_dropped": 0, "side_effect_associations_dropped": 0,
                       "command_code_excluded_pairs": 0, "side_transmits_never_enabled": 0,
                       "side_transmits_never_enabled_by_task_order": 0,
                       "side_transmits_requires_without_provider": 0}
        self.never_enabled = []
        # keys of every resource type that each call names (model scoped_by compares them)
        self.call_keys = {}
        for it in self.items:
            call = scope_call(it.ev)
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

    def initial_satisfies(self, rtype, key, state, ev=None):
        """True or False as the model's initial_state says; None when the type declares none. With the consumer's
        event: an initial state that the model says holds only from a step of the start-up (holds_from) does not
        hold for a consumer that ends before that step (design.md 3.13). A consumer that runs on both sides of the
        step, or whose place is not known, keeps the value of the instances."""
        return self.initial_state(rtype, key, state, ev)[0]

    def initial_state(self, rtype, key, state, ev=None):
        """(initial_state_satisfies, record of holds_from or None)."""
        if not self.model.initial_state_declared(rtype):
            return None, None
        holds = any(key_matches(k, key) and state in states for k, states in self.model.initial_instances(rtype))
        at = initial_state_at(ev, holds)
        if at is not None and holds and at["consumer"] == "before":
            return False, at
        return holds, at

    def scope_ok(self, p, c, s):
        """False when the model scopes state s by another resource type and the provider's call and the
        consumer's call name different instances of it (both resolved). A side that names no instance of
        that type (a transmit names no pipe) is not restricted. False also when both name command codes and they
        differ (design.md 3.14)."""
        if not codes_compatible(p.ev, c.ev):
            return False
        sc = self.model.scoped_by(c.type)
        if not sc or s not in sc[1]:
            return True
        stype = sc[0]
        pk = (self.call_keys.get(scope_call(p.ev)) or {}).get(stype)
        ck = (self.call_keys.get(scope_call(c.ev)) or {}).get(stype)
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
        init_ok, init_at = self.initial_state(c.type, c.key, s, c.ev)
        tolerated = c.effect.tolerated(s) if c.effect else None
        on_fail = consumer_on_failure(c.ev)
        removals = [it.id for it in group if s in it.removes]
        removed_by_model = [n for n in self.model.removed_by(c.type, s) if n in self.model.non_api_ops]
        tested = unmet_codes_tested(self.model, c.ev, c.effect, s)
        starts = provider_starts_consumer(p, c)
        runs_before = provider_runs_before_consumer(p, c)
        order, order_rec = start_order_check(p, c)
        ordered = order == "always_after"
        paths = consumer_call_paths(c.ev)
        # a required order is a candidate only where a failed call is not seen to be made again: not by a loop
        # of its function (retries) and not by its callers (a path from a task entry without a loop exists)
        once = paths is None or paths["reading"] == "once_from_a_task_entry"
        required = (init_ok is False and not others and tolerated is not True and on_fail != "retries"
                    and not tested and not starts and not runs_before and not ordered and once)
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
            # `all`: every provider is off. It is not said beside a provider without an actor: such an event is
            # code that the tool could not attribute, and it is not known to be off.
            "providers_off": {"off": n_off, "of": len(provs),
                              "all": bool(provs) and n_off == len(provs) and not no_actor},
            "providers_without_actor": no_actor,
            "other_providers": len(others),
            "other_provider_actors": others,
            "unmet_pre_tolerated": tolerated,
            "consumer_on_failure": on_fail,
            "consumer_tests_unmet_codes": tested,
            "provider_starts_consumer": starts,
            "provider_runs_before_consumer": runs_before,
            "consumer_may_run_before_provider": order,
            "start_order": order_rec,
            "state_can_be_removed": bool(removals),
            "removed_by_non_api_ops": removed_by_model,
        }
        if init_at is not None:
            checks["initial_state_from"] = init_at
        cc = code_check(p.ev, c.ev)
        if cc is not None:
            checks["command_code"] = cc
        loop = consumer_loop(c.ev)
        if loop:
            # what consumer_on_failure read from the loops of the call's function
            checks["consumer_loop"] = loop
        if paths:
            checks["consumer_call_paths"] = paths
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
            if runs_before:
                demoted_by.append("provider_runs_before_consumer")
            if ordered:
                demoted_by.append("ordered_by_start_up")
            if not once:
                demoted_by.append("consumer_" + paths["reading"])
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
            "evidence": relation_evidence(p.ev, c.ev),
        }
        add_transmits(rel, p.ev, c.ev)
        if same_actor:
            rel["same_task"] = bool(set(p.ev.get("tasks") or []) & set(c.ev.get("tasks") or []))
        return rel

    def drop_never_enabled_transmits(self):
        """A message that an API sends inside the call only while a service state holds (side effect `requires`,
        design.md 3.14) is not sent where that state never holds before the call: the model's initial state does not
        give it, and every event that provides it starts after the call ends (start-up order, design.md 3.13). Such a
        send event forms no relation and no unprovided row; it is listed in infer_run.json. A provider with an
        unresolved key or an unknown position keeps the send. With no provider event at all the send is kept and
        counted: the model may not name how the state is set in this build.
        A provider of the sender's own task also starts after the call when the send is only in the part of the task
        before the call that ends its start and the provider only in the part from that call on (order.task_order).
        This is used only for a send whose actor is a core application: a core application is not restarted,
        reloaded or deleted (cfe_es_apps.c:81-86), so the first part of its task runs once."""
        keep = []
        for it in self.items:
            req = (it.ev.get("transmit") or {}).get("requires") if is_side_transmit(it.ev) else None
            if not isinstance(req, dict) or not req.get("resource") or not req.get("states"):
                keep.append(it)
                continue
            rtype, key = req["resource"], req.get("key")
            never = []
            for s in req["states"]:
                if self.initial_state(rtype, key, s, it.ev)[0] is not False:
                    break
                provs = [p for p in self.items if p is not it and p.type == rtype and any(st == s for st, _c in p.provides)
                         and (p.key is None or p.resolution == "unknown" or key is None or key_matches(p.key, key))]
                if not provs:
                    self.counts["side_transmits_requires_without_provider"] += 1
                    break
                if any(p.key is None or p.resolution == "unknown" or key is None for p in provs):
                    break
                by = {}
                for p in provs:
                    pp, cp = p.ev.get("start_position"), it.ev.get("start_position")
                    if start_order_compare(pp, cp)[0] == "always_before":
                        by[p.id] = "start_up_order"
                    elif it.ev.get("actor_kind") == CORE and task_order(pp, cp) == "always_before":
                        by[p.id] = "task_order"
                if len(by) < len(provs):
                    break
                never.append({"state": s, "providers": sorted(by), "ordered_by": sorted(set(by.values()))})
            else:
                if never:
                    self.never_enabled.append({"event": it.id, "actor": it.actor, "api": it.ev.get("api"),
                                               "resource": {"type": rtype, "key": key}, "states": never,
                                               "position": position_text(it.ev.get("start_position")),
                                               "loc": it.ev.get("loc")})
                    continue
            keep.append(it)
        self.counts["side_transmits_never_enabled"] = len(self.never_enabled)
        self.counts["side_transmits_never_enabled_by_task_order"] = sum(
            1 for n in self.never_enabled if any("task_order" in st["ordered_by"] for st in n["states"]))
        self.items = keep

    def run(self):
        self.drop_never_enabled_transmits()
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
                    if not codes_compatible(a.ev, b.ev):
                        # both name command codes and none is common: two different command messages of the same
                        # message ID, so the pair forms no relation, not even an association (design.md 3.14)
                        self.counts["command_code_excluded_pairs"] += 1
                        continue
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
                        elif is_side_transmit(a.ev) and is_side_transmit(b.ev) and \
                                self.options["singleton_associations"] == "drop":
                            # two messages that the service sends inside the calls of two actors: the message ID is
                            # the service's own, so such pairs are every pair of callers of the API (as for a
                            # single-instance type). Counted, not written (design.md 3.14)
                            self.counts["side_effect_associations_dropped"] += 1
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
                                "evidence": relation_evidence(a.ev, b.ev),
                                "note": "no post/pre connection; provider and consumer are the two events in the order of events.jsonl",
                            })
                            add_transmits(self.relations[-1], a.ev, b.ev)
            # Consumers that no relation of this configuration provides for. The kinds of rows are kept apart:
            # no_provider (no event provides the state), providers_without_actor (the tool found no actor for
            # the providing events, so they form no relation), providers_off (every provider has an actor and is
            # off with the default configuration; the relations stay as they are) and
            # providers_off_or_without_actor (the providers that have an actor are all off, and others have no
            # actor: it is not said that every provider is off).
            for c in group:
                for s in c.pre:
                    provs = [it for it in group if it is not c and self.scope_ok(it, c, s)
                             and any(st == s for st, _ in it.provides)]
                    with_actor = [it for it in provs if it.actor]
                    without = len(provs) - len(with_actor)
                    off = [it for it in with_actor if event_status(it.ev) == "off"]
                    if not provs:
                        kind, reason = "no_provider", "no event of the configuration provides the state"
                    elif not with_actor:
                        kind, reason = "providers_without_actor", \
                            "the tool found no actor for the events that provide the state, so they form no " \
                            "relation; why no actor was found is in provider_contexts (this does not say that " \
                            "the code is not run)"
                    elif len(off) != len(with_actor):
                        if not c.actor:
                            # a consumer without an actor forms no relation; with a provider that has an actor it is
                            # not unprovided either: it is listed here so that it is not lost from every output
                            self.consumers_without_actor_provided.append(f"{c.id} {s}")
                        continue
                    elif without:
                        kind, reason = "providers_off_or_without_actor", \
                            f"every provider that has an actor is off with the default configuration " \
                            f"({len(off)}); {without} provider(s) have no actor and are not known to be off"
                    else:
                        kind, reason = "providers_off", \
                            "every provider of the state is off with the default configuration"
                    init_ok = self.initial_satisfies(rtype, key, s, c.ev)
                    if init_ok:
                        continue
                    unresolved_providers = sum(
                        1 for it in self.items if it.type == rtype and it.key is None and
                        any(st == s for st, _ in it.provides))
                    self.unprovided.append({
                        "kind": kind, "reason": reason,
                        "providers": [it.id for it in provs][:50],
                        "providers_without_actor": without, "providers_off": len(off),
                        # where the relations with the providers are: relations.jsonl, or same_actor.jsonl for a
                        # provider of the consumer's own actor
                        "providers_of_the_same_actor": sum(1 for it in with_actor if it.actor == c.actor),
                        # why the tool found no actor for a provider (the context reason of its event)
                        "provider_contexts": [{"event": it.id, "function": it.ev.get("function"),
                                               "context_reason": it.ev.get("context_reason")}
                                              for it in provs if not it.actor][:50],
                        "consumer": c.id, "consumer_actor": c.actor, "resource": {"type": rtype, "key": key},
                        "resolution": c.resolution, "state": s, "api": c.ev.get("api") or c.ev.get("non_api_op"),
                        "unmet_pre_tolerated": c.effect.tolerated(s) if c.effect else None,
                        "consumer_on_failure": consumer_on_failure(c.ev),
                        "providers_with_unresolved_key": unresolved_providers,
                        "initial_state_in_model": init_ok is not None,
                        "activity": relation_activity(None, c.ev),
                        "evidence": relation_evidence(None, c.ev),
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
                    "evidence": relation_evidence(None, c.ev),
                })
        self.keyless_rows()
        return self

    def keyless_rows(self):
        """One record per call (actor, effect) that has rows without a key: rows of a table image or of an
        initializer whose key value is empty or zero. Such a row names no resource, so it gives no event and no
        relation, and no key is made up for it. The record is the trace of that row beside the relations of the
        other rows of the same call."""
        seen = {}
        for it in self.items:
            res = it.ev.get("resource") or {}
            w = res.get("rows_without_key")
            if not isinstance(w, dict) or not w.get("count"):
                continue
            k = (it.ev.get("call"), it.actor, it.ev.get("effect"), it.ev.get("module"))
            rec = seen.get(k)
            if rec is None:
                act = it.ev.get("activity") or {}
                on_rows = ((act.get("correlation") or {}).get("rows_without_key") or {}).get("own_status")
                rec = seen[k] = {
                    "call": it.ev.get("call"), "actor": it.actor, "api": it.ev.get("api"), "op": it.ev.get("op"),
                    "effect": it.ev.get("effect"), "function": it.ev.get("function"), "loc": it.ev.get("loc"),
                    "resource": {"type": it.type, "key": None},
                    "rows": w, "source_images": res.get("source_images") or [],
                    "states_needed": list(it.pre), "states_provided": [s for s, _c in it.provides],
                    "events": [], "keys_of_other_rows": [],
                    # status of the call's own guards with the row fixed, where the key and a guard share the
                    # row (null: not evaluated per row)
                    "own_status_on_rows": on_rows,
                    "relations": 0,
                    "note": "the rows name no resource: no event and no relation is formed for them",
                }
                self.rows_without_key.append(rec)
            rec["events"].append(it.id)
            if it.key is not None:
                rec["keys_of_other_rows"].append(it.key)
            else:
                rec["event_without_key"] = {"id": it.id, "status": event_status(it.ev),
                                            "why_unknown": res.get("why_unknown")}
        ids = {}
        for rec in self.rows_without_key:
            for i in rec["events"]:
                ids[i] = rec
        for r in self.relations:
            for side in ("provider", "consumer"):
                if r.get(side) in ids and r.get("level") != "unknown":
                    ids[r[side]]["relations"] += 1


def run_infer(model_dir, events_path, outdir, options=None):
    t0 = time.time()
    model = Model.load(model_dir)
    events = read_jsonl(events_path, "events file")
    inf = Inference(model, events, options).run()
    os.makedirs(outdir, exist_ok=True)
    write_jsonl(os.path.join(outdir, "relations.jsonl"), inf.relations)
    write_jsonl(os.path.join(outdir, "same_actor.jsonl"), inf.same_actor)
    write_jsonl(os.path.join(outdir, "unprovided.jsonl"), inf.unprovided)
    write_jsonl(os.path.join(outdir, "rows_without_key.jsonl"), inf.rows_without_key)
    levels = {}
    for r in inf.relations:
        levels[r["level"]] = levels.get(r["level"], 0) + 1
    by_activity = {}
    for r in inf.relations:
        st = r["activity"]["status"]
        by_activity[st] = by_activity.get(st, 0) + 1
    by_kind, by_kind_actor = {}, {}
    for u in inf.unprovided:
        by_kind[u["kind"]] = by_kind.get(u["kind"], 0) + 1
        # a consumer without an actor is itself in code that the tool could not attribute
        d = by_kind_actor.setdefault("consumer_with_actor" if u.get("consumer_actor") else "consumer_without_actor", {})
        d[u["kind"]] = d.get(u["kind"], 0) + 1
    all_off = sum(1 for r in inf.relations if ((r.get("checks") or {}).get("providers_off") or {}).get("all"))
    loop_readings = {}
    for r in inf.relations:
        cl = (r.get("checks") or {}).get("consumer_loop")
        if cl:
            d = loop_readings.setdefault(cl["reading"], {})
            lv = r["level"] + (" (consumer_retries)" if "consumer_retries" in
                               ((r.get("checks") or {}).get("not_required_because") or []) else "")
            d[lv] = d.get(lv, 0) + 1
    # start-up order (design.md 3.13): the values of the check by level and layer, and how often each rule that
    # rests on it decided something
    order_counts = {"relations": {}, "same_actor": {}, "ordered_by_start_up": 0,
                    "ordered_by_start_up_only_reason": 0, "initial_state_from": {}}
    for name, rows in (("relations", inf.relations), ("same_actor", inf.same_actor)):
        for r in rows:
            ch = r.get("checks") or {}
            v = ch.get("consumer_may_run_before_provider")
            if v is None:
                continue
            d = order_counts[name].setdefault(v, {})
            k = f"{r['level']} {r['layer']}"
            d[k] = d.get(k, 0) + 1
            if name != "relations":
                continue
            nrb = ch.get("not_required_because") or []
            if "ordered_by_start_up" in nrb:
                order_counts["ordered_by_start_up"] += 1
                order_counts["ordered_by_start_up_only_reason"] += nrb == ["ordered_by_start_up"]
            isf = ch.get("initial_state_from")
            if isinstance(isf, dict):
                k = f"{isf['consumer']} (instances hold: {isf['instances_hold']})"
                order_counts["initial_state_from"][k] = order_counts["initial_state_from"].get(k, 0) + 1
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
                          unprovided_by_consumer_actor=by_kind_actor,
                          same_actor_rows=len(inf.same_actor),
                          calls_with_rows_without_key=len(inf.rows_without_key),
                          rows_without_key=sum(r["rows"]["count"] for r in inf.rows_without_key),
                          consumer_loop_readings=loop_readings, start_order=order_counts,
                          consumers_without_actor_provided=len(inf.consumers_without_actor_provided)),
           "consumers_without_actor_provided": inf.consumers_without_actor_provided,
           # sends made inside an API call whose required service state never holds before the call (design.md 3.14)
           "side_transmits_never_enabled": inf.never_enabled,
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
