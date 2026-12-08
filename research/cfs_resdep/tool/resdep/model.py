"""API semantic model: loading, validation and the extractor's API list (design.md 3.2, 3.6)."""

import glob
import os
import re

import yaml

from .util import ResdepError

BUFFER_ARGS = ("dst", "src", "default", "dst_size", "src_size")
KNOWN_ROLES = ("key", "out", "fn", "val")
KNOWN_VIA = ("handle", "location")
# Operation vocabulary of the model files (model/README.md, design.md 3.6).
KNOWN_OPS = ("register", "acquire", "create", "remove", "query", "send", "receive",
             "bind", "use", "update", "control")
# Execution contexts that a function argument may run in (header comment of the model files).
KNOWN_RUNS_IN = ("new task", "caller task", "service task", "timer context")
NORMALIZE_FIELDS = ("app", "value")
EVIDENCE_RE = re.compile(r"^[^\s:]+:\d+(-\d+)?$")
# Start-up order (design.md 3.13): where the order of repeated actions comes from (read from the build by the tool),
# how one action ends before the next one starts, and the kinds of application of a post_if argument range.
ORDER_FROM = ("core object table", "startup script")
NEXT_AFTER = ("created", "returned")
EARLY_INIT = ("first",)
APP_KINDS = ("core", "app")


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a mapping key written twice."""


def _construct_mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            hashable = key in seen
        except TypeError:
            hashable = False
        if hashable:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark)
        try:
            seen.add(key)
        except TypeError:
            pass
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


class Effect:
    """One effect of an API call or of a non-API operation on one resource type.

    index 0 is the entry itself; index i > 0 is also[i-1].
    """

    def __init__(self, name, index, spec, resource, op, key, owner_spec, label=None, when=None):
        self.name = name
        self.index = index
        self.spec = spec
        self.resource = resource
        self.op = op
        self.key = key
        self.owner_spec = owner_spec
        self.pre = list(spec.get("pre") or [])
        self.post = list(spec.get("post") or [])
        self.removes = list(spec.get("removes") or [])
        self.pre_absent = list(spec.get("pre_absent") or [])
        self.post_if = [p for p in (spec.get("post_if") or []) if isinstance(p, dict)]
        self.on_unmet_pre = spec.get("on_unmet_pre") or {}
        self.unmet_pre_tolerated = spec.get("unmet_pre_tolerated")
        self.when = spec.get("when") if index else None
        if when is not None:
            self.when = when
        self._label = label

    @property
    def label(self):
        if self._label is not None:
            return self._label
        return "api" if self.index == 0 else f"also[{self.index - 1}]"

    def provides(self):
        """States this effect may create: post, and post_if with their conditions."""
        out = [(s, None) for s in self.post]
        for p in self.post_if:
            if p.get("state") and p["state"] not in self.post:
                out.append((p["state"], p.get("when")))
        return out

    def tolerated(self, state):
        """True when the model marks an unmet `state` as a normal outcome of this effect."""
        entry = self.on_unmet_pre.get(state) if isinstance(self.on_unmet_pre, dict) else None
        if isinstance(entry, dict) and "tolerated" in entry:
            return bool(entry["tolerated"])
        if self.unmet_pre_tolerated is not None:
            return bool(self.unmet_pre_tolerated)
        return None


CONST_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def key_form(form, args_by_index=None):
    """Normalise a key form of the model to a dict with field 'kind'.

    A bare scalar that is one identifier (such as CFE_TBL) is a constant key; any other bare text
    describes the key in words and is not machine-readable.
    """
    if form is None:
        return {"kind": "none"}
    if isinstance(form, dict):
        if "arg" in form:
            idx = form["arg"]
            spec = (args_by_index or {}).get(idx, {})
            via = form.get("via")
            normalize = form.get("normalize")
            if via is None and normalize is None:
                via, normalize = spec.get("via"), spec.get("normalize")
            return {"kind": "arg", "index": idx, "normalize": normalize, "via": via}
        if "const" in form:
            return {"kind": "const", "value": form["const"]}
        if form.get("caller"):
            return {"kind": "caller"}
        if "script_field" in form:
            return {"kind": "script_field", "index": form["script_field"]}
        if "core_entry_field" in form:
            return {"kind": "core_entry_field", "field": form["core_entry_field"]}
        if form.get("from_steps") == "key":
            return {"kind": "steps"}
        if form.get("created_before_step") is True:
            # every key of the resource type that the actions of the start-up sequence before the step create
            # (design.md 3.14): read from the build by the tool
            return {"kind": "created_before_step"}
        if "through_link" in form:
            return {"kind": "link", "link": form["through_link"], "of_arg": form.get("of_arg")}
        return {"kind": "text", "text": str(form)}
    if isinstance(form, (str, int)) and CONST_KEY.match(str(form)):
        return {"kind": "const", "value": form}
    return {"kind": "text", "text": str(form)}


def if_arg_ok(ia, arg_indexes):
    """Form of a post_if argument range: {index: an argument, core|app: {min: int, max: int not below min}}."""
    if not isinstance(ia, dict) or ia.get("index") not in arg_indexes:
        return False
    kinds = [k for k in ia if k != "index"]
    if not kinds or any(k not in APP_KINDS for k in kinds):
        return False
    for k in kinds:
        r = ia[k]
        if not isinstance(r, dict) or type(r.get("min")) is not int or \
                ("max" in r and (type(r["max"]) is not int or r["max"] < r["min"])):
            return False
    return True


class Model:
    def __init__(self, path):
        self.path = path
        self.files = []
        self.meta = {}
        self.resource_types = {}
        self.apis = {}
        self.value_wrappers = {}
        self.buffer_transforms = {}
        self.print_functions = {}
        self.format_functions = {}     # functions that format into a buffer (design.md 5, G3)
        self.read_only_functions = {}  # functions that only read the strings they get (design.md 5, G3)
        self.message_size = None  # (file, spec): the size field of a message header (design.md 5)
        self.command_code = None  # (file, spec): the function code of a command message (design.md 3.14)
        self.messages = {}
        # functions of a service that transmit inside API calls and that the model leaves out (design.md 3.14)
        self.transmits_not_modelled = {}
        self.non_api_ops = {}
        self.codes = {}
        self.errors = []
        self.warnings = []
        self.where = {}

    # ------------------------------------------------------------------ loading

    @classmethod
    def load(cls, path, strict=True):
        m = cls(path)
        if not os.path.isdir(path):
            raise ResdepError(f"model directory not found: {path}")
        files = sorted(glob.glob(os.path.join(path, "*.yaml")) + glob.glob(os.path.join(path, "*.yml")))
        if not files:
            raise ResdepError(f"{path}: no YAML files")
        for f in files:
            m._load_file(f)
        if strict and m.errors:
            raise ResdepError("model has errors (run 'resdep model check'):\n  " + "\n  ".join(m.errors[:20]))
        return m

    def _load_file(self, f):
        base = os.path.basename(f)
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = yaml.load(fh, Loader=_UniqueKeyLoader)
        except yaml.YAMLError as e:
            self.errors.append(f"{base}: YAML error: {e}")
            return
        if data is None:
            self.warnings.append(f"{base}: empty file")
            return
        if not isinstance(data, dict):
            self.errors.append(f"{base}: top level must be a mapping")
            return
        self.files.append(base)
        self.meta[base] = data.get("meta")
        for section, store in (("resource_types", self.resource_types), ("apis", self.apis),
                               ("value_wrappers", self.value_wrappers), ("buffer_transforms", self.buffer_transforms),
                               ("print_functions", self.print_functions), ("messages", self.messages),
                               ("format_functions", self.format_functions),
                               ("read_only_functions", self.read_only_functions),
                               ("transmits_not_modelled", self.transmits_not_modelled)):
            block = data.get(section) or {}
            if not isinstance(block, dict):
                self.errors.append(f"{base}: '{section}' must be a mapping")
                continue
            for name, spec in block.items():
                if name in store:
                    self.errors.append(f"{base}: {section}.{name} is also defined in {self.where[(section, name)]}")
                    continue
                store[name] = spec
                self.where[(section, name)] = base
        if data.get("command_code") is not None:
            if self.command_code is not None:
                self.errors.append(f"{base}: command_code is also defined in {self.command_code[0]}")
            else:
                self.command_code = (base, data["command_code"])
        if data.get("message_size") is not None:
            if self.message_size is not None:
                self.errors.append(f"{base}: message_size is also defined in {self.message_size[0]}")
            else:
                self.message_size = (base, data["message_size"])
        for t, rt in (data.get("resource_types") or {}).items():
            if isinstance(rt, dict):
                for n, op in (rt.get("non_api_ops") or {}).items():
                    if n in self.non_api_ops:
                        self.errors.append(f"{base}: non_api_ops.{n} is also defined for type {self.non_api_ops[n][0]}")
                        continue
                    self.non_api_ops[n] = (t, op)
                    self.where[("non_api_ops", n)] = base
        for n, op in (data.get("non_api_ops") or {}).items():
            if isinstance(op, dict) and n not in self.non_api_ops:
                self.non_api_ops[n] = (op.get("resource"), op)
                self.where[("non_api_ops", n)] = base
        codes = data.get("codes") or {}
        if isinstance(codes, dict):
            for n, v in codes.items():
                val = v.get("value") if isinstance(v, dict) else v
                if isinstance(val, int):
                    self.codes[n] = val

    # ------------------------------------------------------------------ queries

    def api(self, name):
        return self.apis.get(name)

    def states(self, rtype):
        rt = self.resource_types.get(rtype)
        if not isinstance(rt, dict):
            return []
        return list(rt.get("states") or [])

    def args_by_index(self, api):
        spec = self.apis.get(api) or {}
        return {a.get("index"): a for a in (spec.get("args") or []) if isinstance(a, dict)}

    def primary_key(self, api):
        """Key form of the entry itself."""
        spec = self.apis.get(api) or {}
        resource = spec.get("resource")
        for a in spec.get("args") or []:
            if isinstance(a, dict) and a.get("role") == "key" and a.get("resource") in (None, resource):
                return {"kind": "arg", "index": a.get("index"), "normalize": a.get("normalize"), "via": a.get("via")}
        if spec.get("key_from") == "caller":
            return {"kind": "caller"}
        if "key_const" in spec:
            return {"kind": "const", "value": spec["key_const"]}
        return {"kind": "none"}

    def effects(self, api):
        spec = self.apis.get(api)
        if not isinstance(spec, dict):
            return []
        out = [Effect(api, 0, spec, spec.get("resource"), spec.get("op"), self.primary_key(api), spec)]
        abi = self.args_by_index(api)
        for i, al in enumerate(spec.get("also") or []):
            if not isinstance(al, dict):
                continue
            out.append(Effect(api, i + 1, al, al.get("resource"), al.get("op"), key_form(al.get("key"), abi), spec))
        return out

    def non_api_effects(self, name):
        t, spec = self.non_api_ops.get(name, (None, None))
        if not isinstance(spec, dict):
            return []
        out = [Effect(name, 0, spec, t, spec.get("op"), key_form(spec.get("key")), spec)]
        for i, al in enumerate(spec.get("also") or []):
            if isinstance(al, dict):
                out.append(Effect(name, i + 1, al, al.get("resource"), al.get("op"), key_form(al.get("key")), spec))
        return out

    # ------------------------------------------------------------------ side-effect transmits (design.md 3.14)

    def transmit_side_effects(self, api):
        """[(i, side effect)] of an API: the transmits made inside the call (kind transmit with `sent_in`, not
        deferred to an operation of the service)."""
        spec = self.apis.get(api) or {}
        out = []
        for i, se in enumerate(spec.get("side_effects") or []):
            if isinstance(se, dict) and se.get("kind") == "transmit" and isinstance(se.get("sent_in"), dict) \
                    and not se.get("deferred"):
                out.append((i, se))
        return out

    def transmitting_api(self, se):
        """The model API that makes the transmit of a side effect (its message's `api`), or None."""
        msg = self.messages.get(se.get("message")) if isinstance(se, dict) else None
        api = msg.get("api") if isinstance(msg, dict) else None
        spec = self.apis.get(api) if api else None
        return api if isinstance(spec, dict) and spec.get("op") == "send" else None

    def side_effect(self, api, i):
        """The effect of side effect i of an API, a transmit made inside the call: the states of the transmitting
        API's own effect (a send needs a subscription and makes the message published). When the side effect
        `requires` states of another resource, the publication is conditional (post_if with the side effect's
        `when`). None when side effect i is not such a transmit."""
        se = dict(self.transmit_side_effects(api)).get(i)
        tapi = self.transmitting_api(se) if se else None
        if tapi is None:
            return None
        base = self.effects(tapi)[0]
        when = se.get("when")
        spec = {"pre": list(base.pre), "removes": list(base.removes), "on_unmet_pre": base.on_unmet_pre,
                "unmet_pre_tolerated": base.unmet_pre_tolerated}
        if se.get("requires"):
            spec["post"], spec["post_if"] = [], [{"state": s, "when": when} for s in base.post]
        else:
            spec["post"] = list(base.post)
        return Effect(api, 0, spec, base.resource, base.op,
                      {"kind": "side_effect", "sent_in": se["sent_in"].get("function")}, base.owner_spec,
                      label=f"side_effects[{i}]", when=when)

    def transmits_not_made(self, api):
        """{function: entry} of an API: functions that its code reaches but that make no transmit for it."""
        spec = self.apis.get(api) or {}
        return {t.get("function"): t for t in spec.get("transmits_not_made") or []
                if isinstance(t, dict) and isinstance(t.get("function"), str)}

    def send_apis(self):
        """Model APIs whose own effect sends a message (the transmit calls): op send on the resource type of the
        APIs that the model's messages name (a give of an OSAL semaphore or a put to a queue is not a message)."""
        rtypes = {(self.apis.get(m.get("api")) or {}).get("resource") for m in self.messages.values()
                  if isinstance(m, dict) and isinstance(self.apis.get(m.get("api")), dict)}
        return sorted(n for n, s in self.apis.items()
                      if isinstance(s, dict) and s.get("op") == "send" and s.get("resource") in rtypes)

    def code_functions(self, kind):
        """{function: spec} of command_code.<kind> (set_by, cleared_by, read_by) whose argument indexes are given."""
        spec = self.command_code[1] if self.command_code else None
        out = {}
        for n, x in ((spec or {}).get(kind) or {}).items() if isinstance(spec, dict) else []:
            if isinstance(x, dict) and type(x.get("message_arg")) is int and \
                    (kind == "cleared_by" or type(x.get("code_arg")) is int):
                out[n] = x
        return out

    def trigger_spec(self):
        """command_code.trigger: what a command-triggered operation needs (resource, pre, tolerated), or None."""
        spec = self.command_code[1] if self.command_code else None
        tr = spec.get("trigger") if isinstance(spec, dict) else None
        if not isinstance(tr, dict) or tr.get("resource") not in self.resource_types or not tr.get("pre"):
            return None
        return tr

    def trigger_message(self, name):
        """The trigger_message of a non-API operation ({} when it has none)."""
        _t, op = self.non_api_ops.get(name, (None, None))
        tm = op.get("trigger_message") if isinstance(op, dict) else None
        return tm if isinstance(tm, dict) else {}

    def trigger_effect(self, name):
        """The effect of the message that triggers a non-API operation (design.md 3.14): it needs the message sent
        (command_code.trigger). None when the operation has no trigger_message or the model no trigger."""
        tr = self.trigger_spec()
        if tr is None or not self.trigger_message(name):
            return None
        spec = {"pre": list(tr["pre"]), "on_unmet_pre": {s: {"tolerated": bool(tr.get("tolerated"))} for s in tr["pre"]},
                "evidence": tr.get("evidence")}
        _t, op = self.non_api_ops[name]
        return Effect(name, 0, spec, tr["resource"], "receive", {"kind": "trigger"}, op, label="trigger_message")

    def fn_args(self, api):
        """[(index, runs_in, arg spec)] for the function-pointer arguments of an API."""
        return [(a.get("index"), a.get("runs_in"), a) for a in (self.apis.get(api, {}) or {}).get("args") or []
                if isinstance(a, dict) and a.get("role") == "fn"]

    def binds(self, api):
        spec = self.apis.get(api) or {}
        b = spec.get("binds")
        if isinstance(b, dict) and "location_arg" in b and "key_arg" in b:
            return b["location_arg"], b["key_arg"]
        return None

    def initial_instances(self, rtype):
        rt = self.resource_types.get(rtype) or {}
        ist = rt.get("initial_state") or {}
        out = []
        for inst in (ist.get("instances") or []) if isinstance(ist, dict) else []:
            if isinstance(inst, dict) and "key" in inst:
                out.append((inst["key"], list(inst.get("states") or [])))
        return out

    def scoped_by(self, rtype):
        """(resource type, states) when the model says that these states of rtype exist per key of another
        resource type as well (a subscription is a destination of one pipe); None otherwise."""
        rt = self.resource_types.get(rtype) or {}
        sc = rt.get("scoped_by") if isinstance(rt, dict) else None
        if not isinstance(sc, dict) or not sc.get("resource"):
            return None
        return sc["resource"], set(sc.get("states") or [])

    def is_singleton(self, rtype):
        """True when the type has exactly one instance: its key is a constant (the state of a service itself)."""
        rt = self.resource_types.get(rtype) or {}
        return isinstance(rt, dict) and key_form(rt.get("key")).get("kind") == "const"

    def initial_state_declared(self, rtype):
        rt = self.resource_types.get(rtype)
        return isinstance(rt, dict) and isinstance(rt.get("initial_state"), dict)

    def removed_by(self, rtype, state):
        rt = self.resource_types.get(rtype) or {}
        so = (rt.get("state_ops") or {}).get(state) or {}
        return list(so.get("removed_by") or []) if isinstance(so, dict) else []

    # ------------------------------------------------------------------ start-up order (design.md 3.13)

    def start_sequence(self):
        """(name, items) of the one non-API operation whose `sequence` gives the program order of the start-up
        context; (None, None) when the model has none or more than one."""
        found = [(n, op["sequence"]) for n, (_t, op) in sorted(self.non_api_ops.items())
                 if isinstance(op, dict) and isinstance(op.get("sequence"), list)]
        return found[0] if len(found) == 1 else (None, None)

    def start_order(self, name):
        """The `start_order` of a non-API operation ({} when it has none)."""
        _t, op = self.non_api_ops.get(name, (None, None))
        so = op.get("start_order") if isinstance(op, dict) else None
        return so if isinstance(so, dict) else {}

    def steps(self, name):
        """The steps of a non-API operation that have a key (a step told in words has none)."""
        _t, op = self.non_api_ops.get(name, (None, None))
        st = op.get("steps") if isinstance(op, dict) else None
        return [x for x in st or [] if isinstance(x, dict) and "key" in x] if isinstance(st, list) else []

    def step_pre(self, name, key):
        """The effect of the `pre` of step `key` of a non-API operation (design.md 3.14): what the step needs before it
        is taken. None when the step has none."""
        st = next((x for x in self.steps(name) if str(x["key"]) == str(key)), None)
        pre = st.get("pre") if st else None
        if not isinstance(pre, dict):
            return None
        spec = {"pre": pre.get("states") or [], "on_unmet_pre": pre.get("on_unmet_pre") or {},
                "evidence": pre.get("evidence")}
        return Effect(name, 0, spec, pre.get("resource"), pre.get("op"), key_form(pre.get("key")), pre,
                      label=f"steps[{st['key']}].pre", when=st.get("when"))

    def steps_with_pre(self, name):
        """Keys of the steps of a non-API operation that have a `pre`."""
        return [x["key"] for x in self.steps(name) if isinstance(x.get("pre"), dict)]

    def performed_in(self, name):
        """Functions that carry out a non-API operation (performed_in), in the order the model gives them."""
        _t, op = self.non_api_ops.get(name, (None, None))
        pin = op.get("performed_in") if isinstance(op, dict) else None
        out = []
        for spec in pin if isinstance(pin, list) else [pin] if pin is not None else []:
            fn = spec.get("function") if isinstance(spec, dict) else None
            if isinstance(fn, str):
                out.append(fn)
        return out

    def holds_from(self, rtype):
        """{op, step} from which the initial state of a resource type holds; None: from the start."""
        rt = self.resource_types.get(rtype) or {}
        ist = rt.get("initial_state") if isinstance(rt, dict) else None
        hf = ist.get("holds_from") if isinstance(ist, dict) else None
        return {"op": hf.get("op"), "step": hf.get("step")} if isinstance(hf, dict) else None

    # ------------------------------------------------------------------ API list (design.md 3.2)

    def api_list(self):
        out = {}
        for name in sorted(self.apis):
            spec = self.apis[name]
            args = []
            for a in sorted((a for a in spec.get("args") or [] if isinstance(a, dict)), key=lambda a: a.get("index", 0)):
                item = {"index": a.get("index"), "role": a.get("role")}
                if a.get("via"):
                    item["via"] = a["via"]
                if a.get("extent_arg") is not None:
                    item["extent_arg"] = a["extent_arg"]
                args.append(item)
            out[name] = {"args": args}
        if self.buffer_transforms:
            out["buffer_transforms"] = {
                name: {k: spec[k] for k in BUFFER_ARGS} for name, spec in self.buffer_transforms.items()
            }
        # message and log printing functions: the extractor's reach summaries take an address converted to an
        # integer that is only formatted by one of them as touching no memory (design.md 5)
        if self.print_functions:
            out["print_functions"] = {name: {"format": spec["format"]}
                                      for name, spec in sorted(self.print_functions.items())}
        # functions that format into a buffer and functions that only read strings (design.md 5)
        if self.format_functions:
            out["format_functions"] = {n: {k: s[k] for k in ("destination", "size", "format")}
                                       for n, s in sorted(self.format_functions.items())}
        if self.read_only_functions:
            out["read_only_functions"] = {n: {"args": list(s["args"])}
                                          for n, s in sorted(self.read_only_functions.items())}
        # the functions that set the command code of a message: their calls are listed with the values of the message
        # and code arguments (design.md 3.14)
        setters = self.code_functions("set_by")
        if setters:
            out["recorded_calls"] = {n: {"args": sorted({x["message_arg"], x["code_arg"]})}
                                     for n, x in sorted(setters.items())}
        # the size field of a message header, its setters and the functions that copy as many bytes of a message
        # as it gives: the extractor uses them at a call where the size is shown (design.md 5)
        if self.message_size is not None:
            ms = self.message_size[1]
            out["message_size"] = {
                "field_offset": ms["field"]["offset"], "field_bytes": ms["field"]["bytes"],
                "size_offset": ms["size_offset"], "field_max": ms["field_max"],
                "set_by": {n: {"message_arg": s["message_arg"], "size_arg": s["size_arg"]}
                           for n, s in sorted((ms.get("set_by") or {}).items())},
                "copies_by_size": {n: {"message_arg": s["message_arg"], "reads_only": bool(s.get("reads_only")),
                                       "sites": list(s.get("sites") or [])}
                                   for n, s in sorted((ms.get("copies_by_size") or {}).items())}}
        return out

    # ------------------------------------------------------------------ validation

    def check(self):
        """Validate the structure; fills self.errors and self.warnings. Returns the error count."""
        E, W = self.errors, self.warnings

        def where(section, name):
            return f"{self.where.get((section, name), '?')}: {section}.{name}"

        def states_ok(rtype, states, ctx):
            declared = self.states(rtype)
            for s in states:
                if s not in declared:
                    E.append(f"{ctx}: state '{s}' is not declared for resource type '{rtype}' (states: {declared})")

        def evidence_ok(spec, ctx, required=True):
            ev = spec.get("evidence") if isinstance(spec, dict) else None
            if not ev:
                (E if required else W).append(f"{ctx}: no evidence")
                return
            if not isinstance(ev, list):
                E.append(f"{ctx}: evidence must be a list")
                return
            for e in ev:
                if not isinstance(e, str) or not EVIDENCE_RE.match(e.strip()):
                    W.append(f"{ctx}: evidence entry {e!r} is not 'file:line' or 'file:first-last'")

        def effect_states_ok(spec, rtype, ctx):
            for fld in ("pre", "post", "removes", "pre_absent"):
                v = spec.get(fld)
                if v is None:
                    continue
                if not isinstance(v, list):
                    E.append(f"{ctx}: '{fld}' must be a list")
                    continue
                states_ok(rtype, v, f"{ctx}.{fld}")
            for p in spec.get("post_if") or []:
                if isinstance(p, dict):
                    states_ok(rtype, [p.get("state")], f"{ctx}.post_if")
            for fld in ("on_unmet_pre", "on_present"):
                v = spec.get(fld)
                if isinstance(v, dict):
                    states_ok(rtype, [k for k in v if k not in ("evidence", "notes")], f"{ctx}.{fld}")
            oup = spec.get("on_unmet_pre")
            if isinstance(oup, dict):
                pre = spec.get("pre") or []
                for k in oup:
                    if k not in ("evidence", "notes") and k not in pre:
                        W.append(f"{ctx}.on_unmet_pre: state '{k}' is not in pre {pre}")

        for name, rt in self.resource_types.items():
            ctx = where("resource_types", name)
            if not isinstance(rt, dict):
                E.append(f"{ctx}: must be a mapping")
                continue
            if not isinstance(rt.get("states"), list):
                E.append(f"{ctx}: missing list 'states'")
                continue
            if not (rt.get("key_evidence") or rt.get("evidence") or
                    any(isinstance(v, dict) and v.get("evidence") for v in (rt.get("state_ops") or {}).values())):
                E.append(f"{ctx}: no evidence (key_evidence, evidence or state_ops.*.evidence)")
            for s in (rt.get("state_ops") or {}):
                if s not in rt["states"]:
                    E.append(f"{ctx}.state_ops: state '{s}' is not declared")
            for so_name, so in (rt.get("state_ops") or {}).items():
                if isinstance(so, dict):
                    for n in (so.get("created_by") or []) + (so.get("removed_by") or []):
                        if n not in self.apis and n not in self.non_api_ops:
                            W.append(f"{ctx}.state_ops.{so_name}: '{n}' is neither an API nor a non_api_op")
            for inst_key, inst_states in self.initial_instances(name):
                states_ok(name, inst_states, f"{ctx}.initial_state.instances[{inst_key}]")
            hf = (rt.get("initial_state") or {}).get("holds_from") if isinstance(rt.get("initial_state"), dict) \
                else None
            if hf is not None:
                if not isinstance(hf, dict) or hf.get("op") not in self.non_api_ops or \
                        hf.get("step") not in [x["key"] for x in self.steps(hf.get("op"))]:
                    E.append(f"{ctx}.initial_state.holds_from: needs op (a non_api_op) and one of its step keys")
                else:
                    evidence_ok(hf, f"{ctx}.initial_state.holds_from")
            sc = rt.get("scoped_by")
            if sc is not None:
                if not isinstance(sc, dict) or sc.get("resource") not in self.resource_types:
                    E.append(f"{ctx}.scoped_by: 'resource' must name a declared resource type")
                else:
                    states_ok(name, sc.get("states") or [], f"{ctx}.scoped_by.states")
                    evidence_ok(sc, f"{ctx}.scoped_by")

        for name, (rtype, op) in self.non_api_ops.items():
            ctx = where("non_api_ops", name)
            if not isinstance(op, dict):
                E.append(f"{ctx}: must be a mapping")
                continue
            self._check_start_order(name, op, ctx, evidence_ok)
            tm = op.get("trigger_message")
            if tm is not None and not (isinstance(tm, dict) and all(
                    isinstance(tm.get(k), dict) and isinstance(tm[k].get("macro"), str) for k in ("msgid", "command_code"))):
                E.append(f"{ctx}: trigger_message needs msgid and command_code, each {{macro: M}}")
            if op.get("op") is not None and op["op"] not in KNOWN_OPS:
                E.append(f"{ctx}: unknown op '{op['op']}' (known: {', '.join(KNOWN_OPS)})")
            if not op.get("actor"):
                W.append(f"{ctx}: no actor")
            evidence_ok(op, ctx)
            effect_states_ok(op, rtype, ctx)
            for i, al in enumerate(op.get("also") or []):
                if isinstance(al, dict) and al.get("resource") in self.resource_types:
                    effect_states_ok(al, al["resource"], f"{ctx}.also[{i}]")

        for name, spec in self.apis.items():
            ctx = where("apis", name)
            if not isinstance(spec, dict):
                E.append(f"{ctx}: must be a mapping")
                continue
            missing = [f for f in ("resource", "op", "args", "pre", "post", "evidence") if f not in spec]
            if missing:
                E.append(f"{ctx}: missing field(s) {', '.join(missing)}")
            rtype = spec.get("resource")
            if rtype is not None and rtype not in self.resource_types:
                E.append(f"{ctx}: resource type '{rtype}' is not declared")
            if spec.get("op") is not None and spec.get("op") not in KNOWN_OPS:
                E.append(f"{ctx}: unknown op '{spec.get('op')}' (known: {', '.join(KNOWN_OPS)})")
            evidence_ok(spec, ctx)
            args = spec.get("args")
            if args is not None and not isinstance(args, list):
                E.append(f"{ctx}: 'args' must be a list")
                args = []
            seen_idx = set()
            for a in args or []:
                if not isinstance(a, dict):
                    E.append(f"{ctx}: argument entry must be a mapping: {a!r}")
                    continue
                actx = f"{ctx}.args[{a.get('index')}]"
                if not isinstance(a.get("index"), int):
                    E.append(f"{actx}: 'index' must be an integer")
                elif a["index"] in seen_idx:
                    E.append(f"{actx}: index used twice")
                else:
                    seen_idx.add(a["index"])
                if a.get("role") not in KNOWN_ROLES:
                    E.append(f"{actx}: unknown role '{a.get('role')}' (known: {', '.join(KNOWN_ROLES)})")
                if a.get("via") is not None and a["via"] not in KNOWN_VIA:
                    E.append(f"{actx}: unknown via '{a['via']}' (known: {', '.join(KNOWN_VIA)})")
                if a.get("resource") is not None and a["resource"] not in self.resource_types:
                    E.append(f"{actx}: resource type '{a['resource']}' is not declared")
                if a.get("role") == "key" and not a.get("normalize") and not a.get("via"):
                    E.append(f"{actx}: key argument needs 'normalize' or 'via'")
                if a.get("normalize") is not None:
                    fields = re.findall(r"\{([^}]*)\}", str(a["normalize"]))
                    bad = [f for f in fields if f not in NORMALIZE_FIELDS]
                    if bad or "value" not in fields:
                        E.append(f"{actx}: normalize '{a['normalize']}' must use {{value}} and may use {{app}} only")
                if a.get("role") == "fn":
                    if a.get("runs_in") not in KNOWN_RUNS_IN:
                        E.append(f"{actx}: role fn needs runs_in in {KNOWN_RUNS_IN}, found {a.get('runs_in')!r}")
            # extent_arg: the bytes the function touches through a pointer argument are [0, value of the argument
            # extent_arg) (design.md 5, member extent: a call to a function with no code in the build whose size is
            # larger than the member is not under the assumption)
            by_index = {a.get("index"): a for a in args or [] if isinstance(a, dict)}
            for a in args or []:
                if not isinstance(a, dict) or "extent_arg" not in a:
                    continue
                actx = f"{ctx}.args[{a.get('index')}]"
                k = a["extent_arg"]
                if type(k) is not int or k == a.get("index") or k not in by_index or \
                        "size" not in str(by_index[k].get("what") or ""):
                    E.append(f"{actx}: extent_arg must be the index of another argument whose 'what' is a size")
            if self.primary_key(name)["kind"] == "none":
                E.append(f"{ctx}: no key (a key argument, key_from: caller or key_const)")
            b = spec.get("binds")
            if b is not None:
                if not (isinstance(b, dict) and b.get("location_arg") in seen_idx and b.get("key_arg") in seen_idx):
                    E.append(f"{ctx}: binds must name existing location_arg and key_arg")
            if rtype in self.resource_types:
                effect_states_ok(spec, rtype, ctx)
            for owner, s2 in [("", spec)] + [(f".also[{i}]", al) for i, al in enumerate(spec.get("also") or [])]:
                for j, p in enumerate((s2.get("post_if") or []) if isinstance(s2, dict) else []):
                    ia = p.get("if_arg") if isinstance(p, dict) else None
                    if ia is not None and not if_arg_ok(ia, seen_idx):
                        E.append(f"{ctx}{owner}.post_if[{j}].if_arg: needs index (an argument) and ranges "
                                 f"{{min, max}} of integers per kind {APP_KINDS}")
            for i, al in enumerate(spec.get("also") or []):
                actx = f"{ctx}.also[{i}]"
                if not isinstance(al, dict):
                    E.append(f"{actx}: must be a mapping")
                    continue
                if al.get("resource") not in self.resource_types:
                    E.append(f"{actx}: resource type '{al.get('resource')}' is not declared")
                    continue
                if al.get("op") not in KNOWN_OPS:
                    E.append(f"{actx}: unknown op '{al.get('op')}'")
                evidence_ok(al, actx)
                effect_states_ok(al, al["resource"], actx)
                kf = key_form(al.get("key"))
                if kf["kind"] == "arg" and kf["index"] not in seen_idx:
                    E.append(f"{actx}: key refers to argument {kf['index']} which is not in args")
                if kf["kind"] in ("text", "none"):
                    W.append(f"{actx}: key is not machine-readable: {al.get('key')!r}")

        self._check_transmits(where, evidence_ok)

        for name, spec in self.buffer_transforms.items():
            ctx = where("buffer_transforms", name)
            fields = [spec.get(k) for k in BUFFER_ARGS] if isinstance(spec, dict) else []
            if (len(fields) != len(BUFFER_ARGS) or not all(type(i) is int and i >= 0 for i in fields)
                    or len(set(fields)) != len(fields)):
                E.append(f"{ctx}: needs distinct nonnegative argument indexes for {', '.join(BUFFER_ARGS)}")
            if name in self.apis or "buffer_transforms" in self.apis:
                E.append(f"{ctx}: buffer helper or section name conflicts with a resource API")
            evidence_ok(spec, ctx)

        for name, spec in self.print_functions.items():
            ctx = where("print_functions", name)
            if not isinstance(spec, dict) or type(spec.get("format")) is not int or spec["format"] < 0:
                E.append(f"{ctx}: needs a nonnegative integer 'format'")
            if name in self.apis or name in ("buffer_transforms", "print_functions"):
                E.append(f"{ctx}: printing function name conflicts with a resource API or a section name")
            evidence_ok(spec, ctx)

        def standard_ok(spec, ctx):
            st = spec.get("standard") if isinstance(spec, dict) else None
            if not isinstance(st, list) or not st or not all(isinstance(x, str) and re.match(r"^C11 [\d.]+$", x)
                                                             for x in st):
                E.append(f"{ctx}: needs 'standard', a list of sections such as 'C11 7.21.6.5'")
        for name, spec in self.format_functions.items():
            ctx = where("format_functions", name)
            idx = [spec.get(k) for k in ("destination", "size", "format")] if isinstance(spec, dict) else []
            if len(idx) != 3 or not all(type(i) is int and i >= 0 for i in idx) or len(set(idx)) != 3:
                E.append(f"{ctx}: needs distinct nonnegative destination, size and format")
            if name in self.apis or name in self.print_functions:
                E.append(f"{ctx}: also a resource API or a printing function")
            standard_ok(spec, ctx)
        for name, spec in self.read_only_functions.items():
            ctx = where("read_only_functions", name)
            if not isinstance(spec, dict) or not isinstance(spec.get("args"), list) or not spec["args"] or \
                    not all(type(i) is int and i >= 0 for i in spec["args"]):
                E.append(f"{ctx}: needs 'args', a list of nonnegative argument indexes")
            standard_ok(spec, ctx)
        if self.command_code is not None:
            base, cc = self.command_code
            ctx = f"{base}: command_code"
            if not isinstance(cc, dict) or not cc.get("set_by") or not cc.get("read_by"):
                E.append(f"{ctx}: needs set_by and read_by")
            else:
                for kind in ("set_by", "cleared_by", "read_by"):
                    for n, x in (cc.get(kind) or {}).items():
                        need = ("message_arg",) if kind == "cleared_by" else ("message_arg", "code_arg")
                        if not isinstance(x, dict) or any(type(x.get(k)) is not int or x[k] < 0 for k in need) or \
                                (kind == "cleared_by" and type(x.get("value")) is not int):
                            E.append(f"{ctx}.{kind}.{n}: needs {', '.join(need)}"
                                     + (" and value" if kind == "cleared_by" else ""))
                        else:
                            evidence_ok(x, f"{ctx}.{kind}.{n}")
                        if kind == "set_by" and n in self.apis:
                            E.append(f"{ctx}.set_by.{n}: is also an API (a set_by call gives no event)")
                tr = cc.get("trigger")
                if tr is not None:
                    if not isinstance(tr, dict) or tr.get("resource") not in self.resource_types or \
                            not tr.get("pre") or any(x not in self.states(tr["resource"]) for x in tr["pre"]) or \
                            not isinstance(tr.get("tolerated"), bool):
                        E.append(f"{ctx}.trigger: needs resource (declared), pre (its states) and tolerated")
                    else:
                        evidence_ok(tr, f"{ctx}.trigger")
        if self.message_size is not None:
            base, ms = self.message_size
            ctx = f"{base}: message_size"
            ok = isinstance(ms, dict) and isinstance(ms.get("field"), dict)
            nonneg = lambda v: type(v) is int and v >= 0
            if not ok or not all(nonneg(ms["field"].get(k)) for k in ("offset", "bytes")) or \
                    ms["field"]["bytes"] not in (1, 2, 4) or not nonneg(ms.get("size_offset")) or \
                    not nonneg(ms.get("field_max")):
                E.append(f"{ctx}: needs field {{offset, bytes (1, 2 or 4)}}, size_offset and field_max")
            else:
                evidence_ok(ms, ctx)
                for n, s in (ms.get("set_by") or {}).items():
                    if not isinstance(s, dict) or not nonneg(s.get("message_arg")) or not nonneg(s.get("size_arg")):
                        E.append(f"{ctx}.set_by.{n}: needs message_arg and size_arg")
                    else:
                        evidence_ok(s, f"{ctx}.set_by.{n}")
                for n, s in (ms.get("copies_by_size") or {}).items():
                    if not isinstance(s, dict) or not nonneg(s.get("message_arg")) or not s.get("sites") or \
                            not all(isinstance(x, str) and re.match(r"^[\w./+-]+:\d+$", x) for x in s["sites"]):
                        E.append(f"{ctx}.copies_by_size.{n}: needs message_arg and sites (path:line)")
                    else:
                        evidence_ok(s, f"{ctx}.copies_by_size.{n}")
                if not ms.get("set_by") or not ms.get("copies_by_size"):
                    E.append(f"{ctx}: needs set_by and copies_by_size")

        for name, spec in self.value_wrappers.items():
            ctx = where("value_wrappers", name)
            if not isinstance(spec, dict) or "arg" not in spec:
                E.append(f"{ctx}: needs 'arg'")
            evidence_ok(spec, ctx)

        for name, spec in self.messages.items():
            evidence_ok(spec, where("messages", name), required=False)
        return len(E)

    def _check_transmits(self, where, evidence_ok):
        """Form of the side-effect transmits (design.md 3.14): a transmit with `sent_in` names a function and has
        evidence, its message names a model API whose op is send, `requires` names declared states of a declared
        resource type; `transmits_not_made` entries and `transmits_not_modelled` entries name a function and give
        why with evidence."""
        E = self.errors
        for name, spec in self.apis.items():
            if not isinstance(spec, dict):
                continue
            ctx = where("apis", name)
            for i, se in enumerate(spec.get("side_effects") or []):
                if not isinstance(se, dict) or "sent_in" not in se:
                    continue
                sctx = f"{ctx}.side_effects[{i}]"
                si = se.get("sent_in")
                if se.get("kind") != "transmit" or se.get("deferred"):
                    E.append(f"{sctx}: sent_in is for a transmit made inside the call (kind transmit, not deferred)")
                if not isinstance(si, dict) or not isinstance(si.get("function"), str):
                    E.append(f"{sctx}.sent_in: needs function (a name) and evidence")
                else:
                    evidence_ok(si, f"{sctx}.sent_in")
                if self.transmitting_api(se) is None:
                    E.append(f"{sctx}: message must name a message whose api is a model API with op send")
                rq = se.get("requires")
                if rq is not None:
                    if not isinstance(rq, dict) or rq.get("resource") not in self.resource_types or \
                            not rq.get("states") or any(x not in self.states(rq["resource"]) for x in rq["states"]):
                        E.append(f"{sctx}.requires: needs resource (declared) and states declared for it")
            for j, t in enumerate(spec.get("transmits_not_made") or []):
                tctx = f"{ctx}.transmits_not_made[{j}]"
                if not isinstance(t, dict) or not isinstance(t.get("function"), str) or not t.get("why"):
                    E.append(f"{tctx}: needs function, why and evidence")
                else:
                    evidence_ok(t, tctx)
        for fn, t in self.transmits_not_modelled.items():
            ctx = where("transmits_not_modelled", fn)
            if not isinstance(t, dict) or not t.get("why") or not t.get("what"):
                E.append(f"{ctx}: needs what, why and evidence")
            else:
                evidence_ok(t, ctx)

    def _check_step_pre(self, name, op, i, st, ctx, evidence_ok):
        """Form of the `pre` of a step (design.md 3.14): a declared resource type and states of it, an op, the key
        {created_before_step: true}, an outcome per state with `tolerated`, evidence; and an operation of the sequence
        before the step that creates instances of that type (else the step needs nothing that the build can name)."""
        E = self.errors
        pre = st["pre"]
        if not isinstance(pre, dict) or pre.get("resource") not in self.resource_types:
            E.append(f"{ctx}: needs resource (a declared resource type)")
            return
        rtype = pre["resource"]
        states = pre.get("states")
        if not isinstance(states, list) or not states:
            E.append(f"{ctx}: needs states (a non-empty list)")
        else:
            for s in states:
                if s not in self.states(rtype):
                    E.append(f"{ctx}: state '{s}' is not declared for resource type '{rtype}'")
        if pre.get("op") not in KNOWN_OPS:
            E.append(f"{ctx}: unknown op {pre.get('op')!r}")
        if key_form(pre.get("key")).get("kind") != "created_before_step":
            E.append(f"{ctx}: key must be {{created_before_step: true}}")
        oup = pre.get("on_unmet_pre")
        for s in states if isinstance(states, list) else []:
            o = oup.get(s) if isinstance(oup, dict) else None
            if not isinstance(o, dict) or not isinstance(o.get("tolerated"), bool):
                E.append(f"{ctx}: on_unmet_pre.{s} needs tolerated (true or false)")
            else:
                evidence_ok(o, f"{ctx}.on_unmet_pre.{s}")
        evidence_ok(pre, ctx)
        seq = op.get("sequence") if isinstance(op.get("sequence"), list) else []
        before = []
        for item in seq:
            if isinstance(item, dict) and item.get("step") == st["key"]:
                break
            if isinstance(item, dict):
                before += [n for n in item.get("ops") or [] if n in self.non_api_ops]
        if not any(e.resource == rtype and e.post for n in before for e in self.non_api_effects(n)):
            E.append(f"{ctx}: no operation of the sequence before step {st['key']} creates {rtype}")

    def _check_start_order(self, name, op, ctx, evidence_ok):
        """Form of the start-up order fields of one non-API operation (design.md 3.13)."""
        E = self.errors
        steps = op.get("steps")
        keys = []
        for i, st in enumerate(steps if isinstance(steps, list) else []):
            if isinstance(st, dict):
                if "key" not in st or "when" not in st:
                    E.append(f"{ctx}.steps[{i}]: needs key and when")
                else:
                    keys.append(st["key"])
                    evidence_ok(st, f"{ctx}.steps[{i}]")
                    if "pre" in st:
                        self._check_step_pre(name, op, i, st, f"{ctx}.steps[{i}].pre", evidence_ok)
        if key_form(op.get("key")).get("kind") == "steps" and not keys:
            E.append(f"{ctx}: key {{from_steps: key}} needs steps with keys")
        seq = op.get("sequence")
        if seq is not None:
            if not isinstance(seq, list) or not seq:
                E.append(f"{ctx}.sequence: must be a non-empty list")
            for i, item in enumerate(seq if isinstance(seq, list) else []):
                ictx = f"{ctx}.sequence[{i}]"
                if isinstance(item, dict) and "step" in item:
                    if item["step"] not in keys:
                        E.append(f"{ictx}: step {item['step']!r} is not a step key of {name}")
                elif not isinstance(item, dict) or not isinstance(item.get("ops"), list) or not item["ops"] or \
                        any(n not in self.non_api_ops for n in item["ops"]) or item.get("order_from") not in ORDER_FROM:
                    E.append(f"{ictx}: needs ops (non_api_ops) and order_from in {ORDER_FROM}, or step")
        so = op.get("start_order")
        if so is not None:
            sctx = f"{ctx}.start_order"
            if not isinstance(so, dict):
                E.append(f"{sctx}: must be a mapping")
            else:
                na = so.get("next_after")
                if isinstance(na, dict):
                    if na.get("resource") not in self.resource_types or \
                            na.get("state") not in self.states(na.get("resource")):
                        E.append(f"{sctx}.next_after: names no declared state of a resource type")
                elif na not in NEXT_AFTER:
                    E.append(f"{sctx}.next_after: must be one of {NEXT_AFTER} or {{resource, state}}")
                if "early_init" in so and so["early_init"] not in EARLY_INIT:
                    E.append(f"{sctx}.early_init: must be one of {EARLY_INIT}")
                evidence_ok(so, sctx)
        pin = op.get("performed_in")
        if pin is not None:
            for j, spec in enumerate(pin if isinstance(pin, list) else [pin]):
                if not isinstance(spec, dict) or not isinstance(spec.get("function"), str):
                    E.append(f"{ctx}.performed_in: needs function (a name) and evidence")
                else:
                    evidence_ok(spec, f"{ctx}.performed_in[{j}]")

    def summary(self):
        ops, roles, per_file, types = {}, {}, {}, {}
        for name, spec in self.apis.items():
            if not isinstance(spec, dict):
                continue
            f = self.where.get(("apis", name), "?")
            per_file[f] = per_file.get(f, 0) + 1
            ops[spec.get("op")] = ops.get(spec.get("op"), 0) + 1
            types[spec.get("resource")] = types.get(spec.get("resource"), 0) + 1
            for a in spec.get("args") or []:
                if isinstance(a, dict):
                    roles[a.get("role")] = roles.get(a.get("role"), 0) + 1
        return {
            "files": self.files,
            "resource_types": len(self.resource_types),
            "apis": len(self.apis),
            "apis_per_file": per_file,
            "apis_per_resource_type": types,
            "ops": ops,
            "roles": roles,
            "non_api_ops": len(self.non_api_ops),
            "value_wrappers": len(self.value_wrappers),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
        }
