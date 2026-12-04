"""Hand-written small models, facts and configurations for the resdep tests."""

import json
import os
import sys
import tempfile

TOOL = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if TOOL not in sys.path:
    sys.path.insert(0, TOOL)

MODEL_YAML = """
meta: {cfe: test, osal: test}
resource_types:
  table:
    key: "{app}.{name}"
    key_evidence: ["tbl.c:1"]
    states: [registered, loaded]
    state_ops:
      registered: {created_by: [CFE_TBL_Register], removed_by: [CFE_TBL_Unregister, tbl_cleanup_app], evidence: ["tbl.c:2"]}
    initial_state: {instances: [], evidence: ["tbl.c:3"]}
    non_api_ops:
      tbl_cleanup_app:
        what: clean-up of the tables of a deleted application
        actor: CFE_TBL
        runs_in: service task
        key: tables of the deleted application
        op: remove
        removes: [registered]
        evidence: ["tbl.c:4"]
  tbl_service:
    key: "CFE_TBL"
    key_evidence: ["tbl.c:5"]
    states: [ready]
    initial_state: {instances: [], evidence: ["tbl.c:6"]}
    non_api_ops:
      tbl_task_init:
        what: initialisation of the service task
        actor: CFE_TBL
        runs_in: service task
        key: CFE_TBL
        op: update
        post: [ready]
        evidence: ["tbl.c:7"]
  sb_route:
    key: "{msgid}"
    key_evidence: ["sb.c:1"]
    states: [subscribed, published]
    initial_state: {instances: [], evidence: ["sb.c:2"]}
  sb_pipe:
    key: "{name}"
    key_evidence: ["sb.c:3"]
    states: [created]
  osal_queue:
    key: "{name}"
    key_evidence: ["os.c:1"]
    states: [created]
    initial_state:
      instances:
        - {key: BOOT_QUEUE, states: [created], evidence: ["os.c:2"]}
      evidence: ["os.c:3"]
  osal_task:
    key: "{name}"
    key_evidence: ["os.c:4"]
    states: [created]
  osal_timer:
    key: "{name}"
    key_evidence: ["os.c:5"]
    states: [created]
  es_app:
    key: "{name}"
    key_evidence: ["es.c:1"]
    states: [registered]
    initial_state:
      instances:
        - {key: CFE_TBL, states: [registered], evidence: ["es.c:2"]}
      evidence: ["es.c:3"]
    non_api_ops:
      es_startup_entry:
        what: start of an application from an entry of the startup script
        actor: CFE_ES
        runs_in: the start-up context
        trigger: "a startup-script entry whose first field is CFE_APP"
        key: {script_field: 3}
        op: create
        post: [registered]
        evidence: ["es.c:4"]
apis:
  CFE_TBL_Register:
    resource: table
    op: register
    args:
      - {index: 0, role: out, what: handle}
      - {index: 1, role: key, what: name, normalize: "{app}.{value}"}
      - {index: 4, role: fn, what: validation_fn, runs_in: caller task}
    pre: []
    post: [registered]
    removes: []
    unmet_pre_tolerated: false
    also:
      - {resource: tbl_service, op: use, key: {const: CFE_TBL}, pre: [ready], when: on error, evidence: ["tbl.c:9"]}
    evidence: ["tbl.c:8"]
  CFE_TBL_Share:
    resource: table
    op: acquire
    args:
      - {index: 0, role: out, what: handle}
      - {index: 1, role: key, what: name, normalize: "{value}"}
    pre: [registered]
    post: []
    removes: []
    on_unmet_pre:
      registered: {returns: CFE_TBL_ERR_INVALID_NAME, tolerated: false, evidence: ["tbl.c:11"]}
    unmet_pre_tolerated: false
    evidence: ["tbl.c:10"]
  CFE_TBL_Unregister:
    resource: table
    op: remove
    args:
      - {index: 0, role: key, what: handle, via: handle}
    pre: [registered]
    post: []
    removes: [registered]
    unmet_pre_tolerated: false
    evidence: ["tbl.c:12"]
  CFE_TBL_Load:
    resource: table
    op: update
    args:
      - {index: 0, role: key, what: handle, via: handle}
      - {index: 1, role: val, what: source_type}
      - {index: 2, role: val, what: source}
    pre: [registered]
    post: [loaded]
    removes: []
    unmet_pre_tolerated: false
    evidence: ["tbl.c:14"]
  CFE_TBL_GetAddress:
    resource: table
    op: use
    args:
      - {index: 0, role: out, what: table_address}
      - {index: 1, role: key, what: handle, via: handle}
    pre: [loaded]
    post: []
    removes: []
    unmet_pre_tolerated: false
    evidence: ["tbl.c:13"]
  CFE_SB_CreatePipe:
    resource: sb_pipe
    op: create
    args:
      - {index: 0, role: out, what: pipe_id}
      - {index: 2, role: key, what: name, normalize: "{value}"}
    pre: []
    post: [created]
    removes: []
    unmet_pre_tolerated: false
    evidence: ["sb.c:10"]
  CFE_SB_Subscribe:
    resource: sb_route
    op: register
    args:
      - {index: 0, role: key, what: msgid, normalize: "{value}"}
      - {index: 1, role: key, what: pipe_id, via: handle, resource: sb_pipe}
    pre: []
    post: [subscribed]
    removes: []
    unmet_pre_tolerated: false
    also:
      - {resource: sb_pipe, op: use, key: {arg: 1, via: handle}, pre: [created], evidence: ["sb.c:12"]}
    evidence: ["sb.c:11"]
  CFE_SB_TransmitMsg:
    resource: sb_route
    op: send
    args:
      - {index: 0, role: key, what: message, via: location}
    pre: [subscribed]
    post: [published]
    removes: []
    on_unmet_pre:
      subscribed: {returns: CFE_SUCCESS, tolerated: true, evidence: ["sb.c:14"]}
    unmet_pre_tolerated: true
    evidence: ["sb.c:13"]
  CFE_SB_ReceiveBuffer:
    resource: sb_pipe
    op: receive
    args:
      - {index: 0, role: out, what: buffer}
      - {index: 1, role: key, what: pipe_id, via: handle}
    pre: [created]
    post: []
    removes: []
    unmet_pre_tolerated: false
    evidence: ["sb.c:15"]
  CFE_MSG_Init:
    resource: sb_route
    op: bind
    args:
      - {index: 0, role: out, what: message}
      - {index: 1, role: key, what: msgid, normalize: "{value}"}
    binds: {location_arg: 0, key_arg: 1}
    pre: []
    post: []
    removes: []
    unmet_pre_tolerated: false
    evidence: ["msg.c:1"]
  OS_QueueCreate:
    resource: osal_queue
    op: create
    args:
      - {index: 0, role: out, what: id}
      - {index: 1, role: key, what: name, normalize: "{value}"}
    pre: []
    post: [created]
    removes: []
    unmet_pre_tolerated: false
    evidence: ["os.c:10"]
  OS_QueueGetIdByName:
    resource: osal_queue
    op: query
    args:
      - {index: 0, role: out, what: id}
      - {index: 1, role: key, what: name, normalize: "{value}"}
    pre: [created]
    post: []
    removes: []
    on_unmet_pre:
      created: {returns: OS_ERR_NAME_NOT_FOUND, tolerated: false, evidence: ["os.c:12"]}
    unmet_pre_tolerated: false
    evidence: ["os.c:11"]
  CFE_ES_CreateChildTask:
    resource: osal_task
    op: create
    args:
      - {index: 0, role: out, what: task_id}
      - {index: 1, role: key, what: name, normalize: "{value}"}
      - {index: 2, role: fn, what: entry_function, runs_in: new task}
    pre: []
    post: [created]
    removes: []
    unmet_pre_tolerated: false
    evidence: ["es.c:10"]
  OS_TimerCreate:
    resource: osal_timer
    op: create
    args:
      - {index: 0, role: out, what: id}
      - {index: 1, role: key, what: name, normalize: "{value}"}
      - {index: 3, role: fn, what: callback, runs_in: timer context}
    pre: []
    post: [created]
    removes: []
    unmet_pre_tolerated: false
    evidence: ["os.c:13"]
"""


