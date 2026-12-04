"""Pass 4: identity resolution. Combines the facts of all modules with the mission
configuration and writes events.jsonl (design.md 3.7)."""

import os
import re
import time

from . import VERSION
from .config import APP, CORE, PLATFORM, IDENT, build_config
from .contexts import Contexts
from .facts import FactsSet, clean_file
from .guards import NO_GUARDS, STATUSES, GuardEvaluator, chain_vars
from .model import Model
from .params import make as make_params
from .startup import (ENTRY_TYPES, load_manifest, load_modules_json, not_analysed_modules, parse_startup,
                      source_names)
from .util import sha256_file, write_json, write_jsonl
from .values import CAT_EMPTY, CATEGORIES, Evaluator, Vals

LAYER_OF_ROLE = {APP: "user-app", CORE: "core-service"}


def _loc(site):
    site = site or {}
    return {"file": clean_file(site.get("file")), "line": site.get("line")}


def _reasons_text(reasons):
    return "; ".join(f"{c}: {d}" for c, d in reasons) if reasons else None


def _rows_without_key(vals, shown):
    """(rows without key, zero values read) for an event whose key lost zero or empty alternatives.

    The rows are those that the dropped alternatives were read from. When nothing else about the key is
    unresolved they are rows without a key: they name no resource and give no event of their own (no key is
    made up for them). When the key is unresolved for another reason as well (a table that could not be told
    apart from others, a run-time value), the tool does not know that the rows are rows of the key: they are
    recorded as zero values that were read, and nothing is said about what they name."""
    if not vals.empty_rows or not vals.counts.get("zero_alternatives_dropped"):
        return None, None
    rows = [_row_text(src, idx) for src, idx in vals.empty_rows]
    rec = {"count": len(rows), "rows": rows[:shown]}
    return (None, rec) if vals.reasons else (rec, None)


def _row_text(src, idx):
    return f"{src}[{']['.join(str(i) for i in idx)}]"


def _key_rows(vals, value, shown):
    """Record of the rows of a table image or of an initializer that a key value was read from."""
    d = vals.rows.get((type(value).__name__, value))
    if not d:
        return None
    rows = sorted(_row_text(src, idx) for src, idx in d)
    return {"count": len(rows), "rows": rows[:shown]}


IMAGE_SOURCE = "default table image "

# Assumptions every run rests on (design.md 5). They are written to run.json; the counts that show where they
# were used are in run.json stats.
ASSUMPTIONS = [
    {"name": "table_contents_are_the_default_image",
     "text": "A value read from a table is read from the table's default image (the CFE_TBL_FileDef object of "
             "the same table name): the load of that file is taken to succeed, and the table is taken not to be "
             "loaded again later (from another file, from an address, by a command). Values read this way are "
             "'may'. A table without a default image whose contents the program writes through its address has "
             "those writes as its contents.",
     "evidence_fields": ["resource.source", "resource.key_rows", "resource.source_images",
                         "resource.other_load_paths"],
     "counts": ["stats.events_with_other_load_paths", "stats.tables_without_default_image_filled_by_program"]},
]

# name of a loop counter in the facts (design.md 3.10): <function>:iv<header block>:<start>:<step>
LOOP_COUNTER = re.compile(r"^(.+):iv(\d+):(-?\d+):(-?\d+)$")


def counter_name(var):
    """A variable name without the mark of an extension (:z, :s)."""
    return var[:-2] if isinstance(var, str) and var.endswith((":z", ":s")) else var


