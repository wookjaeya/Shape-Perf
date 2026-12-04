"""Shared input handling of the comparison baselines.

The baselines read only:
  * modules.json of the bitcode build (module names, kinds, source lists,
    bundle root, build directory),
  * the build's compile database (include directories of every unit, owner
    application of every table image),
  * the bundle source tree (text of C files and headers),
  * the startup script,
  * llvm-nm output on the per-module bitcode (call graph only).
They do not use the extractor, its facts, or the resdep pipeline.

Every relation written by a baseline is one JSON line:
  {"baseline": NAME,
   "provider": SITE, "consumer": SITE,
   "resource": {"type": T, "key": K},
   "note": TEXT}
  SITE = {"module": M, "file": F, "line": L, ...}
File names are relative to the bundle root, like the file names inside the
bitcode. Extra site fields: "line_end" (last line of the call statement, used
for line tolerance when comparing), "api" (the API named at the site), "role".
"""
from __future__ import annotations

import bisect
import json
import os
import re
import shlex
import time
from collections import defaultdict

# ---------------------------------------------------------------------------
# locations

SPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPO_DIR = os.path.dirname(os.path.dirname(SPACE_DIR))


def default_work_dir() -> str:
    env = os.environ.get("RESDEP_WORK")
    if env:
        return env
    return os.path.join(os.path.dirname(REPO_DIR), "work", "resdep")


DEFAULT_TARGET = "cfs-v7.0.1-native_std-cpu1"


def default_target_dir() -> str:
    return os.path.join(default_work_dir(), "targets", DEFAULT_TARGET)


def default_startup_script() -> str:
    return os.path.join(SPACE_DIR, "targets", DEFAULT_TARGET, "cfe_es_startup.scr")


def default_out_dir() -> str:
    return os.path.join(default_work_dir(), "run", "dev", "baselines")


# ---------------------------------------------------------------------------
# target description


class Target:
    """modules.json, the compile database and the startup script of one target."""

    def __init__(self, target_dir: str, startup_script: str | None = None,
                 cfs_dir: str | None = None, build_dir: str | None = None):
        self.target_dir = os.path.abspath(target_dir)
        with open(os.path.join(self.target_dir, "modules.json")) as f:
            self.manifest = json.load(f)
        self.cfs_dir = os.path.abspath(cfs_dir or self.manifest["cfs_dir"])
        self.build_dir = os.path.abspath(build_dir or self.manifest.get("build_dir") or self.cfs_dir)
        self.modules = list(self.manifest["modules"])
        self.by_name = {m["name"]: m for m in self.modules}
        rel_build = os.path.relpath(self.build_dir, self.cfs_dir)
        # the top directory of the build tree inside the bundle (holds generated headers)
        self.build_root = (os.path.join(self.cfs_dir, rel_build.split(os.sep)[0])
                           if not rel_build.startswith("..") else self.build_dir)
        self.compile_db = self._load_compile_db()
        self.startup_script = startup_script
        self.startup = parse_startup_script(startup_script) if startup_script else []

    # -- paths
    def abs(self, rel: str) -> str:
        return os.path.normpath(os.path.join(self.cfs_dir, rel))

    def rel(self, path: str) -> str:
        p = os.path.normpath(os.path.abspath(path))
        r = os.path.relpath(p, self.cfs_dir)
        return p if r.startswith("..") else r

    # -- compile database
    def _load_compile_db(self) -> dict:
        path = os.path.join(self.build_dir, "compile_commands.json")
        index = {}
        if not os.path.exists(path):
            return index
        with open(path) as f:
            entries = json.load(f)
        for e in entries:
            src = e["file"]
            if not os.path.isabs(src):
                src = os.path.join(e["directory"], src)
            key = os.path.realpath(src)
            index.setdefault(key, []).append(e)
        return index

    def compile_entries(self, rel_src: str) -> list:
        return self.compile_db.get(os.path.realpath(self.abs(rel_src)), [])

    def include_dirs(self, rel_src: str) -> list:
        """Include search directories of one unit, in command-line order."""
        dirs = []
        for e in self.compile_entries(rel_src)[:1]:
            args = shlex.split(e["command"]) if "command" in e else list(e["arguments"])
            i = 0
            while i < len(args):
                a = args[i]
                val = None
                for opt in ("-iquote", "-isystem", "-I"):
                    if a == opt and i + 1 < len(args):
                        val = args[i + 1]
                        i += 1
                        break
                    if a.startswith(opt) and len(a) > len(opt):
                        val = a[len(opt):]
                        break
                if val is not None:
                    if not os.path.isabs(val):
                        val = os.path.join(e["directory"], val)
                    dirs.append(os.path.normpath(val))
                i += 1
        return dirs

    def table_owner(self, module: dict) -> str | None:
        """Owner application of a table image, from its compile target name."""
        for src in module.get("sources", []):
            for e in self.compile_entries(src):
                out = e.get("output", "") or ""
                m = re.search(r"CMakeFiles/([^/]+?)\.dir/", out)
                if not m:
                    continue
                t = re.match(r"tblobj_[^_]+_(.+?)\.tbl[0-9a-f]*$", m.group(1))
                if t and t.group(1) in self.by_name:
                    return t.group(1)
        # fallback: the longest module name that prefixes the table file stem
        stem = module["name"].split("/")[-1]
        best = None
        for m in self.modules:
            if m["kind"] == "table":
                continue
            n = m["name"]
            if stem == n or stem.startswith(n + "_"):
                if best is None or len(n) > len(best):
                    best = n
        return best

    # -- components
    def component_dir(self, rel_src: str) -> str:
        """Root directory of the component that holds a source file.

        A component of the bundle is a separately kept repository (an app, a
        library, cFE, OSAL, PSP): the nearest directory above the file, below
        the bundle root, that has a .git entry. Without one, the nearest
        directory with a CMakeLists.txt. Files of the build tree (generated
        sources) and files with neither use their own directory.
        """
        path = self.abs(rel_src)
        start = os.path.dirname(path)
        if _is_under(start, self.build_root):
            return start
        for marker in (".git", "CMakeLists.txt"):
            d = start
            while _is_under(d, self.cfs_dir) and os.path.normpath(d) != os.path.normpath(self.cfs_dir):
                if os.path.exists(os.path.join(d, marker)):
                    return d
                d = os.path.dirname(d)
        return start

    # -- startup script
    def app_name_of_module(self) -> dict:
        """module name -> application/library name of the startup script."""
        out = {}
        for e in self.startup:
            if e["object"] in self.by_name:
                out[e["object"]] = e["name"]
        return out


