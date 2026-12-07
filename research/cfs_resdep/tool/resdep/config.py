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
        self.platform_start_order = None
        self.libs = []
        self.module_role = {}
        self.module_owner = {}
        self.startup_actor = None
        self.problems = []
        # startup entries whose module the manifest lists as not analysed (their code is not in the facts)
        self.not_analysed = []
        self.core_object_table = None
        # rows of the core object table in the order ES walks them (design.md 3.13): [{row, name, global,
        # early_init, task_main}]; None when the order was not read. core_order says where it was read from.
        self.core_rows = None
        self.core_order = None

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
            "platform_start_order": self.platform_start_order,
            "startup_actor": self.startup_actor,
            "module_roles": self.module_role,
            "not_analysed": self.not_analysed,
            "core_object_table": self.core_object_table,
            "core_order": dict(self.core_order or {}, rows=self.core_rows),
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


def constant_global(facts, name):
    """(module, global) of the one global of this name that has an initializer and is constant, else (None, {}).
    `constant` in the facts is LLVM's flag (GlobalVariable::isConstant): the C type of the object is
    const-qualified, also through a typedef, and its initializer is a constant. The object is placed in read-only
    data, so its initializer is the value every load reads; a global that is not marked has writers that the
    facts may not list (another module can store to it)."""
    found = [(m, m.globals[name]) for m in facts.modules.values() if name in m.globals and m.globals[name].get("init")]
    if len(found) == 1 and found[0][1].get("constant"):
        return found[0]
    return None, {}


def constant_pointer(facts, av, depth=4):
    """The name of the global or function that a pointer value is the address of, when the value is that address
    or a load through fields of constant globals that holds it; else None."""
    if depth < 0 or not isinstance(av, dict) or av.get("cut"):
        return None
    if av.get("k") == "addr":
        loc = av.get("loc") or {}
        base = loc.get("base")
        return base[1:] if isinstance(base, str) and base.startswith("@") and not loc.get("path") else None
    if av.get("k") != "load":
        return None
    loc = av.get("loc") or {}
    base, path = loc.get("base"), loc.get("path") or []
    if not path or any(set(s) != {"field"} for s in path):
        return None
    name = base[1:] if isinstance(base, str) and base.startswith("@") else constant_pointer(facts, base, depth - 1)
    init = constant_global(facts, name)[1].get("init") if name else None
    for step in path:
        init = struct_field(init, step["field"])
    return constant_pointer(facts, init, depth - 1) if isinstance(init, dict) and init.get("k") == "addr" else \
        (init.get("v") if isinstance(init, dict) and init.get("k") == "fn" and not init.get("cut") else None)


def is_position(v):
    """A field position: an integer of at least 0 (a bool is not one)."""
    return type(v) is int and v >= 0


def null_pointer(av):
    """Whether a value read from an initializer is a null pointer or a run of zero rows (the dispatcher's list
    terminator is a row whose Name is null; the compiler writes it as zeros or as an integer 0)."""
    return isinstance(av, dict) and (av.get("k") == "zeros" or (av.get("k") == "int" and av.get("v") == 0))


PSP_BASE_NEED = (("global", str), ("startup_function", str), ("init_function", str), ("dispatch_function", str),
                 ("module_kind", str))


