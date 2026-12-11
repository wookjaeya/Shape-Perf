#!/usr/bin/env python3
"""Check the API semantic model files of one target version against the target source tree.

Copy of model/cfs-v7.0.1/check_model.py for cFE 6.4.1 with OSAL 4.1.1: only the headers of the status codes differ
(CODE_HEADERS: cfe_error.h of cfe-core and osapi.h of OSAL 4.1.1; CODE_ALIAS_HEADERS: none), and a status code
value may carry an integer suffix (0xc4000001L) and a cast before the parenthesis ((int32)(0xcc000001L), the TBL
codes); 6.4.1 has no OS_PRINTF, so a print function may instead cite a variadic prototype whose parameter `format`
is a const char pointer, the last named parameter.

Usage: check_model.py <model-dir> <bundle-root> [--fix-codes]

Checks (standard library + PyYAML only):
  - every file parses, has no duplicate mapping key, and carries the expected top-level sections
  - every API entry has the required fields with values from the small vocabularies
  - every state named in pre / post / removes / pre_absent / on_unmet_pre is declared for its resource type
  - every evidence string is "path:line[-line]", the file exists and the lines are inside it
  - every API entry cites a .c range that contains the definition of the function
  - every status code, event ID, macro or counter named in a mapping with evidence appears in the lines cited by
    that mapping or by an enclosing one
  - every status code named in the file has an entry in `codes` whose value equals the header value
  - every printing function (`print_functions`) has a nonnegative `format`, a cited header range whose prototype
    carries OS_PRINTF(format + 1, format + 2), and a cited .c range that contains its definition
  - every argument with `extent_arg` (the bytes the function touches through it are [0, that argument)) names
    another argument whose `what` is a size, and the API cites a .c range with a memset, memcpy, memmove or
    message-queue send or receive call
  - `format_functions` and `read_only_functions` (C library functions, libc.yaml) cite sections of the C standard
    (`standard`), not lines of the bundle: only their form is checked here
  - `message_size`: every function of set_by and copies_by_size has a cited .c range that contains its
    definition; every site of copies_by_size is a line with a memcpy or memmove inside a cited range of that
    function; a function marked reads_only has a cited header line whose prototype passes the message argument
    as a pointer to const; `field.offset` and `field.bytes` are the place of `field.member` in the structure of
    the cited header range (members before it: arrays of uint8), `size_offset` is the value of the macro
    `size_offset_macro` defined in a cited line, and a cited line refuses a size above (field_max + that macro)
  - start-up order (docs/design.md 3.13): `sequence` items name non_api_ops of the model and an `order_from` of
    the vocabulary, or a step of the same operation; every step that is a mapping (not a step told in words) has
    key, when and evidence, and a key
    {from_steps: key} needs steps; `start_order` has evidence, `next_after` is created, returned or a declared
    state of a resource type, `early_init` is first; every `performed_in` function is defined in a cited .c range;
    `initial_state.holds_from` names an operation and one of its step keys and has evidence; `post_if[].if_arg`
    names an argument of the API and gives integer ranges per kind of application; the `pre` of a step names a
    declared resource type and states of it, an op, the key {created_before_step: true}, an outcome with tolerated
    and evidence per state, and evidence (docs/design.md 3.14)
  - side-effect transmits (docs/design.md 3.14): a transmit with `sent_in` is not deferred, names a message and a
    function defined in a cited .c range, and its `requires` names declared states; every `transmits_not_made`
    entry names a function that the cited lines name; every `transmits_not_modelled` entry has what, why and a
    cited .c range that defines the function
  - command codes (docs/design.md 3.14): every function of command_code.set_by, cleared_by and read_by has its
    argument indexes and a cited .c range that defines it; command_code.trigger names declared states with tolerated
    and evidence; every trigger_message of a non_api_op has msgid and command_code, each {macro: M}
With --fix-codes the `codes:` block (the last top-level section of each file) is rewritten from the headers.
"""
import os
import re
import sys

import yaml

OPS = {"create", "register", "acquire", "use", "update", "send", "receive", "remove", "bind", "query", "control"}
ROLES = {"key", "out", "fn", "val"}
VIA = {"handle", "location"}
RUNS_IN = {"caller task", "service task", "new task", "timer context"}
REQUIRED_API = ["resource", "op", "args", "pre", "post", "removes", "success",
                "on_unmet_pre", "unmet_pre_tolerated", "side_effects", "evidence"]
EVID = re.compile(r"^([\w./+-]+):(\d+)(?:-(\d+))?$")
CODE_HEADERS = ["cfe/fsw/cfe-core/src/inc/cfe_error.h", "osal/src/os/inc/osapi.h"]
CODE_DEF = re.compile(r"^#define\s+([A-Z0-9_]+)\s+(?:\(\s*(?:CFE_Status_t|int32|osal_status_t)\s*\)\s*)?"
                      r"\(\s*(?:\(\s*(?:CFE_Status_t|int32|osal_status_t)\s*\)\s*)?"
                      r"(-?(?:0x[0-9a-fA-F]+|\d+))[uUlL]*\s*\)")   # 6.4.1: values carry an L suffix
