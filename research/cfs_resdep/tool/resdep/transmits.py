"""Side-effect transmits (design.md 3.14): messages that a service API sends inside the call, in the task of the
caller. The model names the function of the service that makes the transmit call (side_effects[].sent_in); the
message ID is read from the build, as the key of that transmit call (the constant the service gives CFE_MSG_Init).

The coverage record checks the model against the build: for every function of the cFE service modules that code
outside them calls directly, the transmit calls its code reaches by direct calls are each accounted for by a
side effect of the model (`sent_in`), by `transmits_not_made` of the API, or by `transmits_not_modelled`."""

from .config import CORE, CORE_LIB, TABLE
from .facts import fn_names_in
from .order import _only_functions
from .values import Vals

SERVICE_ROLES = (CORE, CORE_LIB)


def _unresolved_kinds(av):
    """The kinds of the parts of an indirect call's target that are not function names: param, other."""
    out = set()

    def walk(v):
        if not isinstance(v, dict) or v.get("cut"):
            out.add("other")
        elif v.get("k") == "phi":
            for a in v.get("alts") or []:
                walk(a)
        elif v.get("k") == "param":
            out.add("param")
        elif not (v.get("k") == "fn" or (v.get("k") == "int" and v.get("v") == 0)):
            out.add("other")
    walk(av)
    return sorted(out)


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
        # function -> functions of the service modules that its indirect calls with a resolved target made of
        # function names may call (coverage only: the graph does not follow them, design.md 4)
        self.indirect_callees = {}
        # function -> [(site, kinds)] of its indirect calls whose target has parts that are not function names:
        # kind param (a parameter of the function: its values are the function arguments of the calls of the
        # function, which the coverage follows) or other (a pointer read from memory: checked by hand)
        self.unresolved_indirect = {}
        self.address_taken = set()      # functions of the service modules passed as function arguments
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
                    t = c.get("target")
                    kinds = [] if t is not None and _only_functions(t) else _unresolved_kinds(t)
                    if "param" not in kinds:
                        # the function names of a target with a parameter part are the function arguments of every
                        # call of the function; they are followed at those calls (below), not here
                        self.indirect_callees.setdefault(c["caller"], set()).update(
                            f for f in fn_names_in(t, set()) if f in self.defined)
                    if kinds:
                        site = c.get("site") or {}
                        self.unresolved_indirect.setdefault(c["caller"], []).append(
                            (f"{site.get('file')}:{site.get('line')}", kinds))
                    continue
                # the function arguments of a direct call run inside the call (a callback of an iteration),
                # except those of a model API that runs them in another context (a new task, a timer)
                elsewhere = {i for i, runs_in, _a in self.model.fn_args(c.get("callee"))
                             if runs_in != "caller task"}
                for a in c.get("fn_args") or []:
                    if a.get("fn") in self.defined:
                        self.address_taken.add(a["fn"])
                        if a.get("index") not in elsewhere:
                            self.indirect_callees.setdefault(c["caller"], set()).add(a["fn"])
                if c.get("callee") in self.defined:
                    self.callees.setdefault(c["caller"], set()).add(c["callee"])
            for c in m.api_calls.values():
                if c["api"] in self.send_apis:
                    self.transmits.setdefault(c["caller"], []).append((m, c))
        self._reach = {}
        self._keys = {}
        self.problems = []
        self.counts = {"calls_with_side_effect_transmits": 0, "events": 0, "message_ids": {},
                       "side_effects_not_reached": 0, "side_effects_without_transmit_call": 0}

    def reach(self, fn, indirect=False):
        """Functions of the service modules reached from fn by direct calls (fn included). With indirect, also
        through the indirect calls whose resolved target is made of function names (the coverage record only; the
        call graph and the side-effect events use direct calls). The code of a transmit call (a model API whose
        op is send) is not entered: the message it sends is that of the function that calls it."""
        k = (fn, indirect)
        if k not in self._reach:
            seen, todo = {fn}, [fn]
            while todo:
                g = todo.pop()
                if g in self.send_apis and g != fn:
                    continue
                nxt = self.callees.get(g, set()) | (self.indirect_callees.get(g, set()) if indirect else set())
                for h in nxt:
                    if h not in seen:
                        seen.add(h)
                        todo.append(h)
            self._reach[k] = seen
        return self._reach[k]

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
        make transmit calls in its reach (direct calls and indirect calls whose resolved target is made of function
        names), each classified: modelled (a side effect of the API names it in sent_in), not_made
        (transmits_not_made of the API), not_modelled (transmits_not_modelled of the model) or not_accounted (none of
        these: a gap of the model). The transmitting functions that no such function reaches are listed apart (they
        send only from the tasks of the services), and the indirect calls with an unresolved target in the reach of
        the called functions are listed for a check by hand (design.md 3.14)."""
        called, calls_from_outside = set(), {}
        for mname, m in self.facts.modules.items():
            if self.config.module_role.get(mname) in SERVICE_ROLES + (TABLE,):
                continue
            for c in m.calls:
                if c.get("callee") in self.defined:
                    called.add(c["callee"])
                    calls_from_outside[c["callee"]] = calls_from_outside.get(c["callee"], 0) + 1
            for c in m.api_calls.values():
                if c["api"] in self.defined:
                    called.add(c["api"])
        pairs = {"modelled": 0, "not_made": 0, "not_modelled": 0, "not_accounted": 0}
        by_function, not_accounted, only_through_indirect = {}, [], []
        modelled_seen, reached_tx, unresolved = set(), set(), {}
        calls_reaching_not_modelled = {}
        for f in sorted(called):
            if f in self.send_apis:
                continue  # the transmit calls themselves
            direct = self.reach(f)
            reach = self.reach(f, indirect=True)
            for g in sorted(reach):
                for site, kinds in self.unresolved_indirect.get(g, []):
                    unresolved.setdefault((f"{g} at {site}", "+".join(kinds)), set()).add(f)
            sent = {(se.get("sent_in") or {}).get("function") for _i, se in self.model.transmit_side_effects(f)}
            not_made = self.model.transmits_not_made(f)
            for t in sorted(g for g in reach if self.transmits.get(g)):
                reached_tx.add(t)
                if t not in direct:
                    only_through_indirect.append({"api": f, "function": t})
                if t in sent:
                    cls = "modelled"
                    modelled_seen.add((f, t))
                elif t in not_made:
                    cls = "not_made"
                elif t in self.model.transmits_not_modelled:
                    cls = "not_modelled"
                    calls_reaching_not_modelled[t] = calls_reaching_not_modelled.get(t, 0) + \
                        calls_from_outside.get(f, 0)
                else:
                    cls = "not_accounted"
                    not_accounted.append({"api": f, "function": t})
                pairs[cls] += 1
                rec = by_function.setdefault(t, {"class": {}, "apis": 0})
                rec["class"][cls] = rec["class"].get(cls, 0) + 1
                rec["apis"] += 1
        task_only = sorted(t for t in self.transmits if t not in reached_tx)
        return {"unit": "(function called from outside the service modules, transmitting function it reaches)",
                "service_modules": self.service_modules, "functions_called_from_outside": len(called),
                "pairs": pairs, "by_transmitting_function": by_function, "not_accounted": not_accounted,
                "reached_only_through_resolved_indirect_calls": only_through_indirect,
                # call sites outside the service modules whose callee reaches a transmitting function of
                # transmits_not_modelled: the send events such an entry would add (design.md 3.14)
                "calls_from_outside_reaching_not_modelled": calls_reaching_not_modelled,
                "transmitting_functions_not_reached_from_outside": task_only,
                # indirect calls in the reach with a target part that is not a function name, with the number of
                # called functions that reach them: param parts are covered by following the function arguments of
                # the calls; other parts are checked by hand (design.md 3.14)
                "unresolved_indirect_calls_in_reach": [{"site": k[0], "kinds": k[1], "functions": len(v)}
                                                       for k, v in sorted(unresolved.items())],
                # functions passed as function arguments anywhere in the service modules whose direct calls reach a
                # transmitting function: the only candidates of an unresolved target part (design.md 3.14)
                "address_taken_functions_reaching_transmits": sorted(
                    g for g in self.address_taken if any(self.transmits.get(h) for h in self.reach(g))),
                "model_side_effects_reached": sorted(f"{f} -> {t}" for f, t in modelled_seen)}

    def to_json(self):
        return dict(self.counts, problems=self.problems, coverage=self.coverage())
