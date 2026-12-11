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
from .order import StartOrder
from .params import make as make_params
from .commands import CommandCodes
from .transmits import SideTransmits
from .startup import (ENTRY_TYPES, load_manifest, load_modules_json, not_analysed_modules, parse_startup,
                      source_names)
from .util import sha256_file, write_json, write_jsonl
from .values import CAT_EMPTY, CATEGORIES, Alt, Evaluator, Vals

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
             "'may'.",
     "evidence_fields": ["resource.source", "resource.key_rows", "resource.source_images",
                         "resource.other_load_paths"],
     "counts": ["stats.events_with_other_load_paths"]},
    {"name": "member_extent_of_calls_to_other_modules",
     "text": "A call to a function of another module (cFE and OSAL APIs included) that receives the address of a "
             "member X of a variable is taken to reach only X, not the whole variable: for the extent of the "
             "writes the call may make through that address and for judging whether a function's address leaves "
             "the module. X is the member, at the top level of the innermost object (the variable or an element "
             "of one of its arrays), that contains the address; when the address is the start of the variable, "
             "the type the callee's parameter points to (from the build's debug information) must be the type of "
             "a member found at offset 0. Calls to functions of the same module are followed through their code. "
             "When the build has the callee's code and that code is seen to access, through the parameter, "
             "bytes outside X, the assumption is not applied and the call is counted as a violation. When the "
             "callee's code is in the build but cannot be summarised completely (a use of the pointer that "
             "cannot be placed, a length not known at the call, the pointer handed on), the rule "
             "member_extent.unsummarised_rule decides: not_applied (the default) does not apply the assumption. "
             "For the extent of writes, members of the variable whose addresses are kept in memory keep the "
             "writer of unknown extent (writes through such addresses are not indexed under the variable); when "
             "the module writes through a pointer moved by a byte distance (a pointer whose object is not known, "
             "or one read back from memory while such a moved pointer is stored there), the whole variable past "
             "the member keeps it (applied_kept_rest_moved_by_bytes); when "
             "such an address cannot be placed in a member the assumption is not applied to the writes. "
             "The assumption covers what the callee does through the address it receives, not through what "
             "it reads from X: the summary follows a pointer read from the received bytes, and any use of it "
             "other than a comparison, printing as an integer, or passing it to a function of the callee's module "
             "whose summary shows nothing done with it makes the summary incomplete; so does an integer at least "
             "as wide as a pointer read from them that is handed on (stored, passed, returned: it may be an "
             "address held as an integer). A callee with no code in the build, one that copies the received "
             "bytes out, or one that hands on bytes (8-bit values) read from them is not applied to when X may "
             "hold a pointer (its C type, or a pointer into the object kept in X); one that hands on a narrower "
             "integer or a floating value is not applied to when X may hold a pointer in a union (C's type rule "
             "lets such a value hold a pointer's bytes only there). A callee with no code in the build may keep "
             "the address for later use by its module: the assumption covers that use too (X only); when the "
             "model gives the bytes it touches through a size argument (extent_arg) and the call's size (an unsigned "
             "value) is larger than what X has from the last place the address may have, or is not known at the "
             "call, the assumption is not used. A pointer the callee keeps in a stack object of its own that "
             "stays in it (its address goes only to functions of the module whose summaries are complete and keep "
             "nothing) is followed through the reads that give it back. An address converted "
             "to an integer that is used only as a formatted argument of a printing function of the model "
             "(print_functions), formatted by an integer conversion of a constant format, touches no memory; "
             "so does one formatted that way by a format function of the model (format_functions, snprintf) into "
             "a stack object of the function that formats, when that buffer is only printed with %s or read by "
             "read_only_functions. Those conversions are counted with their sites, apart. A copy out of the "
             "received bytes of a length not known is taken as a copy of [0, message size) only when the model "
             "says so (message_size.copies_by_size) and the size field of the message is shown at the call to be "
             "set only by message_size.set_by calls with constant sizes (applied_with_message_size). When the "
             "bindings of indirect calls are decided "
             "again, the refusals made on the index set aside are kept in member_extent.discarded_pass.",
     "evidence_fields": ["member_extent.calls", "member_extent.violations", "member_extent.not_summarised",
                         "member_extent.calls[].print_only", "member_extent.print_only_conversions.sites",
                         "member_extent.calls[].format_only", "member_extent.formatted_conversions.sites",
                         "member_extent.calls[].message_size",
                         "member_extent.discarded_pass"],
     "counts": ["member_extent.applied", "member_extent.applied_callee_in_build",
                "member_extent.applied_over_unsummarised", "member_extent.applied_with_print_only_conversions",
                "member_extent.applied_with_formatted_conversions", "member_extent.formatted_conversions.count",
                "member_extent.applied_with_message_size",
                "member_extent.print_only_conversions.count", "member_extent.violated",
                "member_extent.not_applied", "member_extent.kept_unplaced_by_pointer_distance",
                "member_extent.applied_kept_rest_moved_by_bytes"]},
    {"name": "c_type_rule_for_reads_not_placed",
     "text": "C's type rule (C11 6.5p7; the build is -std=c99, and C99 6.5p7 is the same rule): the stored "
             "value of an object is read only through an lvalue of a "
             "compatible type or of a character type. So the bytes of a cell declared as a pointer (no union on "
             "the way) are read as an address only by a read of a pointer or of a character (8-bit integer) "
             "type. When the escape judgment of a function's address (design.md 3.12) meets a read at an address "
             "it cannot place (a read that steps by a byte index over a whole object is not placed within that "
             "object), a read whose every element is an integer of 16 bits or more or a floating value is "
             "taken not to read an address held in such a cell; a read of a pointer (also one through a pointer "
             "read back from memory), of a character, or of an "
             "aggregate or vector with such an element is still taken to read it, and so is any read of a cell "
             "that holds the address in another form (an integer it was stored as, a cell not declared as a "
             "pointer, a union, a place not known). Byte copies (memcpy, memmove, strncpy, loops of 8-bit reads "
             "and writes, aggregate copies) still carry addresses: a read is a load the compiler emitted for the "
             "source (the bitcode is built at -O0); the loads the extractor's own passes make from a memcpy or a "
             "structure copy, and a load that passes a structure in registers, are copies, not reads, and are "
             "counted apart (copies). Leaving out the load that passes a structure in registers follows how clang "
             "lowers a call for the x86-64 ABI, not a rule of C. Whether a cell is in a union is read from the variable's debug type. The "
             "rule is applied to reads the analysis does not place, also when a more precise analysis could "
             "place them (a pointer read from memory whose stored values are known addresses, a view laid over a "
             "variable against its declared type and read at a variable index); a read it places on the cell is "
             "still taken to read it. The width of a read is the width of the load the compiler "
             "emitted, except that a load of a bit-field's storage unit is taken as a character read whatever its "
             "width (a bit-field of a character type may be read through a 64-bit unit). A bit-field is found "
             "from the debug type of the pointer the load reads through (the variable or member it was read "
             "from); one read through a pointer cast in an expression is not found and counts by the width of "
             "the load. The ground of the rule is the C standard, not what a compiler does. The reads that "
             "relied on it are listed with their sites.",
     "evidence_fields": ["type_rule.sites", "type_rule.discarded_pass_sites", "type_rule.copy_sites",
                         "type_rule.discarded_pass_copy_sites"],
     "counts": ["type_rule.reads", "type_rule.discarded_pass_reads", "type_rule.copies",
                "type_rule.discarded_pass_copies"]},
    {"name": "closed_world_does_not_see_names_looked_up_at_run_time",
     "text": "The build's closed world treats an external symbol that no other module of the build defines or "
             "references, and that no string of the build or start-up script names, as internal to its module. "
             "Names a program looks up at run time from data that is not part of the build (for example symbol "
             "names given by ground commands and looked up with OS_SymbolLookup) are not seen: any external "
             "global or function could be reached that way. The analysis assumes it is not. The resolver's "
             "closed world for parameters rests on the same assumption.",
     "evidence_fields": ["closed_world.decided_by_it", "closed_world.named_by_strings"],
     "counts": ["closed_world.treated_as_internal", "closed_world.modules_known"]},
]