# ---------------------------------------------------------------------- abstract values

def I(v, bits=32):
    return {"k": "int", "v": v, "bits": bits}


def S(v):
    return {"k": "str", "v": v}


def FN(v):
    return {"k": "fn", "v": v}


def LOC(base, *path):
    return {"base": base, "path": list(path)}


def ADDR(base, *path, frm=None):
    av = {"k": "addr", "loc": LOC(base, *path)}
    if frm is not None:
        av["from"] = list(frm)
    return av


def LOAD(base, *path, frm=(), bits=None):
    av = {"k": "load", "loc": LOC(base, *path), "from": list(frm)}
    if bits:
        av["bits"] = bits
    return av


def GUARD(lhs, op, rhs, taken=True, line=50, **more):
    """A guard (design.md 3.5); more: unsigned, bits, lext, rext, switch."""
    g = {"lhs": lhs, "op": op, "rhs": rhs, "taken": taken, "site": {"file": "x.c", "line": line, "col": 9}}
    g.update(more)
    return g


def XV(var, n=None):
    """A variable index step that keeps its index variable ("<function>:<id>") and the element count."""
    el = {"index": "*", "var": var}
    if n:
        el["n"] = n
    return el


def PARAM(func, index):
    return {"k": "param", "func": func, "index": index}