def psp_base_entries(c, facts, modules_json, params):
    """Platform startup functions from the built PSP's base module list (parameter psp_base_modules; the default
    is the cFS PSP). Every refusal is appended to c.problems. Sets c.platform_start_order when the start function
    calls the cFE main function after the module initialisation.

    The dispatch contract is CFE_PSP_ModuleInitList in cfe_psp_module.c: it reads each row's API pointer and calls
    its Init slot, stops at the first null name, skips the modules of type 0 (invalid) and a null Init."""
    tab = params.get("psp_base_modules")
    if tab is None:
        return []
    row_fields = tab.get("row_fields") if isinstance(tab, dict) else None
    api_fields = tab.get("api_fields") if isinstance(tab, dict) else None
    row_fields, api_fields = (f if isinstance(f, dict) else {} for f in (row_fields, api_fields))
    if not isinstance(tab, dict) or any(not isinstance(tab.get(k), t) or not tab.get(k) for k, t in PSP_BASE_NEED) \
            or any(not is_position(row_fields.get(f)) for f in ("Name", "Api")) \
            or any(not is_position(api_fields.get(f)) for f in ("ModuleType", "Init")):
        c.problems.append({"what": "parameter psp_base_modules is incomplete",
                           "detail": "needs global, startup_function, init_function, dispatch_function, module_kind, "
                                     "row_fields Name/Api and api_fields ModuleType/Init (positions, integers >= 0)"})
        return []
    table_name, startup, init_name, dispatch = (tab[k] for k in
                                                ("global", "startup_function", "init_function", "dispatch_function"))
    kind, evidence = tab["module_kind"], tab.get("evidence")

    def problem(what, **detail):
        c.problems.append(dict({"what": "platform start-up: " + what, "global": table_name}, **detail))

    def refuse(what, **detail):
        problem("not read: " + what, **detail)
        return []

    def definition(name):
        modules = facts.defined_in.get(name, [])
        return facts.modules[modules[0]] if len(modules) == 1 else None

    def direct_calls(module, caller, callee):
        return [x for x in module.calls_by_caller.get(caller, []) if not x.get("indirect") and x.get("callee") == callee]

    # The OSAL BSP can also define a weak default startup function. The platform implementation and its
    # dispatcher must both be in the PSP.
    startup_modules = [m for m in facts.defined_in.get(startup, []) if modules_json.get(m, {}).get("kind") == kind]
    init_module, dispatcher = definition(init_name), definition(dispatch)
    if len(startup_modules) != 1:
        return refuse("the start function is not defined in exactly one module of the platform kind",
                      function=startup, kind=kind, modules=sorted(startup_modules))
    for fn, m in ((init_name, init_module), (dispatch, dispatcher)):
        if not m or modules_json.get(m.name, {}).get("kind") != kind:
            return refuse("a function of the dispatch is not defined in exactly one module of the platform kind",
                          function=fn, kind=kind, modules=sorted(facts.defined_in.get(fn, [])))
    start_module = facts.modules[startup_modules[0]]
    init_calls = direct_calls(start_module, startup, init_name)
    if not init_calls or not direct_calls(init_module, init_name, dispatch):
        return refuse("the start function does not call the module initialisation, or it does not call the "
                      "dispatch function (direct calls)", function=startup, init_function=init_name,
                      dispatch_function=dispatch)

    def slot(target):
        """The list that a call target reads the Init slot through: the value the list pointer has, as the
        base of load(load(LIST[*].Api).Init); None when the target has another shape."""
        if not isinstance(target, dict) or target.get("cut") or target.get("k") != "load":
            return None
        loc = target.get("loc") or {}
        inner = loc.get("base")
        if loc.get("path") != [{"field": api_fields["Init"]}] or not isinstance(inner, dict) \
                or inner.get("k") != "load" or inner.get("cut"):
            return None
        ref = inner.get("loc") or {}
        path = ref.get("path") or []
        if len(path) != 2 or path[0].get("index") != "*" or path[1] != {"field": row_fields["Api"]}:
            return None
        return ref.get("base")

    # The dispatcher is called for the base list and for the extension list, and reads its own parameter: the
    # alternatives of its call target. All of them must be understood.
    sites = []
    for call in dispatcher.calls_by_caller.get(dispatch, []):
        if not call.get("indirect"):
            continue
        target = call.get("target") or {}
        alts = target.get("alts") or [] if target.get("k") == "phi" else [target]
        lists = [slot(a) for a in alts]
        if any(x == "@" + table_name for x in lists):
            sites.append((call, lists))
    if len(sites) != 1:
        return refuse("the dispatch function does not call the Init slot of the base list at exactly one place",
                      function=dispatch, sites=len(sites))
    site, lists = sites[0]
    n_param = sum(1 for x in lists if isinstance(x, dict) and x.get("k") == "param")
    n_calls = sum(len(direct_calls(m, caller, dispatch)) for m in facts.modules.values()
                  for caller in m.calls_by_caller)
    for x in lists:
        if x == "@" + table_name or (isinstance(x, dict) and x.get("k") == "param"):
            continue
        name = x[1:] if isinstance(x, str) and x.startswith("@") else constant_pointer(facts, x)
        rows = list(object_table_rows(constant_global(facts, name)[1].get("init"))) if name else None
        if x is None or not rows:
            problem("an alternative of the dispatch call target is not a list that can be read", function=dispatch,
                    alternative=x if x is None or isinstance(x, str) else "load")
            continue
        first = rows[0][1]
        first_name = struct_field(first, row_fields["Name"])
        if null_pointer(first) or null_pointer(first_name):
            continue  # the list ends at its first row: the dispatcher calls nothing
        if isinstance(first_name, dict) and first_name.get("k") == "str" and first_name.get("v"):
            problem("a second list is dispatched and is not empty: its modules are not taken as platform entries",
                    list=name, rows=sum(r[2] for r in rows))
        else:
            problem("a second list is dispatched and its first row is not known to be empty: its modules are not "
                    "taken as platform entries", list=name, rows=sum(r[2] for r in rows))
    if n_param and n_calls != len(lists) - n_param:
        problem("the dispatch function also reads its list argument and the calls to it do not match the other "
                "alternatives", function=dispatch, calls=n_calls, alternatives=len(lists) - n_param)

    table_module, table = constant_global(facts, table_name)
    if not table:
        return refuse("the list is not exactly one constant global with an initializer",
                      modules=sorted(m for m, mod in facts.modules.items() if table_name in mod.globals))
    entries, terminated = [], False
    for row, entry, _n in object_table_rows(table.get("init")):
        name = struct_field(entry, row_fields["Name"])
        if null_pointer(entry) or null_pointer(name):
            terminated = True
            break  # the list is terminated by a null name
        if not isinstance(name, dict) or name.get("k") != "str" or not name.get("v"):
            # not a null name, so the dispatcher goes on: where the list ends is not known
            problem("the name of a row is not a string: the rows from it on are not read", row=row)
            terminated = True  # the problem above stands for the missing end
            break
        api_ptr = struct_field(entry, row_fields["Api"]) or {}
        loc = api_ptr.get("loc", {})
        symbol = loc.get("base")
        where = {"row": row, "name": name["v"]}
        if (api_ptr.get("k") != "addr" or api_ptr.get("cut") or loc.get("path")
                or not isinstance(symbol, str) or not symbol.startswith("@")):
            problem("row without the address of an API global", **where)
            continue
        api_module, api = constant_global(facts, symbol[1:])
        if not api:
            problem("the API global of the row is not exactly one constant global with an initializer",
                    api_global=symbol[1:], **where)
            continue
        module_type = struct_field(api.get("init"), api_fields["ModuleType"]) or {}
        init = struct_field(api.get("init"), api_fields["Init"]) or {}
        if module_type.get("k") != "int":
            problem("module type of the row is not an integer", api_global=symbol[1:], **where)
            continue
        if not module_type.get("v") or (init.get("k") == "int" and init.get("v") == 0):
            continue  # the dispatcher skips an invalid module and a null Init
        if init.get("k") != "fn" or init.get("cut"):
            problem("Init of the row is not a function", api_global=symbol[1:], **where)
            continue
        fn = init.get("v")
        owner = api_module if fn in api_module.functions else definition(fn)
        if not owner:
            problem("Init function of the row is not defined in exactly one module", function=fn, **where)
            continue
        entries.append({"module": owner.name, "entry": fn, "origin": {
            "global": table_name, "module": table_module.name, "row": row, "name": name["v"],
            "api_global": symbol[1:], "api_module": api_module.name, "dispatch_site": site.get("site"),
            "evidence": evidence}})
    if not terminated:
        problem("the list has no null name: the dispatcher reads past its rows")
    if entries:
        platform_start_order(c, facts, start_module, startup, init_calls, evidence)
    return entries


