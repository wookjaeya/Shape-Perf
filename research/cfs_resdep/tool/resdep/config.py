"""Mission configuration: applications from the startup script, core services from the
CFE_<X>_ModuleEntry initializers or from one table of typed rows (parameter core_object_table), and
the role of every module."""

import re

from .startup import entry_stem, map_entry

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Module roles.
APP, LIB, CORE, CORE_LIB, SUPPORT, TABLE = "app", "lib", "core", "core-lib", "support", "table"
PLATFORM = "platform"


class Actor:
    def __init__(self, name, kind, module, entry, origin):
        self.name = name
        self.kind = kind  # "app" or "core"
        self.module = module
        self.entry = entry
        self.origin = origin

    def to_json(self):
        return {"name": self.name, "kind": self.kind, "module": self.module, "entry": self.entry,
                "origin": self.origin}


def struct_field(av, pos):
    if not isinstance(av, dict) or av.get("k") != "struct":
        return None
    fields = av.get("fields") or []
    if isinstance(pos, int) and 0 <= pos < len(fields):
        return fields[pos]
    return None


class Config:
    def __init__(self):
        self.entries = []
        self.apps = {}
        self.cores = {}
        self.platform_entries = []
        self.libs = []
        self.module_role = {}
        self.module_owner = {}
        self.startup_actor = None
        self.problems = []
        # startup entries whose module the manifest lists as not analysed (their code is not in the facts)
        self.not_analysed = []
        self.core_object_table = None

    def actor(self, name):
        return self.apps.get(name) or self.cores.get(name)

    def actor_kind(self, name):
        a = self.actor(name)
        if a:
            return a.kind
        if name == PLATFORM and self.platform_entries:
            return PLATFORM
        return None

    def to_json(self):
        return {
            "startup_entries": self.entries,
            "apps": [a.to_json() for a in self.apps.values()],
            "core_services": [a.to_json() for a in self.cores.values()],
            "libraries": self.libs,
            "platform_entries": self.platform_entries,
            "startup_actor": self.startup_actor,
            "module_roles": self.module_role,
            "not_analysed": self.not_analysed,
            "core_object_table": self.core_object_table,
            "problems": self.problems,
        }


def object_table_rows(init):
    """(index, element) of the rows of an array initializer; a run of zeros stands for that many empty rows
    and is given once, with the index of its first row and its length as third item."""
    pos = 0
    for e in (init.get("elems") or []) if isinstance(init, dict) and init.get("k") == "array" else []:
        n = int(e.get("n", 1) or 1) if isinstance(e, dict) and e.get("k") == "zeros" else 1
        yield pos, e, n
        pos += n


