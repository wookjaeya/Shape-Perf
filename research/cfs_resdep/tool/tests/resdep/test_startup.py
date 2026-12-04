import unittest

import fixture  # noqa: F401
from resdep.startup import map_entry, parse_startup_text

SCRIPT = """CFE_LIB, sample_lib,  SAMPLE_LIB_Init,    SAMPLE_LIB,    0,   0,     0x0, 0;
CFE_APP, sch_lab,     SCH_LAB_AppMain,    SCH_LAB,      35,   32768, 0x0, 0;
CFE_APP, ci_lab,
   CI_LAB_AppMain, CI_LAB, 40, 0x8000, 0x10, 1;
CFE_APP, short, Entry, SHORT, 1;
CFE_DRV, drv, Entry, DRV, 1, 1, 0x0, 0;
!
CFE_APP, after_end, X, AFTER, 1, 1, 0x0, 0;
"""


class StartupTest(unittest.TestCase):
    def test_fields_and_end_of_file(self):
        es = parse_startup_text(SCRIPT)
        self.assertEqual([e["name"] for e in es], ["SAMPLE_LIB", "SCH_LAB", "CI_LAB", "SHORT", "DRV"])
        lib, sch, ci, short, drv = es
        self.assertEqual((lib["type"], lib["file"], lib["entry"]), ("CFE_LIB", "sample_lib", "SAMPLE_LIB_Init"))
        self.assertEqual((sch["priority_value"], sch["stack_value"]), (35, 32768))
        self.assertEqual(ci["line"], 3)  # an entry may span lines
        self.assertEqual((ci["stack_value"], ci["load_address"], ci["exception_action_value"]), (0x8000, "0x10", 1))
        self.assertTrue(lib["valid"] and sch["valid"] and ci["valid"])
        self.assertFalse(short["valid"])
        self.assertIn("at least 8", short["problem"])
        self.assertFalse(drv["valid"])
        self.assertIn("unknown entry type", drv["problem"])

    def test_exclamation_mark_anywhere_ends_the_file(self):
        es = parse_startup_text("CFE_APP, a, A_Main, A, 1, 1, 0x0, 0;\nCFE_APP, b, B_Main, B!, 1, 1, 0x0, 0;\n")
        self.assertEqual([e["name"] for e in es], ["A"])

    def test_whitespace_inside_fields_is_dropped(self):
        es = parse_startup_text("CFE_APP, my app, Main, MY APP, 1, 1, 0x0, 0;")
        self.assertEqual((es[0]["file"], es[0]["name"]), ("myapp", "MYAPP"))

    def test_map_entry(self):
        modules = {"sch_lab": {"name": "sch_lab", "kind": "app", "bitcode": "bc/sch_lab.bc"},
                   "other": {"name": "other", "kind": "app", "bitcode": "bc/ci.bc"}}
        self.assertEqual(map_entry({"file": "sch_lab"}, modules), ("sch_lab", "name"))
        self.assertEqual(map_entry({"file": "/cf/sch_lab.so"}, modules)[0], "sch_lab")
        self.assertEqual(map_entry({"file": "ci"}, modules), ("other", "bitcode file name"))
        mod, why = map_entry({"file": "cfe_assert"}, modules)
        self.assertIsNone(mod)
        self.assertIn("no module named 'cfe_assert'", why)


if __name__ == "__main__":
    unittest.main()
