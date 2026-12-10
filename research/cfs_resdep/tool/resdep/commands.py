"""Command codes (design.md 3.14): the function code of the message that a send event sends, where it is a constant
at the sending site, and the events of the messages that trigger command-triggered operations of the services
(non_api_ops with trigger_message), keyed by the message ID and the command code read from the build.

A send's code comes from the calls that write the code at the message's location: the model's command_code.set_by
calls (listed by the extractor with their arguments, apis.json recorded_calls) and cleared_by calls (CFE_MSG_Init
clears the message, so the code is 0). When the message is a local object of the sending function and every write
and the send are calls of that function outside any loop, the last write before the send in source order that runs
on every path to it (its guards are guards of the send) decides, with the writes after it that may run; this is the
order assumption of design.md 3.13 (assumption 1) for one function. Otherwise every write of the location may give
the code."""

from .guards import chain_vars
from .values import Env, Vals


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _guard_ids(guards):
    out = set()
    for g in guards or []:
        if isinstance(g, dict):
            site = g.get("site") or {}
            out.add((site.get("file"), site.get("line"), site.get("col"), g.get("op"), g.get("taken")))
    return out


def _pos(site):
    site = site or {}
    return (site.get("line") or 0, site.get("col") or 0)


class CommandCodes:
    def __init__(self, model, facts, config, contexts, evaluator):
        self.model = model
        self.facts = facts
        self.config = config
        self.ctx = contexts
        self.ev = evaluator
        self.setters = model.code_functions("set_by")
        self.clearers = model.code_functions("cleared_by")
        self.readers = model.code_functions("read_by")
        self._index = {}
        # row_joins_not_made: joins not made because the number of rows is not known or is more than the parameter
        # max_rows (design.md 3.14)
        self.counts = {"send_events": 0, "by_resolution": {}, "by_rule": {}, "writes_after_the_send_left_out": 0,
                       "why_unknown": {}, "triggers": {}, "trigger_events": 0, "row_joins": 0,
                       "row_joins_not_made": 0, "row_join_ids_with_unresolved_code": 0}

    def enabled(self):
        return bool(self.setters or self.clearers)

    # ------------------------------------------------------------------ sends

    def _writers(self, module):
        """{location identity: [writer]} of the command code in a module. A writer: kind (set or clear), the call
        record, the value (AV, or the int of cleared_by), its function, site, guards, whether it is in a loop."""
        if module.name in self._index:
            return self._index[module.name]
        idx = {}

        def add(av, rec):
            seen = set()
            for lid, loc in self.ev.loc_pairs(av, Env(module, rec["caller"]), Vals()):
                if lid not in seen:
                    seen.add(lid)
                    idx.setdefault(lid, []).append(dict(rec, loc=loc))

        for c in module.calls:
            spec = self.setters.get(c.get("callee"))
            if spec is None or not isinstance(c.get("args"), list):
                continue
            args = {a.get("index"): a.get("value") for a in c["args"] if isinstance(a, dict)}
            add(args.get(spec["message_arg"]), {
                "kind": "set", "fn": c["callee"], "caller": c["caller"], "site": c.get("site"),
                "value": args.get(spec["code_arg"]), "guards": c.get("guards") or [],
                "in_loop": bool(c.get("loops")) if isinstance(c.get("loops"), list) else True})
        for c in module.api_calls.values():
            spec = self.clearers.get(c["api"])
            if spec is None:
                continue
            av = next((a.get("value") for a in c.get("args") or [] if a.get("index") == spec["message_arg"]), None)
            add(av, {"kind": "clear", "fn": c["api"], "caller": c["caller"], "site": c.get("site"), "call": c["id"],
                     "value": spec.get("value"), "guards": c.get("guards") or [], "in_loop": bool(c.get("in_loop"))})
        self._index[module.name] = idx
        return idx

    def _values(self, module, w, actor):
        """(set of ints, why not all known) of one writer."""
        if w["kind"] == "clear":
            return ({w["value"]}, None) if _num(w["value"]) is not None else (set(), "cleared value not given")
        v = self.ev.value(w["value"], Env(module, w["caller"], actor))
        vals = {_num(a.value) for a in v.list()} - {None}
        why = None
        if v.reasons or not vals or len(vals) != len(v.list()):
            why = "; ".join(f"{c}: {d}" for c, d in v.reasons) or "the code is not an integer"
        return vals, why

    def at_send(self, module, call, effect, actor):
        """The command code record of a send event (None when the model has no command code or the effect's key is
        not a message location)."""
        if not self.enabled():
            return None
        kf = effect.key
        if kf.get("kind") != "arg" or kf.get("via") != "location":
            return None
        av = next((a.get("value") for a in call.get("args") or [] if a.get("index") == kf["index"]), None)
        pairs = self.ev.loc_pairs(av, Env(module, call["caller"], actor), Vals())
        idx = self._writers(module)
        writers, seen, by_loc = [], set(), {}
        for lid, _loc in pairs:
            mine = by_loc.setdefault(lid, [])
            for w in idx.get(lid, []):
                k = (w["fn"], _pos(w["site"]), w["caller"])
                if all(k != (x["fn"], _pos(x["site"]), x["caller"]) for x in mine):
                    mine.append(w)
                if k not in seen:
                    seen.add(k)
                    writers.append(w)
        return self._decide(module, call, pairs, writers, actor, by_loc)

    def count(self, rec, n):
        """Counts of run.json, per send event."""
        if rec is None or not n:
            return
        self.counts["send_events"] += n
        r = rec["resolution"]
        self.counts["by_resolution"][r] = self.counts["by_resolution"].get(r, 0) + n
        if rec.get("rule"):
            self.counts["by_rule"][rec["rule"]] = self.counts["by_rule"].get(rec["rule"], 0) + n
        if rec.get("why_unknown"):
            w = rec["why_unknown"].split(": ", 1)[0]
            self.counts["why_unknown"][w] = self.counts["why_unknown"].get(w, 0) + n

    @staticmethod
    def merge(recs):
        """One record for a message that several transmit calls may send (a side-effect transmit)."""
        recs = [r for r in recs if r is not None]
        if not recs:
            return None
        if len(recs) == 1:
            return recs[0]
        vals = set()
        for r in recs:
            vals |= set(r.get("values") or [])
        out = {"values": sorted(vals) or None, "rule": "several_transmit_calls",
               "writers": [w for r in recs for w in r.get("writers") or []]}
        unknown = [r for r in recs if r["resolution"] == "unknown"]
        out["resolution"] = "unknown" if unknown else "may"
        if unknown:
            out["why_unknown"] = unknown[0].get("why_unknown")
        return out

    def _decide(self, module, call, pairs, writers, actor, by_loc=None):
        if not writers:
            return {"values": None, "resolution": "unknown",
                    "why_unknown": "no write of the command code at the message location"}
        fn = call["caller"]
        local = bool(pairs) and all(
            loc is not None and isinstance(loc.get("base"), str) and loc["base"].startswith(f"local:{fn}:")
            for _lid, loc in pairs) and all(w["caller"] == fn and not w["in_loop"] for w in writers) and \
            not call.get("in_loop")
        if local:
            # The last write before the send is taken per message location: when the send may send one of several
            # local messages, each location gives its own last write and the codes are joined (design.md 3.14).
            here = _pos(call.get("site"))
            tg = _guard_ids(call.get("guards"))
            if by_loc is None:
                by_loc = {None: writers}
            cand, undecided = [], []
            for lid in by_loc:
                ws = by_loc[lid]
                before = sorted((w for w in ws if _pos(w["site"]) < here), key=lambda w: _pos(w["site"]))
                self.counts["writes_after_the_send_left_out"] += len(ws) - len(before)
                dom = [w for w in before if _guard_ids(w["guards"]) <= tg]
                if not dom:
                    undecided += before
                    continue
                last = dom[-1]
                for w in [last] + [w for w in before if _pos(w["site"]) > _pos(last["site"])]:
                    if all(w is not x for x in cand):
                        cand.append(w)
            if undecided:
                vals = set()
                for w in undecided + cand:
                    vals |= self._values(module, w, actor)[0]
                return {"values": sorted(vals) or None, "resolution": "unknown", "rule": "last_write_before_the_send",
                        "writers": [self._text(module, w) for w in undecided + cand],
                        "why_unknown": "no write before the send runs on every path to it"}
            rule = "last_write_before_the_send"
        else:
            cand = writers
            rule = "every_write_of_the_message"
        vals, whys, by_id, other, partial = set(), [], None, set(), set()
        for w in cand:
            joined = None if local else self._row_join(module, w, cand, actor)
            if joined is not None:
                joined, not_resolved = joined
                by_id = by_id or {}
                partial |= not_resolved
                for k, codes in joined.items():
                    by_id.setdefault(k, set()).update(codes)
                    vals |= codes
                continue
            v, why = self._values(module, w, actor)
            vals |= v
            other |= v
            if why:
                whys.append(why)
        rec = {"values": sorted(vals) or None, "rule": "every_write_of_the_message" if not local else rule,
               "writers": [self._text(module, w) for w in cand]}
        if by_id is not None:
            # the code of each row of the table that also gives the message ID (design.md 3.14)
            rec["by_message_id"] = {k: sorted(v) for k, v in sorted(by_id.items())}
            rec["values_of_other_writes"] = sorted(other)
            if partial:
                # message IDs of a row whose code is not resolved: their codes are not all known (design.md 3.14)
                rec["message_ids_with_unresolved_code"] = sorted(partial)
        if whys:
            rec["resolution"] = "unknown"
            rec["why_unknown"] = "a write of the code is not resolved: " + whys[0]
        elif len(cand) == 1 and len(vals) == 1 and local and len(by_loc or {None: 0}) == 1:
            rec["resolution"] = "must"
        else:
            rec["resolution"] = "may"
        return rec

    def _row_join(self, module, w, cand, actor):
        """({message ID: codes}, IDs of a row whose code is not resolved) of a set_by write that the rows of a table give: the write's message location and
        its code are indexed by one variable V of its function, and a bind of the message ID (a cleared_by call
        that is also a bind of the model) in the same function writes the same location with V and reads its ID
        with V. Then row r of V gives both the ID and the code of the message element r; the IDs and codes are
        read with V pinned to each row (design.md 3.10 pins). None when this is not shown or the rows are more
        than max_rows."""
        if w["kind"] != "set" or not isinstance(w.get("loc"), dict):
            return None
        wvars = {st.get("var") for st in w["loc"].get("path") or [] if isinstance(st, dict) and st.get("var")}
        code_vars = chain_vars(w["value"])
        for b in cand:
            if b["kind"] != "clear" or b["caller"] != w["caller"] or not isinstance(b.get("loc"), dict) or \
                    b["loc"].get("path") != w["loc"].get("path") or b["loc"].get("base") != w["loc"].get("base"):
                continue
            bind = self.model.binds(b["fn"])
            call = self.facts.modules[module.name].api_calls.get(b.get("call")) if b.get("call") else None
            if not bind or call is None:
                continue
            kav = next((a.get("value") for a in call.get("args") or [] if a.get("index") == bind[1]), None)
            key_vars = chain_vars(kav)
            common = [v for v in sorted(wvars) if v in code_vars and v in key_vars]
            if len(common) != 1:
                continue
            var = common[0]
            n = code_vars.get(var) or key_vars.get(var) or 0
            if n <= 0 or n > self.ev.params["max_rows"]:
                self.counts["row_joins_not_made"] += 1
                continue
            spec = self.model.args_by_index(b["fn"]).get(bind[1]) or {}
            out, not_resolved = {}, set()
            for r in range(n):
                env = Env(module, w["caller"], actor, rows={var: r})
                ids = self.ev.normalize(self.ev.value(kav, env), spec.get("normalize") or "{value}", actor)
                cv = self.ev.value(w["value"], Env(module, w["caller"], actor, rows={var: r}))
                codes = {_num(a.value) for a in cv.list()} - {None}
                # a row whose code is not resolved or not an integer leaves the codes of its IDs incomplete; a row
                # whose code is zero gives no value and no reason (zero rows are skipped) and is not incomplete: the
                # clearing write of the bind gives 0
                incomplete = bool(cv.reasons) or len(codes) != len(cv.list())
                for a in ids.list():
                    out.setdefault(str(a.value), set()).update(codes)
                    if incomplete:
                        not_resolved.add(str(a.value))
            self.counts["row_joins"] += 1
            if not_resolved:
                self.counts["row_join_ids_with_unresolved_code"] += len(not_resolved)
            return out, not_resolved
        return None

    @staticmethod
    def _text(module, w):
        site = w.get("site") or {}
        return f"{w['fn']} at {site.get('file')}:{site.get('line')}" + (f" ({w['call']})" if w.get("call") else "")

    # ------------------------------------------------------------------ triggers

    def _reader_value(self, av):
        """True when a guard operand is a value that a read_by function wrote (its code argument)."""
        if not isinstance(av, dict) or av.get("k") != "load":
            return False
        for s in av.get("from") or []:
            if isinstance(s, dict) and s.get("passed_to") in self.readers and \
                    s.get("arg") == self.readers[s["passed_to"]]["code_arg"]:
                return True
        return False

    def trigger_code(self, fns):
        """(codes, why) of a command-triggered operation: the constants that the guards of every call of its
        performed_in functions compare, as eq taken, with a value read by read_by. None with the reason when a call
        has no such guard or no call is in the facts (a dispatch through a table of handlers, an indirect call)."""
        codes, calls = set(), 0
        for fn in fns:
            for mod in self.facts.defined_in.get(fn) or []:
                m = self.facts.modules.get(mod)
                for c in (m.calls_to.get(fn) or []) if m else []:
                    calls += 1
                    found = set()
                    for g in c.get("guards") or []:
                        for op_side, k_side in (("lhs", "rhs"), ("rhs", "lhs")):
                            k = g.get(k_side)
                            if g.get("op") == "eq" and g.get("taken") is True and self._reader_value(g.get(op_side)) \
                                    and isinstance(k, dict) and k.get("k") == "int":
                                found.add(k.get("s", k.get("v")))
                    if not found:
                        return None, f"the call of {fn} at {(c.get('site') or {}).get('line')} has no guard that " \
                                     f"compares the read command code with a constant"
                    codes |= found
        if not calls:
            return None, "no direct call of the performed_in function is in the facts"
        return sorted(codes), None

    def trigger_tasks(self, actor, fns):
        """Tasks of the actor that reach a performed_in function."""
        out = set()
        for fn in fns:
            for mod in self.facts.defined_in.get(fn) or []:
                for j in self.ctx.reach.get((mod, fn)) or []:
                    if self.ctx.roots[j].actor == actor:
                        out.add(self.ctx.roots[j].task)
        return out

    def note_trigger(self, name, rec):
        self.counts["triggers"][name] = rec

    def to_json(self):
        return dict(self.counts)
