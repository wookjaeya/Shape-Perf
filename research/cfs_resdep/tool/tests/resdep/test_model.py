import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

import fixture  # noqa: F401  (puts the tool directory on sys.path)
from resdep.cli import main
from resdep.model import Model


def write_model(text):
    d = tempfile.mkdtemp(prefix="resdep-model-")
    with open(os.path.join(d, "m.yaml"), "w") as f:
        f.write(text)
    return d


def check(text):
    m = Model.load(write_model(text), strict=False)
    m.check()
    return m


class ModelCheckTest(unittest.TestCase):
    def test_fixture_model_is_clean(self):
        m = check(fixture.MODEL_YAML)
        self.assertEqual(m.errors, [])
        s = m.summary()
        self.assertEqual(s["apis"], 14)
        self.assertEqual(s["ops"]["create"], 4)
        self.assertEqual(s["non_api_ops"], 3)

    def test_cli_exit_codes(self):
        good = write_model(fixture.MODEL_YAML)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["model", "check", good]), 0)
        self.assertIn("0 error(s)", out.getvalue())
        bad = write_model(fixture.MODEL_YAML.replace('evidence: ["tbl.c:10"]', ""))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["model", "check", bad]), 1)
        self.assertIn("apis.CFE_TBL_Share: missing field(s) evidence", out.getvalue())

    def test_unknown_role_op_via(self):
        m = check(fixture.MODEL_YAML
                  .replace("{index: 2, role: val", "{index: 2, role: valx")
                  .replace("op: acquire", "op: borrow")
                  .replace("via: location", "via: mailbox"))
        text = "\n".join(m.errors)
        self.assertIn("unknown op 'borrow'", text)
        self.assertIn("unknown via 'mailbox'", text)

    def test_role_checks(self):
        m = check(fixture.MODEL_YAML.replace("{index: 0, role: out, what: handle}\n      - {index: 1, role: key, what: name, normalize: \"{value}\"}",
                                             "{index: 0, role: output, what: handle}\n      - {index: 1, role: key, what: name}"))
        text = "\n".join(m.errors)
        self.assertIn("unknown role 'output'", text)
        self.assertIn("key argument needs 'normalize' or 'via'", text)

    def test_undeclared_states(self):
        m = check(fixture.MODEL_YAML.replace("pre: [registered]\n    post: []\n    removes: []\n    on_unmet_pre",
                                             "pre: [registred]\n    post: []\n    removes: [gone]\n    on_unmet_pre"))
        text = "\n".join(m.errors)
        self.assertIn("state 'registred' is not declared for resource type 'table'", text)
        self.assertIn("state 'gone' is not declared", text)

    def test_fn_argument_needs_runs_in(self):
        m = check(fixture.MODEL_YAML.replace(", runs_in: new task}", "}"))
        self.assertTrue(any("role fn needs runs_in" in e for e in m.errors))

    def test_duplicate_key_is_an_error(self):
        m = check(fixture.MODEL_YAML.replace("  OS_QueueGetIdByName:", "  OS_QueueCreate:"))
        self.assertTrue(any("duplicate key" in e for e in m.errors))

    def test_missing_key_and_bad_normalize(self):
        m = check(fixture.MODEL_YAML.replace('normalize: "{app}.{value}"', 'normalize: "{application}"'))
        self.assertTrue(any("must use {value}" in e for e in m.errors))

    def test_api_list(self):
        d = write_model(fixture.MODEL_YAML)
        out = os.path.join(tempfile.mkdtemp(), "apis.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["model", "apis", d, "-o", out]), 0)
        with open(out) as f:
            apis = json.load(f)
        self.assertEqual(apis["CFE_TBL_Share"], {"args": [{"index": 0, "role": "out"}, {"index": 1, "role": "key"}]})
        self.assertEqual(apis["CFE_SB_TransmitMsg"]["args"], [{"index": 0, "role": "key", "via": "location"}])
        self.assertEqual(apis["CFE_ES_CreateChildTask"]["args"][2], {"index": 2, "role": "fn"})


PRINT_YAML = """
print_functions:
  P_Log:
    format: 1
    evidence: ["log.h:3", "log.c:1-4"]
"""

CHECK_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "model", "cfs-v7.0.1",
                           "check_model.py")