def core_services_from_object_table(c, facts, params):
    """Core services of a cFE that declares them as rows of one table (parameter core_object_table): the rows
    whose ObjectType is one of the recorded core-task values. The name is the ObjectName string and the entry function
    the function in the FuncPtrUnion field (a union: the facts show it as a struct with one member). The
    service's module is the one module that defines the entry function, not the module that holds the table."""
    tab = params.get("core_object_table")
    if not tab:
        return
    fields = tab.get("fields") or {}
    need = ("ObjectType", "ObjectName", "FuncPtrUnion")
    if not isinstance(tab.get("global"), str) or any(not isinstance(fields.get(f), int) for f in need) \
            or not isinstance(tab.get("core_task_types"), list) or not tab["core_task_types"] \
            or any(not isinstance(t, int) for t in tab["core_task_types"]):
        c.problems.append({"what": "parameter core_object_table is incomplete",
                           "detail": "needs global, fields ObjectType/ObjectName/FuncPtrUnion (positions) and "
                                     "core_task_types (a list of ObjectType values)"})
        return
    found = [(mname, m.globals[tab["global"]]) for mname, m in sorted(facts.modules.items())
             if tab["global"] in m.globals and (m.globals[tab["global"]] or {}).get("init")]
    if len(found) != 1:
        c.problems.append({"what": "core object table not found in exactly one module", "global": tab["global"],
                           "modules": [m for m, _g in found]})
        return
    mname, g = found[0]
    by_type, rows = {}, 0
    not_int, typed = [], 0   # rows whose ObjectType is not an integer; rows of one of core_task_types
    for idx, e, n in object_table_rows(g["init"]):
        rows += n
        if not isinstance(e, dict) or e.get("k") != "struct":
            by_type["0"] = by_type.get("0", 0) + n  # a row of zeros: ObjectType 0
            continue
        ot = struct_field(e, fields["ObjectType"])
        tv = ot.get("v") if isinstance(ot, dict) and ot.get("k") == "int" else None
        by_type[str(tv)] = by_type.get(str(tv), 0) + 1
        if tv is None:
            # the position given for ObjectType does not hold an integer in this row: the positions of the
            # parameter do not fit the table
            not_int.append(idx)
            continue
        if tv not in tab["core_task_types"]:
            continue
        typed += 1
        nm = struct_field(e, fields["ObjectName"])
        fp = struct_field(e, fields["FuncPtrUnion"])
        while isinstance(fp, dict) and fp.get("k") == "struct" and len(fp.get("fields") or []) == 1:
            fp = fp["fields"][0]
        if not (isinstance(nm, dict) and nm.get("k") == "str" and nm.get("v")):
            c.problems.append({"what": "core object table row without an ObjectName string", "module": mname,
                               "global": tab["global"], "row": idx})
            continue
        if not (isinstance(fp, dict) and fp.get("k") == "fn"):
            c.problems.append({"what": "core object table row without an entry function", "module": mname,
                               "global": tab["global"], "row": idx, "name": nm["v"]})
            continue
        name, entry = nm["v"], fp["v"]
        defs = facts.defined_in.get(entry) or []
        if len(defs) != 1:
            c.problems.append({"what": "entry function of a core object table row is not defined in exactly "
                                       "one module", "row": idx, "name": name, "function": entry,
                               "modules": list(defs)})
            continue
        owner = defs[0]
        if name in c.cores:
            c.problems.append({"what": "core service declared twice", "name": name, "row": idx})
            continue
        role = c.module_role.get(owner)
        if role in (APP, LIB):
            c.problems.append({"what": "module is both in the startup script and a core service", "module": owner})
            continue
        if role == CORE and c.module_owner.get(owner) != name:
            c.problems.append({"what": "module defines the entry functions of two core services",
                               "module": owner, "names": [c.module_owner.get(owner), name]})
            continue
        origin = {"global": tab["global"], "module": mname, "row": idx, "evidence": tab.get("evidence")}
        c.cores[name] = Actor(name, "core", owner, entry, origin)
        c.module_role[owner] = CORE
        c.module_owner[owner] = name
    if not_int:
        c.problems.append({"what": "core object table rows whose ObjectType field is not an integer: the field "
                                   "positions of core_object_table do not fit the table",
                           "module": mname, "global": tab["global"], "field": fields["ObjectType"],
                           "rows": not_int[:20], "count": len(not_int)})
    if not typed:
        c.problems.append({"what": "no row of the core object table has one of core_task_types: no core service "
                                   "is taken from it",
                           "module": mname, "global": tab["global"], "core_task_types": list(tab["core_task_types"]),
                           "rows_by_object_type": dict(by_type)})
    c.core_object_table = {"global": tab["global"], "module": mname, "rows": rows, "rows_by_object_type": by_type,
                           "core_task_types": list(tab["core_task_types"]),
                           "core_services": sorted(n for n, a in c.cores.items()
                                                   if (a.origin or {}).get("global") == tab["global"])}


