"""Evaluation of abstract values (design.md 3.4) to concrete resource keys (pass 4)."""

import itertools
import re

from .facts import clean_file
from .util import canon

CAT_PARAM = "parameter with unknown callers"
CAT_EXTERNAL = "external input"
CAT_RUNTIME = "run-time value"
CAT_UNSUPPORTED = "unsupported pattern"
CAT_BOUND = "bound hit"
CAT_CONTEXT = "no execution context"
# every alternative of the key was the empty string or zero and was dropped (drop_zero_alternatives)
CAT_EMPTY = "empty key"
CATEGORIES = (CAT_PARAM, CAT_EXTERNAL, CAT_RUNTIME, CAT_UNSUPPORTED, CAT_BOUND, CAT_CONTEXT, CAT_EMPTY)

APPENDING = ("strcat", "strncat")
EXTRACTOR_BOUNDS = ("max_alts", "max_nodes", "max_depth", "guard_depth")
RUNTIME_WHY = ("loop-carried value", "cyclic value", "indirect call")


# Prefix of a count that a read under a guard leaves when it reached a configuration object (a default table
# image, an initialised global), whether or not a value came out of it.
CONFIG_READ = "config_read:"


class Alt:
    __slots__ = ("value", "may", "source")

    def __init__(self, value, may=False, source="constant"):
        self.value = value
        self.may = may
        self.source = source

    def __repr__(self):
        return f"Alt({self.value!r}, may={self.may}, {self.source!r})"