def member_extent_record(facts):
    """The member-extent assumption over the facts of every module (design.md 5): how often it was applied and
    refused, and the calls it was applied to (module, site, callee, argument, use, member)."""
    out = {"unit": "(call, argument, use, address alternative)", "unsummarised_rule": None, "applied": 0,
           "applied_callee_in_build": 0, "applied_over_unsummarised": 0, "applied_with_print_only_conversions": 0,
           "applied_with_message_size": 0,
           "applied_with_formatted_conversions": 0, "formatted_conversions": {"count": 0, "sites": []},
           "print_only_conversions": {"count": 0, "sites": []}, "violated": 0, "not_applied": {},
           "kept_unplaced_by_pointer_distance": 0, "applied_kept_rest_moved_by_bytes": 0,
           "calls": [], "violations": [], "not_summarised": [],
           # the index set aside when a module's bindings were decided again (design.md 3.12)
           "discarded_pass": {"modules": [], "address_escapes": {}, "not_applied": {}, "violations": [],
                              "not_summarised": []}}
    printed, formatted = set(), set()
    rules = set()
    for name, m in sorted(facts.modules.items()):
        me = m.params.get("member_extent") or {}
        if me.get("unsummarised_rule"):
            rules.add(me["unsummarised_rule"])
        for k in ("applied", "applied_callee_in_build", "applied_over_unsummarised",
                  "applied_with_print_only_conversions", "applied_with_message_size", "applied_with_formatted_conversions", "violated",
                  "kept_unplaced_by_pointer_distance", "applied_kept_rest_moved_by_bytes"):
            out[k] += me.get(k, 0)
        # conversions of the address to an integer that the callee only prints (design.md 5), relied on by the
        # applications
        for c in me.get("calls") or []:
            printed.update(c.get("print_only") or [])
            formatted.update(c.get("format_only") or [])
        for k, v in (me.get("not_applied") or {}).items():
            out["not_applied"][k] = out["not_applied"].get(k, 0) + v
        out["calls"] += [dict(c, module=name) for c in me.get("calls") or []]
        out["violations"] += [dict(c, module=name) for c in me.get("violations") or []]
        out["not_summarised"] += [dict(c, module=name) for c in me.get("not_summarised") or []]
        dp = me.get("discarded_pass")
        if dp is not None:
            od = out["discarded_pass"]
            od["modules"].append(name)
            od["address_escapes"].update({f"{name}:{f}": w for f, w in (dp.get("address_escapes") or {}).items()})
            for k, v in (dp.get("not_applied") or {}).items():
                od["not_applied"][k] = od["not_applied"].get(k, 0) + v
            od["violations"] += [dict(c, module=name) for c in dp.get("violations") or []]
            od["not_summarised"] += [dict(c, module=name) for c in dp.get("not_summarised") or []]
    out["discarded_pass"]["not_applied"] = dict(sorted(out["discarded_pass"]["not_applied"].items()))
    out["print_only_conversions"] = {"count": len(printed), "sites": sorted(printed)}
    out["formatted_conversions"] = {"count": len(formatted), "sites": sorted(formatted)}
    out["unsummarised_rule"] = ",".join(sorted(rules)) or None
    out["not_applied"] = dict(sorted(out["not_applied"].items()))
    return out