CODE_ALIAS_HEADERS = []
CODE_ALIAS = re.compile(r"^#define\s+([A-Z0-9_]+)\s+([A-Z0-9_]+)\b")
CODE_TOKEN = re.compile(r"\b((?:CFE|OS)_[A-Z0-9_]+)\b")


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a mapping with the same key twice (PyYAML keeps the last one silently)."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, "duplicate key %r" % (key,), key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


class Tree:
    def __init__(self, root):
        self.root = root
        self.cache = {}

    def lines(self, rel):
        if rel not in self.cache:
            path = os.path.join(self.root, rel)
            if not os.path.isfile(path):
                self.cache[rel] = None
            else:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    self.cache[rel] = fh.read().split("\n")
        return self.cache[rel]

    def codes(self):
        table = {}
        for rel in CODE_HEADERS:
            for num, line in enumerate(self.lines(rel) or [], 1):
                m = CODE_DEF.match(line)
                if m:
                    raw = m.group(2)
                    val = int(raw, 0)
                    if raw.lower().startswith("0x") and val >= 0x80000000:
                        val -= 0x100000000
                    table.setdefault(m.group(1), (val, raw, "%s:%d" % (rel, num), None))
        for rel in CODE_ALIAS_HEADERS:
            for num, line in enumerate(self.lines(rel) or [], 1):
                m = CODE_ALIAS.match(line)
                if m and m.group(2) in table and m.group(1) not in table:
                    val, raw, _, _ = table[m.group(2)]
                    table[m.group(1)] = (val, raw, "%s:%d" % (rel, num), m.group(2))
        return table