def _is_under(path: str, root: str) -> bool:
    p = os.path.normpath(os.path.abspath(path))
    r = os.path.normpath(os.path.abspath(root))
    return p == r or p.startswith(r + os.sep)


def parse_startup_script(path: str) -> list:
    """Entries of a cFE startup script: type, object, entry, name, line.

    The script ends at the first line that starts with '!'.
    """
    entries = []
    with open(path) as f:
        text = f.read()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("!"):
            break
        if not line:
            continue
        fields = [x.strip() for x in line.rstrip(";").split(",")]
        if len(fields) < 4:
            continue
        entries.append({"type": fields[0], "object": fields[1], "entry": fields[2],
                        "name": fields[3], "line": lineno})
    return entries


# ---------------------------------------------------------------------------
# C text

_LEX_RE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)
_STR_RE = re.compile(r'"((?:\\.|[^"\\\n])*)"')
IDENT_RE = re.compile(r"[A-Za-z_]\w*")


def strip_comments(text: str) -> str:
    """Blank out comments; keep string literals, newlines and offsets."""
    def repl(m):
        s = m.group(0)
        if s[0] == "/":
            return re.sub(r"[^\n]", " ", s)
        return s
    return _LEX_RE.sub(repl, text)


class SourceText:
    """One file with comments removed, line lookup and directive lines."""

    _cache: dict = {}

    def __init__(self, path: str):
        with open(path, errors="replace") as f:
            raw = f.read()
        self.path = path
        self.text = strip_comments(raw)
        self.starts = [0]
        for m in re.finditer(r"\n", self.text):
            self.starts.append(m.end())
        lines = self.text.split("\n")
        self.directive = []
        cont = False
        for ln in lines:
            is_dir = cont or ln.lstrip().startswith("#")
            self.directive.append(is_dir)
            cont = is_dir and ln.rstrip().endswith("\\")
        self._logical = None

    @classmethod
    def load(cls, path: str) -> "SourceText":
        key = os.path.realpath(path)
        st = cls._cache.get(key)
        if st is None:
            st = cls(path)
            cls._cache[key] = st
        return st

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)

    def in_directive(self, offset: int) -> bool:
        return self.directive[self.line_of(offset) - 1]

    def logical_directives(self):
        """(first line, text) of every preprocessor directive, continuations joined."""
        if self._logical is None:
            out = []
            lines = self.text.split("\n")
            i = 0
            while i < len(lines):
                ln = lines[i]
                if ln.lstrip().startswith("#"):
                    first = i + 1
                    buf = ln
                    while buf.rstrip().endswith("\\") and i + 1 < len(lines):
                        buf = buf.rstrip()[:-1] + " " + lines[i + 1]
                        i += 1
                    out.append((first, buf))
                i += 1
            self._logical = out
        return self._logical

    def includes(self):
        for line, d in self.logical_directives():
            m = re.match(r'\s*#\s*include\s*([<"])([^>"]+)[>"]', d)
            if m:
                yield line, m.group(1), m.group(2)

    def defines(self):
        """(name, value text, line) of object-like macros."""
        for line, d in self.logical_directives():
            m = re.match(r"\s*#\s*define\s+([A-Za-z_]\w*)(\(?)(.*)$", d)
            if m and not m.group(2):
                yield m.group(1), m.group(3).strip(), line


