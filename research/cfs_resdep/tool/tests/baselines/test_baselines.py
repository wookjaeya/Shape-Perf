#!/usr/bin/env python3
"""Tests of the comparison baselines on small synthetic source trees.

The trees are written at test time into a work directory outside the
repository: $RESDEP_TEST_WORK, else $RESDEP_WORK/build/baselines-tests,
else <repository>/../work/resdep/build/baselines-tests.

  python3 -m unittest discover -s tool/tests/baselines -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINES = os.path.normpath(os.path.join(HERE, "..", "..", "baselines"))
sys.dont_write_bytecode = True
sys.path.insert(0, BASELINES)

import apistring  # noqa: E402
import blcommon as bl  # noqa: E402
import callgraph  # noqa: E402
import compare  # noqa: E402
import sbgraph  # noqa: E402


def work_root() -> str:
    base = os.environ.get("RESDEP_TEST_WORK") or os.path.join(bl.default_work_dir(), "build", "baselines-tests")
    try:
        os.makedirs(base, exist_ok=True)
        return tempfile.mkdtemp(prefix="bl-", dir=base)
    except OSError:
        return tempfile.mkdtemp(prefix="bl-")


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def line_of(path: str, needle: str, nth: int = 1) -> int:
    n = 0
    with open(path) as f:
        for i, ln in enumerate(f, 1):
            if needle in ln:
                n += 1
                if n == nth:
                    return i
    raise AssertionError("%s not in %s" % (needle, path))


ALPHA_C = r"""
#include "alpha_app.h"
#include "alpha_tbl.h"
#include "alpha_msgids.h"
#include "cfe.h"

void ALPHA_Init(void)
{
    int32 Status;
    Status = CFE_TBL_Register(&ALPHA_Data.TblHandle,
                              ALPHA_TBL_NAME,
                              sizeof(int), 0, NULL);
    OS_QueueCreate(&ALPHA_Data.Q, "ALPHA_Q", 4, 8, 0);
    CFE_SB_CreatePipe(&ALPHA_Data.Pipe, 4, ALPHA_INDIRECT_PIPE);
    CFE_MSG_Init(CFE_MSG_PTR(ALPHA_Data.Hk.TelemetryHeader), CFE_SB_ValueToMsgId(ALPHA_HK_TLM_MID), sizeof(ALPHA_Data.Hk));
    CFE_SB_Subscribe(CFE_SB_ValueToMsgId(ALPHA_CMD_MID), ALPHA_Data.Pipe);
    /* CFE_TBL_Share(&h, "BETA.Other"); */
    OS_MutSemCreate(&ALPHA_Data.Mutex, "a, b \"c\"", 0);
}
"""

ALPHA_H = r"""
#ifndef ALPHA_APP_H
#define ALPHA_APP_H
#define ALPHA_INDIRECT_PIPE ALPHA_CFGVAL(PIPE)
#define CALL_IN_MACRO() CFE_TBL_Share(&h, "ALPHA.Cfg")
#endif
"""

BETA_C = r"""
#include "beta_app.h"