def psp_base_entries(facts, modules_json):
    """Recover platform startup functions from the built PSP's base module list.

    The dispatch contract is CFE_PSP_ModuleInitList in cfe_psp_module.c.
    It reads each row's API pointer and calls its Init slot, stopping at
    the first null name and skipping invalid modules.
    """
    table_name = "CFE_PSP_BASE_MODULE_LIST"
    startup = "OS_Application_Startup"
    init_name = "CFE_PSP_ModuleInit"
    dispatch = "CFE_PSP_ModuleInitList"

    def definition(name):
        modules = facts.defined_in.get(name, [])
        return facts.modules[modules[0]] if len(modules) == 1 else None

    def direct(module, caller, callee):
        return module and any(not c.get("indirect") and c.get("callee") == callee
                              for c in module.calls_by_caller.get(caller, []))

    # The OSAL BSP can also define a weak default startup function. The
    # platform implementation and its dispatcher must both be in the PSP.
    startup_modules = [m for m in facts.defined_in.get(startup, [])
                       if modules_json.get(m, {}).get("kind") == "psp"]
    init_module = definition(init_name)
    dispatcher = definition(dispatch)
    if (len(startup_modules) != 1 or not init_module or not dispatcher
            or any(modules_json.get(m.name, {}).get("kind") != "psp" for m in (init_module, dispatcher))
            or not direct(facts.modules[startup_modules[0]], startup, init_name)
            or not direct(init_module, init_name, dispatch)):
        return

    def uses_init_slot(target):
        if target.get("cut"):
            return False
        if target.get("k") == "phi":
            return any(uses_init_slot(a) for a in target.get("alts", []))
        loc = target.get("loc", {})
        base = loc.get("base")
        if target.get("k") != "load" or loc.get("path") != [{"field": 2}]:
            return False
        if not isinstance(base, dict) or base.get("k") != "load" or base.get("cut"):
            return False
        ref = base.get("loc", {})
        path = ref.get("path", [])
        return (ref.get("base") == "@" + table_name and len(path) == 2
                and path[0].get("index") == "*" and path[1] == {"field": 1})

    sites = [c.get("site") for c in dispatcher.calls_by_caller.get(dispatch, [])
             if c.get("indirect") and uses_init_slot(c.get("target") or {})]
    if len(sites) != 1:
        return

    def constant_global(name):
        globals_ = [(m, m.globals[name]) for m in facts.modules.values()
                    if name in m.globals and m.globals[name].get("init")]
        if len(globals_) == 1 and globals_[0][1].get("constant"):
            return globals_[0]
        return None, {}

    table_module, table = constant_global(table_name)
    for row, entry, _ in object_table_rows(table.get("init")):
        name = struct_field(entry, 0) or {}
        if name.get("k") != "str" or not name.get("v"):
            break  # the list is terminated by a null name
        api_ptr = struct_field(entry, 1) or {}
        loc = api_ptr.get("loc", {})
        symbol = loc.get("base")
        if (api_ptr.get("k") != "addr" or api_ptr.get("cut") or loc.get("path")
                or not isinstance(symbol, str) or not symbol.startswith("@")):
            continue
        api_module, api = constant_global(symbol[1:])
        module_type = struct_field(api.get("init"), 0) or {}
        init = struct_field(api.get("init"), 2) or {}
        if module_type.get("k") != "int" or not module_type.get("v") or init.get("k") != "fn" or init.get("cut"):
            continue
        fn = init.get("v")
        owner = api_module if fn in api_module.functions else definition(fn)
        if owner:
            yield {"module": owner.name, "entry": fn, "origin": {
                "global": table_name, "module": table_module.name, "row": row, "name": name["v"],
                "api_global": symbol[1:], "api_module": api_module.name, "dispatch_site": sites[0]}}


