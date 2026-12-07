"""Start-up order (design.md 3.13): the program order of the start-up context and the place of every event in it.

The rules come from the model (the `sequence` of the operation that runs the start-up, and the `start_order` of
each of its operations); the order of the repeated actions is build configuration and comes from the build: the rows
of the core object table (config.core_rows) and the lines of the startup script (config.entries).

The start-up context runs actions one after the other. Action i takes time 2i+1; the gap after it is time 2i+2. A
position is an interval [from, to] of these times, `to` None meaning no end:

  an event of the start-up context in action i          [2i+1, 2i+1]
  code of a task that action a starts                    [2a+1, ...]
  ... that ends before action a+1 starts                 [2a+1, 2a+1]

A task that action a starts begins during action a, not after it: the action finishes the application record only
after the task exists, and the new task waits only for its own task record (cfe_es_apps.c:575-582, 848-869;
cfe_es_start.c:800-818). So an effect of action a is not ordered before the code of the task it starts.

Of two events P and C, P ends before C starts when P.to < C.from. The interval of a task that may still run when
the next action starts has no end; two events in the same gap are not ordered.
"""

from .config import APP, CORE, PLATFORM
from .startup import ENTRY_TYPES

PLATFORM_ACTION = ("platform",)
WAIT_MODES = ("none", "core", "all")


def union(a, b):
    """The smallest interval that holds both (None: nothing yet)."""
    if a is None:
        return dict(b)
    out = {"from": min(a["from"], b["from"]),
           "to": None if a["to"] is None or b["to"] is None else max(a["to"], b["to"]),
           "parts": a["parts"] + [p for p in b["parts"] if p not in a["parts"]]}
    return out


def unknown(why):
    return {"from": None, "to": None, "parts": [], "why_unknown": why}


def compare(p, c):
    """always_after | always_before | may_run_before | unknown, and the reason: whether the start-up order puts the
    consumer's event after the provider's event, before it, or neither."""
    if not isinstance(p, dict) or not isinstance(c, dict):
        return "unknown", "an event carries no start position"
    for side, pos in (("provider", p), ("consumer", c)):
        if pos.get("from") is None:
            return "unknown", f"no start position of the {side}: {pos.get('why_unknown') or 'not given'}"
    if p["to"] is not None and p["to"] < c["from"]:
        return "always_after", "the provider ends before the consumer starts"
    if c["to"] is not None and c["to"] < p["from"]:
        return "always_before", "the consumer ends before the provider starts"
    return "may_run_before", "the start-up order does not put the provider before the consumer"


PART_KINDS = ((": before ", "task, before the call that ends its start"),
              (": after ", "task, from the call that ends its start on"),
              (": whole task", "task, not divided"),
              (": created by ", "child task or callback"),
              (": also created by code without an actor", "child task also created by code without an actor"),
              (": also created through an indirect call", "child task also created through an unfollowed indirect call"),
              (": also reached from code without an actor", "code also reached from code without an actor"),
              (": may be called by an indirect call", "code an unfollowed indirect call may reach"),
              (": startup script line ", "library initialisation"),
              (": platform start-up", "platform start-up"),
              (": code of its module that no task reaches", "application code that no task reaches"))


def part_kind(text):
    """The kind of one part of a position, for the counts of run.json."""
    for marker, kind in PART_KINDS:
        if marker in text:
            return kind
    return "start-up action"


def _site_key(site):
    site = site or {}
    return (site.get("file") or "", site.get("line") or 0, site.get("col") or 0)


