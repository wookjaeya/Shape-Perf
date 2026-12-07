"""Execution contexts (design.md 4): roots, and for every function the roots that reach it
through direct calls. Calls into modules whose role is followed (libraries, support code) are
followed with the caller's contexts."""

from collections import deque

from .config import APP, CORE, PLATFORM, TABLE
from .facts import fn_names_in

R_INDIRECT = "reached only through indirect calls"
R_CORE = "core service code not reached from the service's entries (callers in other modules are not followed)"
R_FOLLOWED = "not called from any execution context"
R_NONE = "not reached from any entry by direct calls"


class Root:
    def __init__(self, actor, task, module, function, kind, runs_in=None, origin=None):
        self.actor = actor
        self.task = task
        self.module = module
        self.function = function
        self.kind = kind
        self.runs_in = runs_in
        self.origin = origin or {}

    def to_json(self):
        return {"actor": self.actor, "task": self.task, "module": self.module, "function": self.function,
                "kind": self.kind, "runs_in": self.runs_in, "origin": self.origin}


def fn_values(av):
    """Function names that an argument value may hold."""
    return sorted(fn_names_in(av, set()))


class Contexts:
    def __init__(self, facts, config, model, params):
        self.facts = facts
        self.config = config
        self.model = model
        self.params = params
        self.roots = []
        self.root_keys = {}
        self.reach = {}
        self.stats = {"indirect_calls_seen": 0, "calls_not_followed": {}, "ambiguous_definitions": 0,
                      "roots_without_definition": 0}
        self.problems = []
        self.global_address_taken = set()
        for m in facts.modules.values():
            self.global_address_taken |= m.address_taken

    # ------------------------------------------------------------------ roots

    def add_root(self, root):
        key = (root.actor, root.task)
        if key in self.root_keys:
            r = self.roots[self.root_keys[key]]
            if root.origin and root.origin != r.origin and root.origin not in r.origin.get("also", []):
                r.origin = dict(r.origin, also=r.origin.get("also", []) + [root.origin])
            return None
        if root.module is None:
            self.stats["roots_without_definition"] += 1
            self.problems.append({"what": "entry function not defined in any module", "task": root.task,
                                  "function": root.function})
        self.root_keys[key] = len(self.roots)
        self.roots.append(root)
        return len(self.roots) - 1

    def define_module(self, fn, prefer=None):
        if prefer and prefer in self.facts.modules and fn in self.facts.modules[prefer].functions:
            return prefer
        defs = self.facts.defined_in.get(fn) or []
        if len(defs) > 1:
            self.stats["ambiguous_definitions"] += 1
        return defs[0] if defs else None

    def initial_roots(self):
        c = self.config
        for a in c.apps.values():
            self.add_root(Root(a.name, f"{a.name}:main", a.module, a.entry, "main", "new task", a.origin))
        for a in c.cores.values():
            self.add_root(Root(a.name, f"{a.name}:main", self.define_module(a.entry, a.module), a.entry, "main",
                               "new task", a.origin))
        for entry in c.platform_entries:
            fn = entry["entry"]
            self.add_root(Root(PLATFORM, f"{PLATFORM}:startup:{entry['module']}:{fn}", entry["module"], fn,
                               "startup", None, entry["origin"]))
        if c.startup_actor:
            for lib in c.libs:
                if not lib["entry"]:
                    continue  # a library without an initialisation function runs nothing at start-up
                self.add_root(Root(c.startup_actor, f"{c.startup_actor}:startup", lib["module"], lib["entry"],
                                   "startup", None, dict(lib["origin"], library=lib["name"])))
                # one start-up context: further library entries are roots of the same task
                idx = self.root_keys[(c.startup_actor, f"{c.startup_actor}:startup")]
                if self.roots[idx].function != lib["entry"]:
                    self.extra_entries.setdefault(idx, []).append((lib["module"], lib["entry"]))
        elif c.libs:
            self.problems.append({"what": "library entries without a start-up actor",
                                  "libraries": [l["name"] for l in c.libs]})

    # ------------------------------------------------------------------ graph

    def successors(self, module, fn):
        m = self.facts.modules.get(module)
        if m is None:
            return
        for call in m.calls_by_caller.get(fn, []):
            yield from self.call_successors(module, m, call)

    def call_successors(self, module, m, call, count=True):
        """The functions (module, name) that one call site leads to in the graph of the contexts. count: add to the
        statistics of the contexts (the start-up order walks the same graph again without counting)."""
        follow = set(self.params["follow_module_roles"])
        callees = []
        if call.get("indirect") or not call.get("callee"):
            if count:
                self.stats["indirect_calls_seen"] += 1
            if self.params["follow_resolved_indirect_calls"] and call.get("target") is not None:
                callees = fn_values(call["target"])
        else:
            callees = [call["callee"]]
        for callee in callees:
            if self.model.api(callee):
                continue
            if callee in m.functions:
                yield (module, callee)
                continue
            defs = self.facts.defined_in.get(callee) or []
            if not defs:
                continue
            target = defs[0]
            role = self.config.module_role.get(target)
            if role in follow:
                yield (target, callee)
            elif count:
                d = self.stats["calls_not_followed"]
                d[role] = d.get(role, 0) + 1

    def bfs(self, idx, starts):
        q = deque()
        for s in starts:
            if s[0] is not None and idx not in self.reach.setdefault(s, set()):
                self.reach[s].add(idx)
                q.append(s)
        while q:
            node = q.popleft()
            for nxt in self.successors(*node):
                st = self.reach.setdefault(nxt, set())
                if idx not in st:
                    st.add(idx)
                    q.append(nxt)

    # ------------------------------------------------------------------ discovery of child tasks and callbacks

    def creating_actors(self, module, fn):
        idxs = self.reach.get((module, fn))
        if idxs:
            return sorted({self.roots[i].actor for i in idxs})
        if self.config.module_role.get(module) == APP:
            return [self.config.module_owner.get(module)]
        return []

    def discover(self):
        new = []
        for mname, m in sorted(self.facts.modules.items()):
            if self.config.module_role.get(mname) == TABLE:
                continue
            for call in m.api_calls.values():
                fargs = self.model.fn_args(call["api"])
                if not fargs:
                    continue
                for index, runs_in, spec in fargs:
                    names = []
                    for a in call.get("args") or []:
                        if a.get("index") == index:
                            names = fn_values(a.get("value"))
                    if not names:
                        for c in m.calls_to.get(call["api"], []):
                            if c.get("caller") == call["caller"] and c.get("site") == call.get("site"):
                                names = [fa["fn"] for fa in c.get("fn_args") or [] if fa.get("index") == index]
                    for actor in self.creating_actors(mname, call["caller"]):
                        if actor is None:
                            continue
                        for fn in names:
                            kind = "child" if runs_in == "new task" else "callback"
                            task = f"{actor}:{kind}:{fn}"
                            origin = {"api_call": call["id"], "api": call["api"], "arg": index,
                                      "module": mname}
                            idx = self.add_root(Root(actor, task, self.define_module(fn, mname), fn, kind,
                                                     runs_in, origin))
                            if idx is not None:
                                new.append(idx)
        return new

    def build(self):
        self.extra_entries = {}
        self.initial_roots()
        pending = list(range(len(self.roots)))
        rounds = 0
        while pending:
            rounds += 1
            for idx in pending:
                r = self.roots[idx]
                starts = [(r.module, r.function)] + list(self.extra_entries.get(idx, []))
                self.bfs(idx, starts)
            pending = self.discover()
        self.stats["discovery_rounds"] = rounds
        return self

    # ------------------------------------------------------------------ queries

    def unreached_reason(self, module, fn):
        role = self.config.module_role.get(module)
        if fn in self.global_address_taken:
            return R_INDIRECT
        if role == CORE:
            return R_CORE
        if role in set(self.params["follow_module_roles"]):
            return R_FOLLOWED
        return R_NONE

    def attributions(self, module, fn):
        """[(actor or None, tasks, reason or None)] for the code of function fn in module."""
        idxs = self.reach.get((module, fn))
        if idxs:
            by_actor = {}
            for i in idxs:
                by_actor.setdefault(self.roots[i].actor, set()).add(self.roots[i].task)
            return [(a, sorted(t), None) for a, t in sorted(by_actor.items())]
        owner = self.config.module_owner.get(module) if self.config.module_role.get(module) == APP else None
        return [(owner, [], self.unreached_reason(module, fn))]

    def tasks_before_actors(self):
        """Tasks that end before any application or core service exists: the platform's start-up roots, when the
        configuration read that the PSP's start function calls the cFE main function after them
        (config.platform_start_order)."""
        if not self.config.platform_start_order:
            return set()
        return {r.task for r in self.roots if r.actor == PLATFORM and r.kind == "startup"}

    def tasks_of(self, actor):
        return sorted(r.task for r in self.roots if r.actor == actor)

    def summary(self):
        per_module = {}
        for mname, m in self.facts.modules.items():
            role = self.config.module_role.get(mname)
            if role == TABLE:
                continue
            reached = sum(1 for f in m.functions if self.reach.get((mname, f)))
            reasons = {}
            for f in m.functions:
                if not self.reach.get((mname, f)):
                    r = self.unreached_reason(mname, f)
                    reasons[r] = reasons.get(r, 0) + 1
            per_module[mname] = {"role": role, "functions": len(m.functions), "reached": reached,
                                 "unreached": reasons}
        return {"roots": [r.to_json() for r in self.roots], "modules": per_module, "stats": self.stats,
                "problems": self.problems}