def loop_record(call, effect):
    """What the facts show about the loops around a call that is in a loop (design.md 3.11).

    enclosing:            the header blocks of the loops around the call, innermost first (the facts' `loops`).
                          Absent when the facts do not list them (facts written before the field existed).
    counters:             guards of the call that test a loop counter of one of those loops, with the value the
                          counter is compared with (`bound` is null when that value is not a constant).
    counters_of_other_loops: guards of the call that test a counter of a loop that is not around the call (a
                          loop that ended before the call). They say nothing about a repetition of the call.
    key_index_variables:  the index variables on the path of the key argument, reached without going through
                          memory.
    Without `enclosing` every tested counter is listed under `counters`: which of them belong to a loop
    around the call is then not known."""
    if not call.get("in_loop"):
        return None
    fn = call.get("caller")
    enclosing = call.get("loops")
    enclosing = [b for b in enclosing if isinstance(b, int)] if isinstance(enclosing, list) and enclosing else None
    counters, others = [], []
    for g in call.get("guards") or []:
        for var_key, other in (("lvar", "rhs"), ("rvar", "lhs")):
            var = counter_name(g.get(var_key))
            m = LOOP_COUNTER.match(var) if isinstance(var, str) else None
            if not m:
                continue
            o = g.get(other)
            bound = o.get("s", o.get("v")) if isinstance(o, dict) and o.get("k") == "int" else None
            rec = {"var": var, "header": int(m.group(2)), "op": g.get("op"), "taken": g.get("taken"),
                   "bound": bound, "side": "lhs" if var_key == "lvar" else "rhs", "site": _loc(g.get("site"))}
            if enclosing is None or (m.group(1) == fn and rec["header"] in enclosing):
                counters.append(rec)
            else:
                others.append(rec)
    kf = effect.key
    kav = next((a.get("value") for a in call.get("args") or [] if a.get("index") == kf.get("index")), None) \
        if kf.get("kind") == "arg" else None
    kvars = sorted({counter_name(v) for v in chain_vars(kav)}) if kav is not None else []
    out = {"counters": counters, "key_index_variables": kvars}
    if enclosing is not None:
        out["enclosing"] = enclosing
        if others:
            out["counters_of_other_loops"] = others
    return out