def PHI(*alts):
    return {"k": "phi", "alts": list(alts)}


def RET(callee, api_call=None):
    av = {"k": "ret", "callee": callee, "site": {"file": "x.c", "line": 1, "col": 1}}
    if api_call:
        av["api_call"] = api_call
    return av


def UNKNOWN(why):
    return {"k": "unknown", "why": why}


def F(n):
    return {"field": n}


def X(n):
    return {"index": n}


def INIT(av):
    return {"init": av}


def STORE(av, line=2, dst=None, fn_in=None, sid=None, **more):
    """A store; dst: the destination path with its index variables, fn_in: the function of the store,
    sid: the number of its record in the section "stores" (Mod.store)."""
    s = {"store": av, "site": {"file": "x.c", "line": line, "col": 1}}
    if dst is not None:
        s["dst"] = list(dst)
    if fn_in is not None:
        s["in"] = fn_in
    if sid is not None:
        s["sid"] = sid
    s.update(more)
    return s


def OUT(call_id, arg=0):
    return {"api_out": call_id, "arg": arg}


def FMT(fmt, *args):
    return {"fmt": fmt, "args": list(args), "site": {"file": "x.c", "line": 3, "col": 1}, "fn": "snprintf"}


def STRUCT(*fields):
    return {"k": "struct", "fields": list(fields)}


def ARRAY(n, *elems):
    return {"k": "array", "len": n, "elems": list(elems)}


def ZEROS(n=1, size=8):
    return {"k": "zeros", "n": n, "bytes": n * size}


# ---------------------------------------------------------------------- facts

class Mod:
    """Builder of one facts file."""

    def __init__(self, name):
        self.name = name
        self.functions, self.calls, self.api_calls, self.globals, self.param_flows = [], [], [], [], []
        self.stores = []
        self.n = 0
        self.file = f"apps/{name}/{name}.c"

    def fn(self, name, linkage="external"):
        self.functions.append({"name": name, "file": self.file, "line": len(self.functions) + 1,
                               "linkage": linkage})
        return self

    def store(self, sid, fn_in, guards=(), sure=True, line=2):
        """The record of a store that guard operands list as a writer: its own guards and whether it runs
        whenever they hold (design.md 3.10)."""
        self.stores.append({"sid": sid, "in": fn_in, "site": {"file": "x.c", "line": line, "col": 1},
                            "sure": sure, "guards": list(guards)})
        return self

    def call(self, caller, callee, indirect=False, fn_args=(), args=None, target=None, guards=None, loops=()):
        """loops: header blocks of the loops of the caller around the call site (the extractor lists them for a
        direct call to a function of the module); None leaves the field out, as in facts written before it."""
        c = {"caller": caller, "callee": None if indirect else callee,
             "site": {"file": self.file, "line": 100 + len(self.calls), "col": 1},
             "indirect": indirect, "fn_args": [{"index": i, "fn": f} for i, f in fn_args]}
        if loops is not None and not indirect:
            c["loops"] = list(loops)
        if args is not None:
            c["args"] = [{"index": i, "value": v} for i, v in args]
        if target is not None:
            c["target"] = target
        if guards is not None:
            c["guards"] = list(guards)
        self.calls.append(c)
        return self

    def api(self, caller, api, args, guards=(), in_loop=False, result=None, id=None, loops=None):
        """args: {index: AV}; the role is not used by resdep. loops: header blocks of the loops around the
        call, innermost first (None: the field is left out, as in facts written before it existed)."""
        self.n += 1
        cid = id or f"{self.name}#{self.n}"
        site = {"file": self.file, "line": 200 + self.n, "col": 5}
        self.api_calls.append({
            "id": cid, "api": api, "caller": caller, "site": site,
            "args": [{"index": i, "role": "key", "value": v} for i, v in sorted(args.items())],
            "result": result if result is not None else {"used": True, "tests": [], "returned": False},
            "guards": list(guards), "in_loop": in_loop})
        if loops is not None:
            self.api_calls[-1]["loops"] = list(loops)
            self.api_calls[-1]["in_loop"] = bool(loops)
        # the extractor also lists the direct call
        self.calls.append({"caller": caller, "callee": api, "site": site, "indirect": False, "fn_args": [
            {"index": i, "fn": v["v"]} for i, v in args.items() if isinstance(v, dict) and v.get("k") == "fn"]})
        return cid

    def glob(self, name, init, constant=False):
        self.globals.append({"name": name, "constant": constant, "linkage": "external", "init": init})
        return self

    def to_json(self):
        return {"module": self.name, "tool": {"name": "test"},
                "params": {"bound_hits": {"max_depth": 0, "max_alts": 0}},
                "functions": self.functions, "calls": self.calls, "api_calls": self.api_calls,
                "globals": self.globals, "param_flows": self.param_flows, "stores": self.stores}


