"""Facts of the extractor (design.md 3.3): loading and indexes."""

import glob
import os

from .util import ResdepError, load_json, require

REQUIRED = ("module", "functions", "calls", "api_calls", "globals")


def clean_file(name):
    if isinstance(name, str) and name.startswith("./"):
        return name[2:]
    return name


def fn_names_in(av, out):
    """Collect function names that appear as {"k":"fn"} anywhere inside a JSON value."""
    if isinstance(av, dict):
        if av.get("k") == "fn" and isinstance(av.get("v"), str):
            out.add(av["v"])
        for v in av.values():
            fn_names_in(v, out)
    elif isinstance(av, list):
        for v in av:
            fn_names_in(v, out)
    return out


class ModuleFacts:
    def __init__(self, path, data):
        self.path = path
        self.data = data
        where = os.path.basename(path)
        for k in REQUIRED:
            require(data, k, f"facts {where}")
            if k != "module" and not isinstance(data[k], list):
                raise ResdepError(f"facts {where}: field '{k}' must be a list")
        self.name = data["module"]
        self.params = data.get("params") or {}
        self.tool = data.get("tool") or {}
        self.functions = {}
        for i, f in enumerate(data["functions"]):
            n = require(f, "name", f"facts {where}: functions[{i}]")
            self.functions[n] = f
        self.calls = data["calls"]
        self.calls_by_caller = {}
        self.calls_to = {}
        for i, c in enumerate(self.calls):
            require(c, "caller", f"facts {where}: calls[{i}]")
            self.calls_by_caller.setdefault(c["caller"], []).append(c)
            if c.get("callee"):
                self.calls_to.setdefault(c["callee"], []).append(c)
        self.api_calls = {}
        self.api_calls_by_caller = {}
        for i, a in enumerate(data["api_calls"]):
            ctx = f"facts {where}: api_calls[{i}]"
            for k in ("id", "api", "caller", "args"):
                require(a, k, ctx)
            self.api_calls[a["id"]] = a
            self.api_calls_by_caller.setdefault(a["caller"], []).append(a)
        self.globals = {}
        for i, g in enumerate(data["globals"]):
            n = require(g, "name", f"facts {where}: globals[{i}]")
            self.globals[n] = g
        self.param_flows = data.get("param_flows") or []
        # stores that guard operands list as writers, with the guards of each store (design.md 3.10)
        self.stores = {st.get("sid"): st for st in data.get("stores") or [] if isinstance(st, dict)}
        # functions whose address is taken inside this module
        self.address_taken = set()
        for c in self.calls:
            for fa in c.get("fn_args") or []:
                if isinstance(fa, dict) and fa.get("fn"):
                    self.address_taken.add(fa["fn"])
            if c.get("target") is not None:
                fn_names_in(c["target"], self.address_taken)
        for g in self.globals.values():
            fn_names_in(g.get("init"), self.address_taken)
        for a in self.api_calls.values():
            for arg in a.get("args") or []:
                fn_names_in(arg.get("value"), self.address_taken)

    def is_external(self, fn):
        f = self.functions.get(fn)
        return f is not None and f.get("linkage", "external") != "internal"

    def bound_hits(self):
        """Bound hits of the extractor run, and (prefixed 'api_args_cut.') the API arguments they cut."""
        out = {k: v for k, v in (self.params.get("bound_hits") or {}).items() if isinstance(v, int)}
        for k, v in (self.params.get("api_args_cut") or {}).items():
            if isinstance(v, int):
                out["api_args_cut." + k] = v
        return out


class FactsSet:
    def __init__(self, path):
        self.path = path
        self.modules = {}
        self.tables = {}
        self.defined_in = {}  # external function name -> [module names]

    @classmethod
    def load(cls, path):
        if not os.path.isdir(path):
            raise ResdepError(f"facts directory not found: {path}")
        fs = cls(path)
        files = sorted(glob.glob(os.path.join(path, "*.json")))
        tfiles = sorted(glob.glob(os.path.join(path, "tables", "*.json")))
        if not files:
            raise ResdepError(f"{path}: no facts files (*.json)")
        for f in files + tfiles:
            data = load_json(f, "facts file")
            m = ModuleFacts(f, data)
            is_table = f in tfiles or str(m.name).startswith("tables/")
            if m.name in fs.modules or m.name in fs.tables:
                raise ResdepError(f"{f}: module '{m.name}' appears in two facts files")
            (fs.tables if is_table else fs.modules)[m.name] = m
        for name, m in fs.modules.items():
            for fn in m.functions:
                if m.is_external(fn):
                    fs.defined_in.setdefault(fn, []).append(name)
        return fs

    def get(self, name):
        return self.modules.get(name) or self.tables.get(name)

    def bound_hits(self):
        total, per_module = {}, {}
        for name, m in list(self.modules.items()) + list(self.tables.items()):
            bh = m.bound_hits()
            nz = {k: v for k, v in bh.items() if v}
            if nz:
                per_module[name] = nz
            for k, v in bh.items():
                total[k] = total.get(k, 0) + v
        return total, per_module

    def extractor_params(self):
        """Parameters of the extractor runs (without the hit counts), with the modules that used each setting."""
        seen = {}
        for name, m in list(self.modules.items()) + list(self.tables.items()):
            # (the closed world, the member-extent record and the type rule have run.json sections of their own)
            p = {k: v for k, v in m.params.items()
                 if k not in ("bound_hits", "api_args_cut", "api_args", "closed_world", "member_extent",
                              "type_rule")}
            key = repr(sorted(p.items()))
            seen.setdefault(key, (p, []))[1].append(name)
        return [{"params": p, "modules": len(mods)} for p, mods in seen.values()]
