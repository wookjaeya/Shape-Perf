"""Synthetic relations for the four-condition filter."""

import unittest

import dependency_filter as f


def rel(level="resource_dependency", order="may_run_before", status="ungated", why=()):
    checks = {"consumer_may_run_before_provider": order}
    if why:
        checks["not_required_because"] = list(why)
    return {"level": level, "checks": checks, "activity": {"status": status},
            "provider": "p", "consumer": "c", "resource": {"type": "R", "key": "k"}}


class FilterTest(unittest.TestCase):
    def test_candidate_needs_all_four(self):
        self.assertTrue(f.is_candidate(rel("required_candidate")))
        self.assertFalse(f.is_candidate(rel("required_candidate", status="off")))
        self.assertFalse(f.is_candidate(rel("required_candidate", order="always_before")))
        self.assertFalse(f.is_candidate(rel("resource_dependency", why=["consumer_retries"])))

    def test_necessity_groups(self):
        self.assertEqual(f.necessity(rel(why=["other_providers", "consumer_retries"])), "not_necessary")
        self.assertEqual(f.necessity(rel(why=["consumer_retries"])), "order_tolerant")
        self.assertEqual(f.necessity(rel(why=["ordered_by_start_up"])), "necessary_order_sensitive_ordered")
        self.assertEqual(f.necessity(rel(why=["consumer_callers_not_seen"])), "undetermined")
        self.assertEqual(f.necessity(rel("required_candidate")), "necessary_order_sensitive")

    def test_unordered_breakdown(self):
        self.assertEqual(f.unordered_breakdown(rel(status="off", why=["consumer_retries"])), "infeasible")
        self.assertEqual(f.unordered_breakdown(rel(why=["provider_starts_consumer"])), "precedence_by_other_rule")

    def test_summary_skips_non_dependencies(self):
        s = f.summarise([rel(), rel("association"), rel("unknown"), rel("required_candidate")])
        self.assertEqual(s["dependencies"], 2)
        self.assertEqual(s["candidate_count"], 1)


if __name__ == "__main__":
    unittest.main()