def strip_outer_parens(t: str) -> str:
    t = t.strip()
    while t.startswith("(") and t.endswith(")"):
        depth = 0
        for i, c in enumerate(t):
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0 and i != len(t) - 1:
                    return t
        t = t[1:-1].strip()
    return t


_ESC_RE = re.compile(r"\\(x[0-9A-Fa-f]+|[0-7]{1,3}|.)", re.S)
_SIMPLE_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "'": "'",
               "a": "\a", "b": "\b", "f": "\f", "v": "\v", "?": "?"}


def _decode(body: str) -> str:
    def repl(m):
        e = m.group(1)
        if e[0] == "x":
            return chr(int(e[1:], 16))
        if e[0] in "01234567":
            return chr(int(e, 8))
        return _SIMPLE_ESC.get(e, e)
    return _ESC_RE.sub(repl, body)


def string_literal_value(text: str):
    """Value of an argument made only of adjacent string literals, else None."""
    t = strip_outer_parens(text)
    parts = _STR_RE.findall(t)
    if not parts:
        return None
    if _STR_RE.sub("", t).strip():
        return None
    return "".join(_decode(p) for p in parts)


def split_args(s: str, open_idx: int):
    """Arguments of the call whose '(' is at open_idx: ([(text, offset)], close_idx)."""
    depth = 0
    args = []
    cur = open_idx + 1
    i = open_idx
    n = len(s)
    while i < n:
        c = s[i]
        if c == '"' or c == "'":
            i += 1
            while i < n and s[i] != c and s[i] != "\n":
                i += 2 if s[i] == "\\" else 1
            i += 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append((s[cur:i], cur))
                if len(args) == 1 and not args[0][0].strip():
                    args = []
                return args, i
        elif c == "," and depth == 1:
            args.append((s[cur:i], cur))
            cur = i + 1
        i += 1
    return None, None


_NOT_DECL_WORDS = {"return", "else", "case", "do"}


def _prev_significant(s: str, i: int, st=None) -> int:
    """Index of the last non-space character before i, skipping directive lines."""
    while i >= 0:
        if s[i].isspace():
            i -= 1
            continue
        if st is not None and st.in_directive(i):
            i = st.starts[st.line_of(i) - 1] - 1
            continue
        return i
    return -1


def is_declaration(s: str, start: int, st=None) -> bool:
    """True when the name at start is declared or defined, not called.

    A call is preceded by an operator, a parenthesis, a statement boundary or
    one of the keywords return/else/case/do; a declaration by a type name.
    Preprocessor directive lines in between are skipped (st given).
    """
    i = _prev_significant(s, start - 1, st)
    if i < 0:
        return False
    c = s[i]
    if c.isalnum() or c == "_":
        j = i
        while j >= 0 and (s[j].isalnum() or s[j] == "_"):
            j -= 1
        return s[j + 1:i + 1] not in _NOT_DECL_WORDS
    if c == "*":
        k = _prev_significant(s, i - 1, st)
        return k >= 0 and (s[k].isalnum() or s[k] in "_*")
    return False


class CallSite:
    __slots__ = ("api", "file", "line", "line_end", "col", "args")

    def __init__(self, api, file, line, line_end, col, args):
        self.api = api
        self.file = file
        self.line = line
        self.line_end = line_end
        self.col = col
        self.args = args


