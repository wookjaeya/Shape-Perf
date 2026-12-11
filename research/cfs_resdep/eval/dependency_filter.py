"""Count resource dependencies by start-up order, necessity and order sensitivity, and apply the four conditions
that make a dependency a candidate order violation (docs/terminology.md 2.5, 2.7, 2.9; docs/limitations.md 7).

Reads relations.jsonl written by `resdep infer`. Does not change any tool output.

    python3 eval/dependency_filter.py NAME=PATH/relations.jsonl [NAME=PATH ...] [-o out.json]
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tool"))
from resdep.report import DEPENDENCY_LEVELS
from resdep.util import read_jsonl

# not_required_because values, grouped as in docs/terminology.md 2.7
NOT_NECESSARY = {"initial_state_satisfies", "other_providers", "unmet_pre_tolerated"}
ORDER_TOLERANT = {"consumer_retries", "consumer_called_again", "consumer_tests_unmet_code"}
OTHER_PRECEDENCE = {"provider_starts_consumer", "provider_runs_before_consumer"}
PRECEDENCE = {"ordered_by_start_up"} | OTHER_PRECEDENCE


def reasons(rel):
    return set((rel.get("checks") or {}).get("not_required_because") or [])


def order(rel):
    return (rel.get("checks") or {}).get("consumer_may_run_before_provider") or "unknown"


def status(rel):
    return (rel.get("activity") or {}).get("status") or "ungated"


def necessity(rel):
    """not_necessary | order_tolerant | necessary_order_sensitive_ordered | necessary_order_sensitive |
    undetermined (only analysis limits demoted it)."""
    r = reasons(rel)
    if r & NOT_NECESSARY:
        return "not_necessary"
    if r & ORDER_TOLERANT:
        return "order_tolerant"
    if rel["level"] == "required_candidate":
        return "necessary_order_sensitive"
    if r & PRECEDENCE:
        return "necessary_order_sensitive_ordered"
    return "undetermined"


def unordered_breakdown(rel):
    """For a pair unordered by start-up intervals: infeasible under c; else not necessary or order-tolerant;
    else ordered by the thread-start rule or initialization-phase precedence; else the necessity group."""
    if status(rel) == "off":
        return "infeasible"
    group = necessity(rel)
    if group in ("not_necessary", "order_tolerant"):
        return group
    if reasons(rel) & OTHER_PRECEDENCE:
        return "precedence_by_other_rule"
    return group


def is_candidate(rel):
    """The four conditions: dependency, unordered, feasible under c (not infeasible), necessary and
    order-sensitive (the tool's required_candidate, which already excludes the other precedence rules)."""
    return (rel["level"] == "required_candidate" and order(rel) == "may_run_before" and status(rel) != "off")


def summarise(rels):
    deps = [r for r in rels if r.get("level") in DEPENDENCY_LEVELS]
    out = {
        "dependencies": len(deps),
        "by_order": dict(Counter(order(r) for r in deps)),
        "always_after_infeasible": sum(1 for r in deps if order(r) == "always_after" and status(r) == "off"),
        "unordered_breakdown": dict(Counter(unordered_breakdown(r) for r in deps if order(r) == "may_run_before")),
        # not exclusive: pairs unordered by start-up intervals for which the thread-start rule or
        # initialization-phase precedence holds, whatever else demoted them
        "unordered_but_ordered_by_other_rule": sum(
            1 for r in deps if order(r) == "may_run_before" and reasons(r) & OTHER_PRECEDENCE),
        "by_necessity": dict(Counter(necessity(r) for r in deps)),
        "candidates": [],
    }
    for r in deps:
        if is_candidate(r):
            out["candidates"].append({"provider": r.get("provider"), "consumer": r.get("consumer"),
                                      "resource": r.get("resource"), "activity": status(r)})
    out["candidate_count"] = len(out["candidates"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("inputs", nargs="+", help="NAME=path/to/relations.jsonl")
    ap.add_argument("-o", "--out", help="write JSON here (default: stdout)")
    a = ap.parse_args(argv)
    result = {}
    for item in a.inputs:
        name, sep, path = item.partition("=")
        if not sep:
            ap.error(f"expected NAME=PATH, got {item}")
        p = Path(path)
        result[name] = {"input_sha256": hashlib.sha256(p.read_bytes()).hexdigest(), **summarise(read_jsonl(p))}
    text = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if a.out:
        Path(a.out).write_text(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
