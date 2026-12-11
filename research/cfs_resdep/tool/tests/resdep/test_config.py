import unittest

from fixture import ADDR, FN, I, S, STRUCT, ARRAY, ZEROS, Case, Mod, by_call, core_module
from resdep.startup import source_names

# One table of typed rows instead of one global per service. The positions and the type value are test data.
TABLE = {"global": "CFE_ES_ObjectTable", "fields": {"ObjectType": 0, "ObjectName": 1, "FuncPtrUnion": 2},
         "core_task_types": [1, 2], "evidence": "es_start.h:1-9"}


def row(kind, name, fn):
    # the union of function pointers is a struct with one member in the facts
    return STRUCT(I(kind), S(name), STRUCT(FN(fn)), I(60), I(8192), I(0))


def build(es_defines_evs_main=False):
    c = Case()
    es = c.add(Mod("es"), kind="core")
    es.fn("CFE_ES_TaskMain").fn("CFE_ES_EarlyInit")
    if es_defines_evs_main:
        es.fn("CFE_EVS_TaskMain")
    es.glob("CFE_ES_ObjectTable", ARRAY(8, ZEROS(1, 48), row(4, "CFE_ES_EarlyInit", "CFE_ES_EarlyInit"),
                                        ZEROS(2, 48), row(1, "CFE_EVS", "CFE_EVS_TaskMain"), ZEROS(1, 48),
                                        row(1, "CFE_ES", "CFE_ES_TaskMain"), ZEROS(1, 48)))
    es.api("CFE_ES_TaskMain", "OS_QueueCreate", {0: ADDR("@EQ"), 1: S("ESQ")}, id="es#q")
    evs = c.add(Mod("evs"), kind="core")
    evs.fn("CFE_EVS_TaskMain")
    evs.api("CFE_EVS_TaskMain", "OS_QueueCreate", {0: ADDR("@VQ"), 1: S("EVSQ")}, id="evs#q")
    a = c.add(Mod("alpha"))
    a.fn("ALPHA_Main")
    c.app("alpha", "ALPHA_Main", "ALPHA")
    return c


def whats(out):
    return [p["what"] for p in out["unresolved"]["configuration_problems"]]


class ObjectTable(unittest.TestCase):
    def test_core_services_are_the_rows_of_the_core_task_type(self):
        # this configuration has no PSP: psp_base_modules is switched off, as a target without one does
        out = build().run(infer=False, params={"core_object_table": TABLE, "psp_base_modules": None})
        cfg = out["contexts"]["configuration"]
        cores = {a["name"]: a for a in cfg["core_services"]}
        self.assertEqual(sorted(cores), ["CFE_ES", "CFE_EVS"])
        # the module is the one that defines the entry function, not the one that holds the table
        self.assertEqual((cores["CFE_EVS"]["module"], cores["CFE_EVS"]["entry"]), ("evs", "CFE_EVS_TaskMain"))
        self.assertEqual(cores["CFE_ES"]["module"], "es")
        # a run of zeros counts as that many rows: 1 + 1 + 2 rows before CFE_EVS
        self.assertEqual(cores["CFE_EVS"]["origin"]["row"], 4)
        self.assertEqual(cores["CFE_ES"]["origin"]["row"], 6)
        self.assertEqual(cores["CFE_ES"]["origin"]["evidence"], "es_start.h:1-9")
        self.assertEqual(cfg["core_object_table"]["rows"], 8)
        self.assertEqual(cfg["core_object_table"]["rows_by_object_type"], {"0": 5, "4": 1, "1": 2})
        self.assertEqual(cfg["module_roles"]["evs"], "core")
        self.assertEqual(whats(out), [])
        self.assertEqual(cfg["core_object_table"]["core_task_types"], [1, 2])
        # the calls of the services' tasks are theirs
        self.assertEqual(by_call(out["events"], "evs#q")[0]["actor"], "CFE_EVS")
        self.assertEqual(by_call(out["events"], "es#q")[0]["tasks"], ["CFE_ES:main"])

    def test_only_the_listed_object_types_are_core_services(self):
        out = build().run(infer=False, params={"core_object_table": dict(TABLE, core_task_types=[4])})
        names = [a["name"] for a in out["contexts"]["configuration"]["core_services"]]
        self.assertEqual(names, ["CFE_ES_EarlyInit"])  # the test row of type 4; types 1 are not taken

    def test_without_the_parameter_the_table_is_not_read(self):
        out = build().run(infer=False)
        self.assertEqual(out["contexts"]["configuration"]["core_services"], [])
        self.assertIsNone(out["contexts"]["configuration"]["core_object_table"])
        self.assertIn("start-up actor of the model is not a core service of this configuration", whats(out))

    def test_one_global_per_service_still_works_beside_it(self):
        c = build()
        c.add(core_module("tblsvc", "CFE_TBL", "CFE_TBL_TaskMain"), kind="core")
        out = c.run(infer=False, params={"core_object_table": TABLE})
        self.assertEqual(sorted(a["name"] for a in out["contexts"]["configuration"]["core_services"]),
                         ["CFE_ES", "CFE_EVS", "CFE_TBL"])

    def test_entry_function_defined_in_two_modules_is_a_problem(self):
        out = build(es_defines_evs_main=True).run(infer=False, params={"core_object_table": TABLE})
        self.assertEqual([a["name"] for a in out["contexts"]["configuration"]["core_services"]], ["CFE_ES"])
        p = [p for p in out["unresolved"]["configuration_problems"] if "exactly one module" in p["what"]]
        self.assertEqual((p[0]["name"], p[0]["modules"]), ("CFE_EVS", ["es", "evs"]))

    def test_incomplete_parameter_is_a_problem(self):
        out = build().run(infer=False, params={"core_object_table": {"global": "CFE_ES_ObjectTable"}})
        self.assertIn("parameter core_object_table is incomplete", whats(out))
        self.assertEqual(out["contexts"]["configuration"]["core_services"], [])


    def test_field_positions_that_do_not_fit_the_table(self):
        """ObjectType points at the name: no service would be found, and the problem names the table."""
        tab = dict(TABLE, fields={"ObjectType": 1, "ObjectName": 0, "FuncPtrUnion": 2})
        out = build().run(infer=False, params={"core_object_table": tab})
        cfg = out["contexts"]["configuration"]
        self.assertEqual(cfg["core_services"], [])
        probs = {p["what"].split(":")[0]: p for p in out["unresolved"]["configuration_problems"]}
        p = probs["core object table rows whose ObjectType field is not an integer"]
        self.assertEqual((p["global"], p["module"], p["field"], p["count"], p["rows"]),
                         ("CFE_ES_ObjectTable", "es", 1, 3, [1, 4, 6]))
        self.assertIn("no row of the core object table has one of core_task_types", probs)

    def test_type_value_that_no_row_has(self):
        out = build().run(infer=False, params={"core_object_table": dict(TABLE, core_task_types=[7])})
        self.assertEqual(out["contexts"]["configuration"]["core_services"], [])
        p, = [p for p in out["unresolved"]["configuration_problems"] if p["what"].startswith("no row of the core")]
        self.assertEqual((p["global"], p["core_task_types"], p["rows_by_object_type"]),
                         ("CFE_ES_ObjectTable", [7], {"0": 5, "4": 1, "1": 2}))
        self.assertFalse([p for p in out["unresolved"]["configuration_problems"] if "not an integer" in p["what"]])