PLATFORM_START_ASSUMED = (
    "the call of the module initialisation (when the start function's module does not define the callee) and the "
    "indirect call of the main function are made without a condition and not in a loop: the facts record the "
    "conditions and loops of a call only for a direct call to a function defined in the same module, so for these "
    "calls the rule rests on the source lines in evidence",
    "of two such calls of one function, the one that comes later in the source runs later: the facts have no "
    "control-flow order, and the function has no jump back between them",
    "every application and core service of the configuration is started by the code that the main function runs, "
    "so none exists while a platform entry runs")


def platform_start_order(c, facts, start_module, startup, init_calls, evidence):
    """Whether the platform entries end before the cFE main function is called: in the start function the module
    initialisation is called once, and after it an indirect call whose target is a constant (a load through
    constant globals) naming a function of the start-up actor's core service. The three assumptions are
    PLATFORM_START_ASSUMED; they are recorded with the result. A guard or loop in the facts on the
    initialisation call is checked (the extractor writes them when the callee is defined in the same module); for
    the other call no such record exists, so the order does not rest on one."""
    def pos(call):
        s = call.get("site") or {}
        return (s.get("file"), s.get("line") or 0, s.get("col") or 0)

    def why(reason, **detail):
        c.problems.append(dict({"what": "platform start order not established: " + reason, "function": startup},
                               **detail))

    if len(init_calls) != 1 or init_calls[0].get("guards") or init_calls[0].get("loops"):
        return why("the module initialisation is not called exactly once without a recorded guard or loop",
                   calls=len(init_calls))
    if not c.startup_actor:
        return why("no start-up actor")
    first = pos(init_calls[0])
    mains = []
    for call in start_module.calls_by_caller.get(startup, []):
        if not call.get("indirect") or pos(call)[0] != first[0] or pos(call)[1:] <= first[1:]:
            continue
        fn = constant_pointer(facts, call.get("target"))
        defs = facts.defined_in.get(fn) or [] if fn else []
        if len(defs) == 1 and c.module_role.get(defs[0]) == CORE and c.module_owner.get(defs[0]) == c.startup_actor:
            mains.append((call, fn, defs[0]))
    if len(mains) != 1:
        return why("no single call of the start-up actor's entry after it", calls=len(mains))
    call, fn, module = mains[0]
    c.platform_start_order = {
        "function": startup, "module": start_module.name, "init_call": init_calls[0].get("site"),
        "main_call": call.get("site"),
        "main_function": fn, "main_module": module, "actor": c.startup_actor,
        "actors_started_after": len(c.apps) + len(c.cores), "evidence": evidence,
        "assumed": list(PLATFORM_START_ASSUMED)}


