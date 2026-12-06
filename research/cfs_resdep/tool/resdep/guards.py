"""Activity of events (design.md 3.10): which guards of a call test configuration values, and whether
they hold with the default configuration.

A guard is a configuration guard when an operand reads a configuration value: the default image of a
table, or a non-zero initializer of a global (also when the read reaches such an object and gives no value:
the verdict is then "undecided"). Every other guard is a run-time guard (API results, loop counters,
parameters, program state) and is left as it is; such guards are only counted by reason.

A verdict speaks about the configuration sources that are taken to reach the test. A location that a
configuration value is copied into is read as follows (design.md 3.10): a copy whose own guards fail for the
row is no source; the initial zero stays a possible value unless a copy is proven to run for the row; a
store in the function of the test, or a store computed from the location's own value, makes the verdict
undecided; writers in other functions are listed beside the verdict (`other_writers`). The order of
execution between functions is not analysed: the function that copies is assumed to run before the test.

Units of the counters (run.json `activity`): `guards*`, `*_guards_by_*` and `undecided_by_reason` count a
guard once per API call; `unpinned_guard_reads` counts sources in the evaluation of each guard without pinned
rows (once per call and actor); `events_*` count events; `effects_*` count effects of a call for one actor;
`functions_*` count (module, function) pairs; `callers.guards_*` count a guard once per call site."""

import copy
import itertools
import re

from .facts import clean_file
from .values import (BINOPS, CAT_BOUND, CAT_CONTEXT, CAT_EXTERNAL, CAT_PARAM, CAT_RUNTIME, CAT_UNSUPPORTED,
                     CONFIG_READ, Env, Vals, is_zero, loc_id)

HOLDS, FAILS, SOME, UNDECIDED = "holds", "fails", "some", "undecided"
ON, OFF, UNGATED = "on", "off", "ungated"
STATUSES = (ON, OFF, SOME, UNDECIDED, UNGATED)
RUNTIME_CATS = (CAT_RUNTIME, CAT_EXTERNAL, CAT_PARAM, CAT_CONTEXT)
COMPARE = ("eq", "ne", "lt", "le", "gt", "ge")
CONFIG_PREFIXES = ("default table image ", "initializer of ")
RAW = "_status_before_unevaluated"  # private to this module, never written out
CAT_STATE = "program state"
CAT_CHOICE = "constant chosen by control flow"
CAT_VALUE = "value not evaluated"
CAT_WRITTEN = "written before the test"
CAT_UNREAD = "configuration value not read"
EXCLUDED, CERTAIN, POSSIBLE, ASSUMED = "excluded", "certain", "possible", "assumed"
ENTRY_FUNCTION = "the function is an entry function"  # the one end of a call path above which nothing is called
_IV01 = re.compile(r":iv\d+:0:1$")

_IDS = re.compile(r"\s*\((?:[\w./-]+#\d+[^)]*)\)|\b[\w./-]+#\d+\b")
_NUM = re.compile(r"\b\d+\b")


def reason_class(cat, detail):
    """A reason without call ids and numbers, to count guards by."""
    d = _IDS.sub("", str(detail))
    d = _NUM.sub("N", d)
    return f"{cat}: {d}".strip()


def _mask(bits):
    return (1 << bits) - 1


def _signed(v, bits):
    v &= _mask(bits)
    return v - (1 << bits) if v >> (bits - 1) else v


class Undecided(Exception):
    pass