def walk(node, path=""):
    """Yield (path, key, value) for every mapping item in the document."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield path, k, v
            yield from walk(v, "%s/%s" % (path, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, "%s[%d]" % (path, i))


def check_evidence(tree, where, ev, errors):
    m = EVID.match(ev) if isinstance(ev, str) else None
    if not m:
        errors.append("%s: bad evidence form %r" % (where, ev))
        return None
    rel, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
    lines = tree.lines(rel)
    if lines is None:
        errors.append("%s: evidence file not found: %s" % (where, rel))
        return None
    if not (1 <= a <= b <= len(lines)):
        errors.append("%s: evidence lines out of range: %s (file has %d lines)" % (where, ev, len(lines)))
        return None
    return rel, a, b


def defines_function(tree, rel, a, b, name):
    pat = re.compile(r"^[A-Za-z_][A-Za-z0-9_ \*]*\b%s\s*\(" % re.escape(name))
    lines = tree.lines(rel)
    return any(pat.match(lines[i - 1]) for i in range(a, b + 1))


def code_block(names, table):
    out = ["codes:"]
    for name in names:
        val, raw, ev, alias = table[name]
        hexs = ', hex: "%s"' % raw if raw.lower().startswith("0x") else ""
        als = ", alias_of: %s" % alias if alias else ""
        out.append('  %s: {value: %d%s%s, evidence: ["%s"]}' % (name, val, hexs, als, ev))
    return "\n".join(out) + "\n"


def used_codes(text, table):
    body = text.split("\ncodes:", 1)[0]
    body = "\n".join(l for l in body.split("\n") if not l.lstrip().startswith("#"))
    seen = []
    for tok in CODE_TOKEN.findall(body):
        if tok in table and tok not in seen:
            seen.append(tok)
    return seen


NAMED_TOKEN = re.compile(r"\b((?:CFE|OS)_[A-Z0-9_]+(?![A-Za-z0-9_])|[A-Z][A-Za-z]+Counter\b)")
NAMED_SKIP = re.compile(r"^(CFE_SUCCESS|OS_SUCCESS|CFE_PLATFORM_\w+|CFE_MISSION_\w+|CFE_[A-Z]+)$")


def own_scalars(node):
    """Strings of a mapping, including nested values that carry no evidence of their own."""
    out = []
    for k, v in node.items():
        if k in ("evidence", "key_evidence"):
            continue
        items = v if isinstance(v, list) else [v]
        for x in items:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict) and "evidence" not in x and "key_evidence" not in x:
                out.extend(own_scalars(x))
    return out


def check_named_in_evidence(tree, doc, f, errors):
    """Every status code, event ID, macro or counter named in a mapping with evidence must appear in the
    lines cited by that mapping or by a mapping that encloses it."""
    def cited_text(evs):
        parts = []
        for ev in evs:
            m = EVID.match(ev) if isinstance(ev, str) else None
            lines = tree.lines(m.group(1)) if m else None
            if lines is not None:
                a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                parts.append("\n".join(lines[a - 1:b]))
        return "\n".join(parts)

    def visit(node, path, outer):
        if isinstance(node, dict):
            evs = list(node.get("evidence") or []) + list(node.get("key_evidence") or [])
            text = outer
            if evs and isinstance(node.get("evidence") or [], list):
                text = outer + "\n" + cited_text(evs)
                for s in own_scalars(node):
                    for tok in sorted(set(NAMED_TOKEN.findall(s))):
                        if not NAMED_SKIP.match(tok) and tok not in text:
                            errors.append("%s%s: %s is not in the cited lines" % (f, path, tok))
            for k, v in node.items():
                visit(v, "%s/%s" % (path, k), text)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                visit(v, "%s[%d]" % (path, i), outer)

    for section, body in doc.items():
        if section != "codes":
            visit(body, "/" + section, "")


ORDER_FROM = {"core object table", "startup script"}
NEXT_AFTER = {"created", "returned"}
EARLY_INIT = {"first"}
APP_KINDS = {"core", "app"}


def cited_defines(tree, spec, name):
    """True when a cited .c range of spec contains the definition of function `name`."""
    for ev in (spec.get("evidence") or []) if isinstance(spec, dict) else []:
        m = EVID.match(ev) if isinstance(ev, str) else None
        lines = tree.lines(m.group(1)) if m and m.group(1).endswith(".c") else None
        if lines is not None:
            a, b = int(m.group(2)), int(m.group(3) or m.group(2))
            if b <= len(lines) and defines_function(tree, m.group(1), a, b, name):
                return True
    return False


def cited_mentions(tree, spec, name):
    """True when the cited lines of spec name `name` as a whole word."""
    pat = re.compile(r"\b%s\b" % re.escape(name))
    for ev in (spec.get("evidence") or []) if isinstance(spec, dict) else []:
        m = EVID.match(ev) if isinstance(ev, str) else None
        lines = tree.lines(m.group(1)) if m else None
        if lines is not None:
            a, b = int(m.group(2)), int(m.group(3) or m.group(2))
            if b <= len(lines) and any(pat.search(l) for l in lines[a - 1:b]):
                return True
    return False


def check_sent_in(tree, se, w, types, errors):
    """A transmit made inside the call (docs/design.md 3.14): kind transmit, not deferred, a message, a `sent_in`
    function defined in a cited .c range, and `requires` naming declared states of a declared resource type."""
    if se.get("kind") != "transmit" or se.get("deferred"):
        errors.append("%s: sent_in is only for a transmit made inside the call" % w)
    if not se.get("message"):
        errors.append("%s: a transmit with sent_in needs message" % w)
    si = se.get("sent_in")
    fn = si.get("function") if isinstance(si, dict) else None
    if not isinstance(fn, str) or not cited_defines(tree, si, fn):
        errors.append("%s: sent_in %r: no cited .c range contains the definition" % (w, fn))
    rq = se.get("requires")
    if rq is not None:
        rt = types.get(rq.get("resource")) if isinstance(rq, dict) else None
        if rt is None or not rq.get("states") or any(x not in (rt[1].get("states") or []) for x in rq["states"]):
            errors.append("%s: requires needs a declared resource type and declared states of it" % w)


def check_command_code(tree, cc, w, types, errors):
    """The command code of a message (docs/design.md 3.14): every function of set_by, cleared_by and read_by is
    defined in a cited .c range and has its argument indexes (cleared_by also the value it leaves); `trigger` names a
    declared resource type, declared states of it, tolerated and evidence."""
    if not isinstance(cc, dict) or not cc.get("set_by") or not cc.get("read_by"):
        errors.append("%s: needs set_by and read_by" % w)
        return
    for kind in ("set_by", "cleared_by", "read_by"):
        for name, x in (cc.get(kind) or {}).items():
            need = ["message_arg"] + (["value"] if kind == "cleared_by" else ["code_arg"])
            if not isinstance(x, dict) or any(type(x.get(k)) is not int for k in need):
                errors.append("%s/%s/%s: needs %s" % (w, kind, name, ", ".join(need)))
            elif not cited_defines(tree, x, name):
                errors.append("%s/%s/%s: no cited .c range contains the definition" % (w, kind, name))
    tr = cc.get("trigger")
    if tr is not None:
        rt = types.get(tr.get("resource")) if isinstance(tr, dict) else None
        if rt is None or not tr.get("pre") or any(x not in (rt[1].get("states") or []) for x in tr["pre"]) or \
                not isinstance(tr.get("tolerated"), bool) or "evidence" not in tr:
            errors.append("%s/trigger: needs a declared resource type, declared pre states, tolerated and evidence" % w)


def check_trigger_messages(docs, errors):
    """Every trigger_message of a non_api_op has msgid and command_code, each {macro: M}."""
    for f, doc in docs.items():
        for tname, t in (doc.get("resource_types") or {}).items():
            for name, op in (t.get("non_api_ops") or {}).items():
                tm = op.get("trigger_message") if isinstance(op, dict) else None
                if tm is None:
                    continue
                ok = isinstance(tm, dict) and all(isinstance(tm.get(k), dict) and isinstance(tm[k].get("macro"), str)
                                                  for k in ("msgid", "command_code"))
                if not ok:
                    errors.append("%s/non_api_ops/%s: trigger_message needs msgid and command_code, each {macro: M}"
                                  % (f, name))


def check_step_pre(pre, w, types, errors):
    """The `pre` of a step (docs/design.md 3.14): a declared resource type and states of it, an op of the
    vocabulary, the key {created_before_step: true} (the instances are read from the build, never written here), an
    outcome with `tolerated` and evidence for every state, and evidence."""
    if not isinstance(pre, dict) or pre.get("resource") not in types:
        errors.append("%s: needs resource (a declared resource type)" % w)
        return
    declared = types[pre["resource"]][1].get("states") or []
    states = pre.get("states")
    if not isinstance(states, list) or not states or any(s not in declared for s in states):
        errors.append("%s: states must be declared states of %s" % (w, pre["resource"]))
        states = []
    if pre.get("op") not in OPS:
        errors.append("%s: op %r not in vocabulary" % (w, pre.get("op")))
    if pre.get("key") != {"created_before_step": True}:
        errors.append("%s: key must be {created_before_step: true}" % w)
    oup = pre.get("on_unmet_pre") if isinstance(pre.get("on_unmet_pre"), dict) else {}
    for s in states:
        o = oup.get(s)
        if not isinstance(o, dict) or not isinstance(o.get("tolerated"), bool) or "evidence" not in o:
            errors.append("%s: on_unmet_pre.%s needs tolerated and evidence" % (w, s))
    if "evidence" not in pre:
        errors.append("%s: evidence missing" % w)


def check_start_order(tree, docs, types, errors):
    """The start-up order fields (docs/design.md 3.13). The order of the core object table and of the startup
    script is build configuration: the model only names where it comes from (order_from)."""
    ops = {}
    for f, doc in docs.items():
        for tname, t in (doc.get("resource_types") or {}).items():
            for name, op in (t.get("non_api_ops") or {}).items():
                ops[name] = (f, tname, op)

    def cited_defines(spec, name):
        for ev in (spec.get("evidence") or []) if isinstance(spec, dict) else []:
            m = EVID.match(ev) if isinstance(ev, str) else None
            lines = tree.lines(m.group(1)) if m and m.group(1).endswith(".c") else None
            if lines is not None:
                a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                if b <= len(lines) and defines_function(tree, m.group(1), a, b, name):
                    return True
        return False

    for name, (f, tname, op) in sorted(ops.items()):
        where = "%s/non_api_ops/%s" % (f, name)
        steps = op.get("steps")
        keys = []
        if steps is not None:
            if not isinstance(steps, list) or not steps:
                errors.append("%s: steps must be a non-empty list" % where)
                steps = []
            for i, st in enumerate(steps):
                if isinstance(st, str):
                    continue  # a step told in words (what the operation does, in order)
                if not isinstance(st, dict) or "key" not in st or "when" not in st or "evidence" not in st:
                    errors.append("%s: steps[%d] needs key, when and evidence" % (where, i))
                    continue
                keys.append(st["key"])
                if "pre" in st:
                    check_step_pre(st["pre"], "%s: steps[%d].pre" % (where, i), types, errors)
            if len(set(map(str, keys))) != len(keys):
                errors.append("%s: step keys repeat" % where)
        key = op.get("key")
        if isinstance(key, dict) and "from_steps" in key and (key["from_steps"] != "key" or not keys):
            errors.append("%s: key {from_steps: key} needs steps with keys" % where)
        seq = op.get("sequence")
        if seq is not None:
            if not isinstance(seq, list) or not seq:
                errors.append("%s: sequence must be a non-empty list" % where)
                seq = []
            for i, item in enumerate(seq):
                w = "%s: sequence[%d]" % (where, i)
                if not isinstance(item, dict):
                    errors.append("%s must be a mapping" % w)
                elif "step" in item:
                    if item["step"] not in keys or len(item) != 1:
                        errors.append("%s: step %r is not a step key of this operation" % (w, item["step"]))
                else:
                    names = item.get("ops")
                    if not isinstance(names, list) or not names or any(n not in ops for n in names):
                        errors.append("%s: ops must list non_api_ops of the model" % w)
                    if item.get("order_from") not in ORDER_FROM:
                        errors.append("%s: order_from %r not in %s" % (w, item.get("order_from"), sorted(ORDER_FROM)))
        so = op.get("start_order")
        if so is not None:
            w = "%s: start_order" % where
            if not isinstance(so, dict) or "evidence" not in so:
                errors.append("%s needs evidence" % w)
                so = so if isinstance(so, dict) else {}
            na = so.get("next_after")
            if isinstance(na, dict):
                rt = types.get(na.get("resource"))
                if rt is None or na.get("state") not in (rt[1].get("states") or []):
                    errors.append("%s: next_after names no declared state of a resource type" % w)
            elif na not in NEXT_AFTER:
                errors.append("%s: next_after %r is not %s or {resource, state}" % (w, na, sorted(NEXT_AFTER)))
            if "early_init" in so and so["early_init"] not in EARLY_INIT:
                errors.append("%s: early_init %r not in %s" % (w, so["early_init"], sorted(EARLY_INIT)))
        pin = op.get("performed_in")
        if pin is not None:
            for spec in pin if isinstance(pin, list) else [pin]:
                fn = spec.get("function") if isinstance(spec, dict) else None
                if not isinstance(fn, str) or not cited_defines(spec, fn):
                    errors.append("%s: performed_in %r: no cited .c range contains the definition" % (where, fn))

    for tname, (f, t) in sorted(types.items()):
        hf = (t.get("initial_state") or {}).get("holds_from")
        if hf is None:
            continue
        w = "%s/resource_types/%s: initial_state.holds_from" % (f, tname)
        op = ops.get(hf.get("op")) if isinstance(hf, dict) else None
        if op is None or "evidence" not in hf:
            errors.append("%s needs op (a non_api_op) and evidence" % w)
            continue
        if hf.get("step") not in [st.get("key") for st in op[2].get("steps") or [] if isinstance(st, dict)]:
            errors.append("%s: step %r is not a step of %s" % (w, hf.get("step"), hf.get("op")))

    for f, doc in docs.items():
        for name, api in (doc.get("apis") or {}).items():
            idx = [a.get("index") for a in api.get("args") or [] if isinstance(a, dict)]
            for owner, spec in [("", api)] + [("also[%d] " % i, al) for i, al in enumerate(api.get("also") or [])]:
                for j, pi in enumerate((spec.get("post_if") or []) if isinstance(spec, dict) else []):
                    ia = pi.get("if_arg") if isinstance(pi, dict) else None
                    if ia is None:
                        continue
                    w = "%s/apis/%s: %spost_if[%d].if_arg" % (f, name, owner, j)
                    if not isinstance(ia, dict) or ia.get("index") not in idx:
                        errors.append("%s: index must name an argument of the API" % w)
                        continue
                    kinds = [k for k in ia if k != "index"]
                    if not kinds or any(k not in APP_KINDS for k in kinds):
                        errors.append("%s: ranges must be given per kind %s" % (w, sorted(APP_KINDS)))
                    for k in kinds:
                        r = ia[k]
                        if not isinstance(r, dict) or type(r.get("min")) is not int or \
                                ("max" in r and (type(r["max"]) is not int or r["max"] < r["min"])):
                            errors.append("%s: %s needs an integer min and an integer max not below it" % (w, k))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fix_codes = "--fix-codes" in sys.argv
    model_dir, root = args[0], args[1]
    tree = Tree(root)
    table = tree.codes()
    files = sorted(f for f in os.listdir(model_dir) if f.endswith(".yaml"))
    docs, errors, stats = {}, [], {}

    if fix_codes:
        for f in files:
            path = os.path.join(model_dir, f)
            text = open(path, encoding="utf-8").read()
            head = text.split("\ncodes:", 1)[0].rstrip("\n") + "\n\n"
            new = head + code_block(used_codes(text, table), table)
            if new != text:
                open(path, "w", encoding="utf-8").write(new)
                print("rewrote codes block of", f)

    for f in files:
        try:
            docs[f] = yaml.load(open(os.path.join(model_dir, f), encoding="utf-8"), Loader=UniqueKeyLoader)
        except yaml.YAMLError as exc:
            errors.append("%s: YAML error: %s" % (f, exc))
    types = {}
    for f, doc in docs.items():
        for tname, t in (doc.get("resource_types") or {}).items():
            if tname in types:
                errors.append("%s: resource type %s is also defined in %s" % (f, tname, types[tname][0]))
            types[tname] = (f, t)

    for f, doc in docs.items():
        meta = doc.get("meta") or {}
        for k in ("cfe", "osal", "bundle"):
            if k not in meta:
                errors.append("%s: meta.%s missing" % (f, k))
        n_ev = 0
        for path, key, val in walk(doc):
            if key in ("evidence", "key_evidence"):
                if not isinstance(val, list) or not val:
                    errors.append("%s%s/%s: must be a non-empty list" % (f, path, key))
                    continue
                for ev in val:
                    n_ev += 1
                    check_evidence(tree, "%s%s" % (f, path), ev, errors)
        for tname, t in (doc.get("resource_types") or {}).items():
            where = "%s/resource_types/%s" % (f, tname)
            for k in ("key", "owner_service", "states", "state_ops", "initial_state"):
                if k not in t:
                    errors.append("%s: %s missing" % (where, k))
            states = t.get("states") or []
            ops = t.get("state_ops") or {}
            for s in states:
                if s not in ops:
                    errors.append("%s: state_ops.%s missing" % (where, s))
                else:
                    for k in ("created_by", "removed_by", "evidence"):
                        if k not in ops[s]:
                            errors.append("%s: state_ops.%s.%s missing" % (where, s, k))
            for s in ops:
                if s not in states:
                    errors.append("%s: state_ops.%s is not in states" % (where, s))
            init = t.get("initial_state") or {}
            if "evidence" not in init:
                errors.append("%s: initial_state.evidence missing" % where)
            known = set((doc.get("apis") or {}).keys()) | set((t.get("non_api_ops") or {}).keys())
            for d in docs.values():
                known |= set((d.get("apis") or {}).keys())
                for t2 in (d.get("resource_types") or {}).values():
                    known |= set((t2.get("non_api_ops") or {}).keys())
            for s, so in ops.items():
                for k in ("created_by", "removed_by"):
                    for name in so.get(k) or []:
                        if name not in known:
                            errors.append("%s: state_ops.%s.%s names %s, which is not a modelled API or non_api_op"
                                          % (where, s, k, name))
        apis = doc.get("apis") or {}
        for name, api in apis.items():
            where = "%s/apis/%s" % (f, name)
            for k in REQUIRED_API:
                if k not in api:
                    errors.append("%s: %s missing" % (where, k))
            if api.get("op") not in OPS:
                errors.append("%s: op %r not in vocabulary" % (where, api.get("op")))
            rtype = api.get("resource")
            if rtype not in types:
                errors.append("%s: resource type %r is not defined" % (where, rtype))
                states = set()
            else:
                states = set(types[rtype][1].get("states") or [])
            idx = []
            for arg in api.get("args") or []:
                idx.append(arg.get("index"))
                if arg.get("role") not in ROLES:
                    errors.append("%s: arg %s role %r" % (where, arg.get("index"), arg.get("role")))
                if arg.get("role") == "key" and "normalize" not in arg and "via" not in arg:
                    errors.append("%s: key arg %s needs normalize or via" % (where, arg.get("index")))
                if "via" in arg and arg["via"] not in VIA:
                    errors.append("%s: arg %s via %r" % (where, arg.get("index"), arg["via"]))
                if arg.get("role") == "fn" and arg.get("runs_in") not in RUNS_IN:
                    errors.append("%s: fn arg %s runs_in %r" % (where, arg.get("index"), arg.get("runs_in")))
                if "resource" in arg and arg["resource"] not in types:
                    errors.append("%s: arg %s resource %r is not defined" % (where, arg.get("index"), arg["resource"]))
            if idx != sorted(set(i for i in idx if isinstance(i, int))):
                errors.append("%s: arg indexes not ascending integers: %r" % (where, idx))
            for k in ("pre", "post", "removes", "pre_absent"):
                for s in api.get(k) or []:
                    if s not in states:
                        errors.append("%s: %s state %r not declared for %s" % (where, k, s, rtype))
            oup = api.get("on_unmet_pre")
            if not isinstance(oup, dict):
                errors.append("%s: on_unmet_pre must be a mapping keyed by state" % where)
                oup = {}
            for s in api.get("pre") or []:
                if s not in oup:
                    errors.append("%s: on_unmet_pre.%s missing" % (where, s))
            for s, o in oup.items():
                if s not in (api.get("pre") or []):
                    errors.append("%s: on_unmet_pre.%s is not a pre state" % (where, s))
                if not isinstance(o, dict) or "tolerated" not in o or "evidence" not in o:
                    errors.append("%s: on_unmet_pre.%s needs tolerated and evidence" % (where, s))
            tol = api.get("unmet_pre_tolerated")
            if not isinstance(tol, bool):
                errors.append("%s: unmet_pre_tolerated must be a boolean" % where)
            elif oup and tol != all(isinstance(o, dict) and o.get("tolerated") is True for o in oup.values()):
                errors.append("%s: unmet_pre_tolerated disagrees with the per-state values" % where)
            for s in (api.get("on_present") or {}):
                if s != "evidence" and s not in (api.get("pre_absent") or []):
                    errors.append("%s: on_present.%s is not in pre_absent" % (where, s))
            for i, pi in enumerate(api.get("post_if") or []):
                if pi.get("state") not in states:
                    errors.append("%s: post_if[%d] state %r not declared" % (where, i, pi.get("state")))
                if "evidence" not in pi or "when" not in pi:
                    errors.append("%s: post_if[%d] needs when and evidence" % (where, i))
            for i, al in enumerate(api.get("also") or []):
                at = al.get("resource")
                if at not in types:
                    errors.append("%s: also[%d] resource %r is not defined" % (where, i, at))
                    continue
                ast = set(types[at][1].get("states") or [])
                for k in ("pre", "post", "removes", "pre_absent"):
                    for s in al.get(k) or []:
                        if s not in ast:
                            errors.append("%s: also[%d] %s state %r not declared for %s" % (where, i, k, s, at))
                if al.get("op") not in OPS:
                    errors.append("%s: also[%d] op %r" % (where, i, al.get("op")))
                if "evidence" not in al or "key" not in al:
                    errors.append("%s: also[%d] needs key and evidence" % (where, i))
            if not isinstance(api.get("side_effects"), list):
                errors.append("%s: side_effects must be a list" % where)
            else:
                for i, se in enumerate(api["side_effects"]):
                    if not isinstance(se, dict) or "kind" not in se:
                        errors.append("%s: side_effects[%d] needs kind" % (where, i))
                    elif "sent_in" in se:
                        check_sent_in(tree, se, "%s: side_effects[%d]" % (where, i), types, errors)
            for i, t in enumerate(api.get("transmits_not_made") or []):
                w = "%s: transmits_not_made[%d]" % (where, i)
                fn = t.get("function") if isinstance(t, dict) else None
                if not isinstance(fn, str) or not t.get("why") or "evidence" not in t:
                    errors.append("%s needs function, why and evidence" % w)
                elif not cited_mentions(tree, t, fn):
                    errors.append("%s: the cited lines do not name %s" % (w, fn))
            found = False
            for ev in api.get("evidence") or []:
                m = EVID.match(ev) if isinstance(ev, str) else None
                if m and m.group(1).endswith(".c") and tree.lines(m.group(1)) is not None:
                    a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                    if b <= len(tree.lines(m.group(1))) and defines_function(tree, m.group(1), a, b, name):
                        found = True
            if not found:
                errors.append("%s: no cited .c range contains the definition of %s" % (where, name))
            by_index = {a.get("index"): a for a in api.get("args") or [] if isinstance(a, dict)}
            for a in api.get("args") or []:
                if not isinstance(a, dict) or "extent_arg" not in a:
                    continue
                k = a["extent_arg"]
                if type(k) is not int or k == a.get("index") or k not in by_index or \
                        "size" not in str(by_index[k].get("what") or ""):
                    errors.append("%s: args[%s].extent_arg must name another argument whose what is a size" % (where, a.get("index")))
                copy_call = re.compile(r"\b(memset|memcpy|memmove|mq_(?:timed)?(?:send|receive))\s*\(")
                cited = False
                for ev in api.get("evidence") or []:
                    m = EVID.match(ev) if isinstance(ev, str) else None
                    lines = tree.lines(m.group(1)) if m and m.group(1).endswith(".c") else None
                    if lines is not None:
                        a0, b0 = int(m.group(2)), int(m.group(3) or m.group(2))
                        cited |= any(copy_call.search(l) for l in lines[a0 - 1:b0])
                if not cited:
                    errors.append("%s: args[%s].extent_arg: no cited .c range has a memset, memcpy, memmove or message-queue call" % (where, a.get("index")))
        for name, pf in (doc.get("print_functions") or {}).items():
            where = "%s/print_functions/%s" % (f, name)
            fmt = pf.get("format") if isinstance(pf, dict) else None
            if type(fmt) is not int or fmt < 0:
                errors.append("%s: format must be a nonnegative integer" % where)
                continue
            attr = re.compile(r"OS_PRINTF\(\s*%d\s*,\s*%d\s*\)" % (fmt + 1, fmt + 2))
            proto = defined = False
            for ev in pf.get("evidence") or []:
                m = EVID.match(ev) if isinstance(ev, str) else None
                lines = tree.lines(m.group(1)) if m else None
                if lines is None:
                    continue
                a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                if b > len(lines):
                    continue
                if m.group(1).endswith(".h"):
                    # the prototype of this function (its name as a whole word, up to the ';') carries the attribute
                    text_h = "\n".join(lines[a - 1:b])
                    for pm in re.finditer(r"\b%s\s*\(" % re.escape(name), text_h):
                        end = text_h.find(";", pm.end())
                        proto |= end >= 0 and attr.search(text_h[pm.end():end]) is not None
                        # 6.4.1 has no OS_PRINTF: the prototype is variadic and its parameter `format` (from 0) is
                        # a const char pointer, the last named parameter before the "..."
                        if end >= 0 and not proto:
                            params = [x.strip() for x in text_h[pm.end():end].rsplit(")", 1)[0].split(",")]
                            proto = (len(params) == fmt + 2 and params[-1] == "..."
                                     and re.match(r"^const\s+char\s*\*", params[fmt]) is not None)
                elif m.group(1).endswith(".c"):
                    defined |= defines_function(tree, m.group(1), a, b, name)
            if not proto:
                errors.append("%s: no cited header range has the prototype with OS_PRINTF(%d, %d) or, in 6.4.1, "
                              "a variadic prototype with the format as parameter %d" % (where, fmt + 1, fmt + 2, fmt))
            if not defined:
                errors.append("%s: no cited .c range contains the definition of %s" % (where, name))
        ms = doc.get("message_size")
        if isinstance(ms, dict):
            def cited(spec):
                for ev in spec.get("evidence") or []:
                    m = EVID.match(ev) if isinstance(ev, str) else None
                    lines = tree.lines(m.group(1)) if m else None
                    if lines is not None:
                        a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                        if b <= len(lines):
                            yield m.group(1), a, b, lines
            # the size field and its constants, read from the cited header and source lines
            texts = [(p, "\n".join(lines[a - 1:b])) for p, a, b, lines in cited(ms)]
            fld = ms.get("field") or {}
            member, off_found = fld.get("member"), None
            for p, text in texts:
                if not p.endswith(".h") or not member:
                    continue
                for sm in re.finditer(r"struct\s*\w*\s*\{(.*?)\}", text, re.S):
                    body = re.sub(r"/\*.*?\*/", "", sm.group(1), flags=re.S)
                    off = 0
                    for decl in [d.strip() for d in body.split(";") if d.strip()]:
                        dm = re.fullmatch(r"uint8\s+(\w+)\s*\[\s*(\d+)\s*\]", decl)
                        if not dm:
                            break
                        if dm.group(1) == member:
                            off_found = (off, int(dm.group(2)))
                            break
                        off += int(dm.group(2))
            if off_found != (fld.get("offset"), fld.get("bytes")):
                errors.append("%s/message_size: field %s is not at offset %r with %r bytes in a cited header structure "
                              "(found %r)" % (f, member, fld.get("offset"), fld.get("bytes"), off_found))
            macro, so = ms.get("size_offset_macro"), ms.get("size_offset")
            defined = bool(macro) and isinstance(so, int) and any(
                re.search(r"#define\s+%s\s+\(?\s*%d\b" % (re.escape(str(macro)), so), t) for _, t in texts)
            if not defined:
                errors.append("%s/message_size: no cited line defines %s as size_offset %r" % (f, macro, so))
            refuses = False
            for _, t in texts:
                for rm in re.finditer(r"Size\s*>\s*\(\s*(0[xX][0-9A-Fa-f]+|\d+)\s*\+\s*%s\s*\)" % re.escape(str(macro)), t):
                    refuses |= int(rm.group(1), 0) == ms.get("field_max")
            if not refuses:
                errors.append("%s/message_size: no cited line refuses a size above (%r + %s)" % (f, ms.get("field_max"), macro))
            for section in ("set_by", "copies_by_size"):
                for name, spec in (ms.get(section) or {}).items():
                    where = "%s/message_size/%s/%s" % (f, section, name)
                    ranges = list(cited(spec)) if isinstance(spec, dict) else []
                    if not any(p.endswith(".c") and defines_function(tree, p, a, b, name) for p, a, b, _ in ranges):
                        errors.append("%s: no cited .c range contains the definition of %s" % (where, name))
                    if section != "copies_by_size":
                        continue
                    for site in spec.get("sites") or []:
                        sp, _, sl = site.rpartition(":")
                        lines = tree.lines(sp)
                        if not lines or not sl.isdigit() or int(sl) > len(lines) or \
                                not re.search(r"\bmem(cpy|move)\s*\(", lines[int(sl) - 1]) or \
                                not any(p == sp and a <= int(sl) <= b for p, a, b, _ in ranges):
                            errors.append("%s: site %s is not a memcpy or memmove line inside a cited range" % (where, site))
                    if spec.get("reads_only"):
                        k = spec.get("message_arg")
                        const = False
                        for p, a, b, lines in ranges:
                            if p.endswith(".h"):
                                text_h = "\n".join(lines[a - 1:b])
                                for pm in re.finditer(r"\b%s\s*\(([^;]*)\)\s*;" % re.escape(name), text_h):
                                    params = [x.strip() for x in pm.group(1).split(",")]
                                    const |= type(k) is int and k < len(params) and params[k].startswith("const ") and "*" in params[k]
                        if not const:
                            errors.append("%s: reads_only needs a cited prototype whose argument %s is a pointer to const" % (where, k))
        text = open(os.path.join(model_dir, f), encoding="utf-8").read()
        codes = doc.get("codes") or {}
        for tok in used_codes(text, table):
            if tok not in codes:
                errors.append("%s: status code %s is used but not listed in codes" % (f, tok))
        for cname, c in codes.items():
            if cname not in table:
                errors.append("%s: codes.%s is not defined in the headers" % (f, cname))
            elif c.get("value") != table[cname][0]:
                errors.append("%s: codes.%s value %r differs from header value %r" % (f, cname, c.get("value"), table[cname][0]))
        cc = doc.get("command_code")
        if cc is not None:
            check_command_code(tree, cc, "%s/command_code" % f, types, errors)
        for fn, t in (doc.get("transmits_not_modelled") or {}).items():
            w = "%s/transmits_not_modelled/%s" % (f, fn)
            if not isinstance(t, dict) or not t.get("what") or not t.get("why") or "evidence" not in t:
                errors.append("%s: needs what, why and evidence" % w)
            elif not cited_defines(tree, t, fn):
                errors.append("%s: no cited .c range contains the definition of %s" % (w, fn))
        check_named_in_evidence(tree, doc, f, errors)
        stats[f] = {"apis": len(apis), "resource_types": len(doc.get("resource_types") or {}),
                    "evidence_strings": n_ev, "codes": len(codes)}

    check_start_order(tree, docs, types, errors)
    check_trigger_messages(docs, errors)

    for f in files:
        if f in stats:
            print("%-10s %s" % (f, stats[f]))
    if errors:
        print("%d problem(s):" % len(errors))
        for e in errors:
            print("  " + e)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
