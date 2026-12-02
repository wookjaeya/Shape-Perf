"""Mission configuration: applications from the startup script, core services from the
CFE_<X>_ModuleEntry initializers, and the role of every module."""

import re

from .startup import map_entry

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Module roles.
APP, LIB, CORE, CORE_LIB, SUPPORT, TABLE = "app", "lib", "core", "core-lib", "support", "table"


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
        self.libs = []
        self.module_role = {}
        self.module_owner = {}
        self.startup_actor = None
        self.problems = []

    def actor(self, name):
        return self.apps.get(name) or self.cores.get(name)

    def actor_kind(self, name):
        a = self.actor(name)
        return a.kind if a else None

    def to_json(self):
        return {
            "startup_entries": self.entries,
            "apps": [a.to_json() for a in self.apps.values()],
            "core_services": [a.to_json() for a in self.cores.values()],
            "libraries": self.libs,
            "startup_actor": self.startup_actor,
            "module_roles": self.module_role,
            "problems": self.problems,
        }


def build_config(entries, modules_json, facts, model, params):
    c = Config()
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
            c.problems.append({"what": "startup entry without module", "line": e["line"], "name": e["name"],
                               "detail": how})
            continue
        if mod not in facts.modules:
            c.problems.append({"what": "module of startup entry has no facts", "line": e["line"],
                               "module": mod})
        elif e["entry"] not in facts.modules[mod].functions:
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
            c.libs.append({"name": e["name"], "module": mod, "entry": e["entry"], "origin": origin})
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
    return c