class Side:
    """Possible values of one guard operand."""

    def __init__(self):
        self.vals = {}      # (value, bits or None) -> source text
        self.config = False  # at least one value comes from a configuration source
        self.basis = []
        self.reasons = []   # (category, detail): why the operand is not (only) a set of known values
        self.writers = []   # run-time writers of the locations that were read
        self.counts = {}
        self.notes = []     # why an initial zero stayed a possible value
        self.note = None

    def note_(self, text):
        if text and text not in self.notes:
            self.notes.append(text)

    def add(self, value, bits, source):
        self.vals.setdefault((value, bits), source)

    def why(self, cat, detail):
        if (cat, detail) not in self.reasons:
            self.reasons.append((cat, detail))

    def based(self, text):
        self.config = True
        if text not in self.basis:
            self.basis.append(text)

    def count(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n

    def meta(self, other):
        """Take everything but the values of `other`."""
        for r in other.reasons:
            self.why(*r)
        for w in other.writers:
            if w not in self.writers:
                self.writers.append(w)
        for b in other.basis:
            self.based(b)
        self.config = self.config or other.config
        for k, n in other.counts.items():
            self.count(k, n)
        for t in other.notes:
            self.note_(t)
        return self

    def merge(self, other):
        for k, s in other.vals.items():
            self.vals.setdefault(k, s)
        return self.meta(other)


def _site(site):
    site = site or {}
    return {"file": clean_file(site.get("file")), "line": site.get("line")}


def chain_vars(av, out=None):
    """Index variables of the path steps of a value that are reached without reading memory back: the
    locations of the value, their bases, the alternatives and operands, but not the writers (`from`)."""
    out = {} if out is None else out
    if isinstance(av, list):
        for a in av:
            chain_vars(a, out)
    elif isinstance(av, dict):
        loc = av.get("loc")
        if isinstance(loc, dict):
            for p in loc.get("path") or []:
                if isinstance(p, dict) and p.get("index") == "*" and isinstance(p.get("var"), str):
                    n = p.get("n")
                    out[p["var"]] = max(out.get(p["var"]) or 0, n if isinstance(n, int) else 0)
            if isinstance(loc.get("base"), dict):
                chain_vars(loc["base"], out)
        for k in ("alts", "lhs", "rhs"):
            if k in av:
                chain_vars(av[k], out)
    return out


def has_cut(av, name):
    if isinstance(av, list):
        return any(has_cut(a, name) for a in av)
    if isinstance(av, dict):
        return av.get("cut") == name or any(has_cut(v, name) for v in av.values())
    return False


class GuardEvaluator:
    def __init__(self, evaluator, params):
        self.ev = evaluator
        self.params = params
        self.cache = {}
        self.counting = True
        self.nested = 0      # inside the guards of a copying store
        self.caller_cache = {}
        self.off_cache, self.off_busy = {}, set()
        self.caller_counted = set()
        self.test_fns = []   # function of the guard that is being judged
        self.stats = {
            "calls_with_guards": 0, "guards": 0,
            "guards_by_kind": {"configuration": 0, "run-time": 0, "not evaluated": 0},
            "configuration_guards_by_verdict": {HOLDS: 0, FAILS: 0, SOME: 0, UNDECIDED: 0},
            "run_time_guards_by_reason": {}, "not_evaluated_guards_by_reason": {},
            "undecided_by_reason": {},
            "guards_cut_by_guard_depth": 0, "calls_with_guard_cut_by_guard_depth": 0,
            # sources seen while each guard is evaluated without pinned rows (once per call and actor); the
            # evaluations with a pinned row are not in these numbers (see events_by_counted_rule)
            "unpinned_guard_reads": {"initial_zero_sources_dropped": 0, "initial_zero_sources_kept": 0,
                                     "guard_weak_sources_dropped": 0},
            "bound_hits": {"max_alts": 0, "max_rows": 0},
            "callers": {"effects_with_caller_guards": 0, "events_with_caller_guards": 0, "events_changed": {},
                        "guards_by_kind": {"configuration": 0, "run-time": 0, "not evaluated": 0},
                        "configuration_guards_by_verdict": {HOLDS: 0, FAILS: 0, SOME: 0, UNDECIDED: 0},
                        # the function of the API call has callers that are not all known: by unit
                        "functions_that_are_entry_functions": 0, "effects_in_entry_functions": 0,
                        "events_in_entry_functions": 0,
                        "functions_without_known_callers_by_reason": {},
                        "effects_without_known_callers_by_reason": {},
                        "events_without_known_callers_by_reason": {},
                        # a caller path with a guard that was not evaluated, beside a path without any guard
                        "effects_with_unevaluated_guard_on_some_caller_path": 0,
                        "events_with_unevaluated_guard_on_some_caller_path": 0,
                        # call chains that were not followed further up: one count per (module, function, actor)
                        # at which the walk stopped, and the effects and events below such a stop
                        "recursive_call_chains": 0,
                        "bound_hits": {"caller_guard_depth": 0},
                        "effects_below_caller_guard_depth": 0, "events_below_caller_guard_depth": 0,
                        # the callers of the function are known, and a call path above them ends somewhere else
                        # than at an entry function (a pointer call, another module, no call site, the bound)
                        "effects_with_caller_paths_not_followed": 0, "events_with_caller_paths_not_followed": 0},
            "correlation": {"calls_with_common_variable": 0, "effects_with_common_variable": 0,
                            "effects_pinned": 0, "rows_evaluated": 0,
                            "alternatives_decided_by_rows": 0, "alternatives_not_reproduced": 0,
                            "effects_with_rows_without_key": 0,
                            "effects_not_correlated_by_reason": {}, "events_not_correlated_by_reason": {}},
        }
        self.caller_info = {}   # (module, function, actor, depth) -> what is known of the call paths
        self.reach_cache = {}   # (module, function, depth) -> {(end of the path, in a loop of a caller): paths}
        self.fn_counted = set()
        self.common_counted = set()

    # ------------------------------------------------------------------ operands

    def side(self, av, env):
        s = Side()
        if not isinstance(av, dict):
            s.why(CAT_UNSUPPORTED, "operand missing")
            return s
        if av.get("cut"):
            s.why(CAT_BOUND, f"extractor {av['cut']}")
        k = av.get("k")
        if k == "int":
            s.add(av.get("v"), av.get("bits"), "constant")
        elif k == "zeros":
            s.add(0, None, "zero initializer")
        elif k == "phi":
            for a in av.get("alts") or []:
                s.merge(self.side(a, env))
        elif k == "load":
            self._load(av, env, s)
        elif k == "binop":
            self._binop(av, env, s)
        elif k == "param":
            scratch = Vals()
            sites = self.ev._param_avs(av, env, scratch)
            for r in scratch.reasons:
                s.why(*r)
            for a, cenv in sites:
                s.merge(self.side(a, cenv))
            if not sites and not scratch.reasons:
                s.why(CAT_PARAM, f"parameter {av.get('index')} of {av.get('func')} without a call site "
                                 f"in the configuration")
        elif k == "addr":
            s.why(CAT_VALUE, "an address is compared")
        elif k == "fn":
            s.why(CAT_VALUE, "a function address is compared")
        elif k == "str":
            s.why(CAT_VALUE, "a string constant is compared")
        else:
            scratch = self.ev.value(av, env)
            for r in scratch.reasons:
                s.why(*r)
            if not scratch.reasons:
                s.why(CAT_UNSUPPORTED, f"operand of kind {k!r}")
        t = av.get("trunc")
        if isinstance(t, int) and t > 0 and s.vals:
            # the value is cut to t bits before it is used
            cut = {}
            for (v, b), src in s.vals.items():
                if isinstance(v, int) and (not b or b > t):
                    v, b = v & _mask(t), t
                cut.setdefault((v, b), src)
            s.vals = cut
        return self._cap(s)

    def _cap(self, s):
        mx = self.params["max_alts"]
        if len(s.vals) > mx:
            s.vals = dict(list(s.vals.items())[:mx])
            s.why(CAT_BOUND, f"pass 4 max_alts={mx}")
            self.stats["bound_hits"]["max_alts"] += 1
        return s

    def _take(self, vals, bits):
        """Values of a read (a Vals of the key evaluator) as values of `bits` bits."""
        part = Side()
        for r in vals.reasons:
            part.why(*r)
        for a in vals.list():
            v = a.value
            if isinstance(v, str):
                # a character array read as an integer: the load of its first byte
                if bits == 8:
                    v = v.encode("utf-8", "replace")[0] if v else 0
                else:
                    part.why(CAT_UNSUPPORTED, f"a string read as a {bits}-bit value")
                    continue
            if not isinstance(v, int):
                part.why(CAT_UNSUPPORTED, "value that is not an integer")
                continue
            part.add(v, bits, a.source)
            if a.source.startswith(CONFIG_PREFIXES[0]):
                part.based(a.source)
        return part

    def _load(self, av, env, s):
        loc = av.get("loc") or {}
        base, path, bits = loc.get("base"), loc.get("path") or [], av.get("bits")
        scratch = Vals()
        srcs = self.ev._strong(av.get("from") or [], scratch, "guard_weak_sources_dropped")
        if self.counting:
            self.stats["unpinned_guard_reads"]["guard_weak_sources_dropped"] += \
                scratch.counts.get("weak_sources_dropped", 0)
        test_fn = self.test_fns[-1] if self.test_fns else None
        config = []    # (Side, source record or None): values that come from the configuration
        consts = []    # (Side, source record, writer record): constants that a store puts into the location
        zeros = 0      # initial zero: zero initializer, memset to zero
        zero_kept = []  # why the initial zero stays a possible value
        state = []     # run-time writers: (writer record, Side or None)
        blockers = []  # writers that make the configuration values say nothing at the test

        def writer_of(src, kind):
            w = {"kind": kind, "site": _site(src.get("site"))}
            if src.get("fn") or src.get("passed_to"):
                w["by"] = src.get("fn") or src.get("passed_to")
            if src.get("scope"):
                w["scope"] = src["scope"]
                if src["scope"] == "maybe_enclosing":
                    w["weak"] = True  # the extractor could not bound what this writer writes
            return w

        def run_time(w, part, src, computed):
            """A writer that is not a configuration source."""
            where = f"{w['site'].get('file')}:{w['site'].get('line')}"
            if w.get("weak"):
                pass
            elif computed and isinstance(src, dict) and _reads_loc(src.get("store", src.get("copy_from")), loc):
                blockers.append(f"the location is computed from its own value at {where}")
            elif test_fn is not None and _fn_of(src, env) == test_fn:
                blockers.append(f"the location is written at {where} in the function of the test")
            elif computed and isinstance(src, dict) and _cyclic_operand(src.get("store", src.get("copy_from"))):
                # The extractor cut the stored value where it came back to a read that it was describing:
                # the read of this location, or one that this read is part of. The facts do not name which,
                # so the store is not called a self-reference; it is counted, and the verdict is not decided.
                blockers.append(f"the location is written at {where} with a value computed from a cyclic value "
                                f"(a read that was being described; the facts do not name it)")
                s.count("writes_computed_from_a_cyclic_value")
            state.append((w, part))

        if isinstance(base, dict):
            pv = Vals()
            self.ev._pointer_read(base, path, env, pv, bits)
            part = self._take(pv, bits)
            marks = sorted(k[len(CONFIG_READ):] for k in pv.counts if k.startswith(CONFIG_READ))
            if marks and (part.reasons or not part.vals):
                # The read is one of a configuration object (a table, an initialised global) but gave no
                # value, or not only values: the guard is a configuration guard that is not decided.
                part.based(marks[-1])
                part.reasons = [(CAT_UNREAD, f"{c}: {d}") for c, d in part.reasons] or \
                               [(CAT_UNREAD, "no value at the path")]
            if part.vals and not part.config:
                # contents of an initialised global reached through a pointer
                if any(v != 0 for v, _b in part.vals):
                    part.based(sorted({src for src in part.vals.values()})[0])
            if part.reasons or not part.vals:
                s.meta(part)
            if part.vals and part.config:
                config.append((part, None))
            elif part.vals and not part.reasons:
                zeros += 1
        for src in srcs:
            if not isinstance(src, dict):
                continue
            senv = self.ev._src_env(src, loc, env)
            if senv is None:
                continue
            if "init" in src:
                name = base[1:] if isinstance(base, str) and base.startswith("@") else "?"
                part = None
                if isinstance(base, str) and base.startswith("@"):
                    # the whole initializer is in the facts: read the rows from it (the pinned row, or all)
                    tv = Vals()
                    self.ev._global_init(name, path, env, tv, bits)
                    if not tv.reasons:
                        part = self._take(tv, bits)
                if part is None:
                    part = self.side(src["init"], senv)
                if part.reasons or not part.vals:
                    state.append(({"kind": "init", "of": name}, part))
                elif all(v == 0 for v, _b in part.vals):
                    zeros += 1
                else:
                    part.based(f"initializer of {name}")
                    config.append((part, None))
            elif "store" in src or "copy_from" in src:
                val = src.get("store", src.get("copy_from"))
                w = writer_of(src, "store" if "store" in src else "copy")
                if src.get("fn") == "memset" and is_zero(val):
                    zeros += 1
                    if test_fn is not None and _fn_of(src, env) == test_fn:
                        zero_kept.append("the location is cleared in the function of the test")
                    continue
                if isinstance(val, dict) and val.get("k") in ("addr", "str", "fn"):
                    run_time(w, None, src, False)
                    continue
                part = self.side(val, senv)
                if _reads_loc(val, loc):
                    run_time(w, part, src, True)  # x--, x = x + c: the value at the test is not the copied one
                elif part.config and part.reasons and all(c in (CAT_UNREAD, CAT_WRITTEN) for c, _d in part.reasons):
                    config.append((part, src))  # a copy of a configuration value that could not be read
                elif part.reasons or not part.vals:
                    run_time(w, part, src, True)
                elif part.config:
                    config.append((part, src))
                else:
                    consts.append((part, src, w))
            elif "api_out" in src:
                call = env.module.api_calls.get(src["api_out"]) or {}
                w = writer_of(src, "api_out")
                w.update(by=call.get("api"), call=src["api_out"], site=_site(call.get("site")))
                run_time(w, None, dict(src, **{"in": call.get("caller")}), False)
            elif "passed_to" in src:
                run_time(writer_of(src, "passed_to"), None, src, False)
            else:
                run_time(writer_of(src, "fmt" if "fmt" in src else "other"), None, src, False)
        if not srcs and not isinstance(base, dict):
            if isinstance(base, str) and base.startswith("@"):
                tv = Vals()
                self.ev._global_init(base[1:], path, env, tv, bits)
                part = self._take(tv, bits)
                if part.reasons or not part.vals:
                    state.append(({"kind": "init", "of": base[1:]}, part))
                elif all(v == 0 for v, _b in part.vals):
                    zeros += 1
                else:
                    part.based(f"initializer of {base[1:]}")
                    config.append((part, None))
            else:
                s.why(CAT_UNSUPPORTED, "no writer of the location recorded")

        # Stores of the function that copies the configuration value: each is a source for the row that is
        # read unless one of its own guards fails there; the initial zero is left out only when a store is
        # proven to run for that row (design.md 3.10).
        copy_fns = {_fn_of(src, env) for _p, src in config if src is not None} - {None}
        proven = False
        used = 0
        for part, src in config:
            if src is None:
                s.merge(part)
                used += 1
                continue
            if test_fn is not None and _fn_of(src, env) == test_fn:
                s.merge(part)
                used += 1
                s.count("copies_of_configuration_values_read")
                zero_kept.append("a copy of the configuration value is in the function of the test")
                continue
            st, info = self._store_state(src, loc, env)
            s.meta(info)
            if st == EXCLUDED:
                s.count("copies_excluded_by_their_guards")
                s.based(next(iter(part.basis), "configuration"))
                continue
            s.merge(part)
            used += 1
            s.count("copies_of_configuration_values_read")
            if st == CERTAIN and not part.reasons:
                proven = True
            else:
                zero_kept.append(info.note or "the copy is not proven to run for the row")
        for part, src, w in consts:
            fn = _fn_of(src, env)
            if fn is None or fn not in copy_fns or fn == test_fn:
                run_time(w, part, src, False)
                continue
            st, info = self._store_state(src, loc, env)
            s.meta(info)
            if st == EXCLUDED:
                s.count("copies_excluded_by_their_guards")
                continue
            for (v, b) in part.vals:
                s.add(v, b if b else bits, f"constant stored at {w['site'].get('file')}:{w['site'].get('line')}")
            used += 1
            s.count("constants_of_the_copying_function")
            if st == CERTAIN:
                proven = True
        if config:
            s.config = True
            mode = self.params.get("guard_initial_zero")
            if zeros:
                drop = mode == "drop_when_config_source" or (mode == "drop_when_copy_proven" and proven
                                                             and not zero_kept)
                if drop:
                    s.count("initial_zero_sources_dropped", zeros)
                    if self.counting:
                        self.stats["unpinned_guard_reads"]["initial_zero_sources_dropped"] += zeros
                else:
                    s.add(0, bits, "initial zero")
                    s.count("initial_zero_sources_kept", zeros)
                    if self.counting:
                        self.stats["unpinned_guard_reads"]["initial_zero_sources_kept"] += zeros
                    for why in zero_kept[:1]:
                        s.note_(why)
            elif not zeros and not used:
                s.why(CAT_WRITTEN, "every copy of the configuration value is excluded by its guards and no "
                                   "initial value of the location is recorded")
            for b in blockers:
                s.why(CAT_WRITTEN, b)
            for w, part in state:
                if w["kind"] == "init":
                    continue
                if part is not None:
                    for w2 in part.writers:
                        if w2 not in s.writers:
                            s.writers.append(w2)
                if w not in s.writers:
                    s.writers.append(w)
        elif state and self._written_by_off_calls(state, zeros, env, s, bits):
            pass
        elif state:
            # first the reasons that the writers' values carry, then the kind of the writers
            for _w, part in state:
                if part is not None:
                    for r in part.reasons:
                        if r[0] in RUNTIME_CATS:
                            s.why(*r)
            kinds = sorted({(w["kind"], w.get("by") or "") for w, _p in state})
            if any(k == "api_out" for k, _b in kinds):
                s.why(CAT_RUNTIME, "location written by " + ", ".join(sorted({b for k, b in kinds if k == "api_out"})))
            elif any(k == "passed_to" for k, _b in kinds):
                s.why(CAT_RUNTIME, "location passed to " + ", ".join(sorted({b for k, b in kinds if k == "passed_to"})))
            else:
                s.why(CAT_STATE, "location written by the program only (no configuration source)")
        elif zeros and not s.reasons:
            s.why(CAT_STATE, "only the initial zero of the location is recorded")

    def _written_by_off_calls(self, state, zeros, env, s, bits):
        """A location whose only recorded writers besides its initial zero are out arguments of API calls
        that are off: with the default configuration it keeps its zero. True when that is the case."""
        outs = [w for w, _p in state if not w.get("weak")]
        if not zeros or not outs or self.nested or any(w["kind"] != "api_out" or not w.get("call") for w in outs):
            return False
        bases = []
        for w in outs:
            basis = self._call_off(env.module, w["call"], env.actor)
            if basis is None:
                return False
            bases.append(f"call {w['call']} ({w.get('by')}) is off: {basis}")
        s.add(0, bits, "initial zero")
        for b in bases:
            s.based(b)
        s.count("writers_that_are_off_calls", len(outs))
        for w, _p in state:
            if w not in s.writers:
                s.writers.append(dict(w, off=True) if w in outs else w)
        return True

    def _call_off(self, module, call_id, actor):
        """The basis text when every event of the API call is off, else None."""
        ck = (module.name, call_id, actor)
        if ck in self.off_cache:
            return self.off_cache[ck]
        call = module.api_calls.get(call_id)
        if call is None or ck in self.off_busy or not self.ev.model.api(call["api"]):
            return None
        self.off_busy.add(ck)
        saved = (copy.deepcopy(self.stats), set(self.__dict__.get("_counted", ())), self.counting, self.test_fns,
                 set(self.fn_counted), set(self.common_counted))
        self.test_fns = []
        out, bases = None, []
        try:
            statuses = []
            for effect in self.ev.model.effects(call["api"]):
                keys = [a.value for a in self.ev.effect_keys(module, call, effect, actor).list()]
                for act in self.activities(module, call, effect, actor, keys).values():
                    statuses.append(act["status"])
                    if act.get("basis") and act["basis"] not in bases:
                        bases.append(act["basis"])
            if statuses and all(x == OFF for x in statuses):
                out = "; ".join(bases) or "configuration"
        finally:
            self.stats, self._counted, self.counting, self.test_fns, self.fn_counted, self.common_counted = saved
            self.off_busy.discard(ck)
        self.off_cache[ck] = out
        return out

    # ------------------------------------------------------------------ the guards of a copying store

    def _store_state(self, src, loc, env):
        """Whether the store `src` is a source of the location `loc` read under `env`: EXCLUDED (one of its
        dominating guards fails for the row), CERTAIN (it runs for the row whenever its function runs: the
        extractor proved that it runs when its guards hold, and they hold) or POSSIBLE. The second value is a
        Side that carries the basis, the writers and the counts of the guards that were evaluated."""
        info = Side()
        st = env.module.stores.get(src.get("sid")) if src.get("sid") is not None else None
        if st is None or st.get("in") != src.get("in"):
            info.note = "the guards of the copy are not in the facts"
            return POSSIBLE, info
        if self.nested:
            info.note = "the copy is behind another copy"
            return POSSIBLE, info
        senv = self.ev._src_env(src, loc, env)
        rows = senv.rows if senv is not None and senv is not env else None
        genv = Env(env.module, st["in"], env.actor, env.depth, None, rows, True)
        certain = st.get("sure") is True
        info.note = None if certain else "the copy does not run in every pass of its function (or loop)"
        self.nested += 1
        self.test_fns.append(st["in"])
        counting, self.counting = self.counting, False
        try:
            for g in st.get("guards") or []:
                v, rec = self._store_guard(g, genv)
                if rec is not None:
                    for b in rec.get("basis") or []:
                        info.based(b)
                    for w in rec.get("writers") or []:
                        if w not in info.writers:
                            info.writers.append(w)
                if v == FAILS and not g.get("gap"):
                    info.config = False
                    return EXCLUDED, info
                if v == ASSUMED:
                    info.count("copy_guards_on_call_results_assumed")
                elif v != HOLDS or g.get("gap"):
                    # a gap branch has no direction of its own: only a test of a call result is passed over
                    if certain:
                        info.note = f"a guard of the copy is not decided ({_site(g.get('site')).get('file')}:" \
                                    f"{_site(g.get('site')).get('line')})"
                    certain = False
        finally:
            self.nested -= 1
            self.test_fns.pop()
            self.counting = counting
        info.config = False
        return (CERTAIN if certain else POSSIBLE), info

    def _store_guard(self, g, env):
        """(HOLDS | FAILS | ASSUMED | None, guard record or None) for one guard of a copying store."""
        rows = env.rows or {}
        for var_key, other_key, swap in (("lvar", "rhs", False), ("rvar", "lhs", True)):
            var = g.get(var_key)
            if var not in rows:
                continue
            other = self.side(g.get(other_key), env)
            if other.reasons or not other.vals:
                return None, None
            row, width, uns = rows[var], g.get("bits"), bool(g.get("unsigned"))

            def holds(r):
                out = set()
                for b, bb in other.vals:
                    x = (b, bb, r, width) if swap else (r, width, b, bb)
                    out.add(compare(g.get("op"), x[0], x[1], x[2], x[3], width, uns, None, None))
                return out
            try:
                taken = bool(g.get("taken"))
                if holds(row) == {not taken}:
                    return FAILS, None
                # the row is reached when the loop passed every row before it: a counter from 0 by 1
                if not _IV01.search(var) or any(holds(r) != {taken} for r in range(row + 1)):
                    return None, None
            except Undecided:
                return None, None
            return HOLDS, None
        rec = self.guard(g, env)
        if rec["kind"] == "configuration":
            return (rec["verdict"] if rec["verdict"] in (HOLDS, FAILS) else None), rec
        if rec["kind"] == "run-time" and any(isinstance(g.get(k), dict) and g[k].get("k") == "ret"
                                             for k in ("lhs", "rhs")):
            return ASSUMED, None
        return None, None

    def _binop(self, av, env, s):
        op = av.get("op")
        l, r = self.side(av.get("lhs"), env), self.side(av.get("rhs"), env)
        s.meta(l).meta(r)
        if l.reasons or r.reasons:
            return
        if not l.vals or not r.vals:
            s.why(CAT_UNSUPPORTED, f"operand of ({op}) without a value")
            return
        # The operation is done at the recorded width; the casts that brought the operands to it are not in
        # the value, so a narrower operand is used only when both extensions give the same value.
        bits = av.get("bits")
        if not isinstance(bits, int) or bits <= 0:
            s.why(CAT_UNSUPPORTED, f"the width of ({op}) is not recorded")
            return
        mx, n = self.params["max_alts"], 0
        for (a, ab), (b, bb) in itertools.product(l.vals, r.vals):
            n += 1
            if n > mx:
                s.why(CAT_BOUND, f"pass 4 max_alts={mx}")
                self.stats["bound_hits"]["max_alts"] += 1
                break
            try:
                if op in COMPARE:
                    s.add(1 if compare(op, a, ab, b, bb, bits, bool(av.get("unsigned")), None, None) else 0,
                          1, "comparison")
                    continue
                a, b = widen(a, ab, bits, None), widen(b, bb, bits, None)
                if op in ("sdiv", "srem", "ashr"):
                    a, b = _signed(a, bits), (_signed(b, bits) if op != "ashr" else b)
                f = BINOPS.get(op)
                res = f(a, b) if f else None
                if op == "srem" and res is not None and b:
                    res = abs(a) % abs(b) * (-1 if a < 0 else 1)
                if res is None:
                    raise Undecided(f"arithmetic ({op}) not evaluated")
                s.add(res & _mask(bits), bits, "arithmetic")
            except Undecided as e:
                s.why(CAT_UNSUPPORTED, str(e))
                return

    # ------------------------------------------------------------------ one guard

    def guard(self, g, env):
        """Record of one guard: kind 'configuration' (with a verdict), 'run-time' or 'not evaluated'."""
        l, r = self.side(g.get("lhs"), env), self.side(g.get("rhs"), env)
        rec = {"site": _site(g.get("site")), "op": g.get("op"), "taken": bool(g.get("taken"))}
        reasons = l.reasons + [x for x in r.reasons if x not in l.reasons]
        runtime = [x for x in reasons if x[0] in RUNTIME_CATS or x[0] == CAT_STATE]
        config = l.config or r.config
        if runtime:
            rec.update(kind="run-time", reason=reason_class(*runtime[0]))
            return rec
        if not config:
            if reasons:
                rec.update(kind="not evaluated", reason=reason_class(*reasons[0]))
            else:
                rec.update(kind="run-time", reason=CAT_CHOICE)
            return rec
        rec["kind"] = "configuration"
        rec["basis"] = l.basis + [b for b in r.basis if b not in l.basis]
        writers = l.writers + [w for w in r.writers if w not in l.writers]
        writers.sort(key=lambda w: bool(w.get("weak")))  # the writers of unknown extent last
        rec["writers"] = writers
        counts = dict(l.counts)
        for k, n in r.counts.items():
            counts[k] = counts.get(k, 0) + n
        if counts:
            rec["counts"] = counts
        notes = l.notes + [t for t in r.notes if t not in l.notes]
        if notes:
            rec["notes"] = notes
        rec["lhs"] = sorted({v for v, _b in l.vals if isinstance(v, int)})
        rec["rhs"] = sorted({v for v, _b in r.vals if isinstance(v, int)})
        if reasons:
            rec.update(verdict=UNDECIDED, reason=reason_class(*reasons[0]))
            return rec
        if not l.vals or not r.vals:
            rec.update(verdict=UNDECIDED, reason="an operand has no value")
            return rec
        op, uns = g.get("op"), bool(g.get("unsigned"))
        width = g.get("bits") or max([b for _v, b in list(l.vals) + list(r.vals) if b] or [0]) or None
        outcomes = set()
        try:
            if g.get("switch") and op == "eq":
                # a switch: the value is one of the case values (rhs), or none of them
                for a, ab in l.vals:
                    outcomes.add(any(compare(op, a, ab, b, bb, width, uns, g.get("lext"), None) for b, bb in r.vals))
            else:
                for (a, ab), (b, bb) in itertools.product(l.vals, r.vals):
                    outcomes.add(compare(op, a, ab, b, bb, width, uns, g.get("lext"), g.get("rext")))
        except Undecided as e:
            rec.update(verdict=UNDECIDED, reason=str(e))
            return rec
        taken = bool(g.get("taken"))
        if outcomes == {taken}:
            rec["verdict"] = HOLDS
        elif outcomes == {not taken}:
            rec["verdict"] = FAILS
        else:
            rec["verdict"] = SOME
        return rec

    # ------------------------------------------------------------------ one call

    def call_guards(self, module, call, actor, rows=None):
        """Records of the guards of a call, without pinned rows (cached) or for one assignment of rows."""
        ck = (module.name, call["id"], actor)
        if rows is None and ck in self.cache:
            self._count(module, call, self.cache[ck])
            return self.cache[ck]
        env = Env(module, call["caller"], actor, 0, None, rows, True)
        self.counting = rows is None  # the counters count each guard once, not once per row
        self.test_fns.append(call["caller"])
        try:
            recs = [self.guard(g, env) for g in call.get("guards") or []]
        finally:
            self.test_fns.pop()
        self.counting = True
        if rows is None:
            self.cache[ck] = recs
            self._count(module, call, recs)
        return recs

    def _count(self, module, call, recs):
        ck = (module.name, call["id"])
        counted = self.__dict__.setdefault("_counted", set())
        if ck in counted:
            return
        counted.add(ck)
        st = self.stats
        guards = call.get("guards") or []
        if guards:
            st["calls_with_guards"] += 1
        cut = sum(1 for g in guards if has_cut(g, "guard_depth"))
        st["guards_cut_by_guard_depth"] += cut
        st["calls_with_guard_cut_by_guard_depth"] += 1 if cut else 0
        for rec in recs:
            st["guards"] += 1
            st["guards_by_kind"][rec["kind"]] += 1
            if rec["kind"] == "configuration":
                st["configuration_guards_by_verdict"][rec["verdict"]] += 1
                if rec["verdict"] == UNDECIDED:
                    d = st["undecided_by_reason"]
                    d[rec["reason"]] = d.get(rec["reason"], 0) + 1
            else:
                d = st["run_time_guards_by_reason" if rec["kind"] == "run-time" else "not_evaluated_guards_by_reason"]
                d[rec["reason"]] = d.get(rec["reason"], 0) + 1

    # ------------------------------------------------------------------ events

    def _why_not(self, reason, events=1, effect_seen=None):
        """Counts a reason why rows were not matched: once for the effect and once for each of its events."""
        c = self.stats["correlation"]
        if effect_seen is None or reason not in effect_seen:
            c["effects_not_correlated_by_reason"][reason] = c["effects_not_correlated_by_reason"].get(reason, 0) + 1
            if effect_seen is not None:
                effect_seen.add(reason)
        c["events_not_correlated_by_reason"][reason] = c["events_not_correlated_by_reason"].get(reason, 0) + events
        return reason

    def activities(self, module, call, effect, actor, alt_values, n_events=None):
        """{key alternative: activity} for the events of one effect of a call (None: the unresolved event).
        n_events: the number of events of the effect, for the counters (default: one per alternative)."""
        fn = call["caller"]
        part = self.caller_part(module, fn, actor)
        info = self.caller_info.get((module.name, fn, actor, 1)) or {}
        out = self._own_activities(module, call, effect, actor, alt_values)
        n = len(out) if n_events is None else n_events
        c = self.stats["callers"]

        def bump(name, by, reason=None):
            if reason is None:
                c[name] += by
            else:
                c[name][reason] = c[name].get(reason, 0) + by

        extra = {}
        if not info.get("known") and info.get("reason") == ENTRY_FUNCTION:
            # An entry function has nothing above it: its callers are not unknown, there are none to look at.
            # Counted under a name of its own.
            extra["entry_function"] = True
            if (module.name, fn) not in self.fn_counted:
                self.fn_counted.add((module.name, fn))
                bump("functions_that_are_entry_functions", 1)
            bump("effects_in_entry_functions", 1)
            bump("events_in_entry_functions", n)
        elif not info.get("known"):
            why = info.get("reason") or "the callers are not followed"
            extra["callers_unknown"] = why
            if (module.name, fn) not in self.fn_counted:
                self.fn_counted.add((module.name, fn))
                bump("functions_without_known_callers_by_reason", 1, why)
            bump("effects_without_known_callers_by_reason", 1, why)
            bump("events_without_known_callers_by_reason", n, why)
        else:
            # The status is taken from one call path (a path without any guard leaves the event as it is). What
            # the paths carry is recorded when they are not all alike: a path without guards beside others, or
            # guards that were not evaluated on some of the paths and not on all.
            paths = info["paths"]
            total = sum(paths.values())
            uneval = sum(k for (_st, u), k in paths.items() if u)
            conf = sum(k for (st, _u), k in paths.items() if st != UNGATED)
            if (part is None and (uneval or conf)) or (part is not None and 0 < uneval < total):
                extra["caller_paths"] = {"paths": total, "without_guards": paths.get((UNGATED, 0), 0),
                                         "with_guards_not_evaluated": uneval, "with_configuration_guards": conf}
            if 0 < uneval < total or (part is None and uneval):
                bump("effects_with_unevaluated_guard_on_some_caller_path", 1)
                bump("events_with_unevaluated_guard_on_some_caller_path", n)
        if info.get("below_depth_bound"):
            bump("effects_below_caller_guard_depth", 1)
            bump("events_below_caller_guard_depth", n)
        if info.get("known"):
            # the call paths that do not end at an entry function: the guards above their end were not seen
            open_tops = {why: k for why, k in info["tops"].items() if why != ENTRY_FUNCTION}
            if open_tops:
                extra["caller_paths_not_followed"] = open_tops
                bump("effects_with_caller_paths_not_followed", 1)
                bump("events_with_caller_paths_not_followed", n)
        if part is not None:
            bump("effects_with_caller_guards", 1)
            bump("events_with_caller_guards", n)
            for k, act in out.items():
                new = self.with_callers(act, part)
                if new["status"] != act["status"]:
                    c["events_changed"][f"{act['status']} -> {new['status']}"] = \
                        c["events_changed"].get(f"{act['status']} -> {new['status']}", 0) + 1
                out[k] = new
        return {k: dict({f: v for f, v in act.items() if f != RAW}, **extra) for k, act in out.items()}

    def _own_activities(self, module, call, effect, actor, alt_values):
        recs = self.call_guards(module, call, actor)
        base = self._activity([[r] for r in recs], recs)
        out = {k: base for k in alt_values} if alt_values else {None: base}
        conf = [i for i, r in enumerate(recs) if r["kind"] == "configuration"]
        if not conf or not alt_values:
            return out
        if not any(recs[i]["verdict"] in (SOME, UNDECIDED) for i in conf):
            return out  # every row gives the same verdicts
        # row correlation: index variables of the calling function that the key and a guard both use
        guards = call.get("guards") or []
        gvars = {}
        for i in conf:
            chain_vars([guards[i].get("lhs"), guards[i].get("rhs")], gvars)
        kf = effect.key
        kav = next((a.get("value") for a in call.get("args") or [] if a.get("index") == kf.get("index")), None) \
            if kf.get("kind") == "arg" else None
        kvars = chain_vars(kav)
        # The extractor leaves on the values of a call only index variables of the calling function and, where
        # a row came in as a parameter, of the function that holds the direct call: one value of each at the call.
        common = sorted(v for v in gvars if v in kvars)
        if not common:
            if not any(_has_star([guards[i].get("lhs"), guards[i].get("rhs")]) for i in conf):
                why = "the undecided guards read no row through a variable index"
            elif not _has_star(kav):
                why = "the key is not read through a variable index"
            else:
                why = "no index variable is common to the key and a configuration guard"
            base = dict(base, correlation={"proven": False, "reason": self._why_not(why, len(out))})
            return {k: base for k in out}
        if (module.name, call["id"]) not in self.common_counted:
            self.common_counted.add((module.name, call["id"]))
            self.stats["correlation"]["calls_with_common_variable"] += 1
        self.stats["correlation"]["effects_with_common_variable"] += 1
        extents = [max(gvars.get(v) or 0, kvars.get(v) or 0) or self.ev.extents.get(v, 0) for v in common]
        if any(n <= 0 for n in extents):
            base = dict(base, correlation={"proven": False, "variables": common, "reason": self._why_not(
                "the number of rows of an index variable is not known", len(out))})
            return {k: base for k in out}
        total = 1
        for n in extents:
            total *= n
        if total > self.params["max_rows"]:
            self.stats["bound_hits"]["max_rows"] += 1
            base = dict(base, correlation={"proven": False, "variables": common, "reason": self._why_not(
                f"more rows than max_rows={self.params['max_rows']}", len(out))})
            return {k: base for k in out}
        self.stats["correlation"]["effects_pinned"] += 1
        per_alt = {k: [] for k in alt_values}
        nokey = []  # rows at which the key is empty or zero: they name no resource and give no event
        for combo in itertools.product(*[range(n) for n in extents]):
            rows = dict(zip(common, combo))
            self.stats["correlation"]["rows_evaluated"] += 1
            kv = self.ev.effect_keys(module, call, effect, actor, 0, rows)
            keys = {a.value for a in kv.list()}
            hit = [k for k in alt_values if k in keys]
            if not hit:
                if not keys and not kv.reasons and kv.counts.get("zero_alternatives_dropped"):
                    nokey.append(combo)
                continue
            rrecs = self.call_guards(module, call, actor, rows)
            for k in hit:
                per_alt[k].append((combo, rrecs))
        shown = self.params["guard_values_shown"]
        without = None
        if nokey:
            # what the guards of the call say at the rows without a key (the callers are not in it)
            self.stats["correlation"]["effects_with_rows_without_key"] += 1
            tally = {}
            for combo in nokey:
                rrecs = self.call_guards(module, call, actor, dict(zip(common, combo)))
                st = path_status(self._row_status(rrecs, conf), base.get("guards_not_evaluated", 0))
                tally[st] = tally.get(st, 0) + 1
            without = {"rows": [list(c) if len(c) > 1 else c[0] for c in nokey[:shown]], "rows_total": len(nokey),
                       "own_status": tally}
        seen_reasons = set()

        def corr(**fields):
            return dict(fields, rows_without_key=without) if without else fields

        for k, found in per_alt.items():
            if not found:
                self.stats["correlation"]["alternatives_not_reproduced"] += 1
                out[k] = dict(base, correlation=corr(proven=False, variables=common, reason=self._why_not(
                    "the key alternative does not appear at any single row", 1, seen_reasons)))
                continue
            # The rows are proven to be those of the key only when pinning them narrowed a guard: a guard whose
            # values are the same at every row is not tied to the row of the key.
            narrowed = any(
                rr[i].get("kind") != "configuration" or rr[i].get("verdict") != recs[i]["verdict"]
                or set(rr[i].get("lhs") or []) != set(recs[i].get("lhs") or [])
                or set(rr[i].get("rhs") or []) != set(recs[i].get("rhs") or [])
                for _c, rr in found for i in conf if recs[i]["verdict"] in (SOME, UNDECIDED))
            if not narrowed:
                out[k] = dict(base, correlation=corr(proven=False, variables=common, reason=self._why_not(
                    "the guarded value is not tied to the row of the key", 1, seen_reasons)))
                continue
            self.stats["correlation"]["alternatives_decided_by_rows"] += 1
            act = self._activity([[rr[i] for _c, rr in found] for i in range(len(recs))], recs,
                                 [self._row_status(rr, conf) for _c, rr in found])
            act["correlation"] = corr(proven=True, variables=common,
                                      rows=[list(c) if len(c) > 1 else c[0] for c, _r in found[:shown]],
                                      rows_total=len(found))
            out[k] = act
        return out

    @staticmethod
    def _row_status(recs, conf):
        """Status at one row; `conf` are the guards that are configuration guards without pinned rows."""
        return status_of([recs[i]["verdict"] if recs[i]["kind"] == "configuration" else UNDECIDED for i in conf])

    def _activity(self, per_guard, recs, row_statuses=None):
        """Activity from the records of each guard (one record without pinned rows, or one per row)."""
        shown = self.params["guard_values_shown"]
        guards, writers, basis, verdicts = [], [], [], []
        runtime = unevaluated = 0
        for group, rec0 in zip(per_guard, recs):
            kinds = {r["kind"] for r in group}
            if kinds == {"run-time"}:
                runtime += 1
                continue
            if "configuration" not in kinds:
                unevaluated += 1
                continue
            conf = [r for r in group if r["kind"] == "configuration"]
            vs = {r["verdict"] for r in conf}
            if len(conf) != len(group) or UNDECIDED in vs:
                verdict = UNDECIDED
            elif vs == {HOLDS}:
                verdict = HOLDS
            elif vs == {FAILS}:
                verdict = FAILS
            else:
                verdict = SOME
            verdicts.append(verdict)
            lhs = sorted({v for r in conf for v in r.get("lhs") or []})
            rhs = sorted({v for r in conf for v in r.get("rhs") or []})
            g = {"site": rec0["site"], "op": rec0["op"], "taken": rec0["taken"], "verdict": verdict,
                 "lhs_values": lhs[:shown], "rhs_values": rhs[:shown]}
            if len(lhs) > shown or len(rhs) > shown:
                g["values_total"] = {"lhs": len(lhs), "rhs": len(rhs), "shown": shown}
            reasons = sorted({r["reason"] for r in group if r.get("reason")})
            if verdict == UNDECIDED and reasons:
                g["reason"] = "; ".join(reasons[:3])
            gb = []
            for r in conf:
                for b in r.get("basis") or []:
                    if b not in gb:
                        gb.append(b)
                for w in r.get("writers") or []:
                    if w not in writers:
                        writers.append(w)
            g["basis"] = gb
            for b in gb:
                if b not in basis:
                    basis.append(b)
            counts = {}
            for r in conf[:1]:
                counts.update(r.get("counts") or {})
            if counts:
                g["counts"] = counts
            notes = sorted({t for r in conf for t in r.get("notes") or []})
            if notes:
                g["notes"] = notes[:3]
            guards.append(g)
        if row_statuses:
            status = OFF if all(s == OFF for s in row_statuses) else \
                     ON if all(s == ON for s in row_statuses) else \
                     UNGATED if all(s == UNGATED for s in row_statuses) else \
                     UNDECIDED if any(s == UNDECIDED for s in row_statuses) else SOME
        else:
            status = status_of(verdicts)
        # a guard that could not be evaluated may be a configuration guard that fails
        raw, status = status, path_status(status, unevaluated)
        note = f"{unevaluated} guard(s) of the call were not evaluated" if status != raw else None
        wshown = self.params["guard_writers_shown"]
        act = {"status": status, RAW: raw, "basis": "; ".join(basis) if basis else None, "guards": guards,
               "other_writers": writers[:wshown]}
        if len(writers) > wshown:
            act["other_writers_total"] = len(writers)
        act["run_time_guards"] = runtime
        if unevaluated:
            act["guards_not_evaluated"] = unevaluated
        if note:
            act["status_reason"] = note
        return act

    # ------------------------------------------------------------------ guards in the callers

    def _known_callers(self, module, fn):
        """The call sites of `fn` when they are all direct calls inside its module, else (None, reason)."""
        if fn in self.ev.ctx.global_address_taken or fn in module.address_taken:
            return None, "the function is called through a pointer"
        if (module.name, fn) in self.ev.root_functions:
            return None, ENTRY_FUNCTION
        if module.is_external(fn):
            for om in self.ev.facts.modules.values():
                if om is not module and om.calls_to.get(fn):
                    return None, "the function is called from another module"
        sites = module.calls_to.get(fn) or []
        if not sites:
            return None, "no call site of the function in its module"
        return sites, None

    def caller_part(self, module, fn, actor, depth=1, seen=()):
        """What the guards in the callers of `fn` say (design.md 3.10): None when they say nothing, else
        {"status", "paths", "sites", "guards", "writers", "basis"}. A path is one chain of call sites up to
        the bound: (status of its configuration guards, number of its guards that were not evaluated). The
        guards of one path must all let the call through; the function is reached through any path. The
        paths are kept apart because a guard that was not evaluated counts against the path it is on, in
        whichever function of the path it stands."""
        ck = (module.name, fn, actor, depth)
        if ck in self.caller_cache:
            return self.caller_cache[ck]
        st = self.stats["callers"]
        out = None
        # What is known of the call paths, kept beside the result (caller_info): "paths" counts every path
        # {(status, guards not evaluated): number}, also when a path without guards makes the result None.
        # "tops" says where the paths end: {reason: number of paths}. A path that ends at an entry function was
        # followed to its start; any other end means that the guards above it were not seen.
        info = {"known": False}
        sites, why = self._known_callers(module, fn)
        if sites is None:
            info.update(reason=why, tops={why: 1})
        elif depth > self.params["caller_guard_depth"]:
            st["bound_hits"]["caller_guard_depth"] += 1
            info.update(reason=f"the callers are not followed above caller_guard_depth="
                               f"{self.params['caller_guard_depth']}", cut="caller_guard_depth")
            info["tops"] = {info["reason"]: 1}
        elif fn in seen:
            st["recursive_call_chains"] += 1
            info.update(reason="the call chain is recursive", cut="recursion", tops={"the call chain is recursive": 1})
        else:
            paths, guards, writers, basis = [], [], [], []
            info = {"known": True, "sites": len(sites), "paths": {}, "below_depth_bound": False, "tops": {}}
            for c in sites:
                env = Env(module, c["caller"], actor, 0, None, None, True)
                self.test_fns.append(c["caller"])
                counting, self.counting = self.counting, False
                try:
                    recs = [self.guard(g, env) for g in c.get("guards") or []]
                finally:
                    self.test_fns.pop()
                    self.counting = counting
                key = (module.name, c["caller"], fn, (c.get("site") or {}).get("line"), (c.get("site") or {}).get("col"))
                if key not in self.caller_counted:
                    self.caller_counted.add(key)
                    for r in recs:
                        st["guards_by_kind"][r["kind"]] += 1
                        if r["kind"] == "configuration":
                            st["configuration_guards_by_verdict"][r["verdict"]] += 1
                act = self._activity([[r] for r in recs], recs)
                here = (act[RAW], act.get("guards_not_evaluated", 0))
                up = self.caller_part(module, c["caller"], actor, depth + 1, tuple(seen) + (fn,))
                upinfo = self.caller_info.get((module.name, c["caller"], actor, depth + 1)) or {}
                if upinfo.get("cut") == "caller_guard_depth" or upinfo.get("below_depth_bound"):
                    info["below_depth_bound"] = True
                for why_top, k in (upinfo.get("tops") or {}).items():
                    info["tops"][why_top] = info["tops"].get(why_top, 0) + k
                for x, k in ((upinfo.get("paths") if upinfo.get("known") else None) or {(UNGATED, 0): 1}).items():
                    p = and_path(here, x)
                    info["paths"][p] = info["paths"].get(p, 0) + k
                for path in ([and_path(here, x) for x in up["paths"]] if up is not None else [here]):
                    if path not in paths:
                        paths.append(path)
                if up is not None:
                    guards += [g for g in up["guards"] if g not in guards]
                    writers += [w for w in up["writers"] if w not in writers]
                    basis += [b for b in up["basis"] if b not in basis]
                for g in act["guards"]:
                    g = dict(g, caller=c["caller"], call_site=_site(c.get("site")), callee=fn)
                    guards.append(g)
                    basis += [b for b in g.get("basis") or [] if b not in basis]
                writers += [w for w in act["other_writers"] if w not in writers]
            # a path without configuration guards and without unevaluated ones leaves the callee as it is
            if paths and (UNGATED, 0) not in paths:
                best = path_status(*max(paths, key=path_rank))
                out = {"status": best, "paths": paths, "sites": len(sites), "guards": guards, "writers": writers,
                       "basis": basis}
        self.caller_cache[ck] = out
        self.caller_info[ck] = info
        return out

    # ------------------------------------------------------------------ how a call is reached

    # kinds of entry functions that the platform runs once for each start of a task
    TASK_ENTRY_KINDS = ("main", "child", "startup")

    def _entry_kinds(self, module, fn):
        return sorted({r.kind for r in self.ev.ctx.roots if (r.module, r.function) == (module.name, fn)})

    def _reach(self, module, fn, depth, seen):
        """{(end, looped): number of call paths} above `fn`. end: "task entry", "callback entry" or the reason
        why the path was not followed to an entry function. looped: True when a call site of the path lies in
        a loop of its caller, False when none does, None when a call site does not list its loops."""
        ck = (module.name, fn, depth)
        if ck in self.reach_cache:
            return self.reach_cache[ck]
        sites, why = self._known_callers(module, fn)
        if sites is None:
            if why == ENTRY_FUNCTION:
                kinds = self._entry_kinds(module, fn)
                why = "task entry" if kinds and all(k in self.TASK_ENTRY_KINDS for k in kinds) else "callback entry"
            out = {(why, False): 1}
        elif depth > self.params["caller_guard_depth"]:
            out = {(f"the callers are not followed above caller_guard_depth={self.params['caller_guard_depth']}",
                    False): 1}
        elif fn in seen:
            out = {("the call chain is recursive", False): 1}
        else:
            out = {}
            for c in sites:
                loops = c.get("loops")
                here = bool(loops) if isinstance(loops, list) else None
                for (end, up), k in self._reach(module, c["caller"], depth + 1, tuple(seen) + (fn,)).items():
                    looped = True if (here or up) else (None if here is None or up is None else False)
                    out[(end, looped)] = out.get((end, looped), 0) + k
        self.reach_cache[ck] = out
        return out

    def call_paths(self, module, fn):
        """How the function of an API call is reached, as far as the direct calls of its module show (design.md
        3.11). The call paths are those of "guards in the callers": chains of call sites up to
        caller_guard_depth. This says nothing about the loops of the function itself (the event's `loop`).

        from_a_task_entry_without_a_loop: paths from the entry function of a task (main task, child task,
            start-up) on which no call site lies in a loop: on such a path the call is made once per start.
        through_a_loop_of_a_caller: paths with a call site inside a loop of the caller.
        from_a_callback: paths from an entry function that the platform calls again (a callback), no loop.
        not_followed: paths that do not end at an entry function (called through a pointer, from another module,
            no call site, the depth bound, recursion); what is above them was not seen.
        loops_not_listed: paths with a call site whose loops the facts do not list."""
        tally = self._reach(module, fn, 1, ())
        out = {"paths": sum(tally.values()), "from_a_task_entry_without_a_loop": 0, "through_a_loop_of_a_caller": 0,
               "from_a_callback": 0, "not_followed": 0, "loops_not_listed": 0}
        ends = {}
        for (end, looped), k in sorted(tally.items(), key=str):
            ends[end] = ends.get(end, 0) + k
            if looped:
                out["through_a_loop_of_a_caller"] += k
            elif looped is None:
                out["loops_not_listed"] += k
            elif end == "task entry":
                out["from_a_task_entry_without_a_loop"] += k
            elif end == "callback entry":
                out["from_a_callback"] += k
            else:
                out["not_followed"] += k
        out["ends"] = ends
        return out

    def with_callers(self, act, part):
        """The activity of an event with the guards of the callers of its function added."""
        if part is None:
            return act
        act = dict(act)
        own = act["status"]
        mine = (act[RAW], act.get("guards_not_evaluated", 0))
        # The function is reached through any of its call paths, so the most lenient one gives the status
        # (path_rank). A path whose guards all hold is taken before a path that has only guards that were not
        # evaluated: of that path nothing is known.
        path = max((and_path(mine, x) for x in part["paths"]), key=lambda p: (path_rank(p), -p[1]))
        status = path_status(*path)
        act["status"] = status
        act.pop("status_reason", None)
        if status != path[0]:
            act["status_reason"] = f"{path[1]} guard(s) on the call path were not evaluated"
        shown = self.params["guard_writers_shown"]
        act["callers"] = {"status": part["status"], "own_status": own, "call_sites": part["sites"],
                          "guards": part["guards"]}
        if path[1] - mine[1]:
            act["callers"]["guards_not_evaluated"] = path[1] - mine[1]
        basis = [b for b in (act.get("basis") or "").split("; ") if b]
        basis += [b for b in part["basis"] if b not in basis]
        act["basis"] = "; ".join(basis) if basis else None
        writers = list(act.get("other_writers") or [])
        total = act.get("other_writers_total", len(writers))
        extra = [w for w in part["writers"] if w not in writers]
        if extra:
            act["other_writers"] = (writers + extra)[:shown]
            if total + len(extra) > shown:
                act["other_writers_total"] = total + len(extra)
        return act


def _fn_of(src, env):
    """Function that holds a writer, when the facts say it."""
    return src.get("in") if isinstance(src, dict) and isinstance(src.get("in"), str) else None


def _reads_loc(av, loc):
    """True when the value reads the location `loc` (not looking into the writers of what it reads)."""
    if isinstance(av, list):
        return any(_reads_loc(a, loc) for a in av)
    if not isinstance(av, dict):
        return False
    inner = av.get("loc")
    if av.get("k") == "load" and isinstance(inner, dict) and loc_id(inner) == loc_id(loc):
        return True
    if isinstance(inner, dict) and isinstance(inner.get("base"), dict) and _reads_loc(inner["base"], loc):
        return True
    return any(_reads_loc(av[k], loc) for k in ("alts", "lhs", "rhs") if k in av)


def _cyclic_operand(av, under_binop=False):
    """True when the value is computed from the extractor's cut of a cycle ({"k":"unknown","why":"cyclic
    value"}): the cut is an operand of an arithmetic operation, directly or through the writers of a location
    that the value reads. `Tmp = x; x = Tmp - 1` has the cut as the stored value of Tmp, below the subtraction;
    `Tmp = x - 1; x = Tmp` has the subtraction in the writer of Tmp. The facts do not name the read that a cut
    goes back to, so a copy of another location that counts on its own (`x = Ticks`, with `Ticks++` elsewhere)
    looks the same as the second form and is treated the same way.
    A bare alternative that is the cut (`x = c ? x : 3`, or `Tmp = x; x = Tmp`) keeps a value and computes
    nothing."""
    if isinstance(av, list):
        return any(_cyclic_operand(a, under_binop) for a in av)
    if not isinstance(av, dict):
        return False
    k = av.get("k")
    if k == "unknown":
        return under_binop and av.get("why") == "cyclic value"
    if k == "binop":
        return _cyclic_operand(av.get("lhs"), True) or _cyclic_operand(av.get("rhs"), True)
    if k == "phi":
        return _cyclic_operand(av.get("alts") or [], under_binop)
    if k == "load":
        for src in av.get("from") or []:
            if isinstance(src, dict) and _cyclic_operand(src.get("store", src.get("copy_from")), under_binop):
                return True
    return False


def _has_star(x):
    """True when a location path of the value (not of its writers) has a variable index."""
    if isinstance(x, list):
        return any(_has_star(e) for e in x)
    if isinstance(x, dict):
        loc = x.get("loc")
        if isinstance(loc, dict):
            if any(isinstance(p, dict) and p.get("index") == "*" for p in loc.get("path") or []):
                return True
            if _has_star(loc.get("base")):
                return True
        return any(_has_star(x[k]) for k in ("alts", "lhs", "rhs") if k in x)
    return False


def status_of(verdicts):
    """Status of an event from the verdicts of its configuration guards."""
    if not verdicts:
        return UNGATED
    if FAILS in verdicts:
        return OFF
    if UNDECIDED in verdicts:
        return UNDECIDED
    if SOME in verdicts:
        return SOME
    return ON


def and_status(a, b):
    """Status of two conditions that must both let the call through."""
    for s in (OFF, UNDECIDED, SOME, ON):
        if s in (a, b):
            return s
    return UNGATED


def and_path(a, b):
    """Two parts of one call path, each (status, guards not evaluated)."""
    return and_status(a[0], b[0]), a[1] + b[1]


def path_rank(path):
    """How lenient a call path (status, guards not evaluated) is, for the choice among the paths of a function:
    off < undecided < a path without configuration guards that has guards that were not evaluated < some < on <
    a path without any guard. Of a path that has only unevaluated guards nothing is known, so it does not take
    the place of a path whose configuration guards were all evaluated."""
    st = path_status(*path)
    if st == UNGATED and path[1]:
        return 1.5
    return {OFF: 0, UNDECIDED: 1, SOME: 2, ON: 3, UNGATED: 4}[st]


def path_status(status, unevaluated):
    """Status of a path: `on` and `some` need every guard of the path evaluated. A guard that was not evaluated
    may be a configuration guard that fails, so neither "every guard holds" nor "the guards hold for some of
    the rows" is said beside it. `off` stays (one failing guard is enough) and `ungated` stays (nothing is
    said; the number of such guards is recorded)."""
    return UNDECIDED if status in (ON, SOME) and unevaluated else status


def widen(v, bits, width, ext):
    """A value of `bits` bits as a value of `width` bits; ext: 'z', 's' or None (not recorded)."""
    if width is None:
        return v
    if not bits or bits >= width:
        return v & _mask(width)
    v &= _mask(bits)
    if not (v >> (bits - 1)) or ext == "z":
        return v
    if ext == "s":
        return (v - (1 << bits)) & _mask(width)
    raise Undecided("the extension of a narrower value with its top bit set is not recorded")


def compare(op, a, abits, b, bbits, width, unsigned, aext, bext):
    """Outcome of `a op b` at `width` bits. A value narrower than the comparison is extended as the guard
    records (lext/rext: 'z' or 's'); without a record it is decided only when both extensions agree."""
    if not isinstance(a, int) or not isinstance(b, int):
        raise Undecided("an operand is not an integer")
    a, b = widen(a, abits, width, aext), widen(b, bbits, width, bext)
    if op == "eq":
        return a == b
    if op == "ne":
        return a != b
    if not unsigned:
        if width is None:
            raise Undecided("the width of a signed comparison is not recorded")
        a, b = _signed(a, width), _signed(b, width)
    if op == "lt":
        return a < b
    if op == "le":
        return a <= b
    if op == "gt":
        return a > b
    if op == "ge":
        return a >= b
    raise Undecided(f"comparison {op!r}")


NO_GUARDS = {"status": UNGATED, "basis": None, "guards": [], "other_writers": [], "run_time_guards": 0}
