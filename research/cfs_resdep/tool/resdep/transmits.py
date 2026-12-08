"""Side-effect transmits (design.md 3.14): messages that a service API sends inside the call, in the task of the
caller. The model names the function of the service that makes the transmit call (side_effects[].sent_in); the
message ID is read from the build, as the key of that transmit call (the constant the service gives CFE_MSG_Init).

The coverage record checks the model against the build: for every function of the cFE service modules that code
outside them calls directly, the transmit calls its code reaches by direct calls are each accounted for by a
side effect of the model (`sent_in`), by `transmits_not_made` of the API, or by `transmits_not_modelled`."""

from .config import CORE, CORE_LIB, TABLE
from .values import Vals

SERVICE_ROLES = (CORE, CORE_LIB)


class SideTransmits:
    def __init__(self, model, facts, config, evaluator):
        self.model = model
        self.facts = facts
        self.config = config
        self.ev = evaluator
        self.send_apis = set(model.send_apis())
        # functions of the service modules, their direct callees there, and the transmit calls they make
        self.service_modules = sorted(n for n, r in config.module_role.items() if r in SERVICE_ROLES
                                      and n in facts.modules)
        self.defined = {}       # function -> [module]
        self.callees = {}       # function -> set of functions of the service modules it calls directly
        self.indirect = {}      # function -> number of indirect calls in it
        self.transmits = {}     # function -> [(module, api call)] of send APIs
        for mname in self.service_modules:
            m = facts.modules[mname]
            for f in m.functions:
                self.defined.setdefault(f, []).append(mname)
        for mname in self.service_modules:
            m = facts.modules[mname]
            for c in m.calls:
                if c.get("indirect"):
                    self.indirect[c["caller"]] = self.indirect.get(c["caller"], 0) + 1
                elif c.get("callee") in self.defined:
                    self.callees.setdefault(c["caller"], set()).add(c["callee"])
            for c in m.api_calls.values():
                if c["api"] in self.send_apis:
                    self.transmits.setdefault(c["caller"], []).append((m, c))
        self._reach = {}
        self._keys = {}
        self.problems = []
        self.counts = {"calls_with_side_effect_transmits": 0, "events": 0, "message_ids": {},
                       "side_effects_not_reached": 0, "side_effects_without_transmit_call": 0}

    def reach(self, fn):
        """Functions of the service modules reached from fn by direct calls (fn included); the indirect calls met
        on the way are not followed and are counted in the coverage record."""
        if fn not in self._reach:
            seen, todo = {fn}, [fn]
            while todo:
                for g in self.callees.get(todo.pop(), ()):
                    if g not in seen:
                        seen.add(g)
                        todo.append(g)
            self._reach[fn] = seen
        return self._reach[fn]

    def message_keys(self, api, i, se):
        """(Vals of the message ID, [transmit call ids]) of side effect i of an API in this build, or (None, why)."""
        k = (api, i)
        if k in self._keys:
            return self._keys[k]
        fn = (se.get("sent_in") or {}).get("function")
        if api not in self.defined:
            out = (None, f"{api} is not defined in the service modules of the build")
        elif fn not in self.reach(api):
            out = (None, f"the code of {api} does not reach {fn} by direct calls in the build")
            self.counts["side_effects_not_reached"] += 1
        elif not self.transmits.get(fn):
            out = (None, f"{fn} makes no transmit call in the build")
            self.counts["side_effects_without_transmit_call"] += 1
        else:
            v, ids = Vals(), []
            calls = self.transmits[fn]
            for m, c in calls:
                ids.append(c["id"])
                kv = self.ev.effect_keys(m, c, self.model.effects(c["api"])[0], None)
                v.merge(kv, may=len(calls) > 1, source=f"key of {c['id']} ({c['api']}) in {fn}")
            out = (v, ids)
        if out[0] is None:
            self.problems.append({"api": api, "side_effect": i, "sent_in": fn, "why": out[1]})
        self._keys[k] = out
        return out

    def coverage(self):
        """Every function of the service modules that code outside them calls directly, with the functions that
        make transmit calls in its reach, each classified: modelled (a side effect of the API names it in sent_in),
        not_made (transmits_not_made of the API), not_modelled (transmits_not_modelled of the model) or
        not_accounted (none of these: a gap of the model)."""
        called = set()
        for mname, m in self.facts.modules.items():
            if self.config.module_role.get(mname) in SERVICE_ROLES + (TABLE,):
                continue
            for c in m.calls:
                if c.get("callee") in self.defined:
                    called.add(c["callee"])
            for c in m.api_calls.values():
                if c["api"] in self.defined:
                    called.add(c["api"])
        pairs = {"modelled": 0, "not_made": 0, "not_modelled": 0, "not_accounted": 0}
        by_function, not_accounted, with_indirect = {}, [], 0
        modelled_seen = set()
        for f in sorted(called):
            if f in self.send_apis:
                continue  # the transmit calls themselves
            reach = self.reach(f)
            if any(self.indirect.get(g) for g in reach):
                with_indirect += 1
            sent = {(se.get("sent_in") or {}).get("function") for _i, se in self.model.transmit_side_effects(f)}
            not_made = self.model.transmits_not_made(f)
            for t in sorted(g for g in reach if self.transmits.get(g)):
                if t in sent:
                    cls = "modelled"
                    modelled_seen.add((f, t))
                elif t in not_made:
                    cls = "not_made"
                elif t in self.model.transmits_not_modelled:
                    cls = "not_modelled"
                else:
                    cls = "not_accounted"
                    not_accounted.append({"api": f, "function": t})
                pairs[cls] += 1
                rec = by_function.setdefault(t, {"class": {}, "apis": 0})
                rec["class"][cls] = rec["class"].get(cls, 0) + 1
                rec["apis"] += 1
        return {"unit": "(function called from outside the service modules, transmitting function it reaches)",
                "service_modules": self.service_modules, "functions_called_from_outside": len(called),
                "pairs": pairs, "by_transmitting_function": by_function, "not_accounted": not_accounted,
                "functions_with_unfollowed_indirect_calls_in_reach": with_indirect,
                "model_side_effects_reached": sorted(f"{f} -> {t}" for f, t in modelled_seen)}

    def to_json(self):
        return dict(self.counts, problems=self.problems, coverage=self.coverage())