class Pass4:
    def __init__(self, model, facts, config, contexts, params, module_sources=None):
        self.model = model
        self.facts = facts
        self.config = config
        self.ctx = contexts
        self.params = params
        self.ev = Evaluator(facts, config, contexts, model, params)
        self.ge = GuardEvaluator(self.ev, params)
        self.pending = []  # (module, call, effect, actor, [events]) whose activity is computed after the keys
        self.events = []
        self.unresolved = []
        self.apis_not_in_model = {}
        self.non_api_skipped = []
        # {module name: names of its sources inside the bitcode}, from the manifest
        self.module_sources = module_sources or {}

    def source_images(self, texts):
        """The table images that source texts ("default table image <table>", with or without a row) name:
        table name, module of the image, object and the source files of that module. This is what ties a key
        or a guard value to a file of the mission configuration."""
        out, seen = [], set()
        for t in texts:
            if not isinstance(t, str) or not t.startswith(IMAGE_SOURCE):
                continue
            table = t[len(IMAGE_SOURCE):].split("[", 1)[0]
            for img in self.ev.images.get(table) or []:
                if (table, img["module"]) in seen:
                    continue
                seen.add((table, img["module"]))
                out.append({"table": table, "module": img["module"], "object": img["object"],
                            "files": list(self.module_sources.get(img["module"]) or [])})
        return out

    def other_load_paths(self, base, images):
        """Loads from an address of the tables whose default images a key was read from (evidence for the
        assumption that a table holds its default image; design.md 5)."""
        m = self.facts.modules.get(base.get("module"))
        if m is None:
            return []
        out = []
        for img in images:
            for rec in self.ev.other_load_paths(m, img["table"], base.get("actor")):
                r = dict(rec, table=img["table"])
                if r not in out:
                    out.append(r)
        if out:
            self.ev.stats["events_with_other_load_paths"] = self.ev.stats.get("events_with_other_load_paths", 0) + 1
        return out

    def actor_kind(self, actor):
        return self.config.actor_kind(actor) if actor else None

    def emit(self, base, effect, vals, extra, origin=None):
        first = len(self.events)
        self._emit(base, effect, vals, extra)
        if origin is None:
            for ev in self.events[first:]:
                ev["activity"] = dict(NO_GUARDS)
        else:
            self.pending.append(origin + (self.events[first:],))

    def _emit(self, base, effect, vals, extra):
        alts = vals.list()
        res = vals.resolution()
        keys = [a.value for a in alts]
        partial = _reasons_text(vals.reasons) if alts else None
        without, zero_read = _rows_without_key(vals, self.params["guard_values_shown"])
        if not alts:
            reasons = list(vals.reasons)
            dropped = vals.counts.get("zero_alternatives_dropped", 0)
            if not reasons and dropped:
                # nothing was unresolved: the key has values, and each of them is empty or zero
                reasons = [(CAT_EMPTY, "every key alternative is the empty string or zero "
                                       "(dropped by drop_zero_alternatives)")]
            elif not reasons:
                reasons = [("unsupported pattern", "no key value")]
            ev = dict(base)
            ev["id"] = base["id"]
            empty = reasons[0][0] == CAT_EMPTY
            # the count is of distinct values (the empty string is one value however many rows have it)
            suffix = f": {dropped} distinct value(s) dropped" + (f", in {without['count']} row(s)" if without else "")
            ev["resource"] = {"type": effect.resource, "key": None, "resolution": "unknown", "source": None,
                              "alts": [], "why_unknown": _reasons_text(reasons) + (suffix if empty else ""),
                              "reasons": [{"category": c, "detail": d} for c, d in (reasons if empty else vals.reasons)]}
            if dropped:
                ev["resource"]["counts"] = dict(vals.counts)
            if without:
                ev["resource"]["rows_without_key"] = without
                images = self.source_images(without["rows"])
                if images:
                    ev["resource"]["source_images"] = images
            if zero_read:
                ev["resource"]["zero_values_read"] = zero_read
            ev.update(extra)
            self.events.append(ev)
            self.unresolved.append({"event": ev["id"], "api": base.get("api"), "non_api_op": base.get("non_api_op"),
                                    "module": base.get("module"), "function": base.get("function"),
                                    "effect": base.get("effect"), "type": effect.resource,
                                    "reasons": [{"category": c, "detail": d} for c, d in reasons]})
            return
        for j, a in enumerate(alts):
            ev = dict(base)
            ev["id"] = base["id"] + (f"/k{j}" if len(alts) > 1 else "")
            ev["resource"] = {"type": effect.resource, "key": a.value, "resolution": res, "source": a.source,
                              "alts": keys if len(keys) > 1 else [], "why_unknown": None}
            if partial:
                ev["resource"]["unresolved_parts"] = partial
            if vals.counts:
                ev["resource"]["counts"] = dict(vals.counts)
            if without:
                ev["resource"]["rows_without_key"] = without
            if zero_read:
                ev["resource"]["zero_values_read"] = zero_read
            krows = _key_rows(vals, a.value, self.params["guard_values_shown"])
            if krows:
                ev["resource"]["key_rows"] = krows
            images = self.source_images([a.source] + (krows["rows"] if krows else [])
                                        + (without["rows"] if without else []))
            if images:
                ev["resource"]["source_images"] = images
                others = self.other_load_paths(base, images)
                if others:
                    ev["resource"]["other_load_paths"] = others
            ev.update(extra)
            self.events.append(ev)

    def api_events(self):
        follow = set(self.params["follow_module_roles"])
        for mname, m in sorted(self.facts.modules.items()):
            role = self.config.module_role.get(mname)
            for call in m.api_calls.values():
                if not self.model.api(call["api"]):
                    self.apis_not_in_model[call["api"]] = self.apis_not_in_model.get(call["api"], 0) + 1
                    continue
                for actor, tasks, reason in self.ctx.attributions(mname, call["caller"]):
                    if actor:
                        app = actor
                    elif role == CORE:
                        app = self.config.module_owner.get(mname)
                    else:
                        app = None
                    cid = call["id"] + (f"@{actor}" if actor and role in follow else "")
                    actor_kind = self.actor_kind(actor)
                    layer = PLATFORM if actor_kind == PLATFORM else LAYER_OF_ROLE.get(role, "library")
                    for effect in self.model.effects(call["api"]):
                        vals = self.ev.effect_keys(m, call, effect, actor)
                        base = {
                            "id": cid + (f"+also{effect.index - 1}" if effect.index else ""),
                            "call": call["id"], "app": app, "actor": actor,
                            "actor_kind": actor_kind, "layer": layer, "module": mname,
                            "function": call["caller"], "tasks": tasks, "context_reason": reason,
                        }
                        if actor_kind == PLATFORM:
                            # design.md 4.1: every task of the event is a platform start-up task that ends before
                            # the cFE main function is called
                            base["runs_before_actors"] = bool(tasks) and set(tasks) <= self.ctx.tasks_before_actors()
                        extra = {
                            "op": effect.op, "api": call["api"], "effect": effect.label,
                            "when": effect.when, "cond": call.get("guards") or [],
                            "in_loop": bool(call.get("in_loop")), "result": call.get("result"),
                            "loc": _loc(call.get("site")),
                        }
                        loop = loop_record(call, effect)
                        if loop:
                            extra["loop"] = loop
                        extra["call_paths"] = self.ge.call_paths(m, call["caller"])
                        self.emit(base, effect, vals, extra, (m, call, effect, actor))

    def non_api_events(self):
        """Events of the model's non-API operations whose key is a field of a startup-script entry
        or a constant (machine-readable keys only)."""
        for name, (rtype, op) in sorted(self.model.non_api_ops.items()):
            effects = self.model.non_api_effects(name)
            kinds = {e.key["kind"] for e in effects}
            actor = op.get("actor") if isinstance(op.get("actor"), str) and IDENT.match(op.get("actor")) else None
            if not kinds & {"script_field", "const", "core_entry_field"}:
                self.non_api_skipped.append({"non_api_op": name, "why": "key is not machine-readable"})
                continue
            if actor is None:
                self.non_api_skipped.append({"non_api_op": name, "why": f"actor {op.get('actor')!r}"})
                continue
            runs_in = str(op.get("runs_in") or "")
            if "start-up" in runs_in:
                tasks = [f"{actor}:startup"]
            elif runs_in == "service task":
                tasks = [f"{actor}:main"]
            else:
                tasks = []
            trigger = str(op.get("trigger") or "")
            types = [t for t in ENTRY_TYPES if t in trigger]
            if "script_field" in kinds:
                entries = [e for e in self.config.entries if e["valid"] and e.get("module")
                           and (not types or e["type"] in types)]
            elif "core_entry_field" in kinds:
                # core object table entries with a TaskMain (config: CFE_<X>_ModuleEntry initializers)
                entries = [{"core": c} for _n, c in sorted(self.config.cores.items())]
            else:
                entries = [None]
            for e in entries:
                for effect in effects:
                    kf = effect.key
                    v = Vals()
                    if kf["kind"] == "script_field":
                        tok = e["tokens"][kf["index"]] if e and kf["index"] < len(e["tokens"]) else None
                        if tok:
                            from .values import Alt
                            v.add(Alt(tok, False, f"startup script line {e['line']}"))
                        else:
                            v.why("unsupported pattern", f"startup entry has no field {kf['index']}")
                    elif kf["kind"] == "const":
                        from .values import Alt
                        v.add(Alt(str(kf["value"]), False, "constant of the model"))
                    elif kf["kind"] == "core_entry_field" and e and "core" in e:
                        from .values import Alt
                        if kf.get("field") == "Name":
                            v.add(Alt(e["core"].name, False, f"core object table entry {e['core'].name}"))
                        else:
                            v.why("unsupported pattern", f"core object table field {kf.get('field')}")
                    else:
                        self.non_api_skipped.append({"non_api_op": name, "effect": effect.label,
                                                     "why": "key is not machine-readable"})
                        continue
                    if e and "core" in e:
                        eid = f"core:{e['core'].name}:{name}"
                    else:
                        eid = f"startup:{e['line']}:{name}" if e else f"model:{name}"
                    base = {"id": eid + (f"+also{effect.index - 1}" if effect.index else ""),
                            "call": None, "app": actor, "actor": actor, "actor_kind": self.actor_kind(actor),
                            "layer": "core-service", "module": None, "function": None, "tasks": tasks,
                            "context_reason": None if tasks else "context of the operation not named by the model"}
                    extra = {"op": effect.op, "api": None, "non_api_op": name, "effect": effect.label,
                             "when": effect.when, "cond": [], "in_loop": False, "result": None,
                             "loc": ({"file": "startup script", "line": e["line"]} if e and "line" in e
                                     else {"file": "core object table", "line": None,
                                           "entry": (e["core"].origin or {}).get("global")} if e else None)}
                    self.emit(base, effect, v, extra)

    def activities(self):
        """Activity of every API event (design.md 3.10). Runs after all keys are resolved, with counters of its
        own, so that the key resolution and its counts do not depend on it."""
        key_stats = self.ev.stats
        self.ev.stats = {"pass4_bound_hits": {"max_alts": 0, "max_depth": 0}, "extractor_cuts_seen": 0,
                         "closed_world_parameters": 0, "table_rows_skipped": 0, "zero_alternatives_dropped": 0}
        try:
            for m, call, effect, actor, events in self.pending:
                keys = [e["resource"]["key"] for e in events if e["resource"]["key"] is not None]
                acts = self.ge.activities(m, call, effect, actor, keys, len(events))
                for e in events:
                    e["activity"] = acts.get(e["resource"]["key"]) or acts.get(None) or dict(NO_GUARDS)
                    # how many events rest on each counted rule (the per-guard counters count a guard once,
                    # without pinned rows)
                    names = set()
                    act = e["activity"]
                    for g in (act.get("guards") or []) + ((act.get("callers") or {}).get("guards") or []):
                        names |= set(g.get("counts") or {})
                    tally = self.ge.stats.setdefault("events_by_counted_rule", {})
                    for n in sorted(names):
                        tally[n] = tally.get(n, 0) + 1
        finally:
            self.activity_evaluator_stats = self.ev.stats
            self.ev.stats = key_stats

    def run(self):
        self.api_events()
        self.non_api_events()
        self.activities()
        return self