class Vals:
    """Alternatives of a value, and the reasons why parts of it are not resolved."""

    def __init__(self):
        self.alts = {}
        self.reasons = []
        self.counts = {}
        # {(source, row indexes)}: rows of a table image or of an initializer whose value at the path that was
        # read is zero or the empty string, while the row itself is not all zero. A set: one row is one entry
        # however often the value is merged. While a value is read this holds every such row; the key template
        # (Evaluator.normalize) keeps only the rows of the zero alternatives that it drops.
        self.empty_rows = {}
        # {(type name, value): {(source, row indexes): True}}: the rows of a table image or of an initializer
        # that a value was read from. Kept through merges and through the key template; a value that is
        # computed (formatted, arithmetic) has no entry.
        self.rows = {}

    def note_rows(self, value, source, idxs):
        d = self.rows.setdefault((type(value).__name__, value), {})
        for i in idxs:
            d[(source, i)] = True

    def add(self, alt):
        k = (type(alt.value).__name__, alt.value)
        old = self.alts.get(k)
        if old is None:
            self.alts[k] = alt
        else:
            old.may = old.may and alt.may

    def why(self, cat, detail):
        r = (cat, detail)
        if r not in self.reasons:
            self.reasons.append(r)

    def count(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n

    def merge(self, other, may=False, source=None):
        for a in other.alts.values():
            self.add(Alt(a.value, a.may or may, source or a.source))
        for r in other.reasons:
            self.why(*r)
        for k, n in other.counts.items():
            self.count(k, n)
        self.empty_rows.update(other.empty_rows)
        for k, d in other.rows.items():
            self.rows.setdefault(k, {}).update(d)
        return self

    def list(self):
        return list(self.alts.values())

    def resolution(self):
        if not self.alts:
            return "unknown"
        if len(self.alts) == 1 and not self.list()[0].may and not self.reasons:
            return "must"
        return "may"


class Env:
    """Where a value is evaluated.

    rows:  None, or {index variable: row} for the index variables of the function `func` that are pinned
           to one row (design.md 3.10). The pins hold along SSA values only: a value that was read back
           from memory is evaluated with the pins that its writer's destination transfers (Evaluator._src_env).
    guard: the value is an operand of a guard: rows of a table that are all zero are values too."""
    __slots__ = ("module", "func", "actor", "depth", "bindings", "rows", "guard")

    def __init__(self, module, func=None, actor=None, depth=0, bindings=None, rows=None, guard=False):
        self.module = module
        self.func = func
        self.actor = actor
        self.depth = depth
        self.bindings = bindings
        self.rows = rows
        self.guard = guard

    def deeper(self, module=None, func=None):
        return Env(module or self.module, func or self.func, self.actor, self.depth + 1, self.bindings,
                   self.rows, self.guard)

    def caller(self, module, func, keep_rows=False):
        """Environment of a call site of the current function: the pins of this function do not hold there."""
        return Env(module, func, self.actor, self.depth + 1, self.bindings,
                   self.rows if keep_rows and func != self.func else None, self.guard)


# ---------------------------------------------------------------------- C format strings

_CONV = re.compile(r"%([-+ #0]*)(\d+)?(?:\.(\d+))?(hh|h|ll|l|j|z|t|L)?([diouxXcs%])")


def c_format(fmt, values):
    """printf-style formatting of resolved arguments; None when a conversion is not supported."""
    out, pos, vi = [], 0, 0
    for m in _CONV.finditer(fmt):
        out.append(fmt[pos:m.start()])
        pos = m.end()
        flags, width, prec, _len, conv = m.groups()
        if conv == "%":
            out.append("%")
            continue
        if vi >= len(values):
            return None
        val = values[vi]
        vi += 1
        spec = "%" + (flags or "") + (width or "") + (("." + prec) if prec is not None else "")
        try:
            if conv == "s":
                out.append((spec + "s") % (val if isinstance(val, str) else str(val)))
            elif conv == "c":
                if not isinstance(val, int):
                    return None
                out.append((spec + "c") % chr(val & 0xFF))
            else:
                if not isinstance(val, int):
                    return None
                out.append((spec + ("d" if conv in "iu" else conv)) % val)
        except (TypeError, ValueError, OverflowError):
            return None
    if "%" in fmt[pos:]:
        return None
    out.append(fmt[pos:])
    return "".join(out)


# ---------------------------------------------------------------------- aggregate initializers

def _program_writes(srcs):
    """The location has writers in the program that give it values (not only escapes and API outputs)."""
    return any(isinstance(s, dict) and any(k in s for k in ("store", "copy_from", "fmt", "bounded_string"))
               for s in srcs)


def is_zero(av):
    if not isinstance(av, dict):
        return av in (0, "", None)
    k = av.get("k")
    if k == "zeros":
        return True
    if k == "int":
        return av.get("v") == 0
    if k == "str":
        return av.get("v") == ""
    if k == "struct":
        return all(is_zero(f) for f in av.get("fields") or [])
    if k == "array":
        return all(is_zero(e) for e in av.get("elems") or [])
    return False


def _elements(arr):
    """Yield (element, repeat count) of an array initializer; runs of zeros carry their length."""
    for e in arr.get("elems") or []:
        if isinstance(e, dict) and e.get("k") == "zeros":
            yield e, int(e.get("n", 1) or 1)
        else:
            yield e, 1


def _element_at(arr, idx):
    pos = 0
    for e, n in _elements(arr):
        if pos <= idx < pos + n:
            return e
        pos += n
    return {"k": "zeros", "n": 1}


def read_path(init, path, bits=None, rows=None, keep_zero=False, extents=None, empty_rows=None, value_rows=None):
    """Values at `path` inside an initializer. Returns (values, skipped zero rows, problems).

    empty_rows: a list that receives the indexes (one per variable index step) of the rows whose value at the
               path is zero or the empty string; rows that are all zero are skipped and are not in it.

    With `bits` (the width of the load), an aggregate at the end of the path is read at its first
    member, repeatedly: a load from the start of an aggregate reads its first member.
    rows:      {index variable: row}; a variable index step that carries a pinned variable reads that row only.
    keep_zero: rows that are all zero are read as the value 0 instead of being skipped.
    extents:   {index variable: length}, filled with the lengths of the arrays that each variable indexes.
    value_rows: a list that receives (value, indexes) for every value read below a variable index step."""
    values, problems = [], []
    skipped = [0]

    def note_empty(value, idx):
        if empty_rows is not None and idx and value in (0, "") and idx not in empty_rows:
            empty_rows.append(idx)
        if value_rows is not None and idx and (value, idx) not in value_rows:
            value_rows.append((value, idx))

    def leaf(node, idx=()):
        k = node.get("k") if isinstance(node, dict) else None
        # a struct with one member, or an array with one element, has the value of that member
        while k in ("struct", "array"):
            inner = node.get("fields") if k == "struct" else node.get("elems")
            if not inner or len(inner) != 1 or (k == "array" and node.get("len", 1) != 1):
                break
            node = inner[0]
            k = node.get("k") if isinstance(node, dict) else None
        while bits and k in ("struct", "array"):
            inner = node.get("fields") if k == "struct" else node.get("elems")
            if not inner:
                break
            node = inner[0]
            k = node.get("k") if isinstance(node, dict) else None
        # Without `bits` (the address of a name): the extractor leaves out trailing steps to a first
        # member ({field: 0}, {index: 0}), so a name that is the first member of a row ends the path at the
        # row; descend to it. An array of integers (bytes) is a value of its own.
        while not bits and k in ("struct", "array"):
            inner = node.get("fields") if k == "struct" else node.get("elems")
            if not inner or (k == "array" and isinstance(inner[0], dict) and inner[0].get("k") == "int"):
                break
            node = inner[0]
            k = node.get("k") if isinstance(node, dict) else None
        if bits and k == "int" and node.get("bits") and node.get("bits") != bits:
            problems.append(f"load of {bits} bits from a {node.get('bits')}-bit member")
            return
        if k in ("int", "str"):
            values.append(node.get("v"))
            note_empty(node.get("v"), idx)
        elif k == "zeros":
            values.append(0)
            note_empty(0, idx)
        elif k == "fn":
            values.append(node.get("v"))
            note_empty(node.get("v"), idx)
        else:
            problems.append(f"value at the path is {k!r}, not a scalar")

    def rec(node, i, first, at=()):
        if i == len(path):
            leaf(node, at)
            return
        if not isinstance(node, dict):
            problems.append("no initializer at the path")
            return
        el = path[i]
        k = node.get("k")
        if k == "zeros":
            # the rest of the path lies inside a zero block
            if not keep_zero and any(isinstance(p, dict) and p.get("index") == "*" for p in path[i:]):
                skipped[0] += 1
            else:
                values.append(0)
                note_empty(0, at)
            return
        if "field" in el:
            if k == "struct":
                fields = node.get("fields") or []
                f = el["field"]
                rec(fields[f] if isinstance(f, int) and 0 <= f < len(fields) else {"k": "zeros", "n": 1},
                    i + 1, False, at)
            elif k == "array" and first:
                rec(_element_at(node, 0), i, False, at)
            else:
                problems.append(f"field {el['field']} of a {k!r} value")
        elif "index" in el:
            idx = el["index"]
            if k == "array":
                var = el.get("var") if idx == "*" else None
                if var is not None and extents is not None and isinstance(node.get("len"), int):
                    extents[var] = max(extents.get(var, 0), node["len"])
                if var is not None and rows and var in rows:
                    row = rows[var]
                    if 0 <= row < node.get("len", row + 1):
                        e = _element_at(node, row)
                        if is_zero(e) and not keep_zero:
                            skipped[0] += 1
                        else:
                            rec(e, i + 1, False, at + (row,))
                elif idx == "*":
                    pos = 0
                    for e, n in _elements(node):
                        if is_zero(e) and not keep_zero:
                            skipped[0] += n
                        else:
                            rec(e, i + 1, False, at + (pos,))
                        pos += n
                elif isinstance(idx, int):
                    rec(_element_at(node, idx), i + 1, False, at)
                else:
                    problems.append(f"index {idx!r}")
            elif first and idx in (0, "*"):
                # a pointer to one object read as a sequence: the object is row 0, there is no other row here
                if idx == "*" and rows and rows.get(el.get("var"), 0) != 0:
                    return
                rec(node, i + 1, False, at + (0,) if idx == "*" else at)
            else:
                problems.append(f"index {idx!r} of a {k!r} value")
        else:
            problems.append(f"path element {el!r}")

    rec(init, 0, True)
    return values, skipped[0], problems


def combine_paths(p1, p2):
    """Path of `ptr[..]...` where ptr = address of p1: a leading index of p2 moves along p1's last index."""
    p1, p2 = list(p1 or []), list(p2 or [])
    if p2 and isinstance(p2[0], dict) and "index" in p2[0]:
        if p1 and isinstance(p1[-1], dict) and "index" in p1[-1] and p1[-1]["index"] == 0:
            return p1[:-1] + p2
        if p2[0]["index"] == 0:
            return p1 + p2[1:]
    return p1 + p2


PATH_NOTES = ("var", "n")
# Notes that the extractor adds to a writer: where it wrote ("dst"), in which function ("in") and the number
# of its record in the section "stores" ("sid"). None of them is part of the identity of a value.
WRITER_KEYS = ("store", "copy_from", "passed_to", "fmt", "bounded_string")
WRITER_NOTES = ("dst", "in", "sid")


def strip_vars(x):
    """A value without the index variable notes of its path steps ({"index":"*","var":..,"n":..}) and without
    the destination notes of its writers ("dst", "in"): the form that identities are compared in."""
    if isinstance(x, list):
        return [strip_vars(e) for e in x]
    if isinstance(x, dict):
        if x.get("index") == "*" and ("var" in x or "n" in x):
            return {"index": "*"}
        writer = any(k in x for k in WRITER_KEYS)
        return {k: strip_vars(v) for k, v in x.items() if not (writer and k in WRITER_NOTES)}
    return x


def has_vars(x):
    if isinstance(x, list):
        return any(has_vars(e) for e in x)
    if isinstance(x, dict):
        return (x.get("index") == "*" and "var" in x) or any(has_vars(v) for v in x.values())
    return False


def star_in_base(loc):
    """True when the base of a location is itself reached through a variable index."""
    base = loc.get("base") if isinstance(loc, dict) else None
    while isinstance(base, dict):
        inner = base.get("loc")
        if not isinstance(inner, dict):
            return base.get("k") not in ("load", "addr")
        if any(isinstance(p, dict) and p.get("index") == "*" for p in inner.get("path") or []):
            return True
        base = inner.get("base")
    return False


def align_rows(read_path_, rows, dst_path, func):
    """Pins that a read of `read_path_` under the pins `rows` gives to the index variables (of function
    `func`) of a writer's destination path `dst_path` on the same base.

    Returns None when the writer cannot have written the row that is read (a constant index that is another
    row), else {variable: row}. Paths of different shape transfer nothing."""
    out = {}
    rp, dp = list(read_path_ or []), list(dst_path or [])
    if len(rp) != len(dp):
        return out
    for r, d in zip(rp, dp):
        if not isinstance(r, dict) or not isinstance(d, dict):
            return {}
        if "index" in r and "index" in d:
            ri, di = r["index"], d["index"]
            row = ri if isinstance(ri, int) else (rows or {}).get(r.get("var")) if ri == "*" else None
            if isinstance(di, int):
                if isinstance(row, int) and row != di:
                    return None
            elif di == "*":
                var = d.get("var")
                if isinstance(row, int) and isinstance(var, str) and var.startswith(str(func) + ":"):
                    if out.get(var, row) != row:
                        return {}
                    out[var] = row
            else:
                return {}
        elif "field" in r and "field" in d:
            if r["field"] != d["field"]:
                return {}
        elif "offset" in r and "offset" in d:
            if r["offset"] != d["offset"]:
                return {}
        else:
            return {}
    return out


def loc_id(loc):
    """Identity of a location: the address of a first member is the address of its container."""
    loc = strip_vars(loc)
    base = loc.get("base") if isinstance(loc, dict) else None
    path = list((loc or {}).get("path") or [])
    while path and isinstance(path[-1], dict) and (path[-1].get("field") == 0 or path[-1].get("index") == 0):
        path.pop()
    return canon({"base": base if isinstance(base, str) else canon(base), "path": path})


def fmt_value(v):
    return str(v)


BINOPS = {
    "add": lambda a, b: a + b, "sub": lambda a, b: a - b, "mul": lambda a, b: a * b,
    "and": lambda a, b: a & b, "or": lambda a, b: a | b, "xor": lambda a, b: a ^ b,
    "shl": lambda a, b: a << b, "lshr": lambda a, b: a >> b, "ashr": lambda a, b: a >> b,
    "shr": lambda a, b: a >> b,
    "udiv": lambda a, b: a // b if b else None, "sdiv": lambda a, b: int(a / b) if b else None,
    "urem": lambda a, b: a % b if b else None, "srem": lambda a, b: a % b if b else None,
}


class Evaluator:
    def __init__(self, facts, config, contexts, model, params):
        self.facts = facts
        self.config = config
        self.ctx = contexts
        self.model = model
        self.params = params
        self.stats = {"pass4_bound_hits": {"max_alts": 0, "max_depth": 0}, "extractor_cuts_seen": 0,
                      "closed_world_parameters": 0, "table_rows_skipped": 0, "zero_alternatives_dropped": 0,
                      # the counts the assumption on table contents points to (resolve.ASSUMPTIONS)
                      "events_with_other_load_paths": 0, "tables_without_default_image_filled_by_program": 0}
        self.key_cache = {}
        self.extents = {}  # index variable -> length of the longest array it was seen to index
        self.bind_cache = {}
        self.load_cache = {}
        self.images = self._image_index()
        self.root_functions = {(r.module, r.function) for r in contexts.roots}

    # ------------------------------------------------------------------ table images

    def _image_index(self):
        idx = {}
        self.image_problems = []
        g = self.params["table_filedef_global"]
        pos = self.params["table_filedef_fields"]
        for tname, tm in sorted(self.facts.tables.items()):
            fd = tm.globals.get(g)
            init = fd.get("init") if fd else None
            if not (isinstance(init, dict) and init.get("k") == "struct"):
                self.image_problems.append({"module": tname, "problem": f"no {g} initializer"})
                continue
            fields = init.get("fields") or []

            def fld(name):
                p = pos.get(name)
                f = fields[p] if isinstance(p, int) and 0 <= p < len(fields) else None
                return f.get("v") if isinstance(f, dict) and f.get("k") in ("str", "int") else None

            table_name = fld("TableName")
            obj = fld("ObjectName")
            if not table_name or not obj:
                self.image_problems.append({"module": tname, "problem": "FileDef without TableName or ObjectName"})
                continue
            idx.setdefault(table_name, []).append({
                "module": tname, "object": obj, "file": fld("TgtFilename"), "description": fld("Description"),
                "object_size": fld("ObjectSize")})
        return idx

    # ------------------------------------------------------------------ helpers

    def _cap(self, v):
        mx = self.params["max_alts"]
        if len(v.alts) > mx:
            keep = list(v.alts.items())[:mx]
            v.alts = dict(keep)
            v.why(CAT_BOUND, f"pass 4 max_alts={mx}")
            self.stats["pass4_bound_hits"]["max_alts"] += 1
        return v

    def _too_deep(self, env, v):
        if env.depth > self.params["max_depth"]:
            v.why(CAT_BOUND, f"pass 4 max_depth={self.params['max_depth']}")
            self.stats["pass4_bound_hits"]["max_depth"] += 1
            return True
        return False

    def _cut(self, av, v):
        if isinstance(av, dict) and av.get("cut"):
            self.stats["extractor_cuts_seen"] += 1
            v.why(CAT_BOUND, f"extractor {av['cut']}")

    def _unknown(self, av, v):
        why = str(av.get("why") or "unknown")
        if any(b in why for b in EXTRACTOR_BOUNDS):
            v.why(CAT_BOUND, f"extractor: {why}")
        elif why in RUNTIME_WHY:
            v.why(CAT_RUNTIME, why)
        else:
            v.why(CAT_UNSUPPORTED, why)

    def _global(self, name, module):
        g = module.globals.get(name) if module else None
        if g and g.get("init") is not None:
            return g
        for m in self.facts.modules.values():
            gg = m.globals.get(name)
            if gg and gg.get("init") is not None:
                return gg
        return g

    def call_sites(self, func, env):
        """Direct call sites of func in other modules (when it is external). Call sites in its own
        module are folded into the value by the extractor; they count here only when the facts
        record their arguments."""
        m = env.module
        sites = [(m, c) for c in m.calls_to.get(func, []) if c.get("args") is not None]
        if m.is_external(func):
            restrict = env.actor is not None and self.config.module_role.get(m.name) in \
                set(self.params["follow_module_roles"])
            for om in self.facts.modules.values():
                if om is m or func in om.functions:
                    continue
                for c in om.calls_to.get(func, []):
                    if restrict:
                        actors = {a for a, _t, _r in self.ctx.attributions(om.name, c["caller"])}
                        if env.actor not in actors:
                            continue
                    sites.append((om, c))
        return sites

    def _param_avs(self, av, env, v):
        """[(argument AV, env of the caller)] for a parameter, or reasons in v."""
        func, index = av.get("func"), av.get("index")
        if env.bindings and (func, index) in env.bindings:
            return env.bindings[(func, index)]
        sites = self.call_sites(func, env)
        with_args, without = [], 0
        for cm, c in sites:
            args = c.get("args")
            if args is None:
                without += 1
                continue
            for a in args:
                if a.get("index") == index:
                    with_args.append((a.get("value"), env.caller(cm, c["caller"])))
        if without:
            v.why(CAT_PARAM, f"parameter {index} of {func}: {without} call site(s) without recorded arguments")
        if not sites and not av.get("cut"):
            if func in self.ctx.global_address_taken:
                v.why(CAT_PARAM, f"parameter {index} of {func}, which is called through a pointer")
            elif (env.module.name, func) in self.root_functions:
                v.why(CAT_PARAM, f"parameter {index} of the entry function {func}")
            else:
                # no caller in the configuration: the alternative is empty
                self.stats["closed_world_parameters"] += 1
                v.count("closed_world_parameter")
        return with_args

    # ------------------------------------------------------------------ values

    def value(self, av, env):
        v = Vals()
        if self._too_deep(env, v):
            return v
        if not isinstance(av, dict):
            v.why(CAT_UNSUPPORTED, "argument value missing")
            return v
        self._cut(av, v)
        k = av.get("k")
        if k in ("int", "str"):
            v.add(Alt(av.get("v"), False, "constant"))
        elif k == "fn":
            v.add(Alt(av.get("v"), False, "function"))
        elif k == "zeros":
            v.add(Alt(0, False, "zero initializer"))
        elif k == "phi":
            for alt in av.get("alts") or []:
                v.merge(self.value(alt, env))
        elif k == "load":
            self._load(av, env, v)
        elif k == "addr":
            self._addr(av, env, v)
        elif k == "param":
            for a, cenv in self._param_avs(av, env, v):
                v.merge(self.value(a, cenv), source=None)
        elif k == "ret":
            callee = av.get("callee")
            if callee in self.model.value_wrappers:
                v.why(CAT_RUNTIME, f"return of value wrapper {callee} (its argument is not in the facts)")
            elif av.get("api_call"):
                v.why(CAT_RUNTIME, f"return status of {callee}")
            else:
                v.why(CAT_RUNTIME, f"return value of {callee}")
        elif k == "binop":
            self._binop(av, env, v)
        elif k == "unknown":
            self._unknown(av, v)
        elif k in ("struct", "array"):
            v.why(CAT_UNSUPPORTED, "aggregate value used as a key")
        else:
            v.why(CAT_UNSUPPORTED, f"value kind {k!r}")
        return self._cap(v)

    def _bounded_string(self, s, env, v):
        """NUL-terminated buffer helper. Read whole ASCII names at the start of the destination.
        Only constant bounds are supported. The default (if passed) replaces an empty source."""
        fn = s.get("fn")
        if fn not in self.model.buffer_transforms or s.get("scope"):
            v.why(CAT_UNSUPPORTED, f"unmodelled or overlapping buffer write by {fn}")
            return
        def constant_size(av):
            if isinstance(av, dict) and av.get("k") == "int" and not av.get("cut"):
                n = av.get("v")
                if type(n) is int and n >= 0:
                    return n
        dest_size = constant_size(s.get("dest_size"))
        source_size = constant_size(s.get("source_size"))
        if not dest_size or source_size is None:
            v.why(CAT_UNSUPPORTED, f"unknown bounds or no destination space for {fn}")
            return

        data = self.value(s.get("bounded_string"), env.deeper()) if source_size else Vals()
        if source_size == 0:
            data.add(Alt(""))
        for cat, reason in data.reasons:
            v.why(cat, reason)
        for name, count in data.counts.items():
            v.count(name, count)

        fallback = s.get("default") or {}
        if data.counts.get("zero_rows_skipped") and fallback.get("k") != "int":
            v.why(CAT_UNSUPPORTED, f"default may be selected by skipped zero rows for {fn}")
        for alt in data.list():
            text, limit = alt.value, source_size
            if isinstance(text, str):
                text = text.split("\0", 1)[0]
            if text == "":
                if fallback.get("cut") or fallback.get("trunc"):
                    v.why(CAT_UNSUPPORTED, f"incomplete default string for {fn}")
                    continue
                if fallback.get("k") == "str":
                    text, limit = fallback.get("v"), dest_size
                elif fallback.get("k") != "int" or fallback.get("v") != 0:
                    v.why(CAT_UNSUPPORTED, f"unknown default string for {fn}")
                    continue
            if not isinstance(text, str) or not text.isascii():
                v.why(CAT_UNSUPPORTED, f"non-ASCII or unknown string bytes for {fn}")
                continue
            name = text.split("\0", 1)[0][:min(limit, dest_size - 1)]
            v.add(Alt(name, alt.may, f"{fn} from {alt.source}"))
            for origin, row in data.rows.get((type(alt.value).__name__, alt.value), {}):
                v.note_rows(name, origin, [row])
                if not name:
                    v.empty_rows[(origin, row)] = True

    def _src_value(self, s, env, v, bits=None):
        if isinstance(s, dict) and s.get("cell") == "may":
            # written through a pointer read from a cell that may be another one (design.md 3.3): every value
            # of this writer is a possible value, never a certain one
            w = Vals()
            self._src_value({k: x for k, x in s.items() if k != "cell"}, env, w, bits)
            v.merge(w, may=True)
            v.count("cell_may_writers")
            return
        if not isinstance(s, dict):
            v.why(CAT_UNSUPPORTED, "source entry is not an object")
        elif "init" in s:
            v.merge(self.value(s["init"], env))
        elif "store" in s:
            v.merge(self.value(s["store"], env))
        elif "bounded_string" in s:
            if bits:
                v.why(CAT_UNSUPPORTED, "integer load from a copied string")
            else:
                self._bounded_string(s, env, v)
        elif "copy_from" in s:
            v.merge(self.value(s["copy_from"], env))
        elif "fmt" in s:
            self._fmt(s, env, v)
        elif "passed_to" in s:
            v.why(CAT_RUNTIME, f"buffer written by {s.get('passed_to')}")
        elif "api_out" in s:
            call = env.module.api_calls.get(s["api_out"])
            api = call["api"] if call else "?"
            spec = self.model.api(api) or {}
            if spec.get("op") == "receive":
                v.why(CAT_EXTERNAL, f"value written by {api} ({s['api_out']})")
            else:
                v.why(CAT_RUNTIME, f"value written by {api} ({s['api_out']}) out argument {s.get('arg')}")
        else:
            v.why(CAT_UNSUPPORTED, f"source {sorted(s)}")

    def _src_env(self, s, loc, env):
        """Environment for the value of writer `s` of the location `loc` that is read under `env`.

        Without pinned rows this is `env`. With pinned rows, the pins of the reader say nothing about the
        index variables at the writer: only the pins that the writer's destination path gives are kept
        (a writer `Dst[v].x = ...` read at row r wrote it with v == r). Returns None when the writer cannot
        have written the row that is read."""
        if env.rows is None:
            return env
        rows = {}
        if isinstance(s, dict) and isinstance(loc, dict) and "dst" in s and not s.get("scope") \
                and not star_in_base(loc):
            rows = align_rows(loc.get("path"), env.rows, s.get("dst"), s.get("in"))
            if rows is None:
                self.stats["row_writers_skipped"] = self.stats.get("row_writers_skipped", 0) + 1
                return None
            if rows:
                self.stats["row_pins_through_writers"] = self.stats.get("row_pins_through_writers", 0) + 1
        return Env(env.module, s.get("in") if isinstance(s, dict) and s.get("in") else env.func, env.actor,
                   env.depth, env.bindings, rows, env.guard)

    def _strong(self, srcs, v, stat="weak_sources_dropped"):
        """Sources of a read without the weak ones: when an API call wrote this exact location through an
        out argument, writes whose extent the extractor could not bound (scope maybe_enclosing, a write
        through the folded address of the first member of an enclosing object) are dropped
        (parameter weak_sources)."""
        if self.params.get("weak_sources") != "drop_when_exact_api_out":
            return srcs
        if not any(isinstance(s, dict) and "api_out" in s and not s.get("scope") for s in srcs):
            return srcs
        out = [s for s in srcs if not (isinstance(s, dict) and s.get("scope") == "maybe_enclosing")]
        if len(out) != len(srcs):
            n = len(srcs) - len(out)
            v.count("weak_sources_dropped", n)
            self.stats[stat] = self.stats.get(stat, 0) + n
        return out

    def _load(self, av, env, v):
        loc = av.get("loc") or {}
        base, path = loc.get("base"), loc.get("path") or []
        srcs = self._strong(av.get("from") or [], v)
        bits = av.get("bits")
        if isinstance(base, dict):
            self._pointer_read(base, path, env, v, bits, program_writes=_program_writes(srcs))
        for s in srcs:
            senv = self._src_env(s, loc, env)
            if senv is not None:
                self._src_value(s, senv, v, bits)
        if not srcs and not isinstance(base, dict):
            if isinstance(base, str) and base.startswith("@"):
                self._global_init(base[1:], path, env, v, bits)
            else:
                v.why(CAT_UNSUPPORTED, "no writer of the location recorded")

    def _addr(self, av, env, v):
        loc = av.get("loc") or {}
        base, path = loc.get("base"), loc.get("path") or []
        srcs = self._strong(av.get("from") or [], v)
        for s in srcs:
            senv = self._src_env(s, loc, env)
            if senv is not None:
                self._src_value(s, senv, v)
        if isinstance(base, dict):
            self._pointer_read(base, path, env, v, program_writes=_program_writes(srcs))
        elif srcs:
            pass
        elif isinstance(base, str) and base.startswith("@"):
            self._global_init(base[1:], path, env, v)
        else:
            v.why(CAT_UNSUPPORTED, "contents of a local buffer not recorded")

    def _global_init(self, name, path, env, v, bits=None):
        g = self._global(name, env.module)
        if not g or g.get("init") is None:
            v.why(CAT_UNSUPPORTED, f"no initializer of {name} in the facts")
            return
        empty, vrows = (None, None) if env.guard else ([], [])
        vals, skipped, problems = read_path(g["init"], path, bits, env.rows, env.guard, self.extents, empty, vrows)
        for r in empty or []:
            v.empty_rows[(f"initializer of {name}", r)] = True
        for x, r in vrows or []:
            v.note_rows(x, f"initializer of {name}", [r])
        if env.guard and not is_zero(g["init"]):
            v.count(CONFIG_READ + f"initializer of {name}")
        for p in problems:
            v.why(CAT_UNSUPPORTED, f"initializer of {name}: {p}")
        if skipped:
            v.count("zero_rows_skipped", skipped)
        for x in vals:
            v.add(Alt(x, False, f"initializer of {name}"))

    def _fmt(self, s, env, v):
        if not isinstance(s.get("fmt"), str):
            v.why(CAT_UNSUPPORTED, f"format string of {s.get('fn') or 'a formatting call'} is not constant")
            return
        if s.get("fn") in APPENDING:
            v.why(CAT_UNSUPPORTED, f"string appended with {s.get('fn')}")
            return
        args = [self.value(a, env) for a in s.get("args") or []]
        for a in args:
            for r in a.reasons:
                v.why(*r)
        if any(not a.alts for a in args):
            return
        mx = self.params["max_alts"]
        lists = [a.list() for a in args]
        n = 0
        for combo in itertools.product(*lists):
            n += 1
            if n > mx:
                v.why(CAT_BOUND, f"pass 4 max_alts={mx}")
                self.stats["pass4_bound_hits"]["max_alts"] += 1
                break
            text = c_format(s.get("fmt", ""), [a.value for a in combo])
            if text is None:
                v.why(CAT_UNSUPPORTED, f"format {s.get('fmt')!r}")
                return
            v.add(Alt(text, any(a.may for a in combo), f"{s.get('fn') or 'formatted'} {s.get('fmt')!r}"))

    def _binop(self, av, env, v):
        lhs = self.value(av.get("lhs"), env)
        rhs = self.value(av.get("rhs"), env)
        op = av.get("op")
        f = BINOPS.get(op)
        for r in lhs.reasons + rhs.reasons:
            v.why(*r)
        if f is None:
            v.why(CAT_UNSUPPORTED, f"arithmetic {op!r}")
            return
        if not lhs.alts or not rhs.alts:
            v.why(CAT_RUNTIME, f"arithmetic ({op}) on a value that is not constant")
            return
        mx, n = self.params["max_alts"], 0
        for a, b in itertools.product(lhs.list(), rhs.list()):
            n += 1
            if n > mx:
                v.why(CAT_BOUND, f"pass 4 max_alts={mx}")
                self.stats["pass4_bound_hits"]["max_alts"] += 1
                break
            if isinstance(a.value, int) and isinstance(b.value, int):
                r = f(a.value, b.value)
                if r is not None:
                    v.add(Alt(r, a.may or b.may, "arithmetic on constants"))
            else:
                v.why(CAT_UNSUPPORTED, f"arithmetic ({op}) on a non-integer value")

    # ------------------------------------------------------------------ reading through pointers

    def _pointer_read(self, ptr, path, env, v, bits=None, program_writes=False):
        """Values read at `path` through the pointer value `ptr`. program_writes: the location that is read has
        writers of its own in the program (stores, copies, string writes): for a table without a default image
        they are its contents (design.md 5)."""
        if self._too_deep(env, v):
            return
        if not isinstance(ptr, dict):
            v.why(CAT_UNSUPPORTED, "pointer value missing")
            return
        self._cut(ptr, v)
        k = ptr.get("k")
        if k == "addr":
            loc = ptr.get("loc") or {}
            base = loc.get("base")
            if isinstance(base, str) and base.startswith("@"):
                self._global_init(base[1:], combine_paths(loc.get("path"), path), env, v, bits)
            else:
                v.why(CAT_UNSUPPORTED, "read through the address of a local or computed location")
        elif k == "load":
            srcs = self._strong(ptr.get("from") or [], v)
            if not srcs:
                v.why(CAT_UNSUPPORTED, "pointer without a recorded writer")
            for s in srcs:
                if s.get("cell") == "may":
                    # the pointer was written through a cell that may be another one: what it points at is a
                    # possible value only
                    w = Vals()
                    self._pointer_read({"k": "load", "from": [{k: x for k, x in s.items() if k != "cell"}]},
                                       path, env, w, bits, program_writes)
                    v.merge(w, may=True)
                    v.count("cell_may_writers")
                elif "api_out" in s:
                    self._content_read(s, path, env, v, bits, program_writes)
                elif "passed_to" in s:
                    v.why(CAT_RUNTIME, f"pointer written by {s.get('passed_to')}")
                else:
                    inner = s.get("init", s.get("store", s.get("copy_from")))
                    if inner is None:
                        v.why(CAT_UNSUPPORTED, f"pointer source {sorted(s)}")
                    elif is_zero(inner):
                        continue  # null pointer before the pointer is set
                    else:
                        # the pointer was computed where it was stored: its own index variables are not
                        # the reader's (the reader's pins hold for the reader's path only)
                        if env.rows is not None and has_vars(inner):
                            inner = strip_vars(inner)
                        self._pointer_read(inner, path, env, v, bits, program_writes)
        elif k == "phi":
            for a in ptr.get("alts") or []:
                if isinstance(a, dict) and a.get("k") == "int" and a.get("v") == 0:
                    # a null alternative of a pointer designates nothing: nothing is read through it
                    v.count("null_pointer_alternatives_dropped")
                    self.stats["null_pointer_alternatives_dropped"] = \
                        self.stats.get("null_pointer_alternatives_dropped", 0) + 1
                    continue
                self._pointer_read(a, path, env, v, bits, program_writes)
        elif k == "param":
            for a, cenv in self._param_avs(ptr, env, v):
                if env.rows is not None and cenv.func != env.func:
                    cenv.rows = env.rows  # the path below the parameter is the reader's
                self._pointer_read(a, path, cenv, v, bits, program_writes)
        elif k == "ret":
            v.why(CAT_RUNTIME, f"read through a pointer returned by {ptr.get('callee')}")
        elif k == "unknown":
            self._unknown(ptr, v)
        else:
            v.why(CAT_UNSUPPORTED, f"read through a pointer of kind {k!r}")

    def _content_read(self, src, path, env, v, bits=None, program_writes=False):
        call = env.module.api_calls.get(src.get("api_out"))
        if call is None:
            v.why(CAT_UNSUPPORTED, f"api_out {src.get('api_out')} not in the facts of {env.module.name}")
            return
        spec = self.model.args_by_index(call["api"]).get(src.get("arg")) or {}
        entry = self.model.api(call["api"]) or {}
        if spec.get("what") in self.params["content_out_whats"]:
            effect = self.model.effects(call["api"])[0]
            keys = self.effect_keys(env.module, call, effect, env.actor, env.depth + 1, key_at=src.get("key_at"))
            if env.guard and keys.reasons:
                # the table is not known: it may be one with a default image
                v.count(CONFIG_READ + "a table whose name is not resolved")
            for r in keys.reasons:
                v.why(r[0], f"table of {call['id']}: {r[1]}")
            for kalt in keys.list():
                images = self.images.get(kalt.value)
                if not images and program_writes:
                    # a table that the program fills through its address: the writes of the location are its
                    # contents (read by the caller); the missing image is counted, it is not a reason
                    v.count("table_without_default_image_filled_by_program")
                    self.stats["tables_without_default_image_filled_by_program"] = \
                        self.stats.get("tables_without_default_image_filled_by_program", 0) + 1
                    continue
                if not images:
                    if env.guard:
                        # under a guard: a table that the program fills itself is program state
                        v.why(CAT_RUNTIME, f"contents of the table {kalt.value}, which has no default image")
                    else:
                        v.why(CAT_UNSUPPORTED, f"no default table image named {kalt.value}")
                    continue
                if len(images) > 1:
                    files = self._loaded_files(env.module, kalt.value, env.actor)
                    chosen = [i for i in images if i["file"] in files]
                    if chosen:
                        images = chosen
                        v.count("table_image_chosen_by_load_file")
                    else:
                        v.count("table_images_not_narrowed")
                for img in images:
                    tm = self.facts.tables.get(img["module"])
                    g = tm.globals.get(img["object"]) if tm else None
                    if not g or g.get("init") is None:
                        v.why(CAT_UNSUPPORTED, f"object {img['object']} of image {img['module']} not in the facts")
                        continue
                    empty, vrows = (None, None) if env.guard else ([], [])
                    vals, skipped, problems = read_path(g["init"], path, bits, env.rows, env.guard, self.extents,
                                                        empty, vrows)
                    for r in empty or []:
                        v.empty_rows[(f"default table image {kalt.value}", r)] = True
                    for x, r in vrows or []:
                        v.note_rows(x, f"default table image {kalt.value}", [r])
                    if env.guard:
                        v.count(CONFIG_READ + f"default table image {kalt.value}")
                    for p in problems:
                        v.why(CAT_UNSUPPORTED, f"default table image {kalt.value}: {p}")
                    if skipped:
                        v.count("zero_rows_skipped", skipped)
                        self.stats["table_rows_skipped"] += skipped
                    for x in vals:
                        v.add(Alt(x, True, f"default table image {kalt.value}"))
        elif entry.get("op") == "receive":
            v.why(CAT_EXTERNAL, f"contents of a message received by {call['api']} ({call['id']})")
        else:
            v.why(CAT_RUNTIME, f"contents behind a pointer written by {call['api']} ({call['id']})")

    def other_load_paths(self, module, table_key, actor):
        """Calls in `module` that load the table `table_key` from an address (an argument whose model 'what' is
        in load_source_type_whats has the model's value for 'address'): the table can get its contents from
        somewhere else than its default image. Evidence only (design.md 5, the assumption on table contents);
        these loads are not key alternatives."""
        ck = ("other_load", module.name, table_key, actor)
        if ck in self.load_cache:
            return self.load_cache[ck]
        self.load_cache[ck] = []
        out = []
        whats = set(self.params["load_source_type_whats"])
        for call in module.api_calls.values():
            types = {i: a for i, a in self.model.args_by_index(call["api"]).items() if a.get("what") in whats
                     and isinstance(a.get("values"), dict) and isinstance(a["values"].get("address"), int)}
            if not types:
                continue
            effect = self.model.effects(call["api"])[0]
            k = self.effect_keys(module, call, effect, actor, 1)
            if table_key not in [a.value for a in k.list()]:
                continue
            for a in call.get("args") or []:
                spec = types.get(a.get("index"))
                if spec is None:
                    continue
                vals = self.value(a.get("value"), Env(module, call["caller"], actor, 1))
                if spec["values"]["address"] in [x.value for x in vals.list()]:
                    site = call.get("site") or {}
                    out.append({"call": call["id"], "api": call["api"],
                                "loc": f"{clean_file(site.get('file'))}:{site.get('line')}",
                                "source": "address"})
        self.load_cache[ck] = out
        return out

    def _loaded_files(self, module, table_key, actor):
        """Base names of the constant file names that calls in `module` load into the table `table_key`
        (arguments whose model 'what' is in load_source_whats)."""
        ck = (module.name, table_key, actor)
        if ck in self.load_cache:
            return self.load_cache[ck]
        self.load_cache[ck] = set()
        files = set()
        whats = set(self.params["load_source_whats"])
        for call in module.api_calls.values():
            idx = [i for i, a in self.model.args_by_index(call["api"]).items() if a.get("what") in whats]
            if not idx:
                continue
            effect = self.model.effects(call["api"])[0]
            k = self.effect_keys(module, call, effect, actor, 1)
            if table_key not in [a.value for a in k.list()]:
                continue
            for a in call.get("args") or []:
                if a.get("index") in idx:
                    for alt in self.value(a.get("value"), Env(module, call["caller"], actor, 1)).list():
                        if isinstance(alt.value, str) and alt.value:
                            files.add(alt.value.rsplit("/", 1)[-1])
        self.load_cache[ck] = files
        return files

    # ------------------------------------------------------------------ handles

    def handle_producers(self, av, env, v):
        """[(module, api call)] that wrote the handle value av; reasons go to v."""
        out = []
        if self._too_deep(env, v):
            return out
        if not isinstance(av, dict):
            v.why(CAT_UNSUPPORTED, "handle value missing")
            return out
        self._cut(av, v)
        k = av.get("k")
        if k == "load":
            srcs = self._strong(av.get("from") or [], v)
            if not srcs:
                v.why(CAT_UNSUPPORTED, "handle location without a recorded writer")
            for s in srcs:
                if "api_out" in s:
                    call = env.module.api_calls.get(s["api_out"])
                    if call is None:
                        v.why(CAT_UNSUPPORTED, f"api_out {s['api_out']} not in the facts")
                    else:
                        out.append((env.module, call, s.get("arg"), s.get("key_at")))
                elif "store" in s or "copy_from" in s:
                    inner = s.get("store", s.get("copy_from"))
                    if is_zero(inner):
                        v.count("handle_zero_value_ignored")
                    else:
                        out += self.handle_producers(inner, env, v)
                elif "init" in s:
                    v.count("handle_initial_value_ignored")
                elif "passed_to" in s:
                    v.why(CAT_RUNTIME, f"handle written by {s.get('passed_to')}")
                else:
                    v.why(CAT_UNSUPPORTED, f"handle source {sorted(s)}")
        elif k == "phi":
            for a in av.get("alts") or []:
                out += self.handle_producers(a, env, v)
        elif k == "param":
            for a, cenv in self._param_avs(av, env, v):
                out += self.handle_producers(a, cenv, v)
        elif k == "ret":
            v.why(CAT_RUNTIME, f"handle returned by {av.get('callee')}")
        elif k in ("int", "zeros"):
            v.why(CAT_UNSUPPORTED, "constant used as a handle")
        elif k == "unknown":
            self._unknown(av, v)
        else:
            v.why(CAT_UNSUPPORTED, f"handle value of kind {k!r}")
        return out

    def handle_keys(self, av, env, rtype):
        v = Vals()
        prods = self.handle_producers(av, env, v)
        seen = set()
        uniq = []
        for pm, pc, arg, key_at in prods:
            ident = (pm.name, pc["id"], canon(key_at) if key_at else None)
            if ident not in seen:
                seen.add(ident)
                uniq.append((pm, pc, arg, key_at))
        for pm, pc, arg, key_at in uniq:
            effects = [e for e in self.model.effects(pc["api"]) if e.resource == rtype]
            if not effects:
                types = sorted({e.resource for e in self.model.effects(pc["api"])})
                v.why(CAT_UNSUPPORTED, f"handle from {pc['api']} ({pc['id']}) refers to {types}, not {rtype}")
                continue
            keys = self.effect_keys(pm, pc, effects[0], env.actor, env.depth + 1, key_at=key_at)
            v.merge(keys, may=len(uniq) > 1, source=f"handle from {pc['id']} ({pc['api']})")
        return v

    # ------------------------------------------------------------------ locations

    def loc_ids(self, av, env, v):
        return [lid for lid, _loc in self.loc_pairs(av, env, v)]

    def loc_pairs(self, av, env, v, direct=True):
        """[(identity, location or None)]: the location (with its index variables) is given for an address
        that the value is directly, not for one that was read back from memory or came from a caller."""
        out = []
        if self._too_deep(env, v):
            return out
        if not isinstance(av, dict):
            v.why(CAT_UNSUPPORTED, "location value missing")
            return out
        k = av.get("k")
        if k == "addr":
            out.append((loc_id(av.get("loc") or {}), (av.get("loc") or {}) if direct else None))
        elif k == "phi":
            for a in av.get("alts") or []:
                out += self.loc_pairs(a, env, v, direct)
        elif k == "load":
            out.append((canon(strip_vars(av)), None))
            for s in av.get("from") or []:
                inner = s.get("store", s.get("init", s.get("copy_from"))) if isinstance(s, dict) else None
                if isinstance(inner, dict) and inner.get("k") in ("addr", "phi", "load") and not is_zero(inner):
                    out += self.loc_pairs(inner, env, v, False)
        elif k == "param":
            for a, cenv in self._param_avs(av, env, v):
                out += self.loc_pairs(a, cenv, v, False)
        elif k == "ret" and isinstance(av.get("site"), dict):
            # a buffer returned by one call site (e.g. an allocated message buffer): the call site is the
            # identity of the buffer within the module
            out.append((canon({"ret": av.get("callee"), "site": av.get("site")}), None))
        else:
            v.why(CAT_UNSUPPORTED, f"location of kind {k!r}")
        return out

    def _binds(self, module):
        if module.name in self.bind_cache:
            return self.bind_cache[module.name]
        idx = {}
        for call in module.api_calls.values():
            b = self.model.binds(call["api"])
            if not b:
                continue
            loc_arg, _key_arg = b
            av = next((a.get("value") for a in call.get("args") or [] if a.get("index") == loc_arg), None)
            scratch = Vals()
            seen = set()
            for lid, loc in self.loc_pairs(av, Env(module, call["caller"]), scratch):
                if lid not in seen:
                    seen.add(lid)
                    idx.setdefault(lid, []).append((call, loc))
        self.bind_cache[module.name] = idx
        return idx

    def location_keys(self, av, env, rtype):
        v = Vals()
        pairs = self.loc_pairs(av, env, v)
        ids = list(dict.fromkeys(lid for lid, _l in pairs))
        found, bind_rows = [], {}
        for lid, rloc in pairs:
            for call, bloc in self._binds(env.module).get(lid, []):
                if call not in found:
                    found.append(call)
                if env.rows is not None:
                    # pins of the reader carried to the index variables of the bind call's location argument
                    # (the bind call wrote row r of the buffer array with its variable equal to r)
                    rows = {}
                    if rloc is not None and bloc is not None and not star_in_base(rloc):
                        rows = align_rows(rloc.get("path"), env.rows, bloc.get("path"), call["caller"])
                    old = bind_rows.get(call["id"], rows)
                    bind_rows[call["id"]] = rows if rows == old else {}
        if not found:
            if ids:
                v.why(CAT_UNSUPPORTED, "no bind call on the location")
            return v
        for call in found:
            if env.rows is not None and bind_rows.get(call["id"]) is None:
                continue  # this bind call is on another row
            effects = [e for e in self.model.effects(call["api"]) if e.resource == rtype]
            loc_arg, key_arg = self.model.binds(call["api"])
            spec = self.model.args_by_index(call["api"]).get(key_arg) or {}
            kav = next((a.get("value") for a in call.get("args") or [] if a.get("index") == key_arg), None)
            raw = self.value(kav, Env(env.module, call["caller"], env.actor, env.depth + 1, env.bindings,
                                      bind_rows.get(call["id"]) if env.rows is not None else None))
            keys = self.normalize(raw, spec.get("normalize") or "{value}", env.actor)
            if not effects and rtype != (self.model.api(call["api"]) or {}).get("resource"):
                v.why(CAT_UNSUPPORTED, f"bind {call['api']} is not on {rtype}")
                continue
            v.merge(keys, may=len(found) > 1, source=f"bound by {call['id']} ({call['api']})")
        return v

    # ------------------------------------------------------------------ keys

    def normalize(self, raw, template, actor):
        v = Vals()
        for r in raw.reasons:
            v.why(*r)
        for k, n in raw.counts.items():
            v.count(k, n)
        for a in raw.list():
            if self.params["drop_zero_alternatives"] and a.value in (0, ""):
                v.count("zero_alternatives_dropped")
                self.stats["zero_alternatives_dropped"] += 1
                # the rows that this alternative was read from: a zero that was read on the way to another
                # value (and is not an alternative of the key) is not a row without a key
                for src_row in raw.rows.get((type(a.value).__name__, a.value)) or {}:
                    if src_row in raw.empty_rows:
                        v.empty_rows[src_row] = True
                continue
            if "{app}" in template and not actor:
                v.why(CAT_CONTEXT, "the key names the calling application, which is not known")
                continue
            text = template.replace("{app}", actor or "").replace("{value}", fmt_value(a.value))
            v.add(Alt(text, a.may, a.source))
            d = raw.rows.get((type(a.value).__name__, a.value))
            if d:
                v.rows.setdefault((type(text).__name__, text), {}).update(d)
        return v

    # ------------------------------------------------------------------ links

    def _link_spec(self, name):
        """(from type, link spec) of a link declared under resource_types.<t>.links."""
        for rtype, rt in self.model.resource_types.items():
            links = rt.get("links") if isinstance(rt, dict) else None
            if isinstance(links, dict) and isinstance(links.get(name), dict):
                return rtype, links[name]
        return None, None

    @staticmethod
    def _arg_effect(effects, rtype, index):
        return next((e for e in effects if e.resource == rtype and e.key.get("kind") == "arg"
                     and e.key.get("index") == index), None)

    def link_index(self, name):
        """{from key: {to key: [call ids]}} over every API call that makes link `name`
        (model: links.<name>.made_by {API: {pipe_arg, key_arg}})."""
        cache = getattr(self, "_link_cache", None)
        if cache is None:
            cache = self._link_cache = {}
        if name in cache:
            return cache[name]
        from_type, spec = self._link_spec(name)
        idx = {}
        stats = {"calls": 0, "calls_unresolved": 0}
        cache[name] = (idx, stats, from_type, spec)
        if spec is None:
            return cache[name]
        to_type = spec.get("to")
        for api, mb in (spec.get("made_by") or {}).items():
            if not isinstance(mb, dict) or "pipe_arg" not in mb or "key_arg" not in mb:
                continue
            effs = self.model.effects(api)
            pe = self._arg_effect(effs, from_type, mb["pipe_arg"])
            ke = self._arg_effect(effs, to_type, mb["key_arg"])
            if pe is None or ke is None:
                continue
            for mname, m in sorted(self.facts.modules.items()):
                for c in m.api_calls.values():
                    if c["api"] != api:
                        continue
                    stats["calls"] += 1
                    actors = sorted({a for a, _t, _r in self.ctx.attributions(mname, c["caller"])},
                                    key=lambda a: a or "") or [None]
                    linked = False
                    for actor in actors:
                        pv = self.effect_keys(m, c, pe, actor)
                        kv = self.effect_keys(m, c, ke, actor)
                        for p in pv.list():
                            for k in kv.list():
                                linked = True
                                ids = idx.setdefault(p.value, {}).setdefault(k.value, [])
                                if c["id"] not in ids:
                                    ids.append(c["id"])
                    if not linked:
                        stats["calls_unresolved"] += 1
        return cache[name]

    def link_keys(self, module, call, kf, actor, depth=0):
        """Keys of the `to` type that link kf['link'] connects to the resource of argument kf['of_arg']:
        the message IDs subscribed to the pipe a receive or delete names."""
        v = Vals()
        idx, _stats, from_type, spec = self.link_index(kf.get("link"))
        if spec is None:
            v.why(CAT_UNSUPPORTED, f"link {kf.get('link')} is not declared in the model")
            return v
        pe = self._arg_effect(self.model.effects(call["api"]), from_type, kf.get("of_arg"))
        if pe is None:
            v.why(CAT_UNSUPPORTED, f"argument {kf.get('of_arg')} of {call['api']} does not key {from_type}")
            return v
        pv = self.effect_keys(module, call, pe, actor, depth)
        for r in pv.reasons:
            v.why(*r)
        for p in pv.list():
            linked = idx.get(p.value) or {}
            if not linked:
                v.why(CAT_UNSUPPORTED, f"no call links {from_type} {p.value!r} ({kf.get('link')})")
                continue
            for k, ids in sorted(linked.items(), key=lambda kv: str(kv[0])):
                src = f"link {kf.get('link')} of {from_type} {p.value} by {','.join(sorted(set(ids))[:4])}"
                v.add(Alt(k, True if (len(linked) > 1 or p.may) else False, src))
        return v

    def effect_keys(self, module, call, effect, actor, depth=0, rows=None, key_at=None):
        """Keys of one effect of a call. With `rows` ({index variable of the caller: row}) the key is the one
        of those rows; such a request is not cached. With `key_at` (the extractor's arguments of the call that
        wrote a location that is read, design.md 3.12) those arguments replace the call's own; not cached."""
        if key_at:
            over = {a.get("index"): a.get("value") for a in key_at if isinstance(a, dict)}
            call = dict(call, args=[dict(a, value=over[a.get("index")]) if a.get("index") in over else a
                                    for a in call.get("args") or []])
            self.stats["api_out_key_at_used"] = self.stats.get("api_out_key_at_used", 0) + 1
            ck = (module.name, call["id"], effect.name, effect.index, actor, canon(key_at))
            if ck in self.key_cache:
                cached = self.key_cache[ck]
                if cached is None:
                    v = Vals()
                    v.why(CAT_UNSUPPORTED, f"cyclic key resolution at {call['id']}")
                    return v
                return cached
            self.key_cache[ck] = None
            v = self._arg_keys(module, call, effect, actor, Env(module, call["caller"], actor, depth))
            if depth and any(c == CAT_BOUND and d.startswith("pass 4 max_depth") for c, d in v.reasons):
                del self.key_cache[ck]
            else:
                self.key_cache[ck] = v
            return v
        if rows is not None:
            env = Env(module, call["caller"], actor, depth, None, rows)
            kf = effect.key
            if kf["kind"] != "arg":
                return self.effect_keys(module, call, effect, actor, depth)
            av = next((a.get("value") for a in call.get("args") or [] if a.get("index") == kf["index"]), None)
            if av is None:
                return self.effect_keys(module, call, effect, actor, depth)
            if kf.get("via") == "handle":
                return self.handle_keys(av, env, effect.resource)
            if kf.get("via") == "location":
                return self.location_keys(av, env, effect.resource)
            return self.normalize(self.value(av, env), kf.get("normalize") or "{value}", actor)
        ck = (module.name, call["id"], effect.name, effect.index, actor)
        if ck in self.key_cache:
            cached = self.key_cache[ck]
            if cached is None:
                v = Vals()
                v.why(CAT_UNSUPPORTED, f"cyclic key resolution at {call['id']}")
                return v
            return cached
        self.key_cache[ck] = None
        v = self._arg_keys(module, call, effect, actor, Env(module, call["caller"], actor, depth))
        if depth and any(c == CAT_BOUND and d.startswith("pass 4 max_depth") for c, d in v.reasons):
            del self.key_cache[ck]  # cut by the depth of this request; resolve again from a shallower one
        else:
            self.key_cache[ck] = v
        return v

    def _arg_keys(self, module, call, effect, actor, env):
        depth = env.depth
        kf = effect.key
        v = Vals()
        if kf["kind"] == "arg":
            av = next((a.get("value") for a in call.get("args") or [] if a.get("index") == kf["index"]), None)
            if av is None:
                v.why(CAT_UNSUPPORTED, f"argument {kf['index']} of {call['api']} not in the facts")
            elif kf.get("via") == "handle":
                v = self.handle_keys(av, env, effect.resource)
            elif kf.get("via") == "location":
                v = self.location_keys(av, env, effect.resource)
            else:
                v = self.normalize(self.value(av, env), kf.get("normalize") or "{value}", actor)
        elif kf["kind"] == "const":
            v.add(Alt(fmt_value(kf["value"]), False, "constant of the model"))
        elif kf["kind"] == "caller":
            if actor:
                v.add(Alt(actor, False, "calling application"))
            else:
                v.why(CAT_CONTEXT, "the key is the calling application, which is not known")
        elif kf["kind"] == "link":
            v = self.link_keys(module, call, kf, actor, depth)
        else:
            v.why(CAT_UNSUPPORTED, f"key form {kf['kind']} is not machine-readable")
        return v