def find_calls(st: SourceText, rel_file: str, names, stats: dict | None = None):
    """Call sites of the given function names in one file (no preprocessing).

    Occurrences inside preprocessor directives (macro bodies) and
    declarations/definitions are skipped and counted in stats.
    """
    if not names:
        return []
    pat = re.compile(r"\b(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\s*\(")
    out = []
    s = st.text
    for m in pat.finditer(s):
        start = m.start(1)
        if st.in_directive(start):
            if stats is not None:
                stats["skipped_in_directive"] += 1
            continue
        if is_declaration(s, start, st):
            if stats is not None:
                stats["skipped_declaration"] += 1
            continue
        args, close = split_args(s, m.end() - 1)
        if args is None:
            if stats is not None:
                stats["skipped_unbalanced"] += 1
            continue
        line = st.line_of(start)
        col = start - st.starts[line - 1] + 1
        out.append(CallSite(m.group(1), rel_file, line, st.line_of(close), col,
                            [(a, st.line_of(o)) for a, o in args]))
    return out


# ---------------------------------------------------------------------------
# file sets of a module


class FileSet:
    """The C files of a module and the headers they include from their component.

    Includes are resolved like the compiler does for quoted includes (the
    directory of the including file, then the -iquote/-I/-isystem
    directories of the unit). A header is kept when it lies in the component
    directory of the including C file. Generated headers of the build tree
    are followed (they only forward to a header of a component) but not kept.
    """

    def __init__(self, target: Target, module: dict):
        self.target = target
        self.module = module
        self.units = []          # [(rel C file, [rel component headers in include order])]
        self.unresolved_includes = 0
        for src in module.get("sources", []):
            if not os.path.exists(target.abs(src)):
                continue
            self.units.append((src, self._closure(src)))

    def _closure(self, rel_src: str) -> list:
        t = self.target
        comp = t.component_dir(rel_src)
        dirs = t.include_dirs(rel_src)
        seen = set()
        kept = []
        stack = [t.abs(rel_src)]
        while stack:
            cur = stack.pop()
            st = SourceText.load(cur)
            for _line, kind, name in st.includes():
                cands = ([os.path.join(os.path.dirname(cur), name)] if kind == '"' else []) + \
                        [os.path.join(d, name) for d in dirs]
                if os.path.isabs(name):
                    cands = [name]
                found = None
                for c in cands:
                    if os.path.isfile(c):
                        found = os.path.normpath(c)
                        break
                if found is None:
                    self.unresolved_includes += 1
                    continue
                real = os.path.realpath(found)
                if real in seen:
                    continue
                seen.add(real)
                if _is_under(found, comp):
                    kept.append(t.rel(found))
                    stack.append(found)
                elif _is_under(found, t.build_root):
                    stack.append(found)
        return kept

    def files(self):
        """Every file of the set once: C files first, then headers."""
        seen = set()
        for src, hdrs in self.units:
            for f in [src] + hdrs:
                if f not in seen:
                    seen.add(f)
                    yield f

    def macros_for(self, rel_src: str) -> dict:
        """Object-like macros defined in a C file and its component headers."""
        table = defaultdict(list)
        for src, hdrs in self.units:
            if src != rel_src:
                continue
            for f in [src] + hdrs:
                for name, value, line in SourceText.load(self.target.abs(f)).defines():
                    table[name].append((value, f, line))
        return table

    def owner_units(self, rel_file: str) -> list:
        """C files whose set contains rel_file (the file itself or a header)."""
        return [src for src, hdrs in self.units if src == rel_file or rel_file in hdrs]


# ---------------------------------------------------------------------------
# output


def site(module, file, line, line_end=None, **extra):
    d = {"module": module, "file": file, "line": line}
    if line_end is not None:
        d["line_end"] = line_end
    d.update({k: v for k, v in extra.items() if v is not None})
    return d


def relation(baseline, provider, consumer, rtype, key, note=""):
    return {"baseline": baseline, "provider": provider, "consumer": consumer,
            "resource": {"type": rtype, "key": key}, "note": note}


def write_jsonl(path: str, records) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    n = 0
    with open(path, "w") as f:
        for r in records:
            f.write(json.dumps(r, sort_keys=False) + "\n")
            n += 1
    return n


def write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=False)
        f.write("\n")


def read_jsonl(path: str) -> list:
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


class Timer:
    def __init__(self):
        self.t0 = time.perf_counter()

    def elapsed(self) -> float:
        return round(time.perf_counter() - self.t0, 3)


def kind_of(target: Target, module_name: str) -> str:
    m = target.by_name.get(module_name)
    return m["kind"] if m else "startup-script"