class StartOrder:
    def __init__(self, model, config, contexts, facts, params):
        self.model = model
        self.config = config
        self.ctx = contexts
        self.facts = facts
        self.params = params
        self.actions = []     # [{"index": i, "time": 2i+1, "what": ..., ...}]
        self.index = {}       # action key -> index
        self.problems = []
        self.seq_op = None
        self.seq_first = None
        self.splits = {}      # root index -> split record (or a miss)
        self._api_by_caller = {}
        self._reach_cache = {}
        self.counts = {"core_rows_read": 0, "core_rows_with_early_init": 0, "core_rows_with_task_main": 0,
                       "script_entries": 0, "steps": 0, "split_found": 0, "split_missed": {},
                       "waits_counted": 0, "events": {"with_position": 0, "without_position": {}},
                       "events_by_part": {}, "split_call_events_on_both_sides": 0,
                       "created_also_from_code_without_actor": 0, "created_also_by_unfollowed_indirect_calls": 0,
                       "events_also_reached_from_code_without_actor": 0,
                       "events_opened_by_unfollowed_indirect_calls": 0,
                       "address_taken_entries_excluded": {}, "address_taken_reach": 0, "read_dispatch_sites": 0,
                       "address_taken_entries_excluded_with_target_reads": 0,
                       "earliest_unfollowed_indirect_call": None}
        self.opened = []      # events whose position an unfollowed indirect call opens (contexts.json)
        self._ataken_reach = None
        self._excluded = None
        self._callers = None
        self._bound_cache = {}
        self._earliest = None
        self._root_lo_cache = {}
        mode = params.get("waits_counted_for_start_order")
        if mode not in WAIT_MODES:
            self.problems.append(f"parameter waits_counted_for_start_order {mode!r} is not one of {WAIT_MODES}; "
                                 f"none is used")
            mode = "none"
        self.wait_mode = mode

    # ------------------------------------------------------------------ the sequence of the start-up context

    def _add(self, key, what, **more):
        self.index[key] = len(self.actions)
        self.actions.append(dict({"index": len(self.actions), "time": 2 * len(self.actions) + 1, "what": what},
                                 **more))

    def time_of(self, key):
        i = self.index.get(key)
        return None if i is None else 2 * i + 1

    def build(self):
        c = self.config
        if c.platform_start_order:
            # design.md 4.1: the PSP's start function calls the cFE main function after the platform's start-up
            self._add(PLATFORM_ACTION, "platform start-up (before the cFE main function is called)")
        name, items = self.model.start_sequence()
        self.seq_op = name
        self.seq_first = len(self.actions)  # index of the first action of the sequence
        if name is None:
            self.problems.append("the model gives no start-up sequence (one non_api_op with `sequence`)")
            return self
        for item in items:
            if "step" in item:
                self._add(("step", item["step"]), f"{name} step {item['step']}", op=name, step=item["step"])
                self.counts["steps"] += 1
            elif item.get("order_from") == "core object table":
                self._core_rows(item["ops"])
            elif item.get("order_from") == "startup script":
                self._script(item["ops"])
        return self

    def _core_rows(self, ops):
        rows = self.config.core_rows
        if rows is None:
            self.problems.append("the order of the core object table was not read (configuration problems): the "
                                 "core applications have no start position")
            return
        self.counts["core_rows_read"] = len(rows)
        for op in ops:
            so = self.model.start_order(op)
            if so.get("early_init") == "first":
                for r in rows:
                    if r.get("early_init"):
                        self._add(("early_init", r["name"]), f"row {r['row']} {r['name']}: EarlyInit "
                                  f"{r['early_init']}", row=r["row"])
                        self.counts["core_rows_with_early_init"] += 1
            for r in rows:
                if r.get("task_main"):
                    self._add(("core_start", r["name"]), f"row {r['row']} {r['name']}: {op} (main task "
                              f"{r['task_main']})", op=op, row=r["row"], core=r["name"],
                              next_after=so.get("next_after"))
                    self.counts["core_rows_with_task_main"] += 1

    def _script(self, ops):
        for e in self.config.entries:
            if not e.get("valid"):
                continue
            # the operation of the entry: the one whose trigger names the entry type (as pass 4 makes the events)
            match = [op for op in ops if e["type"] in
                     [t for t in ENTRY_TYPES if t in str(self.model.non_api_ops[op][1].get("trigger") or "")]]
            op = match[0] if len(match) == 1 else None
            self._add(("script", e["line"]), f"startup script line {e['line']}: {e['type']} {e['name']}"
                      + ("" if op else " (no operation of the model)"), op=op, line=e["line"],
                      next_after=self.model.start_order(op).get("next_after") if op else None)
            self.counts["script_entries"] += 1

    # ------------------------------------------------------------------ the call that ends a core task's start

    def _api_calls_of(self, module, fn):
        key = (module, fn)
        if key not in self._api_by_caller:
            m = self.facts.modules.get(module)
            self._api_by_caller[key] = [c for c in (m.api_calls.values() if m else []) if c.get("caller") == fn]
        return self._api_by_caller[key]

    def sets_state(self, call, state, kind):
        """True when the call makes `state` (resource, state) hold for the calling application, None when it may
        (an argument the model's condition needs is not a constant), False otherwise."""
        rtype, st = state.get("resource"), state.get("state")
        args = {a.get("index"): a.get("value") for a in call.get("args") or [] if isinstance(a, dict)}
        best = False
        for eff in self.model.effects(call.get("api")):
            if eff.resource != rtype or eff.key.get("kind") != "caller":
                continue
            if st in eff.post:
                return True
            for p in eff.post_if:
                if p.get("state") != st:
                    continue
                ia = p.get("if_arg")
                if not isinstance(ia, dict):
                    best = None
                    continue
                rng = ia.get(kind)
                if not isinstance(rng, dict):
                    continue
                v = args.get(ia.get("index"))
                n = v.get("s", v.get("v")) if isinstance(v, dict) and v.get("k") == "int" else None
                if not isinstance(n, int):
                    best = None
                    continue
                if rng.get("min", n) <= n and ("max" not in rng or n <= rng["max"]):
                    return True
        return best

    def _wait_step(self, call):
        """The step of the start-up sequence that a call waits for: its first effect needs a state that the sequence
        operation provides, on a key that is the key of one of its steps."""
        if self.seq_op is None:
            return None
        effs = self.model.effects(call.get("api"))
        provided = set(self.model.non_api_effects(self.seq_op)[0].post) if self.model.non_api_effects(self.seq_op) \
            else set()
        seq_type = self.model.non_api_ops[self.seq_op][0]
        if not effs or effs[0].resource != seq_type or not set(effs[0].pre) & provided:
            return None
        kf = effs[0].key
        if kf.get("kind") == "const":
            key = kf.get("value")
        elif kf.get("kind") == "arg":
            v = {a.get("index"): a.get("value") for a in call.get("args") or []}.get(kf.get("index"))
            key = v.get("s", v.get("v")) if isinstance(v, dict) and v.get("k") == "int" else None
        else:
            key = None
        return key if ("step", key) in self.index else None

    def split(self, idx):
        """Where the task of root idx reaches the state that the action which started it waits for: the first call in
        its entry function that makes the state hold for the task's application (the `next_after` of the action).
        The record holds that call and the functions reached from the call sites before and after it; a miss holds
        the reason."""
        if idx in self.splits:
            return self.splits[idx]
        r = self.ctx.roots[idx]
        kind = self.config.actor_kind(r.actor)
        state = self._next_after(r)
        rec = None
        if isinstance(state, dict) and r.module in self.facts.modules:
            rec = self._find_split(idx, r, state, kind)
            if "miss" in rec:
                d = self.counts["split_missed"]
                d[rec["miss"]] = d.get(rec["miss"], 0) + 1
            else:
                self.counts["split_found"] += 1
        self.splits[idx] = rec
        return rec

    def _next_after(self, r):
        if r.kind != "main":
            return None
        if self.config.actor_kind(r.actor) == CORE:
            i = self.index.get(("core_start", r.actor))
        else:
            i = self.index.get(("script", (r.origin or {}).get("startup_line")))
        na = self.actions[i].get("next_after") if i is not None else None
        if isinstance(na, dict):
            return na
        if self.wait_mode == "all" and self.config.actor_kind(r.actor) == APP:
            # waits counted for every application: the split is where the task waits (the state its wait sets)
            for a in self.actions:
                if isinstance(a.get("next_after"), dict):
                    return a["next_after"]
        return None

    def _find_split(self, idx, r, state, kind):
        m = self.facts.modules[r.module]
        what = f"{state.get('resource')} {state.get('state')}"
        cands = []
        for call in self._api_calls_of(r.module, r.function):
            v = self.sets_state(call, state, kind)
            if v is not False:
                cands.append((_site_key(call.get("site")), v, call))
        if not cands:
            return {"miss": f"no call in the entry function makes {what} hold"}
        cands.sort(key=lambda x: x[0])
        site, sure, call = cands[0]
        if sure is None:
            return {"miss": f"the first call that may make {what} hold has an argument that is not a constant"}
        if call.get("guards") or call.get("loops") or call.get("in_loop"):
            return {"miss": f"the first call that makes {what} hold is under a condition or in a loop"}
        before, after = [], []
        for c in m.calls_by_caller.get(r.function, []):
            k = _site_key(c.get("site"))
            if k == site:
                continue
            for nxt in self.ctx.call_successors(r.module, m, c, count=False):
                (before if k < site else after).append(nxt)
        B, A = self._reach(before), self._reach(after)
        # indirect calls the graph does not follow, on the after side: they may call any address-taken function
        late = [c for c in m.calls_by_caller.get(r.function, []) if _site_key(c.get("site")) > site]
        for mod, fn in A:
            mm = self.facts.modules.get(mod)
            late += mm.calls_by_caller.get(fn, []) if mm else []
        unfollowed = sum(1 for c in late if self._unfollowed(c))
        for mod, fn in sorted(B):
            for c2 in self._api_calls_of(mod, fn):
                if self.sets_state(c2, state, kind) is not False:
                    return {"miss": f"a call that may make {what} hold is reached before the first one in the "
                                    f"entry function ({c2.get('id')})"}
        loc = call.get("site") or {}
        rec = {"call": call.get("id"), "api": call.get("api"), "site": site,
               "at": f"{loc.get('file')}:{loc.get('line')}", "before": B, "after": A,
               "state": state, "after_unfollowed_indirect_calls": unfollowed}
        step = self._wait_step(call)
        if step is not None and (self.wait_mode == "all" or (self.wait_mode == "core" and kind == CORE)):
            rec["after_from"] = 2 * self.index[("step", step)] + 2
            rec["waits_for_step"] = step
            self.counts["waits_counted"] += 1
        return rec

    def _unfollowed(self, call):
        """A call site whose callees the graph does not know: an indirect call whose target is not followed."""
        if not (call.get("indirect") or not call.get("callee")):
            return False
        return not (self.params.get("follow_resolved_indirect_calls") and call.get("target") is not None)

    def _address_taken_reach(self):
        """Functions that an indirect call the graph does not follow may reach: the address-taken functions and what
        they call, without the entries excluded by _excluded_entries."""
        if self._ataken_reach is None:
            excluded = self._excluded_entries()
            starts = [(mod, fn) for fn in sorted(self.ctx.global_address_taken)
                      for mod in self.facts.defined_in.get(fn) or [] if (mod, fn) not in excluded]
            self._ataken_reach = self._reach(starts)
            self.counts["address_taken_reach"] = len(self._ataken_reach)
        return self._ataken_reach

    def _excluded_entries(self):
        """Entry functions of roots whose address is taken only where the tool reads the root's start: the argument
        of an API that starts a task or registers a callback (model fn_args), the TaskMain of the row of the core
        object table of that core service, the Init slot of the platform module's API structure. The start of such a
        root is placed already (its action, or its creating call with no end), and every call through such an address
        is that start (cfe_es_apps.c:588-601,613-639 CFE_ES_TaskEntryPoint calls the entry kept in the task record;
        cfe_psp_module.c:94-104 CFE_PSP_ModuleInitList calls the Init slot). A function whose address is also taken
        anywhere else (another global's initializer, another call argument) is not excluded. The resolved target of an
        indirect call is a read of an address taken at one of these places, not a place of its own (count
        address_taken_entries_excluded_with_target_reads); a function address that code stores other than as a call
        argument is not in the facts (an assumption)."""
        if self._excluded is None:
            start_globals = {}
            for a in self.config.cores.values():
                g = (a.origin or {}).get("global")
                if g:
                    start_globals.setdefault(a.entry, set()).add(g)
            for e in self.config.platform_entries:
                g = (e.get("origin") or {}).get("api_global")
                if g:
                    start_globals.setdefault(e["entry"], set()).add(g)
            starts = {}
            for fn, why in self._taking_sites().items():
                taken = [s for s in why if s[0] != "target"]
                ok = all(s[0] == "arg" and s[2] in self._fn_arg_indexes(s[1]) or
                         s[0] == "global" and s[1] in start_globals.get(fn, ()) for s in taken)
                if ok and taken:
                    starts[fn] = len(taken) != len(why)
            self._excluded = set()
            for r in self.ctx.roots:
                entries = [(r.module, r.function)] + list(self.ctx.extra_entries.get(self.ctx.root_keys[(r.actor,
                                                                                                           r.task)], []))
                for mod, fn in entries:
                    if fn in starts and (mod, fn) not in self._excluded:
                        self._excluded.add((mod, fn))
                        d = self.counts["address_taken_entries_excluded"]
                        d[r.kind] = d.get(r.kind, 0) + 1
                        if starts[fn]:
                            self.counts["address_taken_entries_excluded_with_target_reads"] += 1
        return self._excluded

    def _fn_arg_indexes(self, api):
        return {i for i, _runs_in, _spec in self.model.fn_args(api) or []}

    def _taking_sites(self):
        """For every function name: the places where its address is taken (as Facts.address_taken collects them)."""
        from .facts import fn_names_in
        out = {}
        for m in self.facts.modules.values():
            for c in m.calls:
                for fa in c.get("fn_args") or []:
                    if isinstance(fa, dict) and fa.get("fn"):
                        callee = c.get("callee")
                        out.setdefault(fa["fn"], []).append(("arg", callee, fa.get("index")) if
                                                            self.model.api(callee) else ("call", callee))
                if c.get("target") is not None:
                    for f in fn_names_in(c["target"], set()):
                        out.setdefault(f, []).append(("target", c.get("caller")))
            for g in m.globals.values():
                for f in fn_names_in(g.get("init"), set()):
                    out.setdefault(f, []).append(("global", g.get("name")))
            for a in m.api_calls.values():
                for arg in a.get("args") or []:
                    for f in fn_names_in(arg.get("value"), set()):
                        out.setdefault(f, []).append(("arg", a.get("api"), arg.get("index")))
        return out

    def earliest_unfollowed(self):
        """The earliest time at which an indirect call that the graph does not follow may run (False: there is no
        such call). A root's earliest time is the start of its action (a child or callback: of the roots that
        create it); code without an actor is bounded as in _without_actor_bound; 1 when nothing is known."""
        if self._earliest is None:
            best = False
            read = self._read_dispatch_sites()
            for mname, m in sorted(self.facts.modules.items()):
                for caller, calls in sorted(m.calls_by_caller.items()):
                    if not any(self._unfollowed(c) and _site_key(c.get("site")) not in read for c in calls):
                        continue
                    node = (mname, caller)
                    los = [self._root_lo(j) for j in sorted(self.ctx.reach.get(node) or [])]
                    b = self._without_actor_bound(mname, caller)
                    if b is not False:
                        los.append(1 if b is None else b)
                    if los:
                        best = min(los) if best is False else min(best, *los)
            self._earliest = best
            self.counts["earliest_unfollowed_indirect_call"] = None if best is False else best
        return self._earliest

    def _read_dispatch_sites(self):
        """Indirect call sites whose targets the configuration has read from the build: the core start function's
        call of the EarlyInit field of the rows of the core object table (config.core_order sites), and the PSP's
        call of the Init slot of its base modules (platform entries' dispatch_site). They call exactly the functions
        read there, so they are not calls of an unknown address-taken function."""
        sites = {_site_key(s) for s in (self.config.core_order or {}).get("sites") or [] if isinstance(s, dict)}
        for e in self.config.platform_entries:
            ds = (e.get("origin") or {}).get("dispatch_site")
            if isinstance(ds, dict):
                sites.add(_site_key(ds))
        self.counts["read_dispatch_sites"] = len(sites)
        return sites

    def _root_lo(self, j, _seen=None):
        """A lower bound of the start of root j (1 when it is not known)."""
        if j in self._root_lo_cache:
            return self._root_lo_cache[j]
        _seen = set(_seen or ()) | {j}
        r = self.ctx.roots[j]
        lo = None
        if r.actor == PLATFORM:
            lo = self.time_of(PLATFORM_ACTION)
        elif r.kind == "main":
            key = ("core_start", r.actor) if self.config.actor_kind(r.actor) == CORE else \
                ("script", (r.origin or {}).get("startup_line"))
            lo = self.time_of(key)
        elif r.kind == "startup":
            times = [self.time_of(("script", (lib.get("origin") or {}).get("startup_line"))) for lib in self.config.libs]
            times = [t for t in times if t is not None]
            lo = min(times) if times else None
        else:
            o = r.origin or {}
            m = self.facts.modules.get(o.get("module"))
            call = m.api_calls.get(o.get("api_call")) if m else None
            if call is not None:
                los = [self._root_lo(k, _seen) for k in sorted(self.ctx.reach.get((o["module"], call["caller"])) or [])
                       if k not in _seen]
                b = self._without_actor_bound(o["module"], call["caller"])
                if b is not False:
                    los.append(1 if b is None else b)
                lo = min(los) if los else None
        lo = 1 if lo is None else lo
        if len(_seen) == 1:
            self._root_lo_cache[j] = lo
        return lo

    def _indirect_from(self, module, fn):
        """False when no unfollowed indirect call may reach code of (module, fn); else the earliest time at which one
        may. Code of an application's own module runs only after its startup-script entry has loaded the module (as
        in _of_tasks), so not before that entry's action."""
        if (module, fn) not in self._address_taken_reach():
            return False
        t = self.earliest_unfollowed()
        if t is False:
            return False
        load = self._app_load_time(module)
        return t if load is None else max(t, load)

    def _app_load_time(self, module):
        owner = self.config.module_owner.get(module) if self.config.module_role.get(module) == APP else None
        if owner is not None and owner in self.config.apps:
            i = self.index.get(("script", (self.config.apps[owner].origin or {}).get("startup_line")))
            if i is not None:
                return 2 * i + 1
        return None

    def _widen(self, module, fn, pos, who):
        """The position of code of (module, fn) widened by the code that may run it outside the roots: code without
        an actor (from its earliest place, no end) and indirect calls the graph does not follow (from the earliest
        one, no end). Returns (position, which rules applied)."""
        applied = []
        if pos is None or pos.get("from") is None:
            return pos, applied
        b = self._without_actor_bound(module, fn)
        if b is None:
            return unknown("code without an actor also reaches this code and its place is not known"), ["no_actor"]
        if b is not False:
            pos = union(pos, {"from": b, "to": None, "parts": [f"{who}: also reached from code without an actor"]})
            applied.append("no_actor")
        t = self._indirect_from(module, fn)
        if t is not False:
            pos = union(pos, {"from": t, "to": None,
                              "parts": [f"{who}: may be called by an indirect call that the graph does not follow"]})
            applied.append("indirect")
        return pos, applied

    def _reach(self, starts):
        seen = set()
        stack = [s for s in starts if s[0] is not None]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            m = self.facts.modules.get(node[0])
            if m is None:
                continue
            for c in m.calls_by_caller.get(node[1], []):
                for nxt in self.ctx.call_successors(node[0], m, c, count=False):
                    if nxt not in seen:
                        stack.append(nxt)
        return seen

    # ------------------------------------------------------------------ positions

    def in_root(self, idx, module, fn, site=None, _seen=None, effect=None):
        """Position of code of function fn of module in the task of root idx (site: the call site, for code of the
        entry function itself; effect: the model effect of the event at that site); None when the root's place is
        not known."""
        r = self.ctx.roots[idx]
        akind = self.config.actor_kind(r.actor)
        task = r.task
        if r.actor == PLATFORM:
            t = self.time_of(PLATFORM_ACTION)
            if r.kind == "startup":
                return {"from": t, "to": t, "parts": [f"{task}: platform start-up"]} if t else None
            return self._created(idx, r, _seen)
        if r.kind == "startup":
            # the start-up context: library entries, each at its startup-script line (it returns before the next)
            out = None
            entries = [(r.module, r.function)] + list(self.ctx.extra_entries.get(idx, []))
            for mod, entry in entries:
                line = None
                for lib in self.config.libs:
                    if lib["module"] == mod and lib["entry"] == entry:
                        line = (lib.get("origin") or {}).get("startup_line")
                t = self.time_of(("script", line))
                a = self.actions[self.index[("script", line)]] if t else None
                if t is None or a.get("next_after") != "returned":
                    continue
                if (mod, entry) not in self._reach_cache:
                    self._reach_cache[(mod, entry)] = self._reach([(mod, entry)])
                if (module, fn) in self._reach_cache[(mod, entry)]:
                    out = union(out, {"from": t, "to": t, "parts": [f"{task}: startup script line {line}"]})
            return out
        if r.kind != "main":
            return self._created(idx, r, _seen)
        if akind == CORE:
            i = self.index.get(("core_start", r.actor))
        elif akind == APP:
            i = self.index.get(("script", (r.origin or {}).get("startup_line")))
        else:
            i = None
        if i is None:
            return None
        lo = 2 * i + 1
        whole = {"from": lo, "to": None, "parts": [f"{task}: whole task"]}
        sp = self.split(idx)
        if not sp or "miss" in sp:
            return whole
        ends = isinstance(self.actions[i].get("next_after"), dict)
        init = {"from": lo, "to": lo if ends else None, "parts": [f"{task}: before {sp['api']} at {sp['at']}"]}
        after = {"from": sp.get("after_from", lo), "to": None, "parts": [f"{task}: after {sp['api']} at {sp['at']}"]}
        if fn == r.function and module == r.module:
            if site is None:
                return union(init, after)
            k = _site_key(site)
            if k == sp["site"]:
                # the call that ends the start: only its effect that makes the state holds before the next action
                # starts; the rest of the call (a wait that follows, cfe_es_api.c:584-607) may go on after it
                if effect is not None and _makes(effect, sp.get("state")):
                    return init
                self.counts["split_call_events_on_both_sides"] += 1
                return union(init, after)
            return init if k < sp["site"] else after
        b, a = (module, fn) in sp["before"], (module, fn) in sp["after"]
        if b and a:
            return union(init, after)
        if b:
            # code that an unfollowed indirect call may reach is opened for every event (_widen), not here
            return init
        if a:
            return after
        return whole

    def _created(self, idx, r, _seen):
        """A child task or callback starts after the call that created it, and has no end."""
        _seen = set(_seen or ()) | {idx}
        o = r.origin or {}
        m = self.facts.modules.get(o.get("module"))
        call = m.api_calls.get(o.get("api_call")) if m else None
        if call is None:
            return None
        lo = None
        for j in sorted(self.ctx.reach.get((o["module"], call["caller"])) or []):
            if j in _seen or self.ctx.roots[j].actor != r.actor:
                continue
            p = self.in_root(j, o["module"], call["caller"], call.get("site"), _seen)
            if p is None:
                return None
            lo = p["from"] if lo is None else min(lo, p["from"])
        if lo is None:
            return None
        parts = [f"{r.task}: created by {o.get('api_call')}"]
        bound = self._without_actor_bound(o["module"], call["caller"])
        if bound is not False:
            # the creating function is also called by code that no task reaches (the start-up context's own code,
            # unreached code of a module): that call may come from that code's earliest place
            if bound is None:
                return None
            lo = min(lo, bound)
            parts.append(f"{r.task}: also created by code without an actor")
            self.counts["created_also_from_code_without_actor"] += 1
        t = self._indirect_from(o["module"], call["caller"])
        if t is not False:
            # the creating function may be called by an indirect call that the graph does not follow
            lo = min(lo, t)
            parts.append(f"{r.task}: also created through an indirect call that the graph does not follow")
            self.counts["created_also_by_unfollowed_indirect_calls"] += 1
        return {"from": lo, "to": None, "parts": parts}

    def _without_actor_bound(self, module, fn):
        """False when every chain of direct calls to (module, fn) comes from code that a root reaches; else the
        earliest time at which code without an actor on such a chain may run (None: not known). Unreached code of
        an application's own module runs from its startup-script line on (as in _of_tasks); other code without an
        actor from the first action of the start-up sequence on."""
        if self._callers is None:
            self._callers = {}
            for mname, m in self.facts.modules.items():
                for caller, calls in m.calls_by_caller.items():
                    for c in calls:
                        callee = c.get("callee")
                        if c.get("indirect") or not callee or self.model.api(callee):
                            continue
                        tgt = mname if callee in m.functions else (self.facts.defined_in.get(callee) or [None])[0]
                        if tgt is not None:
                            self._callers.setdefault((tgt, callee), set()).add((mname, caller))
        if (module, fn) in self._bound_cache:
            return self._bound_cache[(module, fn)]
        seen, stack, bounds = set(), [(module, fn)], []
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            if not self.ctx.reach.get(node):
                bounds.append(self._unreached_from(node[0]))
            stack.extend(self._callers.get(node, ()))
        out = False if not bounds else (None if None in bounds else min(bounds))
        self._bound_cache[(module, fn)] = out
        return out

    def _unreached_from(self, module):
        load = self._app_load_time(module)
        if load is not None:
            return load
        if self.config.module_role.get(module) == PLATFORM and self.actions:
            # the platform's own start-up code (the PSP's start function) runs from the first action on, before
            # the start-up sequence (design.md 4.1)
            return 1
        if self.seq_first is None or self.seq_first >= len(self.actions):
            return None
        return 2 * self.seq_first + 1

    def event_position(self, base, site=None, action=None, effect=None):
        """Start position of an event (base: the event's fields; action: the key of the start-up action of a
        model operation that is one; effect: the model effect of an API event)."""
        op = base.get("non_api_op")
        if action is not None:
            t = self.time_of(action)
            pos = {"from": t, "to": t, "parts": [self.actions[self.index[action]]["what"]]} if t else \
                unknown("the action is not in the start-up sequence")
        elif op:
            pos = self._performed_in(base)
        else:
            pos = self._of_tasks(base, site, effect)
        return pos


    def _of_tasks(self, base, site, effect=None):
        actor, tasks = base.get("actor"), base.get("tasks") or []
        if actor and not tasks and self.config.actor_kind(actor) == APP and \
                self.config.module_owner.get(base.get("module")) == actor:
            # code of an application's own module that no task of the analysis reaches: every task that can run it
            # (the application's tasks, a service task that calls a function the application registered) runs only
            # after the startup-script entry has loaded the module and created the main task
            i = self.index.get(("script", (self.config.apps[actor].origin or {}).get("startup_line")))
            if i is not None:
                return {"from": 2 * i + 1, "to": None,
                        "parts": [f"{actor}: code of its module that no task reaches"]}
        if not actor or not tasks:
            return unknown("no execution context")
        out = None
        for t in tasks:
            idx = self.ctx.root_keys.get((actor, t))
            p = self.in_root(idx, base.get("module"), base.get("function"), site, effect=effect) \
                if idx is not None else None
            if p is None:
                return unknown(f"no start position of task {t}")
            out = union(out, p)
        out, _applied = self._widen(base.get("module"), base.get("function"), out, actor)
        return out

    def _performed_in(self, base):
        fns = self.model.performed_in(base["non_api_op"])
        if not fns:
            return unknown("the model gives no place for this operation (performed_in)")
        out = None
        for fn in fns:
            for mod in self.facts.defined_in.get(fn) or []:
                for j in sorted(self.ctx.reach.get((mod, fn)) or []):
                    if self.ctx.roots[j].actor != base.get("actor"):
                        continue
                    p = self.in_root(j, mod, fn)
                    if p is None:
                        return unknown(f"no start position of task {self.ctx.roots[j].task}")
                    out = union(out, p)
                if out is not None and self.ctx.reach.get((mod, fn)):
                    out, _applied = self._widen(mod, fn, out, base.get("actor") or "code")
                    if out.get("from") is None:
                        return out
        return out or unknown("no task of the actor reaches the function of performed_in")

    def count_events(self, events):
        """Counts of run.json: events with and without a start position, and the kinds of their parts."""
        for ev in events:
            pos = ev.get("start_position") or unknown("no record")
            self._count(pos)
            parts = " ".join(pos.get("parts") or [])
            if ": also reached from code without an actor" in parts:
                self.counts["events_also_reached_from_code_without_actor"] += 1
            if ": may be called by an indirect call" in parts:
                self.counts["events_opened_by_unfollowed_indirect_calls"] += 1
                self.opened.append(f"{ev.get('id')}: {ev.get('module')}:{ev.get('function')}")

    def _count(self, pos):
        if pos.get("from") is None:
            d = self.counts["events"]["without_position"]
            d[pos.get("why_unknown")] = d.get(pos.get("why_unknown"), 0) + 1
            return
        self.counts["events"]["with_position"] += 1
        for p in pos["parts"]:
            k = part_kind(p)
            self.counts["events_by_part"][k] = self.counts["events_by_part"].get(k, 0) + 1

    def initial_state_from(self, rtype):
        """Time from which the initial state of a resource type holds (model holds_from), as recorded on events:
        None when the type has no holds_from."""
        hf = self.model.holds_from(rtype)
        if not hf:
            return None
        t = self.time_of(("step", hf.get("step"))) if hf.get("op") == self.seq_op else None
        out = {"op": hf.get("op"), "step": hf.get("step"), "time": t}
        if t is None:
            out["why_unknown"] = "the step is not in the start-up sequence"
        return out

    def to_json(self):
        return {"sequence_op": self.seq_op, "actions": self.actions, "wait_mode": self.wait_mode,
                "splits": {self.ctx.roots[i].task: ({k: v for k, v in s.items() if k not in ("before", "after")}
                                                    if s else None) for i, s in sorted(self.splits.items())},
                "counts": self.counts, "problems": self.problems, "opened_by_unfollowed_indirect_calls": self.opened,
                "assumed": list(ASSUMED)}