def type_rule_record(facts):
    """C's type rule for reads the escape judgment cannot place (design.md 5): the reads that relied on it, per
    module, in the decision on the index that is used and in the one on the index set aside; and the loads of
    such a type it did not cover because they are copies (copies, copy_sites)."""
    out = {"reads": 0, "sites": [], "copies": 0, "copy_sites": [], "discarded_pass_reads": 0,
           "discarded_pass_sites": [], "discarded_pass_copies": 0, "discarded_pass_copy_sites": []}
    for name, m in sorted(facts.modules.items()):
        tr = m.params.get("type_rule") or {}
        for k in ("reads", "copies", "discarded_pass_reads", "discarded_pass_copies"):
            out[k] += tr.get(k, 0)
        for k in ("sites", "copy_sites", "discarded_pass_sites", "discarded_pass_copy_sites"):
            out[k] += [f"{name}:{s}" for s in tr.get(k) or []]
    return out


def closed_world_record(facts):
    """The build's closed world as the extractor used it (design.md 3.12): modules that had the build's symbol
    list, external definitions treated as internal, and the names for which that decided something."""
    out = {"modules_known": 0, "modules_not_known": 0, "external_definitions": 0, "treated_as_internal": 0,
           "decided_by_it": [], "named_by_strings": []}
    for name, m in sorted(list(facts.modules.items()) + list(facts.tables.items())):
        cw = m.params.get("closed_world") or {}
        if not cw.get("known"):
            out["modules_not_known"] += 1
            continue
        out["modules_known"] += 1
        out["external_definitions"] += cw.get("external_definitions", 0)
        out["treated_as_internal"] += cw.get("treated_as_internal", 0)
        out["decided_by_it"] += [f"{name}:{n}" for n in cw.get("decided_by_it") or []]
        out["named_by_strings"] += [f"{name}:{n}" for n in cw.get("named_by_strings") or []]
    return out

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
        # the instances that steps of the start-up sequence need (design.md 3.14)
        self.step_pre_stats = {"events": 0, "entries_left_out": 0, "actions_without_key": 0}
        # {module name: names of its sources inside the bitcode}, from the manifest
        self.module_sources = module_sources or {}
        # start-up order (design.md 3.13): the place of every event in the start-up
        self.order = StartOrder(model, config, contexts, facts, params).build()
        # messages that service APIs send inside the call (design.md 3.14)
        self.tx = SideTransmits(model, facts, config, self.ev)
        # command codes of sent messages and the messages that trigger operations of the services (design.md 3.14)
        self.cc = CommandCodes(model, facts, config, contexts, self.ev)

    def start_position(self, base, rtype, site=None, action=None, effect=None):
        """The event's start position, with the time from which the initial state of its resource type holds when
        the model gives one (design.md 3.13)."""
        pos = dict(self.order.event_position(base, site, action, effect))
        frm = self.order.initial_state_from(rtype)
        if frm is not None:
            pos["initial_state_from"] = frm
        return pos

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
                        extra["start_position"] = self.start_position(base, effect.resource, call.get("site"),
                                                                      effect=effect)
                        first = len(self.events)
                        self.emit(base, effect, vals, extra, (m, call, effect, actor))
                        if effect.op == "send":
                            self.set_code(self.cc.at_send(m, call, effect, actor), first)
                    self.side_transmit_events(m, call, actor, cid, app, actor_kind, layer, tasks, reason)

    def side_transmit_events(self, m, call, actor, cid, app, actor_kind, layer, tasks, reason):
        """One send event per message that the called API sends inside the call (model side_effects with
        sent_in, design.md 3.14), in the task of the caller: the actor and the place are those of the call. The
        message ID is the key of the transmit call of the service function in the build."""
        made = False
        for i, se in self.model.transmit_side_effects(call["api"]):
            effect = self.model.side_effect(call["api"], i)
            if effect is None:
                continue
            vals, ids = self.tx.message_keys(call["api"], i, se)
            if vals is None:
                continue
            made = True
            base = {"id": f"{cid}+tx{i}", "call": call["id"], "app": app, "actor": actor, "actor_kind": actor_kind,
                    "layer": layer, "module": m.name, "function": call["caller"], "tasks": tasks,
                    "context_reason": reason}
            if actor_kind == PLATFORM:
                base["runs_before_actors"] = bool(tasks) and set(tasks) <= self.ctx.tasks_before_actors()
            extra = {"op": effect.op, "api": call["api"], "effect": effect.label, "when": effect.when,
                     "cond": call.get("guards") or [], "in_loop": bool(call.get("in_loop")),
                     # the result of the call does not show the result of the transmit made inside it
                     "result": None, "loc": _loc(call.get("site")),
                     "transmit": {"message": se.get("message"), "sent_in": se["sent_in"].get("function"),
                                  "transmit_calls": ids, "requires": se.get("requires")}}
            loop = loop_record(call, effect)
            if loop:
                extra["loop"] = loop
            extra["call_paths"] = self.ge.call_paths(m, call["caller"])
            extra["start_position"] = self.start_position(base, effect.resource, call.get("site"), effect=effect)
            first = len(self.events)
            self.emit(base, effect, vals, extra, (m, call, effect, actor))
            self.tx.counts["events"] += len(self.events) - first
            # the code of the message is that of the transmit call in the service function
            self.set_code(self.cc.merge([self.cc.at_send(m2, c2, self.model.effects(c2["api"])[0], None)
                                         for m2, c2 in self.tx.transmits.get(se["sent_in"].get("function")) or []]),
                          first)
            for e in self.events[first:]:
                k = str(e["resource"]["key"])
                self.tx.counts["message_ids"][k] = self.tx.counts["message_ids"].get(k, 0) + 1
        if made:
            self.tx.counts["calls_with_side_effect_transmits"] += 1

    def set_code(self, rec, first):
        """The command code record of the send events from index `first` on (design.md 3.14)."""
        if rec is None:
            return
        for e in self.events[first:]:
            r = rec
            if "by_message_id" in rec:
                # a code per message ID from the rows of a table: the event's own ID gives its codes
                key = str(e["resource"].get("key"))
                r = {k: v for k, v in rec.items()
                     if k not in ("by_message_id", "values_of_other_writes", "message_ids_with_unresolved_code")}
                if key in rec["by_message_id"]:
                    r["values"] = sorted(set(rec["by_message_id"][key]) | set(rec["values_of_other_writes"])) or None
                    r["rows_joined"] = True
                if key in (rec.get("message_ids_with_unresolved_code") or []) and r.get("resolution") != "unknown":
                    # the code of a row that gives this ID is not known: it may be any code
                    r["resolution"] = "unknown"
                    r["why_unknown"] = "the code of a row of the table that gives this message ID is not resolved"
            e["resource"]["command_code"] = r
            self.cc.count(r, 1)

    def trigger_events(self):
        """One event per message ID that may trigger a command-triggered operation of a service (model
        trigger_message, design.md 3.14): the operation needs the command message sent. The command code is the
        constant that the dispatch compares before the call of the operation's performed_in function; the message IDs
        are those that the tasks of the actor that reach that function receive. Operations whose code or IDs are not
        read from the build give no event; why is in run.json."""
        for name, (_rtype, op) in sorted(self.model.non_api_ops.items()):
            if not self.model.trigger_message(name):
                continue
            actor = op.get("actor") if isinstance(op.get("actor"), str) and IDENT.match(op.get("actor")) else None
            effect = self.model.trigger_effect(name)
            fns = self.model.performed_in(name)
            rec = {"read": False}
            if actor is None:
                rec["why"] = f"actor {op.get('actor')!r} is not one service"
            elif effect is None:
                rec["why"] = "the model gives no command_code.trigger"
            elif not fns:
                rec["why"] = "the model gives no performed_in function"
            if rec.get("why"):
                self.cc.note_trigger(name, rec)
                continue
            codes, why = self.cc.trigger_code(fns)
            tasks = self.cc.trigger_tasks(actor, fns)
            if codes is None:
                rec["why"] = why
            elif not tasks:
                rec["why"] = "no task of the actor reaches the performed_in function"
            if rec.get("why"):
                self.cc.note_trigger(name, rec)
                continue
            keys, ids = [], []
            for e in self.events:
                if e.get("actor") == actor and e.get("op") == "receive" and \
                        (e.get("resource") or {}).get("type") == effect.resource and \
                        (e["resource"].get("key") is not None) and set(e.get("tasks") or []) & tasks:
                    if e["resource"]["key"] not in keys:
                        keys.append(e["resource"]["key"])
                    ids.append(e["id"])
            if not keys:
                rec["why"] = "the tasks that reach the performed_in function receive no message with a resolved ID"
                self.cc.note_trigger(name, rec)
                continue
            v = Vals()
            for k in keys:
                v.add(Alt(k, len(keys) > 1, f"received by {', '.join(sorted(tasks))} ({', '.join(ids[:6])})"))
            base = {"id": f"model:{name}+trigger", "call": None, "app": actor, "actor": actor,
                    "actor_kind": self.actor_kind(actor), "layer": "core-service", "module": None, "function": None,
                    "tasks": sorted(tasks), "context_reason": None}
            extra = {"op": effect.op, "api": None, "non_api_op": name, "effect": effect.label,
                     "when": op.get("trigger"), "cond": [], "in_loop": False, "result": None, "loc": None,
                     "start_position": self.start_position(dict(base, non_api_op=name), effect.resource)}
            first = len(self.events)
            self.emit(base, effect, v, extra)
            code = {"values": codes, "resolution": "must" if len(codes) == 1 else "may",
                    "rule": "compared_before_performed_in"}
            for e in self.events[first:]:
                e["resource"]["command_code"] = code
            n = len(self.events) - first
            self.cc.counts["trigger_events"] += n
            self.cc.note_trigger(name, {"read": True, "codes": codes, "message_ids": keys, "events": n})

    def non_api_events(self):
        """Events of the model's non-API operations whose key is a field of a startup-script entry
        or a constant (machine-readable keys only)."""
        for name, (rtype, op) in sorted(self.model.non_api_ops.items()):
            effects = self.model.non_api_effects(name)
            kinds = {e.key["kind"] for e in effects}
            actor = op.get("actor") if isinstance(op.get("actor"), str) and IDENT.match(op.get("actor")) else None
            if not kinds & {"script_field", "const", "core_entry_field", "steps"}:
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
            elif "steps" in kinds:
                # one event per step of the operation (design.md 3.13: es_main_start raises the system state)
                entries = [{"step": st} for st in self.model.steps(name)]
            else:
                entries = [None]
            for e in entries:
                for effect in effects:
                    kf = effect.key
                    v = Vals()
                    if kf["kind"] == "script_field":
                        tok = e["tokens"][kf["index"]] if e and kf["index"] < len(e["tokens"]) else None
                        if tok:
                            v.add(Alt(tok, False, f"startup script line {e['line']}"))
                        else:
                            v.why("unsupported pattern", f"startup entry has no field {kf['index']}")
                    elif kf["kind"] == "const":
                        v.add(Alt(str(kf["value"]), False, "constant of the model"))
                    elif kf["kind"] == "core_entry_field" and e and "core" in e:
                        if kf.get("field") == "Name":
                            v.add(Alt(e["core"].name, False, f"core object table entry {e['core'].name}"))
                        else:
                            v.why("unsupported pattern", f"core object table field {kf.get('field')}")
                    elif kf["kind"] == "steps" and e and "step" in e:
                        v.add(Alt(str(e["step"]["key"]), False, f"step {e['step']['key']} of {name}"))
                    else:
                        self.non_api_skipped.append({"non_api_op": name, "effect": effect.label,
                                                     "why": "key is not machine-readable"})
                        continue
                    if e and "core" in e:
                        eid, action = f"core:{e['core'].name}:{name}", ("core_start", e["core"].name)
                    elif e and "step" in e:
                        eid, action = f"step:{e['step']['key']}:{name}", ("step", e["step"]["key"])
                    else:
                        eid = f"startup:{e['line']}:{name}" if e else f"model:{name}"
                        action = ("script", e["line"]) if e else None
                    base = {"id": eid + (f"+also{effect.index - 1}" if effect.index else ""),
                            "call": None, "app": actor, "actor": actor, "actor_kind": self.actor_kind(actor),
                            "layer": "core-service", "module": None, "function": None, "tasks": tasks,
                            "context_reason": None if tasks else "context of the operation not named by the model"}
                    if e and "line" in e:
                        loc = {"file": "startup script", "line": e["line"]}
                    elif e and "core" in e:
                        loc = {"file": "core object table", "line": None, "entry": (e["core"].origin or {}).get("global")}
                    elif e and "step" in e:
                        loc = {"file": "start-up sequence", "line": None, "step": e["step"]["key"]}
                    else:
                        loc = None
                    extra = {"op": effect.op, "api": None, "non_api_op": name, "effect": effect.label,
                             "when": e["step"].get("when") if e and "step" in e and not effect.index else effect.when,
                             "cond": [], "in_loop": False, "result": None, "loc": loc,
                             "start_position": self.start_position(dict(base, non_api_op=name), effect.resource,
                                                                   action=action)}
                    self.emit(base, effect, v, extra)

    def created_before_step(self, step, rtype):
        """[(key, text of the action)] of the instances of rtype that the actions of the start-up sequence before
        step `step` create (design.md 3.14). The actions and their order are read from the build (core object table,
        startup script); the key of each is the key form of its operation's effect on rtype that has a `post`.
        Startup-script entries without a module in the build are counted and left out, as for their own events."""
        i = self.order.index.get(("step", step))
        out = []
        if i is None:
            return out
        for a in self.order.actions[self.order.seq_first:i]:
            op = a.get("op")
            if not op:
                continue
            for eff in self.model.non_api_effects(op):
                if eff.resource != rtype or not eff.post:
                    continue
                kf = eff.key
                if kf["kind"] == "core_entry_field" and kf.get("field") == "Name" and a.get("core"):
                    out.append((a["core"], a["what"]))
                elif kf["kind"] == "script_field" and a.get("line") is not None:
                    e = next((x for x in self.config.entries if x["line"] == a["line"]), None)
                    tok = e["tokens"][kf["index"]] if e and kf["index"] < len(e["tokens"]) else None
                    if e is None or not e.get("valid") or not e.get("module") or not tok:
                        self.step_pre_stats["entries_left_out"] += 1
                        continue
                    out.append((tok, a["what"]))
                else:
                    self.step_pre_stats["actions_without_key"] += 1
        return out

    def step_pre_events(self):
        """One event per instance that a step of the start-up sequence needs before it is taken (model
        steps[].pre, design.md 3.14): the step uses the state of every instance created before it. The actor is the
        operation's; the position is the step's."""
        name = self.order.seq_op
        if not name:
            return
        for k in self.model.steps_with_pre(name):
            effect = self.model.step_pre(name, k)
            _t, op = self.model.non_api_ops[name]
            actor = op.get("actor") if isinstance(op.get("actor"), str) and IDENT.match(op.get("actor")) else None
            if effect is None or effect.key.get("kind") != "created_before_step" or actor is None:
                self.non_api_skipped.append({"non_api_op": name, "effect": f"steps[{k}].pre",
                                             "why": "key is not machine-readable"})
                continue
            for key, what in self.created_before_step(k, effect.resource):
                v = Vals()
                v.add(Alt(key, False, f"created by start-up action: {what}"))
                base = {"id": f"step:{k}:{name}+pre:{key}", "call": None, "app": actor, "actor": actor,
                        "actor_kind": self.actor_kind(actor), "layer": "core-service", "module": None,
                        "function": None, "tasks": [f"{actor}:startup"], "context_reason": None}
                extra = {"op": effect.op, "api": None, "non_api_op": name, "effect": effect.label,
                         "when": effect.when, "cond": [], "in_loop": False, "result": None,
                         "loc": {"file": "start-up sequence", "line": None, "step": k},
                         "start_position": self.start_position(dict(base, non_api_op=name), effect.resource,
                                                               action=("step", k))}
                self.emit(base, effect, v, extra)
                self.step_pre_stats["events"] += 1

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
        self.step_pre_events()
        self.trigger_events()
        self.activities()
        self.order.count_events(self.events)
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
    write_json(os.path.join(outdir, "contexts.json"), {"configuration": config.to_json(), "contexts": ctx.summary(),
                                                       "start_order": p4.order.to_json()})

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
        "member_extent": member_extent_record(facts),
        "closed_world": closed_world_record(facts),
        "type_rule": type_rule_record(facts),
        "bound_hits": {"pass4": p4.ev.stats["pass4_bound_hits"], "extractor_total": total,
                       "extractor_per_module": per_module},
        "extractor_params": facts.extractor_params(),
        "side_effect_transmits": p4.tx.to_json(),
        "command_codes": p4.cc.to_json(),
        "start_order": {"counts": p4.order.counts, "problems": p4.order.problems,
                        "actions": len(p4.order.actions), "wait_mode": p4.order.wait_mode,
                        "step_pre": p4.step_pre_stats},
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