def build_config(entries, modules_json, facts, model, params, not_analysed=None):
    c = Config()
    not_analysed = not_analysed or {}
    no_entry = params.get("startup_no_entry_symbol")
    c.entries = entries
    # tables first: their facts live under facts/tables
    for name in facts.tables:
        c.module_role[name] = TABLE
    for name, m in modules_json.items():
        if m.get("kind") == "table":
            c.module_role.setdefault("tables/" + name if ("tables/" + name) in facts.tables else name, TABLE)

    for e in entries:
        if not e["valid"]:
            c.problems.append({"what": "startup entry ignored", "line": e["line"], "detail": e["problem"]})
            continue
        mod, how = map_entry(e, modules_json)
        e["module"] = mod
        e["mapped_by"] = how
        if mod is None:
            na = not_analysed.get(entry_stem(e))
            if na is not None:
                # the manifest says why this module has no bitcode: recorded, and its code is not in the events
                c.not_analysed.append({"line": e["line"], "type": e["type"], "name": e["name"],
                                       "file": e["file"], "entry": e["entry"],
                                       "module": na.get("name"), "reason": na.get("reason")})
                continue
            c.problems.append({"what": "startup entry without module", "line": e["line"], "name": e["name"],
                               "detail": how})
            continue
        # a library whose entry-point field is the "no function" text has no initialisation function
        without_entry = bool(no_entry) and e["type"] == "CFE_LIB" and e["entry"] == no_entry
        if mod not in facts.modules:
            c.problems.append({"what": "module of startup entry has no facts", "line": e["line"],
                               "module": mod})
        elif not without_entry and e["entry"] not in facts.modules[mod].functions:
            c.problems.append({"what": "entry symbol not defined in the module", "line": e["line"],
                               "module": mod, "symbol": e["entry"]})
        origin = {"startup_line": e["line"], "type": e["type"], "file": e["file"], "priority": e["priority_value"],
                  "stack": e["stack_value"], "load_address": e["load_address"],
                  "exception_action": e["exception_action_value"]}
        if e["type"] == "CFE_APP":
            if e["name"] in c.apps:
                c.problems.append({"what": "application name used twice in the startup script",
                                   "line": e["line"], "name": e["name"]})
                continue
            c.apps[e["name"]] = Actor(e["name"], "app", mod, e["entry"], origin)
            c.module_role[mod] = APP
            c.module_owner[mod] = e["name"]
        else:
            lib = {"name": e["name"], "module": mod, "entry": None if without_entry else e["entry"],
                   "origin": origin}
            if without_entry:
                lib["no_entry"] = {"symbol": e["entry"], "evidence": params.get("startup_no_entry_evidence")}
            c.libs.append(lib)
            c.module_role.setdefault(mod, LIB)

    pat = re.compile(params["core_entry_global"])
    pos_name = params["core_entry_fields"]["Name"]
    pos_main = params["core_entry_fields"]["TaskMain"]
    for mname, m in sorted(facts.modules.items()):
        for gname, g in m.globals.items():
            if not pat.match(gname) or not g.get("init"):
                continue
            nm = struct_field(g["init"], pos_name)
            tm = struct_field(g["init"], pos_main)
            if not (isinstance(nm, dict) and nm.get("k") == "str"):
                c.problems.append({"what": "core entry without a Name string", "module": mname, "global": gname})
                continue
            name = nm["v"]
            origin = {"global": gname, "module": mname, "evidence": params["core_entry_evidence"]}
            if isinstance(tm, dict) and tm.get("k") == "fn":
                if mname in c.module_role and c.module_role[mname] not in (TABLE,):
                    c.problems.append({"what": "module is both in the startup script and a core service",
                                       "module": mname})
                    continue
                c.cores[name] = Actor(name, "core", mname, tm["v"], origin)
                c.module_role[mname] = CORE
                c.module_owner[mname] = name
            else:
                c.module_role.setdefault(mname, CORE_LIB)
                c.module_owner.setdefault(mname, None)
    core_services_from_object_table(c, facts, params)
    for mname in facts.modules:
        c.module_role.setdefault(mname, SUPPORT)
        c.module_owner.setdefault(mname, None)

    # the actor of the start-up context: the actor the model gives to the startup-script operations
    actors = set()
    for name, (_t, op) in model.non_api_ops.items():
        k = op.get("key") if isinstance(op, dict) else None
        if isinstance(k, dict) and "script_field" in k and isinstance(op.get("actor"), str):
            actors.add(op["actor"])
    actors = {a for a in actors if IDENT.match(a)}
    if len(actors) == 1:
        c.startup_actor = actors.pop()
        if c.startup_actor not in c.cores:
            c.problems.append({"what": "start-up actor of the model is not a core service of this configuration",
                               "actor": c.startup_actor})
    else:
        c.problems.append({"what": "start-up actor not determined from the model",
                           "detail": f"actors of startup-script operations: {sorted(actors)}"})
    platform_entries = list(psp_base_entries(facts, modules_json))
    if platform_entries:
        if c.actor(PLATFORM):
            c.problems.append({"what": "platform actor name collides with a configured application", "actor": PLATFORM})
        else:
            c.platform_entries = platform_entries
    return c