def _makes(effect, state):
    """True when a model effect makes state {resource, state} (post, or a post_if of that state)."""
    if not isinstance(state, dict) or getattr(effect, "resource", None) != state.get("resource"):
        return False
    st = state.get("state")
    return st in (effect.post or []) or any(p.get("state") == st for p in effect.post_if or [])


ASSUMED = (
    "in the entry function of a task, a call that comes later in the source than the call that ends the task's "
    "start runs after it, and an earlier one runs before it, when that call is not under a condition and not in a "
    "loop: the facts have no control-flow order (the same assumption as the platform start order, design.md 4.1)",
    "the core applications run on a system that is not stopped: ES stops the system when a core application does "
    "not reach RUNNING in time (start_order.on_timeout), so on every run that goes on the order holds",
    "code reached from a call site before the call that ends the start runs before it, code reached from a later "
    "site runs after it; code reached from both is placed on both sides",
    "the graph does not follow indirect calls (parameter follow_resolved_indirect_calls): code that an address-taken "
    "function reaches may run from the earliest indirect call that is not followed on, with no end (count "
    "events_opened_by_unfollowed_indirect_calls). Excluded are root entries whose address is taken only where the "
    "tool reads the root's start (count address_taken_entries_excluded), and code of an application's module runs "
    "only after its module is loaded",
    "code that code without an actor (the start-up context's own code, the platform's start code, unreached code) "
    "also reaches by direct calls may run from that code's earliest place on, with no end (count "
    "events_also_reached_from_code_without_actor)",
    "a task that a start-up action starts begins during that action: the action's effects are not ordered before "
    "the task's code (the record is finished after the task exists, cfe_es_apps.c:848-869)",
    "of the call that ends the start, only the effect that makes the awaited state is before the next action; its "
    "other effects (the wait that follows) are placed on both sides",
)