def typed_table_dispatch(c, facts, tab):
    """The indirect call of the function field of the rows of a typed core object table (parameter
    core_object_table.function_call_types): ES calls that field only for the rows whose ObjectType is one of these
    values (a switch on ObjectType that the facts do not show; the source lines are in the parameter's evidence). The
    call site is recorded in core_order.sites, with the functions it calls (function_call_targets): the functions of
    the field in the rows of those types. The facts name every function of the field at that site (the field is a
    union), also the task entries of the core-task rows, which that call does not call. Without the parameter, or
    when the build has not exactly one such call, no site is recorded (a note, not a problem)."""
    types = tab.get("function_call_types")
    if types is None:
        c.core_order["function_call_sites"] = "not read: parameter core_object_table.function_call_types is not given"
        return
    if not isinstance(types, list) or not types or any(type(t) is not int for t in types):
        c.problems.append({"what": "parameter core_object_table.function_call_types is not a list of integers"})
        return
    g, fields = tab["global"], tab["fields"]
    sites = []
    for m in facts.modules.values():
        for call in m.calls:
            t = call.get("target")
            if not call.get("indirect") or not isinstance(t, dict) or t.get("cut") or t.get("k") != "load":
                continue
            loc = t.get("loc") or {}
            path = loc.get("path") or []
            if loc.get("base") == "@" + g and len(path) >= 2 and path[0].get("index") == "*" \
                    and path[1] == {"field": fields["FuncPtrUnion"]} and all(p == {"field": 0} for p in path[2:]):
                sites.append(call.get("site"))
    if len(sites) != 1:
        c.core_order["function_call_sites"] = f"not read: {len(sites)} calls of the function field of the rows"
        return
    _m, tg = constant_global(facts, g)
    init = tg.get("init") if tg else next((mm.globals[g].get("init") for mm in facts.modules.values()
                                           if g in mm.globals and mm.globals[g].get("init")), None)
    targets = set()
    for _idx, e, _n in object_table_rows(init):
        ot = struct_field(e, fields["ObjectType"])
        if not (isinstance(ot, dict) and ot.get("k") == "int" and ot.get("v") in types):
            continue
        fp = struct_field(e, fields["FuncPtrUnion"])
        while isinstance(fp, dict) and fp.get("k") == "struct" and len(fp.get("fields") or []) == 1:
            fp = fp["fields"][0]
        if isinstance(fp, dict) and fp.get("k") == "fn" and not fp.get("cut"):
            targets.add(fp["v"])
    c.core_order.update({"sites": sites, "function_call_types": list(types),
                         "function_call_targets": sorted(targets)})


