"""Command line: python3 -m resdep <command> ..."""

import argparse
import json
import os
import sys

from . import VERSION
from .util import ResdepError, write_json


def _cmd_model_check(a):
    from .model import Model
    m = Model.load(a.model_dir, strict=False)
    m.check()
    s = m.summary()
    print(f"model {a.model_dir}")
    print(f"  files: {', '.join(s['files'])}")
    print(f"  resource types: {s['resource_types']}  APIs: {s['apis']}  non-API operations: {s['non_api_ops']}"
          f"  value wrappers: {s['value_wrappers']}")
    print("  APIs per file: " + ", ".join(f"{k} {v}" for k, v in sorted(s["apis_per_file"].items())))
    print("  ops: " + ", ".join(f"{k} {v}" for k, v in sorted(s["ops"].items(), key=lambda kv: str(kv[0]))))
    print("  roles: " + ", ".join(f"{k} {v}" for k, v in sorted(s["roles"].items(), key=lambda kv: str(kv[0]))))
    for w in m.warnings if a.verbose else []:
        print(f"  warning: {w}")
    for e in m.errors:
        print(f"  error: {e}")
    print(f"  {len(m.errors)} error(s), {len(m.warnings)} warning(s)"
          + ("" if a.verbose or not m.warnings else " (-v lists the warnings)"))
    return 1 if m.errors else 0


def _cmd_model_apis(a):
    from .model import Model
    m = Model.load(a.model_dir, strict=False)
    m.check()
    if m.errors:
        for e in m.errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    write_json(a.output, m.api_list())
    print(f"wrote {a.output}: {len(m.apis)} APIs")
    return 0


def _cmd_resolve(a):
    from .resolve import run_resolve
    res = run_resolve(a.model, a.facts, a.modules, a.startup, a.output, params_override=_params(a))
    print(json.dumps(res, indent=1))
    return 0


def _cmd_infer(a):
    from .infer import run_infer
    res = run_infer(a.model, a.events, a.output)
    print(json.dumps(res, indent=1))
    return 0


def _cmd_report(a):
    from .report import run_report
    res = run_report(a.outdir)
    print(f"wrote {res['markdown']} and {res['json']}")
    return 0


def _cmd_crossbuild(a):
    from .crossbuild import run_crossbuild
    res = run_crossbuild(a.a, a.b, a.output)
    for name in ("events", "relations", "unprovided"):
        p = res[name]
        print(f"{name}: a {p['a']}, b {p['b']}, matched {p['matched']}, same {p['same']}, "
              f"different {len(p['different'])}, only a {len(p['only_a'])}, only b {len(p['only_b'])}")
    if a.output:
        print(f"wrote {a.output}")
    return 0


def _params(a):
    out = {}
    for item in getattr(a, "param", None) or []:
        if "=" not in item:
            raise ResdepError(f"--param needs name=value, found {item!r}")
        k, v = item.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def build_parser():
    p = argparse.ArgumentParser(prog="resdep", description="resource dependency analysis: passes 4-5 and reports")
    p.add_argument("--version", action="version", version=f"resdep {VERSION}")
    sub = p.add_subparsers(dest="command", required=True)

    pm = sub.add_parser("model", help="API semantic model")
    msub = pm.add_subparsers(dest="model_command", required=True)
    pc = msub.add_parser("check", help="validate a model directory and print a summary")
    pc.add_argument("model_dir")
    pc.add_argument("-v", "--verbose", action="store_true", help="also list warnings")
    pc.set_defaults(func=_cmd_model_check)
    pa = msub.add_parser("apis", help="write the extractor's API list (design.md 3.2)")
    pa.add_argument("model_dir")
    pa.add_argument("-o", "--output", required=True)
    pa.set_defaults(func=_cmd_model_apis)

    pr = sub.add_parser("resolve", help="pass 4: identity resolution, writes events.jsonl")
    pr.add_argument("--model", required=True)
    pr.add_argument("--facts", required=True)
    pr.add_argument("--modules", required=True, help="modules.json")
    pr.add_argument("--startup", required=True, help="cfe_es_startup.scr")
    pr.add_argument("-o", "--output", required=True, help="output directory")
    pr.add_argument("--param", action="append", metavar="NAME=VALUE",
                    help="override an analysis parameter (recorded in run.json)")
    pr.set_defaults(func=_cmd_resolve)

    pi = sub.add_parser("infer", help="pass 5: dependency inference, writes relations.jsonl")
    pi.add_argument("--model", required=True)
    pi.add_argument("--events", required=True, help="events.jsonl")
    pi.add_argument("-o", "--output", required=True, help="output directory")
    pi.set_defaults(func=_cmd_infer)

    pp = sub.add_parser("report", help="summary tables (Markdown and JSON) of an output directory")
    pp.add_argument("outdir")
    pp.set_defaults(func=_cmd_report)
    px = sub.add_parser("crossbuild", help="compare the outputs of two builds by location and key, not by "
                                           "event id")
    px.add_argument("a", help="output directory of the first build")
    px.add_argument("b", help="output directory of the second build")
    px.add_argument("-o", "--output", help="JSON file for the full comparison")
    px.set_defaults(func=_cmd_crossbuild)
    return p


def main(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    try:
        return a.func(a)
    except ResdepError as e:
        print(f"resdep: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