class PrintFunctionsTest(unittest.TestCase):
    """The model's message and log printing functions (design.md 3.6, 5): exported to the extractor with the
    index of their format, checked in the model and against the source (check_model.py)."""

    def test_exported_with_their_format(self):
        d = write_model(fixture.MODEL_YAML + PRINT_YAML)
        out = os.path.join(tempfile.mkdtemp(), "apis.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["model", "apis", d, "-o", out]), 0)
        with open(out) as f:
            self.assertEqual(json.load(f)["print_functions"], {"P_Log": {"format": 1}})

    def test_format_must_be_a_nonnegative_integer(self):
        for bad in ("format: -1", "format: \"1\"", "notes: none"):
            m = check(fixture.MODEL_YAML + PRINT_YAML.replace("format: 1", bad))
            self.assertIn("print_functions.P_Log: needs a nonnegative integer 'format'", "\n".join(m.errors), bad)

    def check_source(self, header, fmt=1):
        """check_model.py on a model with one printing function and a source tree of a header and a .c file."""
        root, mdir = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(root, "log.h"), "w") as f:
            f.write(header)
        with open(os.path.join(root, "log.c"), "w") as f:
            f.write("int P_Log(int Id, const char *Spec, ...)\n{\n    return 0;\n}\n")
        with open(os.path.join(mdir, "log.yaml"), "w") as f:
            f.write("meta: {cfe: x, osal: x, bundle: x}\nprint_functions:\n  P_Log:\n    format: %d\n"
                    "    evidence: [\"log.h:1-3\", \"log.c:1-4\"]\ncodes: {}\n" % fmt)
        r = subprocess.run([sys.executable, CHECK_MODEL, mdir, root], capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_prototype_carries_the_format_attribute(self):
        good = "/* log */\nint P_Log(int Id, const char *Spec, ...)\n    OS_PRINTF(2, 3);\n"
        self.assertEqual(self.check_source(good)[0], 0)
        # the format index must match the attribute of the prototype
        rc, out = self.check_source(good, fmt=2)
        self.assertEqual(rc, 1)
        self.assertIn("no cited header range has the prototype with OS_PRINTF(3, 4)", out)
        # the attribute must be on this function's prototype, not on another one whose name starts the same
        other = "int P_LogWithId(int Id, int App, const char *Spec, ...) OS_PRINTF(2, 3);\nint P_Log(int Id, ...);\n\n"
        rc, out = self.check_source(other)
        self.assertEqual(rc, 1)
        self.assertIn("no cited header range has the prototype with OS_PRINTF(2, 3)", out)


SIZE_YAML = """
format_functions:
  snprintf: {destination: 0, size: 1, format: 2, standard: ["C11 7.21.6.5"]}
read_only_functions:
  strlen: {args: [0], standard: ["C11 7.24.6.3"]}
message_size:
  field: {offset: 4, bytes: 2}
  size_offset: 7
  field_max: 65535
  evidence: ["msg.c:1"]
  set_by:
    CFE_MSG_Init: {message_arg: 0, size_arg: 2, evidence: ["msg.c:1"]}
  copies_by_size:
    Send: {message_arg: 0, reads_only: true, sites: ["sb.c:9"], evidence: ["sb.c:1-9"]}
"""


class SizesAndFormatsTest(unittest.TestCase):
    """The model's extents by a size argument (extent_arg), message sizes (message_size), format functions and
    functions that only read strings (design.md 3.6, 5): exported to the extractor and checked in the model and
    against the source (check_model.py)."""

    def model_with(self, extra, extent="extent_arg: 2"):
        text = fixture.MODEL_YAML.replace("{index: 0, role: out, what: message}",
                                          "{index: 0, role: out, what: message, %s}" % extent, 1)
        text = text.replace("{index: 1, role: key, what: msgid, normalize: \"{value}\"}",
                            "{index: 1, role: key, what: msgid, normalize: \"{value}\"}\n"
                            "      - {index: 2, role: val, what: size}", 1)
        return text + extra

    def test_exported(self):
        d = write_model(self.model_with(SIZE_YAML))
        out = os.path.join(tempfile.mkdtemp(), "apis.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["model", "apis", d, "-o", out]), 0)
        with open(out) as f:
            apis = json.load(f)
        self.assertEqual(apis["CFE_MSG_Init"]["args"][0], {"index": 0, "role": "out", "extent_arg": 2})
        self.assertEqual(apis["format_functions"], {"snprintf": {"destination": 0, "size": 1, "format": 2}})
        self.assertEqual(apis["read_only_functions"], {"strlen": {"args": [0]}})
        self.assertEqual(apis["message_size"]["copies_by_size"],
                         {"Send": {"message_arg": 0, "reads_only": True, "sites": ["sb.c:9"]}})
        self.assertEqual((apis["message_size"]["field_offset"], apis["message_size"]["size_offset"]), (4, 7))

    def test_checked(self):
        self.assertEqual(check(self.model_with(SIZE_YAML)).errors, [])
        m = check(self.model_with(SIZE_YAML, extent="extent_arg: 1"))  # argument 1 is not a size
        self.assertIn("extent_arg must be the index of another argument whose 'what' is a size", "\n".join(m.errors))
        m = check(self.model_with(SIZE_YAML.replace('sites: ["sb.c:9"]', "sites: [9]")))
        self.assertIn("copies_by_size.Send: needs message_arg and sites", "\n".join(m.errors))
        m = check(self.model_with(SIZE_YAML.replace('standard: ["C11 7.24.6.3"]', "standard: []")))
        self.assertIn("read_only_functions.strlen: needs 'standard'", "\n".join(m.errors))

    def test_sites_checked_against_the_source(self):
        root, mdir = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(root, "sb.h"), "w") as f:
            f.write("int Send(const void *Msg);\n")
        with open(os.path.join(root, "sb.c"), "w") as f:
            f.write("int Send(const void *Msg)\n{\n    unsigned n = 7;\n    char b[8];\n\n\n\n\n"
                    "    memcpy(b, Msg, n);\n}\n")
        with open(os.path.join(root, "msg.c"), "w") as f:
            f.write("int CFE_MSG_Init(void *Msg, int Id, unsigned Size)\n{\n    return 0;\n}\n"
                    "#define SIZE_OFFSET 7\n"
                    "int SetSize(void *Msg, unsigned Size) { if (Size > (0xFFFF + SIZE_OFFSET)) return 1; return 0; }\n")
        with open(os.path.join(root, "hdr.h"), "w") as f:
            f.write("typedef struct Hdr\n{\n    uint8 Id[2]; /* id */\n    uint8 Seq[2];\n    uint8 Len[2];\n} Hdr_t;\n")
        def run(site, header=True, field="{offset: 4, bytes: 2, member: Len}", size_offset=7, field_max=65535):
            with open(os.path.join(mdir, "m.yaml"), "w") as f:
                f.write("meta: {cfe: x, osal: x, bundle: x}\nmessage_size:\n  field: %s\n"
                        "  size_offset: %d\n  size_offset_macro: SIZE_OFFSET\n  field_max: %d\n"
                        "  evidence: [\"msg.c:1-6\", \"hdr.h:1-6\"]\n  set_by:\n"
                        "    CFE_MSG_Init: {message_arg: 0, size_arg: 2, evidence: [\"msg.c:1-4\"]}\n"
                        "  copies_by_size:\n    Send: {message_arg: 0, reads_only: true, sites: [\"%s\"], "
                        "evidence: [%s\"sb.c:1-10\"]}\ncodes: {}\n"
                        % (field, size_offset, field_max, site, "\"sb.h:1\", " if header else ""))
            r = subprocess.run([sys.executable, CHECK_MODEL, mdir, root], capture_output=True, text=True)
            return r.returncode, r.stdout
        self.assertEqual(run("sb.c:9"), (0, run("sb.c:9")[1]))
        # the size field and its constants are read from the cited header and source lines
        rc, out = run("sb.c:9", field="{offset: 2, bytes: 2, member: Len}")
        self.assertEqual(rc, 1)
        self.assertIn("field Len is not at offset 2 with 2 bytes in a cited header structure (found (4, 2))", out)
        rc, out = run("sb.c:9", size_offset=8)
        self.assertIn("no cited line defines SIZE_OFFSET as size_offset 8", out)
        rc, out = run("sb.c:9", field_max=65534)
        self.assertIn("no cited line refuses a size above (65534 + SIZE_OFFSET)", out)
        rc, out = run("sb.c:3")  # not a memcpy line
        self.assertEqual(rc, 1)
        self.assertIn("site sb.c:3 is not a memcpy or memmove line inside a cited range", out)
        rc, out = run("sb.c:9", header=False)  # reads_only needs the prototype with a pointer to const
        self.assertEqual(rc, 1)
        self.assertIn("reads_only needs a cited prototype", out)


if __name__ == "__main__":
    unittest.main()