def table_image(module, object_name, table_name, init):
    m = Mod("tables/" + module)
    m.glob(object_name, init)
    m.glob("CFE_TBL_FileDef", STRUCT(S(object_name), S(table_name), S("desc"), S(module + ".tbl"), I(64)))
    return m


def core_module(name, service, task_main):
    m = Mod(name)
    m.fn(task_main)
    m.glob(f"CFE_{name.upper()}_ModuleEntry",
           STRUCT(S(service), FN(f"CFE_{name.upper()}_EarlyInit"), FN(task_main), I(0, 64), I(70), I(8192)),
           constant=True)
    return m


class Case:
    """A complete input: model, facts, modules.json and startup script in a temporary directory."""

    def __init__(self, model_yaml=MODEL_YAML):
        self.tmp = tempfile.mkdtemp(prefix="resdep-test-")
        self.model_yaml = model_yaml
        self.mods = []
        self.startup_lines = []
        self.kinds = {}
        self.manifest = {}  # further keys of modules.json (not_analysed, cfs_dir, source_roots)

    def add(self, mod, kind="app"):
        self.mods.append(mod)
        self.kinds[mod.name] = kind
        return mod

    def app(self, file, entry, name):
        self.startup_lines.append(f"CFE_APP, {file}, {entry}, {name}, 50, 16384, 0x0, 0;")

    def lib(self, file, entry, name):
        self.startup_lines.append(f"CFE_LIB, {file}, {entry}, {name}, 0, 0, 0x0, 0;")

    def write(self):
        md = os.path.join(self.tmp, "model")
        os.makedirs(md, exist_ok=True)
        with open(os.path.join(md, "test.yaml"), "w") as f:
            f.write(self.model_yaml)
        fd = os.path.join(self.tmp, "facts")
        os.makedirs(os.path.join(fd, "tables"), exist_ok=True)
        modules = []
        for m in self.mods:
            path = os.path.join(fd, m.name + ".json")
            with open(path, "w") as f:
                json.dump(m.to_json(), f)
            short = m.name.split("/", 1)[-1]
            modules.append({"name": short, "kind": self.kinds[m.name], "sources": [m.file],
                            "bitcode": f"bc/{m.name}.bc", "sha256": "0"})
        mj = os.path.join(self.tmp, "modules.json")
        with open(mj, "w") as f:
            json.dump(dict(self.manifest, modules=modules), f)
        st = os.path.join(self.tmp, "cfe_es_startup.scr")
        with open(st, "w") as f:
            f.write("\n".join(self.startup_lines) + "\n!\nCFE_APP, ignored, X, Y, 1, 1, 0x0, 0;\n")
        return {"model": md, "facts": fd, "modules": mj, "startup": st, "out": os.path.join(self.tmp, "out")}

    def run(self, infer=True, params=None):
        from resdep.resolve import run_resolve
        from resdep.infer import run_infer
        p = self.write()
        run_resolve(p["model"], p["facts"], p["modules"], p["startup"], p["out"], params_override=params)
        out = {"paths": p, "events": _jsonl(os.path.join(p["out"], "events.jsonl"))}
        with open(os.path.join(p["out"], "unresolved.json")) as f:
            out["unresolved"] = json.load(f)
        with open(os.path.join(p["out"], "contexts.json")) as f:
            out["contexts"] = json.load(f)
        if infer:
            run_infer(p["model"], os.path.join(p["out"], "events.jsonl"), p["out"])
            for k in ("relations", "same_actor", "unprovided", "rows_without_key"):
                out[k] = _jsonl(os.path.join(p["out"], k + ".jsonl"))
        return out


def _jsonl(path):
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def by_call(events, call_id, effect="api"):
    return [e for e in events if e.get("call") == call_id and e.get("effect") == effect]


def keys(events):
    return sorted(e["resource"]["key"] for e in events if e["resource"]["key"] is not None)
