#!/usr/bin/env python3
"""Compare the source a model version cites with the source of another build.

The API semantic model of one target version (model/<version>/*.yaml) cites the implementation by
"path:line[-line]". Before the model is used on a build of another version, this script compares,
for the model entries a target description selects (target.yaml, `model_applicability.entries`):

  prototype    the declaration of every selected API in the public headers of both trees
  definition   the text of the function definition in both trees
  evidence     the lines every evidence string of the entry points to

and classifies each as

  identical          the same text at the same lines
  moved              the same text at other lines of the same file (the new lines are given)
  comment-only       the code is the same; comments, white space or line breaks differ
  differs            the code differs (the changed lines are counted, the diff is written to --diff-dir)
  missing            the file or the function is not in the other tree

Text is compared line by line after white space is collapsed. For "comment-only" C comments and
all white space are removed first. Nothing is concluded about meaning: "differs" says that a person has to read the
diff before the model entry is used for that build.

  model_applicability.py --target-yaml targets/<t>/target.yaml --ref <root the model cites>
                         --other <bundle root of the build> --json OUT.json [--diff-dir DIR] [--markdown OUT.md]

The model's own check (model/<version>/check_model.py <model> <root>) is run against --other and
its problems are counted per file and listed for the selected entries.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True

EVID = re.compile(r"^([\w./+-]+):(\d+)(?:-(\d+))?$")
HEADER_DIRS = ("cfe/modules/core_api/fsw/inc", "osal/src/os/inc")


def norm(line: str) -> str:
    return " ".join(line.split())


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def code_lines(text: str) -> list:
    return [x for x in (norm(l) for l in strip_comments(text).split("\n")) if x]


def blank_comments(text: str) -> str:
    """The text with every comment replaced by blanks; line breaks stay where they are."""
    def blank(m):
        return "".join(c if c == "\n" else " " for c in m.group(0))
    text = re.sub(r"/\*.*?\*/", blank, text, flags=re.S)
    return re.sub(r"//[^\n]*", blank, text)


def squeezed(lines: list):
    """(code without comments and white space, line number of every character) of a list of lines."""
    chars, where = [], []
    for n, line in enumerate(blank_comments("\n".join(lines)).split("\n"), 1):
        for c in line:
            if not c.isspace():
                chars.append(c)
                where.append(n)
    return "".join(chars), where


class Tree:
    def __init__(self, root: str):
        self.root = os.path.realpath(root)
        self.cache = {}

    def lines(self, rel: str):
        if rel not in self.cache:
            p = os.path.join(self.root, rel)
            if os.path.isfile(p):
                with open(p, encoding="utf-8", errors="replace") as f:
                    self.cache[rel] = f.read().split("\n")
            else:
                self.cache[rel] = None
        return self.cache[rel]

    def prototype(self, name: str):
        """(header, first line, normalised text) of the declaration of a function in the public headers."""
        pat = re.compile(r"^[A-Za-z_][\w \t\*]*\b%s\s*\(" % re.escape(name))
        for d in HEADER_DIRS:
            full = os.path.join(self.root, d)
            if not os.path.isdir(full):
                continue
            for fn in sorted(os.listdir(full)):
                if not fn.endswith(".h"):
                    continue
                rel = d + "/" + fn
                ls = self.lines(rel)
                for i, l in enumerate(ls):
                    if pat.match(l):
                        j, buf = i, []
                        while j < len(ls):
                            buf.append(ls[j])
                            if ";" in ls[j] or "{" in ls[j]:
                                break
                            j += 1
                        text = norm(" ".join(buf))
                        if text.endswith(";"):
                            return (rel, i + 1, text)
        return None

    def definition(self, rel: str, name: str):
        """(first line, last line, lines) of the definition of a function in a .c file, or None."""
        ls = self.lines(rel)
        if ls is None:
            return None
        pat = re.compile(r"^[A-Za-z_][\w \t\*]*\b%s\s*\(" % re.escape(name))
        for i, l in enumerate(ls):
            if not pat.match(l):
                continue
            j = i
            while j < len(ls) and "{" not in ls[j] and ";" not in ls[j]:
                j += 1
            if j >= len(ls) or ";" in ls[j].split("{")[0]:
                continue        # a declaration
            depth, k = 0, j
            while k < len(ls):
                depth += ls[k].count("{") - ls[k].count("}")
                if depth == 0:
                    return (i + 1, k + 1, ls[i:k + 1])
                k += 1
        return None


def find_block(block: list, hay: list):
    """1-based first lines where the normalised block occurs in the normalised lines."""
    nb = [norm(x) for x in block]
    nh = [norm(x) for x in hay]
    out = []
    first = nb[0]
    for i in range(0, len(nh) - len(nb) + 1):
        if nh[i] == first and nh[i:i + len(nb)] == nb:
            out.append(i + 1)
    return out


def compare_text(ref: list, oth: list) -> dict:
    """How two line lists differ: identical, comment-only or differs (with changed code lines)."""
    if [norm(x) for x in ref] == [norm(x) for x in oth]:
        return {"status": "identical"}
    cr, co = code_lines("\n".join(ref)), code_lines("\n".join(oth))
    if cr == co or squeezed(ref)[0] == squeezed(oth)[0]:
        return {"status": "comment-only"}
    sm = difflib.SequenceMatcher(None, cr, co, autojunk=False)
    removed = sum(i2 - i1 for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag in ("replace", "delete"))
    added = sum(j2 - j1 for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag in ("replace", "insert"))
    return {"status": "differs", "code_lines_ref": len(cr), "code_lines_other": len(co),
            "code_lines_removed": removed, "code_lines_added": added}


def compare_evidence(ref: Tree, oth: Tree, ev: str) -> dict:
    m = EVID.match(ev)
    if not m:
        return {"evidence": ev, "status": "bad form"}
    rel, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
    rl, ol = ref.lines(rel), oth.lines(rel)
    out = {"evidence": ev}
    if rl is None or not (1 <= a <= b <= len(rl)):
        out["status"] = "not in the reference tree"
        return out
    block = rl[a - 1:b]
    if ol is None:
        out["status"] = "missing"
        out["detail"] = "no such file"
        return out
    if [norm(x) for x in ol[a - 1:b]] == [norm(x) for x in block]:
        out["status"] = "identical"
        return out
    at = find_block(block, ol)
    if at:
        out["status"] = "moved"
        out["other_lines"] = ["%d-%d" % (x, x + len(block) - 1) for x in at]
        return out
    # the same code with other comments, white space or line breaks
    want, _w = squeezed(block)
    have, where = squeezed(ol)
    if want:
        at, hits = have.find(want), []
        while at >= 0:
            hits.append("%d-%d" % (where[at], where[at + len(want) - 1]))
            at = have.find(want, at + 1)
        if hits:
            out["status"] = "comment-only"
            out["other_lines"] = hits
            return out
    # the region of the other file that the block aligns with
    nb, no = [norm(x) for x in block], [norm(x) for x in ol]
    sm = difflib.SequenceMatcher(None, nb, no, autojunk=False)
    blocks = [mb for mb in sm.get_matching_blocks() if mb.size and any(nb[mb.a + k] for k in range(mb.size))]
    if not blocks:
        out["status"] = "differs"
        out["detail"] = "no line of the block is in the other file"
        return out
    lo = min(mb.b - mb.a for mb in blocks)
    lo = max(0, min(lo, min(mb.b for mb in blocks)))
    hi = max(mb.b + mb.size for mb in blocks)
    span = ol[lo:hi]
    cmp_ = compare_text(block, span)
    out.update(cmp_)
    out["other_lines"] = ["%d-%d" % (lo + 1, hi)]
    out["_diff"] = list(difflib.unified_diff(block, span, "%s:%d-%d (reference)" % (rel, a, b),
                                             "%s:%d-%d (other)" % (rel, lo + 1, hi), lineterm="", n=2))
    return out


def evidence_of(node, path=""):
    """[(path inside the entry, evidence string)] of a model node."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("evidence", "key_evidence") and isinstance(v, list):
                out += [(path or ".", x) for x in v if isinstance(x, str)]
            else:
                out += evidence_of(v, (path + "/" if path else "") + str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += evidence_of(v, "%s[%d]" % (path, i))
    return out


def worst(statuses: list) -> str:
    order = ["identical", "moved", "comment-only", "differs", "missing", "not in the reference tree", "bad form"]
    return max(statuses, key=order.index) if statuses else "none"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-yaml", required=True)
    ap.add_argument("--ref", required=True, help="source root the model cites")
    ap.add_argument("--other", required=True, help="bundle root of the build to compare")
    ap.add_argument("--json", required=True, help="result file")
    ap.add_argument("--diff-dir", help="write one diff per differing evidence block or definition")
    ap.add_argument("--markdown", help="write the summary tables as Markdown")
    a = ap.parse_args()

    import yaml
    with open(a.target_yaml) as f:
        tdoc = yaml.safe_load(f)
    sel = tdoc.get("model_applicability") or {}
    space = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(a.target_yaml))))
    model_dir = os.path.join(space, sel["model"])
    ref, oth = Tree(a.ref), Tree(a.other)
    result = {"target": tdoc.get("name"), "model": sel["model"], "entries": [], "tool_evidence": []}
    diffs = {}

    def do_entry(fname, kind, name, node, api=None):
        row = {"file": fname, "kind": kind, "name": name}
        evs = evidence_of(node)
        seen, items = set(), []
        for where, ev in evs:
            if ev in seen:
                continue
            seen.add(ev)
            r = compare_evidence(ref, oth, ev)
            r["where"] = where
            d = r.pop("_diff", None)
            if d:
                diffs["%s.%s.%s" % (fname, name, ev.replace("/", "_").replace(":", "_"))] = d
            items.append(r)
        row["evidence"] = items
        row["evidence_status"] = {s: sum(1 for x in items if x["status"] == s) for s in sorted({x["status"] for x in items})}
        if api:
            pr, po = ref.prototype(api), oth.prototype(api)
            row["prototype"] = {"reference": pr, "other": po,
                                "status": "missing" if not (pr and po) else
                                ("identical" if pr[2] == po[2] and pr[0] == po[0] else
                                 "identical text, other header" if pr[2] == po[2] else "differs")}
            dfile = None
            for _w, ev in evs:
                m = EVID.match(ev)
                if m and m.group(1).endswith(".c") and ref.definition(m.group(1), api):
                    dfile = m.group(1)
                    break
            if dfile:
                dr, do = ref.definition(dfile, api), oth.definition(dfile, api)
                if do is None:
                    row["definition"] = {"file": dfile, "reference_lines": "%d-%d" % dr[:2], "status": "missing"}
                else:
                    c = compare_text(dr[2], do[2])
                    c.update({"file": dfile, "reference_lines": "%d-%d" % dr[:2], "other_lines": "%d-%d" % do[:2]})
                    if c["status"] == "identical" and dr[:2] != do[:2]:
                        c["status"] = "moved"
                    if c["status"] == "differs":
                        diffs["%s.%s.definition" % (fname, name)] = list(difflib.unified_diff(
                            dr[2], do[2], "%s:%d-%d (reference)" % ((dfile,) + dr[:2]),
                            "%s:%d-%d (other)" % ((dfile,) + do[:2]), lineterm="", n=2))
                    row["definition"] = c
            else:
                row["definition"] = {"status": "not located in the cited .c files"}
        result["entries"].append(row)

    for fname, want in (sel.get("entries") or {}).items():
        with open(os.path.join(model_dir, fname), encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        for t in want.get("resource_types") or []:
            node = dict(doc["resource_types"][t])
            node.pop("non_api_ops", None)
            do_entry(fname, "resource_type", t, node)
        for item in want.get("non_api_ops") or []:
            t, op = item.split(".", 1)
            do_entry(fname, "non_api_op", item, doc["resource_types"][t]["non_api_ops"][op])
        for api in want.get("apis") or []:
            do_entry(fname, "api", api, doc["apis"][api], api=api)
    for item in sel.get("tool_evidence") or []:
        for ev in item["evidence"]:
            r = compare_evidence(ref, oth, ev)
            d = r.pop("_diff", None)
            if d:
                diffs["tool.%s.%s" % (item["used_by"].replace("/", "_"), ev.replace("/", "_").replace(":", "_"))] = d
            r["used_by"] = item["used_by"]
            r["what"] = item.get("what")
            result["tool_evidence"].append(r)

    # the model's own check against the other tree
    chk = os.path.join(model_dir, "check_model.py")
    if os.path.isfile(chk):
        r = subprocess.run([sys.executable, "-B", chk, model_dir, oth.root], capture_output=True, text=True)
        problems = [l.strip() for l in (r.stdout + r.stderr).split("\n") if re.match(r"^\s+\w+\.yaml[:/]", l)]
        by_file, by_kind = {}, {}
        for p in problems:
            by_file[p.split("/", 1)[0].split(":")[0]] = by_file.get(p.split("/", 1)[0].split(":")[0], 0) + 1
            kind = ("evidence lines out of range" if "out of range" in p else
                    "evidence file not found" if "file not found" in p else
                    "named code not in the cited lines" if "is not in the cited lines" in p else
                    "definition not in the cited range" if "definition" in p else
                    "code value" if "value" in p else "other")
            by_kind[kind] = by_kind.get(kind, 0) + 1
        names = {(e["file"], e["name"].split(".")[-1]) for e in result["entries"]}
        selected = [p for p in problems if any(p.startswith(f + "/") and ("/" + n + "/" in p + "/" or "/" + n + ":" in p)
                                               for f, n in names)]
        result["check_model"] = {"exit_code": r.returncode, "problems": len(problems), "by_file": by_file,
                                 "by_kind": by_kind, "for_selected_entries": selected}

    if a.diff_dir:
        os.makedirs(a.diff_dir, exist_ok=True)
        for name, d in diffs.items():
            with open(os.path.join(a.diff_dir, name + ".diff"), "w") as f:
                f.write("\n".join(d) + "\n")
    with open(a.json, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")

    def cell(d):
        if not d:
            return "-"
        s = d["status"]
        if s == "differs" and "code_lines_removed" in d:
            s += " (-%d +%d of %d code lines)" % (d["code_lines_removed"], d["code_lines_added"], d["code_lines_ref"])
        return s

    md = ["| model entry | prototype | definition | evidence strings: identical / moved / comment-only / differs / missing |",
          "|---|---|---|---|"]
    for e in result["entries"]:
        st = e["evidence_status"]
        md.append("| `%s` %s `%s` | %s | %s | %d: %d / %d / %d / %d / %d |" % (
            e["file"], e["kind"], e["name"], cell(e.get("prototype")), cell(e.get("definition")), len(e["evidence"]),
            st.get("identical", 0), st.get("moved", 0), st.get("comment-only", 0), st.get("differs", 0),
            st.get("missing", 0)))
    md += ["", "| evidence used by the tool | status | lines in the other tree |", "|---|---|---|"]
    for r in result["tool_evidence"]:
        md.append("| `%s` (%s) | %s | %s |" % (r["evidence"], r["used_by"], cell(r), ", ".join(r.get("other_lines", [])) or "-"))
    text = "\n".join(md) + "\n"
    if a.markdown:
        with open(a.markdown, "w") as f:
            f.write(text)
    sys.stdout.write(text)
    if "check_model" in result:
        c = result["check_model"]
        print("\ncheck_model.py against the other tree: %d problems %s %s; %d for the selected entries"
              % (c["problems"], c["by_file"], c["by_kind"], len(c["for_selected_entries"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