def core_table_order(c, facts, params):
    """Order in which ES walks the core object table (design.md 3.13). The order is build configuration: it is read
    from the build, never from the model.

    A cFE that declares its core services as rows of one typed table (parameter core_object_table): the row numbers
    of the core-task rows. Its function-call rows (the early initialisation) are not read. Otherwise the function of
    parameter core_start_function, defined in the start-up actor's core module, must make an indirect call of the
    EarlyInit field (core_entry_fields) of a row of one table that it reaches through constant globals; the rows are
    that table's constant initializer, in array order, each the address of a constant core entry, up to a null
    row. Every refusal is a configuration problem and leaves the order unread."""
    def problem(what, **detail):
        c.problems.append(dict({"what": "core start order not read: " + what}, **detail))

    if c.core_object_table is not None:
        g = c.core_object_table.get("global")
        rows = sorted(((a.origin or {}).get("row"), n) for n, a in c.cores.items()
                      if (a.origin or {}).get("global") == g)
        if not rows or any(not isinstance(r, int) for r, _n in rows):
            return problem("rows of the core object table without a row number", table=g)
        c.core_rows = [{"row": r, "name": n, "global": g, "early_init": None, "task_main": c.cores[n].entry}
                       for r, n in rows]
        c.core_order = {"source": "core_object_table", "table": g, "early_init_read": False,
                        "note": "the function-call rows of the table (early initialisation) are not read",
                        "evidence": (params.get("core_object_table") or {}).get("evidence")}
        typed_table_dispatch(c, facts, params.get("core_object_table") or {})
        return
    spec = params.get("core_start_function")
    if spec is None:
        c.core_order = {"source": None, "note": "parameter core_start_function is None"}
        return
    fields = params.get("core_entry_fields") or {}
    if not isinstance(spec, dict) or not isinstance(spec.get("function"), str) or \
            any(not is_position(fields.get(f)) for f in ("Name", "EarlyInit", "TaskMain")):
        return problem("parameter core_start_function or core_entry_fields is incomplete",
                       detail="needs core_start_function.function and core_entry_fields Name, EarlyInit, TaskMain")
    fn = spec["function"]
    defs = facts.defined_in.get(fn) or []
    if not defs:
        # a build without that function (another cFE, a partial build): the order is not read; StartOrder records
        # that the core applications have no start position
        c.core_order = {"source": None, "note": f"the start function {fn} is not defined in the build"}
        return
    if len(defs) != 1:
        return problem("the start function is not defined in exactly one module", function=fn, modules=list(defs))
    module = facts.modules[defs[0]]
    if c.module_role.get(module.name) != CORE or c.module_owner.get(module.name) != c.startup_actor:
        return problem("the start function is not in the core module of the start-up actor", function=fn,
                       module=module.name, actor=c.startup_actor)
    tables, sites = set(), []
    for call in module.calls_by_caller.get(fn, []):
        t = call.get("target")
        if not call.get("indirect") or not isinstance(t, dict) or t.get("cut") or t.get("k") != "load":
            continue
        loc = t.get("loc") or {}
        row = loc.get("base")
        if loc.get("path") != [{"field": fields["EarlyInit"]}] or not isinstance(row, dict) or \
                row.get("k") != "load" or row.get("cut"):
            continue
        rloc = row.get("loc") or {}
        path = rloc.get("path") or []
        if len(path) != 1 or path[0].get("index") != "*":
            continue
        base = rloc.get("base")
        name = base[1:] if isinstance(base, str) and base.startswith("@") else constant_pointer(facts, base)
        tables.add(name)
        sites.append(call.get("site"))
    if len(tables) != 1 or None in tables:
        return problem("the start function does not call the EarlyInit field of the rows of exactly one table that "
                       "is reached through constant globals", function=fn, tables=sorted(map(str, tables)))
    name = tables.pop()
    tmodule, table = constant_global(facts, name)
    if not table:
        return problem("the table is not exactly one constant global with an initializer", table=name)
    out, ended = [], False
    for idx, e, _n in object_table_rows(table.get("init")):
        if null_pointer(e):
            ended = True
            break
        loc = e.get("loc") or {} if isinstance(e, dict) else {}
        sym = loc.get("base")
        if not isinstance(e, dict) or e.get("k") != "addr" or e.get("cut") or loc.get("path") or \
                not isinstance(sym, str) or not sym.startswith("@"):
            return problem("a row is not the address of a global", table=name, row=idx)
        _m, entry = constant_global(facts, sym[1:])
        init = entry.get("init")
        nm = struct_field(init, fields["Name"])
        if not entry or not (isinstance(nm, dict) and nm.get("k") == "str" and nm.get("v")):
            return problem("a row is not a constant core entry with a Name string", table=name, row=idx,
                           entry=sym[1:])

        def fn_of(pos):
            v = struct_field(init, pos)
            return v.get("v") if isinstance(v, dict) and v.get("k") == "fn" and not v.get("cut") else None
        rec = {"row": idx, "name": nm["v"], "global": sym[1:], "early_init": fn_of(fields["EarlyInit"]),
               "task_main": fn_of(fields["TaskMain"])}
        if rec["task_main"] and (nm["v"] not in c.cores or (c.cores[nm["v"]].origin or {}).get("global") != sym[1:]):
            return problem("a row with a TaskMain is not a core service of the configuration", table=name, row=idx,
                           name=nm["v"])
        out.append(rec)
    if not ended:
        return problem("the table has no null row", table=name)
    missing = sorted(set(c.cores) - {r["name"] for r in out if r["task_main"]})
    if missing:
        # ES starts only the rows of the table; a core entry outside it is not started at all
        c.problems.append({"what": "core services that are not rows of the core object table", "table": name,
                           "names": missing})
    c.core_rows = out
    c.core_order = {"source": "core_start_function", "function": fn, "module": module.name, "table": name,
                    "table_module": tmodule.name, "early_init_read": True, "sites": sites,
                    "evidence": spec.get("evidence")}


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
    core_table_order(c, facts, params)
    platform_entries = psp_base_entries(c, facts, modules_json, params)
    if platform_entries:
        if c.actor(PLATFORM):
            c.problems.append({"what": "platform actor name collides with a configured application", "actor": PLATFORM})
        else:
            c.platform_entries = platform_entries
    return c
