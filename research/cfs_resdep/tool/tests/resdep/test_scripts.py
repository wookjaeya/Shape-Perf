"""Parts of the scripts under tool/scripts that decide what goes into a target or into a record: the per-cpu
table rule of build_bitcode.py, the paths that dev_summary.py writes into params.json and the model labels
that run_c1.py gives to events and relations."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts")


def load(name):
    spec = importlib.util.spec_from_file_location("resdep_script_" + name, os.path.join(SCRIPTS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    return mod


bb = load("build_bitcode")
ds = load("dev_summary")
c1 = load("run_c1")

RULE = "^(?P<cpu>{cpus})_(?P<owner>.+)_{stem}$"


class TableRule(unittest.TestCase):
    def desc(self, cpus=("tx", "rx"), **more):
        return dict({"cpus": list(cpus), "table_target": RULE}, **more)

    def test_table_of_each_cpu(self):
        d = self.desc()
        self.assertEqual(bb.table_cpu("tx_cf_cf_def_config", "mission_defs/tx/tables/cf_def_config.c", d), (True, "tx"))
        self.assertEqual(bb.unit_cpu("rx_cf_cf_def_config", "mission_defs/rx/tables/cf_def_config.c", "apps/cf", d), "rx")
        self.assertEqual(bb.classify("mission_defs/tx/tables/cf_def_config.c", "tx_cf_cf_def_config", "apps/cf", d, True),
                         ("tables/cf_def_config", "table"))
        # a unit of an application is built once for every cpu; the core executable belongs to its cpu
        self.assertIsNone(bb.unit_cpu("cf", "app_path/cf/fsw/src/cf_app.c", "apps/cf", d))
        self.assertEqual(bb.unit_cpu("core-rx", "build/x.c", "rx", d), "rx")

    def test_default_rule_is_the_prefix(self):
        self.assertEqual(bb.table_cpu("tblobj_cpu1_x", "apps/x/fsw/tables/x.c", None), (True, None))
        self.assertEqual(bb.table_cpu("x", "apps/x/fsw/tables/x.c", None), (False, None))

    def test_longest_cpu_name_first(self):
        d = self.desc(cpus=("a", "a_b"))
        self.assertEqual(bb.table_cpu("a_b_cf_tbl", "t/tbl.c", d), (True, "a_b"))
        self.assertEqual(bb.table_cpu("a_cf_tbl", "t/tbl.c", d), (True, "a"))

    def test_rule_without_the_cpu_group_is_refused_when_cpus_are_listed(self):
        with self.assertRaises(bb.DescriptionError) as cm:
            bb.check_table_rule({"cpus": ["tx", "rx"], "table_target": "^({cpus})_(.+)_{stem}$"}, "t.yaml")
        self.assertIn("named group `cpu`", str(cm.exception))
        bb.check_table_rule({"cpus": ["tx", "rx"], "table_target": RULE})
        bb.check_table_rule({"cpus": [], "table_target": "^tbl_{stem}$"})   # one cpu: no group needed
        with self.assertRaises(bb.DescriptionError):
            bb.check_table_rule({"cpus": [], "table_target": "^(", })
        with self.assertRaises(bb.DescriptionError):
            bb.check_table_rule({"cpus": [], "table_output": "{target}/{stem}.tbl"})

    def test_application_whose_target_name_matches_is_not_a_table(self):
        """An application target rx_link_mgr with the source mgr.c matches the name rule. With table_output the
        file that the table rule writes must exist under the build directory of the unit."""
        d = self.desc(table_output="{target}/{stem}.tbl")
        with tempfile.TemporaryDirectory() as build:
            os.makedirs(os.path.join(build, "apps", "cf", "tx_cf_cf_def_config"))
            with open(os.path.join(build, "apps", "cf", "tx_cf_cf_def_config", "cf_def_config.tbl"), "w"):
                pass
            os.makedirs(os.path.join(build, "apps", "rx_link_mgr"))
            app = ("app_path/rx_link_mgr/fsw/src/mgr.c", "rx_link_mgr", "apps/rx_link_mgr")
            self.assertEqual(bb.table_cpu(app[1], app[0], d, build, app[2]), (False, None))
            self.assertEqual(bb.classify(app[0], app[1], app[2], d, True, build), ("rx_link_mgr", "app"))
            self.assertIsNone(bb.unit_cpu(app[1], app[0], app[2], d, build))
            tbl = ("mission_defs/tx/tables/cf_def_config.c", "tx_cf_cf_def_config", "apps/cf")
            self.assertEqual(bb.table_cpu(tbl[1], tbl[0], d, build, tbl[2]), (True, "tx"))
            self.assertEqual(bb.classify(tbl[0], tbl[1], tbl[2], d, True, build), ("tables/cf_def_config", "table"))
        # without table_output the name alone decides (the description did not give the second check)
        self.assertEqual(bb.table_cpu(app[1], app[0], self.desc()), (True, "rx"))

    def test_two_units_of_one_table_module_are_a_problem(self):
        units = {("tables/t", "a/tx/tables/t.c"): ({}, "table", "x"), ("tables/t", "a/rx/tables/t.c"): ({}, "table", "y"),
                 ("tables/u", "a/u.c"): ({}, "table", "z"), ("cf", "a/1.c"): ({}, "app", "p"),
                 ("cf", "a/2.c"): ({}, "app", "q")}
        problems = bb.table_units_problems(units)
        self.assertEqual(len(problems), 1)
        self.assertIn("table module tables/t: 2 units", problems[0])


class RecordPaths(unittest.TestCase):
    WORK, SPACE = "/w/resdep", "/r/Repo/research/space"

    def test_paths_are_relative_to_the_work_directory_or_the_space(self):
        p = lambda x: ds.record_path(x, self.WORK, self.SPACE)
        self.assertEqual(p("/w/resdep/run/dev/facts"), "$RESDEP_WORK/run/dev/facts")
        self.assertEqual(p("/w/resdep"), "$RESDEP_WORK")
        self.assertEqual(p("/r/Repo/research/space/model/cfs-v7.0.1"), "model/cfs-v7.0.1")
        self.assertEqual(p("/somewhere/else/facts"), "(outside the work directory)/facts")
        self.assertEqual(p("/w/resdep2/x"), "(outside the work directory)/x")   # a prefix of a name is not a parent
        self.assertEqual(p("relative/x"), "relative/x")
        self.assertEqual(p(3), 3)

    def test_params_json_holds_no_absolute_path(self):
        run = {"params": {"max_rows": 64, "core_entry_evidence": "cfe/cmake/target/inc/target_objtab.h:47-55"},
               "tool": {"name": "resdep"},
               "inputs": {"facts": {"dir": "/w/resdep/run/dev/facts", "modules": 2},
                          "model": {"dir": "/r/Repo/research/space/model/cfs-v7.0.1", "files": {"es.yaml": "ab"}},
                          "modules_json": {"path": "/w/resdep/targets/t/modules.json", "sha256": "cd"},
                          "startup": {"path": "/elsewhere/cfe_es_startup.scr", "sha256": "ef"}}}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "params.json")
            ds.write_params(path, run, {"params": {"max_depth": 8}}, self.WORK, self.SPACE)
            with open(path) as f:
                text = f.read()
        params = json.loads(text)
        self.assertEqual(params["inputs"]["facts"], {"dir": "$RESDEP_WORK/run/dev/facts", "modules": 2})
        self.assertEqual(params["inputs"]["model"]["dir"], "model/cfs-v7.0.1")
        self.assertEqual(params["inputs"]["modules_json"]["path"], "$RESDEP_WORK/targets/t/modules.json")
        self.assertEqual(params["inputs"]["startup"]["path"], "(outside the work directory)/cfe_es_startup.scr")
        self.assertEqual(params["pass4"]["core_entry_evidence"], "cfe/cmake/target/inc/target_objtab.h:47-55")
        for line in text.splitlines():
            self.assertNotRegex(line, r'"/', line)   # no value starts with a slash


class ModelLabels(unittest.TestCase):
    """An event is labelled by the entry of its own API or model operation, not by its resource type alone."""
    DOC = {"model_applicability": {
        "entries": {"osal.yaml": {"resource_types": ["osal_countsem"], "apis": ["OS_CountSemCreate", "OS_CountSemGive"]},
                    "es.yaml": {"resource_types": ["es_lib"], "non_api_ops": ["es_lib.es_startup_lib_entry"]},
                    "tbl.yaml": {"resource_types": ["table"], "apis": ["CFE_TBL_Register"]}},
        "by_resource_type": {"osal_countsem": {"label": "same"}, "es_lib": {"label": "same"},
                             "table": {"label": "read, differs"}}}}

    def setUp(self):
        self.labels = self.DOC["model_applicability"]["by_resource_type"]
        self.compared = c1.compared_entries(self.DOC)

    def ev(self, eid, rtype, api=None, op=None):
        return {"id": eid, "resource": {"type": rtype}, "api": api, "non_api_op": op}

    def test_compared_entries(self):
        self.assertEqual(self.compared, ({"OS_CountSemCreate", "OS_CountSemGive", "CFE_TBL_Register"},
                                         {"es_startup_lib_entry"}))

    def test_event_label(self):
        lab = lambda e: c1.event_label(e, self.labels, self.compared)
        self.assertEqual(lab(self.ev("a", "osal_countsem", "OS_CountSemCreate")), "same")
        # an API of a compared type whose own entry was not compared
        self.assertEqual(lab(self.ev("b", "osal_countsem", "OS_CountSemDelete")), "not compared")
        self.assertEqual(lab(self.ev("c", "es_lib", op="es_startup_lib_entry")), "same")
        self.assertEqual(lab(self.ev("d", "es_lib", "CFE_ES_GetLibIDByName")), "not compared")
        self.assertEqual(lab(self.ev("e", "table", "CFE_TBL_Register")), "read, differs")
        # a compared API with an effect on a type that was not compared
        self.assertEqual(lab(self.ev("f", "tbl_service", "CFE_TBL_Register")), "not compared")

    def test_relation_label_needs_both_sides(self):
        evs = [self.ev("a", "osal_countsem", "OS_CountSemCreate"), self.ev("g", "osal_countsem", "OS_CountSemGive"),
               self.ev("b", "osal_countsem", "OS_CountSemDelete"), self.ev("e", "table", "CFE_TBL_Register")]
        by_id = {e["id"]: e for e in evs}
        lab = lambda p, c: c1.relation_label({"provider": p, "consumer": c}, by_id, self.labels, self.compared)
        self.assertEqual(lab("a", "g"), "same")
        self.assertEqual(lab("a", "b"), "not compared")
        self.assertEqual(lab(None, "b"), "not compared")
        self.assertEqual(lab(None, "g"), "same")            # a row without a provider event: the consumer alone
        self.assertEqual(lab("a", "e"), "read, differs")


class Stage2Counts(unittest.TestCase):
    """dev_summary.stage2_counts: the uses of the rules of design.md 3.14 that counts.json records."""

    def test_counts_by_kind_of_event(self):
        ev = [{"id": "s", "effect": "steps[5].pre"}, {"id": "t", "effect": "side_effects[0]"},
              {"id": "g", "effect": "trigger_message"}, {"id": "a", "effect": "api"}]
        rel = [{"provider": "a", "consumer": "s", "level": "resource_dependency"},
               {"provider": "t", "consumer": "a", "level": "association"},
               {"provider": "a", "consumer": "g", "level": "resource_dependency",
                "checks": {"command_code": {"match": "same"}}},
               {"provider": "a", "consumer": "a", "level": "association"}]
        run = {"start_order": {"step_pre": {"events": 1}},
               "side_effect_transmits": {"events": 1, "coverage": {"pairs": {"modelled": 1},
                                                                   "by_transmitting_function": {"F": {}}}},
               "command_codes": {"sends": {"must": 1}}}
        infer = {"side_effect_associations_dropped": 4, "command_code_excluded_pairs": 2,
                 "side_transmits_never_enabled": 3, "side_transmits_never_enabled_by_task_order": 1,
                 "side_transmits_requires_without_provider": 0}
        out = ds.stage2_counts(ev, rel, run, infer)
        self.assertEqual({k: (out[k]["events"], out[k]["relations"], out[k]["relations_by_level"])
                          for k in ("step_pre", "side_effect_transmit", "trigger")},
                         {"step_pre": (1, 1, {"resource_dependency": 1}),
                          "side_effect_transmit": (1, 1, {"association": 1}),
                          "trigger": (1, 1, {"resource_dependency": 1})})
        self.assertEqual(out["step_pre"]["pass4"], {"events": 1})
        self.assertEqual(out["side_effect_transmit"]["pass4"], {"events": 1})
        self.assertEqual(out["side_effect_transmit"]["coverage"], {"pairs": {"modelled": 1}})
        self.assertEqual((out["side_effect_transmit"]["associations_dropped"],
                          out["side_effect_transmit"]["never_enabled"],
                          out["side_effect_transmit"]["never_enabled_by_task_order"],
                          out["side_effect_transmit"]["requires_without_provider"]), (4, 3, 1, 0))
        self.assertEqual(out["command_codes"], {"sends": {"must": 1}, "excluded_pairs": 2,
                                                "relations_with_code_check": 1})


if __name__ == "__main__":
    unittest.main()