class StartupEntries(unittest.TestCase):
    def build(self):
        c = Case()
        a = c.add(Mod("alpha"))
        a.fn("ALPHA_Main")
        u = c.add(Mod("util"), kind="lib")
        u.fn("UTIL_Function")
        u.api("UTIL_Function", "OS_QueueCreate", {0: ADDR("@UQ"), 1: S("UTILQ")}, id="util#q")
        c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
        c.lib("prebuilt", "NULL", "PRE_LIB")
        c.lib("util", "NULL", "UTIL_LIB")
        c.app("alpha", "ALPHA_Main", "ALPHA")
        return c

    def test_module_listed_as_not_analysed(self):
        c = self.build()
        c.manifest = {"not_analysed": [{"name": "prebuilt", "reason": "prebuilt: no unit in the compile database",
                                        "startup_line": 1}]}
        out = c.run(infer=False)
        self.assertNotIn("startup entry without module", whats(out))
        na = out["unresolved"]["modules_not_analysed"]
        self.assertEqual([(n["name"], n["module"], n["line"], n["reason"]) for n in na],
                         [("PRE_LIB", "prebuilt", 1, "prebuilt: no unit in the compile database")])
        self.assertEqual(out["contexts"]["configuration"]["not_analysed"], na)

    def test_module_missing_without_a_record_stays_a_problem(self):
        out = self.build().run(infer=False)
        self.assertIn("startup entry without module", whats(out))
        self.assertEqual(out["unresolved"]["modules_not_analysed"], [])

    def test_library_without_an_initialisation_function(self):
        out = self.build().run(infer=False)
        self.assertNotIn("entry symbol not defined in the module", whats(out))
        lib = [l for l in out["contexts"]["configuration"]["libraries"] if l["name"] == "UTIL_LIB"][0]
        self.assertIsNone(lib["entry"])
        self.assertEqual(lib["no_entry"]["symbol"], "NULL")
        # nothing of the library runs at start-up
        roots = out["contexts"]["contexts"]["roots"]
        self.assertFalse([r for r in roots if r["module"] == "util"], roots)
        self.assertEqual(out["unresolved"]["context_problems"], [])

    def test_application_named_null_entry_is_still_a_problem(self):
        c = self.build()
        c.app("alpha2", "NULL", "ALPHA2")
        b = c.add(Mod("alpha2"))
        b.fn("ALPHA2_Main")
        p = [p for p in c.run(infer=False)["unresolved"]["configuration_problems"]
             if p["what"] == "entry symbol not defined in the module"]
        self.assertEqual([(x["module"], x["symbol"]) for x in p], [("alpha2", "NULL")])

    def test_other_text_is_looked_up(self):
        c = self.build()
        out = c.run(infer=False, params={"startup_no_entry_symbol": None})
        p = [p for p in out["unresolved"]["configuration_problems"]
             if p["what"] == "entry symbol not defined in the module"]
        self.assertEqual([x["module"] for x in p], ["util"])


class SourceNames(unittest.TestCase):
    def test_names_inside_the_bitcode(self):
        man = {"cfs_dir": "/w/t/bundle", "source_roots": [{"dir": "/w/t/ws/defs", "in_bitcode": "mission_defs/",
                                                           "name": "mission_defs"}]}
        self.assertEqual(source_names(man, {"sources": ["../ws/defs/tx/tables/t.c", "apps/a/a.c"]}),
                         ["mission_defs/tx/tables/t.c", "apps/a/a.c"])
        # a rebuilt unit of a variant names its sources itself
        self.assertEqual(source_names(man, {"sources": ["../../v/V1/src/x.c"],
                                            "sources_in_bitcode": ["variant/V1/mission_defs/x.c"]}),
                         ["variant/V1/mission_defs/x.c"])
        self.assertEqual(source_names({}, {"sources": ["apps/a/a.c"]}), ["apps/a/a.c"])


if __name__ == "__main__":
    unittest.main()
