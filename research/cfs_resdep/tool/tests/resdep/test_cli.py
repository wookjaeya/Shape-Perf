import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout

from fixture import ADDR, F, I, S, Case, Mod, core_module
from resdep.cli import main


def small_case():
    c = Case()
    a = c.add(Mod("alpha"))
    a.fn("ALPHA_Main")
    a.api("ALPHA_Main", "CFE_TBL_Register", {0: ADDR("@A", F(0)), 1: S("Tbl")}, id="alpha#reg")
    a.api("ALPHA_Main", "CFE_MSG_Init", {0: ADDR("@A", F(2)), 1: I(0x0883)}, id="alpha#init")
    a.api("ALPHA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@A", F(2))}, id="alpha#send")
    b = c.add(Mod("beta"))
    b.fn("BETA_Main")
    b.api("BETA_Main", "CFE_TBL_Share", {0: ADDR("@B"), 1: S("ALPHA.Tbl")}, id="beta#share")
    c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
    c.app("alpha", "ALPHA_Main", "ALPHA")
    c.app("beta", "BETA_Main", "BETA")
    return c


def quiet(argv):
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def test_pipeline(self):
        p = small_case().write()
        rc, out, _ = quiet(["resolve", "--model", p["model"], "--facts", p["facts"], "--modules", p["modules"],
                            "--startup", p["startup"], "-o", p["out"], "--param", "max_alts=8"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["apps"], 2)
        with open(os.path.join(p["out"], "run.json")) as f:
            run = json.load(f)
        self.assertEqual(run["params"]["max_alts"], 8)
        self.assertIn("extractor_total", run["bound_hits"])
        rc, out, _ = quiet(["infer", "--model", p["model"], "--events", os.path.join(p["out"], "events.jsonl"),
                            "-o", p["out"]])
        self.assertEqual(rc, 0)
        levels = json.loads(out)["by_level"]
        with open(os.path.join(p["out"], "relations.jsonl")) as f:
            rel = [json.loads(l) for l in f]
        r, = [x for x in rel if x["provider"] == "alpha#reg" and x["consumer"] == "beta#share"]
        self.assertEqual(r["level"], "required_candidate")
        rc, out, _ = quiet(["report", p["out"]])
        self.assertEqual(rc, 0)
        with open(os.path.join(p["out"], "report.json")) as f:
            rep = json.load(f)
        self.assertEqual(rep["relations"]["by_level"]["required_candidate"], levels["required_candidate"])
        self.assertIn("table", rep["events"]["by_resource_type"])
        with open(os.path.join(p["out"], "report.md")) as f:
            md = f.read()
        self.assertIn("## Relations", md)
        self.assertIn("Pass 4 bound hits", md)

    def test_unknown_parameter_is_rejected(self):
        p = small_case().write()
        rc, _, err = quiet(["resolve", "--model", p["model"], "--facts", p["facts"], "--modules", p["modules"],
                            "--startup", p["startup"], "-o", p["out"], "--param", "depth=3"])
        self.assertEqual(rc, 2)
        self.assertIn("unknown parameter 'depth'", err)

    def test_missing_fact_field_names_file_and_field(self):
        p = small_case().write()
        path = os.path.join(p["facts"], "beta.json")
        with open(path) as f:
            d = json.load(f)
        del d["api_calls"][0]["api"]
        with open(path, "w") as f:
            json.dump(d, f)
        rc, _, err = quiet(["resolve", "--model", p["model"], "--facts", p["facts"], "--modules", p["modules"],
                            "--startup", p["startup"], "-o", p["out"]])
        self.assertEqual(rc, 2)
        self.assertIn("beta.json: api_calls[0]: missing field 'api'", err)

    def test_extra_fields_are_tolerated(self):
        c = small_case()
        p = c.write()
        path = os.path.join(p["facts"], "alpha.json")
        with open(path) as f:
            d = json.load(f)
        d["new_section"] = [1, 2]
        d["api_calls"][0]["new_field"] = {"x": 1}
        d["api_calls"][0]["args"][1]["value"]["extra"] = True
        with open(path, "w") as f:
            json.dump(d, f)
        rc, _, _ = quiet(["resolve", "--model", p["model"], "--facts", p["facts"], "--modules", p["modules"],
                          "--startup", p["startup"], "-o", p["out"]])
        self.assertEqual(rc, 0)

    def test_missing_input_files(self):
        rc, _, err = quiet(["report", "/nonexistent/dir"])
        self.assertEqual(rc, 2)
        self.assertIn("no events.jsonl", err)


if __name__ == "__main__":
    unittest.main()