void BETA_Init(void)
{
    CFE_TBL_Share(&BETA_Data.H, "ALPHA.Cfg");
    CFE_TBL_GetInfo(&Info, TblName);
    OS_QueueGetIdByName(&BETA_Data.Q, "ALPHA_Q");
    OS_QueueGetIdByName(&BETA_Data.Q2, ALPHA_Q_NAME);
    CFE_ES_GetAppIDByName(&Id, "ALPHA");
    CFE_ES_GetAppIDByName(&Id2, "CFE_ES");
    OS_TimeBaseGetIdByName(&Tb, "TB-Master");
    if (CFE_SB_Subscribe(CFE_SB_ValueToMsgId(ALPHA_HK_TLM_MID), BETA_Data.Pipe) != 0) { }
    CFE_SB_Subscribe(MsgId, BETA_Data.Pipe);
    CFE_SB_Subscribe(CFE_SB_ValueToMsgId(BETA_Data.Tbl[i].Mid), BETA_Data.Pipe);
    CFE_SB_Subscribe(CFE_SB_ValueToMsgId(0x1234), BETA_Data.Pipe);
    CFE_MSG_Init(CFE_MSG_PTR(BETA_Data.Hk.TelemetryHeader),
                 CFE_SB_ValueToMsgId(BETA_HK_TLM_MID),
                 sizeof(BETA_Data.Hk));
}
"""

BETA_H = r"""
CFE_Status_t CFE_TBL_Share(CFE_TBL_Handle_t *TblHandlePtr, const char *TblName);
#define BETA_HK_TLM_MID 0x0881
"""

ES_OBJTAB = r"""
const Target_ObjectTable_t CFE_ES_ModuleEntry = {
    .Name     = "CFE_ES",
    .TaskMain = CFE_ES_TaskMain,
};
"""

FS_OBJTAB = r"""
const Target_ObjectTable_t CFE_FS_ModuleEntry = {
    .Name     = "CFE_FS",
    .TaskMain = NULL,
};
"""

ALPHA_TBL = r"""
#include "alpha_msgids.h"
X_t Tbl[] = {
    {CFE_SB_MSGID_WRAP_VALUE(BETA_HK_TLM_MID)},
    {CFE_SB_MSGID_WRAP_VALUE(ALPHA_CMD_MID)},
};
"""

STARTUP = """CFE_LIB, gamma_lib, GAMMA_Init, GAMMA_LIB, 0, 0, 0x0, 0;
CFE_APP, alpha, ALPHA_Main, ALPHA, 50, 16384, 0x0, 0;
CFE_APP, beta, BETA_Main, BETA, 50, 16384, 0x0, 0;
!
CFE_APP, ignored, X_Main, IGNORED, 50, 16384, 0x0, 0;
"""


def make_tree(root: str) -> dict:
    """A small bundle: apps alpha and beta, core es and fs, a table of alpha."""
    cfs = os.path.join(root, "cfs")
    build = os.path.join(cfs, "build", "native", "default_cpu1")
    files = {
        "apps/alpha/CMakeLists.txt": "",
        "apps/alpha/fsw/src/alpha_app.c": ALPHA_C,
        "apps/alpha/fsw/src/alpha_app.h": ALPHA_H,
        "apps/alpha/config/default_alpha_tbl.h": '#define ALPHA_TBL_NAME "Cfg"\n',
        "apps/alpha/config/default_alpha_msgids.h": "#define ALPHA_CMD_MID 0x1880\n#define ALPHA_HK_TLM_MID 0x0880\n",
        "apps/alpha/fsw/tables/alpha_tbl.c": ALPHA_TBL,
        "apps/beta/CMakeLists.txt": "",
        "apps/beta/fsw/src/beta_app.c": BETA_C,
        "apps/beta/fsw/src/beta_app.h": BETA_H,
        "cfe/modules/es/CMakeLists.txt": "",
        "cfe/modules/es/fsw/src/cfe_es_objtab.c": ES_OBJTAB,
        "cfe/modules/fs/CMakeLists.txt": "",
        "cfe/modules/fs/fsw/src/cfe_fs_objtab.c": FS_OBJTAB,
        "psp/.git": "gitdir: elsewhere\n",
        "psp/fsw/inc/psp_tb_api.h": '#define PSP_TB_NAME "TB-Master"\n',
        "psp/fsw/modules/tb/CMakeLists.txt": "",
        "psp/fsw/modules/tb/psp_tb.c": '#include "psp_tb_api.h"\nvoid TB_Init(void) { OS_TimeBaseCreate(&id, PSP_TB_NAME, NULL); }\n',
        # generated wrappers of the build tree forward to the component headers
        "build/inc/alpha_tbl.h": '#include "%s/apps/alpha/config/default_alpha_tbl.h"\n' % cfs,
        "build/inc/alpha_msgids.h": '#include "%s/apps/alpha/config/default_alpha_msgids.h"\n' % cfs,
    }
    for rel, text in files.items():
        write(os.path.join(cfs, rel), text)
    inc = "-I%s/build/inc" % cfs

    def entry(rel, target, extra=""):
        src = os.path.join(cfs, rel)
        return {"directory": build, "file": src,
                "command": "/usr/bin/cc %s -I%s/apps/%s/fsw/src -o CMakeFiles/%s.dir/x.o -c %s" % (
                    inc, cfs, extra or target, target, src),
                "output": "CMakeFiles/%s.dir/%s.o" % (target, os.path.basename(rel))}
    db = [entry("apps/alpha/fsw/src/alpha_app.c", "alpha"),
          entry("apps/beta/fsw/src/beta_app.c", "beta"),
          entry("cfe/modules/es/fsw/src/cfe_es_objtab.c", "es"),
          entry("cfe/modules/fs/fsw/src/cfe_fs_objtab.c", "fs"),
          dict(entry("psp/fsw/modules/tb/psp_tb.c", "tb"),
               command="/usr/bin/cc -I%s/psp/fsw/inc -c %s" % (cfs, os.path.join(cfs, "psp/fsw/modules/tb/psp_tb.c"))),
          entry("apps/alpha/fsw/tables/alpha_tbl.c", "tblobj_cpu1_alpha.tbl0123abcd", "alpha")]
    write(os.path.join(build, "compile_commands.json"), json.dumps(db))
    target = os.path.join(root, "target")
    modules = [
        {"name": "alpha", "kind": "app", "sources": ["apps/alpha/fsw/src/alpha_app.c"], "bitcode": "bc/alpha.bc"},
        {"name": "beta", "kind": "app", "sources": ["apps/beta/fsw/src/beta_app.c"], "bitcode": "bc/beta.bc"},
        {"name": "es", "kind": "core", "sources": ["cfe/modules/es/fsw/src/cfe_es_objtab.c"], "bitcode": "bc/es.bc"},
        {"name": "fs", "kind": "core", "sources": ["cfe/modules/fs/fsw/src/cfe_fs_objtab.c"], "bitcode": "bc/fs.bc"},
        {"name": "tb", "kind": "psp", "sources": ["psp/fsw/modules/tb/psp_tb.c"], "bitcode": "bc/tb.bc"},
        {"name": "tables/alpha_tbl", "kind": "table", "sources": ["apps/alpha/fsw/tables/alpha_tbl.c"],
         "bitcode": "bc/tables/alpha_tbl.bc"},
    ]
    write(os.path.join(target, "modules.json"),
          json.dumps({"cfs_dir": cfs, "build_dir": build, "modules": modules}))
    write(os.path.join(root, "startup.scr"), STARTUP)
    return {"cfs": cfs, "target": target, "startup": os.path.join(root, "startup.scr")}


class TextTests(unittest.TestCase):
    def test_strip_comments_keeps_lines_and_strings(self):
        src = 'a(/* x,\n y */ "s/*t*/", 1); // tail\nb();'
        out = bl.strip_comments(src)
        self.assertEqual(out.count("\n"), src.count("\n"))
        self.assertIn('"s/*t*/"', out)
        self.assertNotIn("tail", out)
        self.assertEqual(len(out), len(src))

    def test_split_args_nested_and_strings(self):
        s = 'f(a(b, c), "x, (y", d[1, 2]);'
        args, close = bl.split_args(s, 1)
        self.assertEqual([a.strip() for a, _ in args], ["a(b, c)", '"x, (y"', "d[1, 2]"])
        self.assertEqual(s[close], ")")

    def test_string_literal_value(self):
        self.assertEqual(bl.string_literal_value(' ("AB" "C\\n") '), "ABC\n")
        self.assertIsNone(bl.string_literal_value('X "A"'))
        self.assertIsNone(bl.string_literal_value("(const char *)\"A\""))

    def test_declarations_are_not_calls(self):
        s = "int32 CFE_X(int a);\nvoid g(void) { r = CFE_X(1); return CFE_X(2); }\nCFE_Status_t *\nCFE_X(int b) {}"
        st = bl.SourceText.__new__(bl.SourceText)
        st.text = s
        st.starts = [0] + [i + 1 for i, c in enumerate(s) if c == "\n"]
        st.directive = [False] * (s.count("\n") + 1)
        calls = bl.find_calls(st, "f.c", ["CFE_X"])
        self.assertEqual([c.args[0][0] for c in calls], ["1", "2"])

    def test_call_after_directive_line(self):
        path = os.path.join(work_root(), "d.c")
        write(path, "void g(void)\n{\n#if X\n    CFE_X(1);\n#endif\n    CFE_X(2);\n}\nint32\n#ifdef Y\nCFE_X(int a);\n#endif\n")
        try:
            st = bl.SourceText(path)
            calls = bl.find_calls(st, "d.c", ["CFE_X"])
            self.assertEqual([(c.line, c.args[0][0]) for c in calls], [(4, "1"), (6, "2")])
        finally:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)


class TreeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bl.SourceText._cache.clear()
        cls.root = work_root()
        cls.paths = make_tree(cls.root)
        cls.target = bl.Target(cls.paths["target"], cls.paths["startup"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def src(self, rel):
        return os.path.join(self.paths["cfs"], rel)


class TargetTests(TreeCase):
    def test_startup_script_stops_at_bang(self):
        names = [e["name"] for e in self.target.startup]
        self.assertEqual(names, ["GAMMA_LIB", "ALPHA", "BETA"])

    def test_component_and_include_closure(self):
        self.assertEqual(self.target.component_dir("apps/alpha/fsw/src/alpha_app.c"),
                         self.src("apps/alpha"))
        # a repository root (.git) wins over the module's own CMakeLists.txt
        self.assertEqual(self.target.component_dir("psp/fsw/modules/tb/psp_tb.c"), self.src("psp"))
        fs = bl.FileSet(self.target, self.target.by_name["alpha"])
        hdrs = fs.units[0][1]
        self.assertIn("apps/alpha/fsw/src/alpha_app.h", hdrs)
        # reached through the generated wrapper of the build tree
        self.assertIn("apps/alpha/config/default_alpha_tbl.h", hdrs)
        self.assertFalse(any(h.startswith("build/") for h in hdrs))
        self.assertEqual(fs.unresolved_includes, 1)  # cfe.h

    def test_table_owner_from_compile_target(self):
        self.assertEqual(self.target.table_owner(self.target.by_name["tables/alpha_tbl"]), "alpha")


class ApiStringTests(TreeCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rels, cls.sites, cls.summary = apistring.build(cls.target, examples=5)

    def find(self, **kw):
        return [s for s in self.sites if all(s.get(k) == v for k, v in kw.items())]

    def test_relations(self):
        got = sorted((r["resource"]["type"], r["resource"]["key"], r["provider"]["module"], r["consumer"]["module"])
                     for r in self.rels)
        self.assertEqual(got, [("es_app", "ALPHA", "alpha", "beta"),
                               ("es_app", "CFE_ES", "es", "beta"),
                               ("osal_queue", "ALPHA_Q", "alpha", "beta"),
                               ("osal_timebase", "TB-Master", "tb", "beta"),
                               ("table", "ALPHA.Cfg", "alpha", "beta")])

    def test_table_pair_uses_app_form_and_statement_span(self):
        r = [r for r in self.rels if r["resource"]["type"] == "table"][0]
        path = self.src("apps/alpha/fsw/src/alpha_app.c")
        first = line_of(path, "CFE_TBL_Register")
        self.assertEqual((r["provider"]["line"], r["provider"]["line_end"]), (first, first + 2))
        self.assertIn("APP.name", r["note"])
        self.assertIn("macro ALPHA_TBL_NAME", r["note"])

    def test_startup_and_core_providers(self):
        es = [r for r in self.rels if r["resource"]["key"] == "ALPHA"][0]
        self.assertEqual((es["provider"]["file"], es["provider"]["line"]), ("startup.scr", 2))
        core = self.find(api="core-module-entry")
        self.assertEqual([s["key"] for s in core], ["CFE_ES"])  # CFE_FS has no task

    def test_unresolved_reasons(self):
        reasons = {(s["api"], s["reason"]) for s in self.sites if s["reason"]}
        self.assertEqual(reasons, {("CFE_TBL_GetInfo", "variable_or_parameter"),
                                   ("OS_QueueGetIdByName", "macro_not_in_component"),
                                   ("CFE_SB_CreatePipe", "macro_not_string_literal")})
        self.assertEqual(self.summary["unresolved"]["variable_or_parameter"]["examples"][0]["arg"], "TblName")

    def test_skips_comments_declarations_and_macro_bodies(self):
        shares = self.find(api="CFE_TBL_Share")
        self.assertEqual(len(shares), 1)
        self.assertEqual(shares[0]["module"], "beta")
        self.assertGreaterEqual(self.summary["scan"].get("skipped_declaration", 0), 1)
        self.assertGreaterEqual(self.summary["scan"].get("skipped_in_directive", 0), 1)

    def test_literal_with_comma_and_escape(self):
        m = self.find(api="OS_MutSemCreate")
        self.assertEqual(m[0]["key"], 'a, b "c"')


class SbGraphTests(TreeCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rels, cls.trels, cls.sites, cls.summary = sbgraph.build(cls.target, examples=5)

    def test_call_pairs(self):
        got = [(r["provider"]["module"], r["consumer"]["module"], r["resource"]["key"]) for r in self.rels]
        self.assertEqual(got, [("alpha", "beta", "ALPHA_HK_TLM_MID")])
        r = self.rels[0]
        self.assertEqual((r["provider"]["role"], r["consumer"]["role"]), ("publisher", "subscriber"))

    def test_unresolved(self):
        reasons = sorted(s["reason"] for s in self.sites if s["reason"])
        self.assertEqual(reasons, ["expression", "no_macro_name", "numeric_literal"])

    def test_table_variant(self):
        got = sorted((r["provider"]["module"], r["consumer"]["module"], r["resource"]["key"],
                      bool(r["provider"].get("table")), bool(r["consumer"].get("table"))) for r in self.trels)
        self.assertEqual(got, [("alpha", "alpha", "ALPHA_CMD_MID", True, False),
                               ("beta", "alpha", "BETA_HK_TLM_MID", False, True)])
        self.assertTrue(all(r["baseline"] == "sbgraph_tables" for r in self.trels))
        self.assertEqual(self.summary["table_relations_by_direction"],
                         {"table_as_publisher": 1, "table_as_subscriber": 1})

    def test_multiline_publisher_span(self):
        p = [s for s in self.sites if s.get("key") == "BETA_HK_TLM_MID" and s["role"] == "publisher"][0]
        self.assertEqual(p["line_end"] - p["line"], 2)


@unittest.skipUnless(shutil.which("clang-18") and shutil.which("llvm-nm-18"), "clang-18 and llvm-nm-18 needed")
class CallGraphTests(unittest.TestCase):
    def test_edges(self):
        root = work_root()
        try:
            srcs = {
                "es": "int CFE_ES_Foo(int x) { return x + 1; }\nint shared_data = 3;\n",
                "alpha": "extern int CFE_ES_Foo(int);\nextern int shared_data;\nextern int ext_only(int);\n"
                         "static int local_helper(void) { return 0; }\n"
                         "int alpha_fn(void) { return CFE_ES_Foo(shared_data) + ext_only(local_helper()); }\n",
                "beta": "extern int alpha_fn(void);\nint beta_fn(void) { return alpha_fn(); }\n",
            }
            mods = []
            for name, text in srcs.items():
                c = os.path.join(root, name + ".c")
                write(c, text)
                bc = os.path.join(root, "bc", name + ".bc")
                os.makedirs(os.path.dirname(bc), exist_ok=True)
                subprocess.run(["clang-18", "-c", "-emit-llvm", "-O0", "-o", bc, c], check=True)
                mods.append({"name": name, "kind": "core" if name == "es" else "app",
                             "sources": [], "bitcode": "bc/%s.bc" % name})
            write(os.path.join(root, "modules.json"),
                  json.dumps({"cfs_dir": root, "build_dir": root, "modules": mods}))
            rels, summary = callgraph.build(bl.Target(root), "llvm-nm-18")
            got = sorted((r["consumer"]["module"], r["provider"]["module"], r["resource"]["type"],
                          r["resource"]["key"]) for r in rels)
            self.assertEqual(got, [("alpha", "es", "data", "shared_data"),
                                   ("alpha", "es", "function", "CFE_ES_Foo"),
                                   ("beta", "alpha", "function", "alpha_fn")])
            self.assertEqual([(e["from"], e["to"]) for e in summary["app_app_edges"]], [("beta", "alpha")])
            self.assertEqual(summary["external_symbols"]["count"], 1)
            self.assertEqual(summary["external_symbols"]["examples"][0]["symbol"], "ext_only")
        finally:
            shutil.rmtree(root, ignore_errors=True)


class ParseNmTests(unittest.TestCase):
    def test_letters(self):
        text = ("---------------- T f_global\n---------------- t f_local\n---------------- D d_global\n"
                "---------------- d d_local\n                 U ext\n                 w weak_ext\n")
        d, u = callgraph.parse_nm(text)
        self.assertEqual(d, {"f_global": "T", "d_global": "D"})
        self.assertEqual(u, {"ext", "weak_ext"})


class CompareTests(TreeCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = os.path.join(cls.root, "baselines")
        rels, sites, _ = apistring.build(cls.target)
        bl.write_jsonl(os.path.join(cls.out, "apistring.jsonl"), rels)
        bl.write_jsonl(os.path.join(cls.out, "apistring_sites.jsonl"), sites)
        srels, strels, ssites, _ = sbgraph.build(cls.target)
        bl.write_jsonl(os.path.join(cls.out, "sbgraph.jsonl"), srels)
        bl.write_jsonl(os.path.join(cls.out, "sbgraph_tables.jsonl"), strels)
        bl.write_jsonl(os.path.join(cls.out, "sbgraph_sites.jsonl"), ssites)
        bl.write_jsonl(os.path.join(cls.out, "callgraph.jsonl"), [bl.relation(
            "callgraph", bl.site("es", None, None), bl.site("beta", None, None), "function", "CFE_ES_Foo")])
        a = "./apps/alpha/fsw/src/alpha_app.c"
        b = "./apps/beta/fsw/src/beta_app.c"
        pa = cls.src(cls, "apps/alpha/fsw/src/alpha_app.c")
        pb = cls.src(cls, "apps/beta/fsw/src/beta_app.c")

        def ev(i, module, f, line, api):
            return {"id": i, "module": module, "loc": {"file": f, "line": line}, "api": api,
                    "resource": {"type": "x"}}
        events = [
            ev("a#1", "alpha", a, line_of(pa, "CFE_TBL_Register") + 1, "CFE_TBL_Register"),  # inside the statement
            ev("b#1", "beta", b, line_of(pb, "CFE_TBL_Share"), "CFE_TBL_Share"),
            ev("b#2", "beta", b, line_of(pb, "CFE_TBL_GetInfo"), "CFE_TBL_GetInfo"),
            ev("a#2", "alpha", a, line_of(pa, "OS_QueueCreate"), "OS_QueueCreate"),
            ev("b#3", "beta", b, line_of(pb, "OS_QueueGetIdByName"), "OS_QueueGetIdByName"),
            ev("a#3", "alpha", a, line_of(pa, "CFE_MSG_Init"), "CFE_MSG_Init"),
            ev("b#4", "beta", b, line_of(pb, "CFE_SB_Subscribe"), "CFE_SB_Subscribe"),
            ev("startup:3", None, "startup script", 3, None),
            ev("b#5", "beta", b, line_of(pb, '"ALPHA"'), "CFE_ES_GetAppIDByName"),
        ]

        def rel(p, c, t, k, layer="app-app", level="resource_dependency"):
            return {"provider": p, "consumer": c, "resource": {"type": t, "key": k}, "level": level,
                    "layer": layer}
        relations = [
            rel("a#1", "b#1", "table", "ALPHA.Cfg"),            # both
            rel("a#1", "b#2", "table", "ALPHA.Cfg"),            # only tool, inside the baseline APIs
            rel("b#3", "a#2", "osal_queue", "ALPHA_Q"),         # both, orientation swapped
            rel("a#2", "b#3", "osal_queue", "OTHER"),           # key differs: only tool
            rel("a#3", "b#4", "sb_route", "2176", level="association"),  # key not compared for the SB graph
            rel("a#1", "a#1", "table", "ALPHA.Cfg", layer="same-app"),   # left out
            rel(None, "b#2", "table", None, layer=None, level="unknown"),  # cannot be matched
            rel("startup:3", "b#5", "es_app", "BETA"),          # startup script line 3 is BETA, not ALPHA
        ]
        cls.tool_dir = os.path.join(cls.root, "tool")
        bl.write_jsonl(os.path.join(cls.tool_dir, "events.jsonl"), events)
        bl.write_jsonl(os.path.join(cls.tool_dir, "relations.jsonl"), relations)
        cls.modules_json = os.path.join(cls.paths["target"], "modules.json")

    def test_baseline_only_without_tool_file(self):
        res = compare.run(os.path.join(self.root, "missing.jsonl"), None, self.out, modules_json=self.modules_json)
        self.assertIsNone(res["tool"])
        self.assertEqual(res["baselines"]["apistring"]["table"]["relations"], 1)
        self.assertEqual(res["baselines"]["sbgraph"]["sb_route"]["app_app"], 1)

    def test_site_matching(self):
        res = compare.run(os.path.join(self.tool_dir, "relations.jsonl"),
                          os.path.join(self.tool_dir, "events.jsonl"), self.out, modules_json=self.modules_json)
        self.assertEqual(res["tool"]["left_out"], {"same_app": 1, "no_provider_or_consumer": 1})
        t = res["compare"]["apistring"]["table"]
        self.assertEqual({k: t["table"][k] for k in ("tool", "in_api", "base", "both_t", "only_t", "only_b")},
                         {"tool": 2, "in_api": 2, "base": 1, "both_t": 1, "only_t": 1, "only_b": 0})
        self.assertEqual((t["osal_queue"]["both_t"], t["osal_queue"]["only_t"]), (1, 1))
        # the startup line of BETA does not match the startup line of ALPHA
        self.assertEqual((t["es_app"]["tool"], t["es_app"]["in_api"], t["es_app"]["both_t"]), (1, 1, 0))
        sb = res["compare"]["sbgraph"]
        self.assertFalse(sb["key_compared"])
        # the SB relation is an association: it has no state, so the module pairs do not take it; the earlier
        # rule by API name did
        self.assertEqual((sb["table"]["sb_route"]["both_t"], sb["module_pairs"]["both"]), (1, 0))
        self.assertEqual(sb["module_pairs"]["tool_unaligned_relations"], 1)
        old = compare.run(os.path.join(self.tool_dir, "relations.jsonl"), os.path.join(self.tool_dir, "events.jsonl"),
                          self.out, modules_json=self.modules_json, sb_direction="api_name")
        self.assertEqual(old["compare"]["sbgraph"]["module_pairs"]["both"], 1)
        self.assertIsNone(res["compare"]["sbgraph_tables"]["table"])
        # the union of the two SB graph files is compared by module pair
        allp = res["compare"]["sbgraph_all"]["module_pairs"]
        self.assertEqual(allp["base"], len({(r["p"].module, r["c"].module) for n in ("sbgraph", "sbgraph_tables")
                                            for r in compare.load_baselines(self.out, False)[0][n]
                                            if r["type"] == "sb_route"}))
        self.assertEqual(res["callgraph_visibility"]["table"]["not_visible"], 2)

    def test_line_slack(self):
        # the tool line of the provider lies one line past the statement when the statement is cut short
        base = compare.Site("alpha", "apps/x.c", 10, 10)
        tool = compare.Site("alpha", "./apps/x.c", 11)
        self.assertFalse(compare.site_match(tool, base, 0))
        self.assertTrue(compare.site_match(tool, base, 1))
        self.assertTrue(compare.site_match(compare.Site(None, "startup script", 2),
                                           compare.Site(None, "x/cfe_es_startup.scr", 2), 0))


class ModulePairTests(unittest.TestCase):
    """Direction of the tool's SB relations in the module pair comparison."""

    @staticmethod
    def rel(p_mod, p_api, c_mod, c_api, state, pm=None, cm=None, key="1"):
        r = {"type": "sb_route", "key": key, "state": state,
             "p": compare.Site(p_mod, "p.c", 1, api=p_api), "c": compare.Site(c_mod, "c.c", 1, api=c_api)}
        r["pm"] = pm or (p_mod, p_mod)
        r["cm"] = cm or (c_mod, c_mod)
        return r

    def pairs(self, rels, **kw):
        tp, und = compare._tool_sb_pairs(rels, kw.get("direction", "state"), kw.get("attribution", "service"))
        return set(tp), und

    def test_plain_send_to_receive(self):
        # earlier rule: neither side is a subscribe API, the relation was left out
        r = self.rel("a", "CFE_SB_TransmitMsg", "b", "CFE_SB_ReceiveBuffer", "published")
        self.assertEqual(self.pairs([r]), ({("a", "b")}, 0))
        self.assertEqual(self.pairs([r], direction="api_name"), (set(), 1))

    def test_subscribe_before_send(self):
        r = self.rel("b", "CFE_SB_Subscribe", "a", "CFE_SB_TransmitMsg", "subscribed")
        self.assertEqual(self.pairs([r]), ({("a", "b")}, 0))
        self.assertEqual(self.pairs([r], direction="api_name"), ({("a", "b")}, 0))

    def test_message_sent_inside_a_subscribe_call(self):
        # TO_LAB's subscribe makes SB send the report that SBN receives
        r = self.rel("to_lab", "CFE_SB_SubscribeEx", "sbn", "CFE_SB_ReceiveBuffer", "published",
                     pm=("to_lab", "sb"))
        self.assertEqual(self.pairs([r]), ({("sb", "sbn")}, 0))
        self.assertEqual(self.pairs([r], attribution="caller"), ({("to_lab", "sbn")}, 0))
        # the earlier rule takes the modules of the two events and reverses the message
        self.assertEqual(self.pairs([r], direction="api_name"), ({("sbn", "to_lab")}, 0))

    def test_reverse_precondition_of_the_same_message_id(self):
        # a subscription (provider) that the report sent inside another subscribe call needs
        r = self.rel("sbn", "CFE_SB_SubscribeLocal", "to_lab", "CFE_SB_SubscribeEx", "subscribed",
                     cm=("to_lab", "sb"))
        self.assertEqual(self.pairs([r]), ({("sb", "sbn")}, 0))
        self.assertEqual(self.pairs([r], direction="api_name"), (set(), 1))

    def test_direction_not_decided(self):
        r = self.rel("a", "CFE_MSG_Init", "b", "CFE_SB_ReceiveBuffer", None)
        self.assertEqual(self.pairs([r]), (set(), 1))

    def test_model_operation_takes_the_module_of_its_actor(self):
        events = {"sbn#1": {"id": "sbn#1", "module": "sbn", "call": "sbn#1", "actor": "SBN", "app": "SBN"},
                  "sb#1": {"id": "sb#1", "module": "sb", "call": "sb#1", "actor": "CFE_SB", "app": "CFE_SB"},
                  "model:op+trigger": {"id": "model:op+trigger", "module": None, "actor": "CFE_SB", "app": "CFE_SB"}}
        by_actor = compare.actor_modules(events)
        self.assertEqual(compare.endpoint_modules(events["model:op+trigger"], events, by_actor), ("sb", "sb"))
        tx = {"id": "sbn#2+tx0", "module": "sbn", "actor": "SBN", "effect": "side_effects[0]",
              "transmit": {"transmit_calls": ["sb#1"]}}
        self.assertEqual(compare.endpoint_modules(tx, events, by_actor), ("sbn", "sb"))


if __name__ == "__main__":
    unittest.main()