def run_resolve(model_dir, facts_dir, modules_path, startup_path, outdir, params_override=None):
    t0 = time.time()
    params = make_params(params_override)
    model = Model.load(model_dir)
    facts = FactsSet.load(facts_dir)
    modules_json = load_modules_json(modules_path)
    entries = parse_startup(startup_path)
    manifest = load_manifest(modules_path)
    config = build_config(entries, modules_json, facts, model, params, not_analysed_modules(manifest))
    ctx = Contexts(facts, config, model, params).build()
    module_sources = {}
    for name, m in modules_json.items():
        names = source_names(manifest, m)
        module_sources[name] = names
        if m.get("kind") == "table":
            module_sources.setdefault("tables/" + name, names)
    p4 = Pass4(model, facts, config, ctx, params, module_sources).run()

    os.makedirs(outdir, exist_ok=True)
    write_jsonl(os.path.join(outdir, "events.jsonl"), p4.events)

    by_reason, by_detail = {c: 0 for c in CATEGORIES}, {}
    for u in p4.unresolved:
        for r in u["reasons"][:1]:
            by_reason[r["category"]] = by_reason.get(r["category"], 0) + 1
        for r in u["reasons"]:
            d = by_detail.setdefault(r["category"], {})
            d[r["detail"]] = d.get(r["detail"], 0) + 1
    partial = {}
    for e in p4.events:
        if e["resource"].get("unresolved_parts"):
            for part in e["resource"]["unresolved_parts"].split("; "):
                cat = part.split(":", 1)[0]
                partial[cat] = partial.get(cat, 0) + 1
    unresolved = {
        "unresolved_keys": len(p4.unresolved),
        "by_reason": by_reason,
        "by_reason_detail": {c: dict(sorted(d.items(), key=lambda kv: -kv[1])) for c, d in by_detail.items()},
        "partially_resolved_parts": partial,
        "keys": p4.unresolved,
        "apis_not_in_model": dict(sorted(p4.apis_not_in_model.items())),
        "non_api_ops_skipped": p4.non_api_skipped,
        "configuration_problems": config.problems,
        "modules_not_analysed": config.not_analysed,
        "context_problems": ctx.problems,
        "table_image_problems": p4.ev.image_problems,
    }
    write_json(os.path.join(outdir, "unresolved.json"), unresolved)
    write_json(os.path.join(outdir, "contexts.json"), {"configuration": config.to_json(), "contexts": ctx.summary()})

    total, per_module = facts.bound_hits()
    run = {
        "pass": 4, "tool": {"name": "resdep", "version": VERSION},
        "inputs": {
            "model": {"dir": os.path.abspath(model_dir), "files": {f: sha256_file(os.path.join(model_dir, f))
                                                                  for f in model.files}},
            "facts": {"dir": os.path.abspath(facts_dir), "modules": len(facts.modules), "tables": len(facts.tables)},
            "modules_json": {"path": os.path.abspath(modules_path), "sha256": sha256_file(modules_path)},
            "startup": {"path": os.path.abspath(startup_path), "sha256": sha256_file(startup_path)},
        },
        "params": params,
        "assumptions": ASSUMPTIONS,
        "bound_hits": {"pass4": p4.ev.stats["pass4_bound_hits"], "extractor_total": total,
                       "extractor_per_module": per_module},
        "extractor_params": facts.extractor_params(),
        "stats": dict(p4.ev.stats, contexts=ctx.stats, events=len(p4.events),
                      unresolved_keys=len(p4.unresolved), table_images=sum(len(v) for v in p4.ev.images.values())),
        "seconds": round(time.time() - t0, 2),
    }
    by_status = {s: 0 for s in STATUSES}
    for e in p4.events:
        st = (e.get("activity") or {}).get("status")
        by_status[st] = by_status.get(st, 0) + 1
    run["activity"] = dict(p4.ge.stats, events_by_status=by_status, evaluator=p4.activity_evaluator_stats)
    write_json(os.path.join(outdir, "run.json"), run)
    res = {"events": len(p4.events), "unresolved_keys": len(p4.unresolved), "apps": len(config.apps),
           "core_services": len(config.cores), "roots": len(ctx.roots), "outdir": outdir}
    return res
