import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dq import checks  # noqa: E402
from dq.runner import load_rows, run_checks  # noqa: E402

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 11, 4, 14, 0, tzinfo=timezone.utc)
ORDERS = load_rows(ROOT / "sample_data" / "orders.jsonl")
CUSTOMERS = load_rows(ROOT / "sample_data" / "customers.jsonl")


class TestChecks(unittest.TestCase):
    def test_freshness_passes_and_reports_the_lag(self):
        result = checks.freshness(ORDERS, {"column": "order_ts", "max_lag_hours": 6}, now=NOW)
        self.assertEqual(result.status, "pass")
        self.assertEqual(result.observed, 2.0)

    def test_stale_table_fails_even_when_the_rows_are_fine(self):
        result = checks.freshness(ORDERS, {"column": "order_ts", "max_lag_hours": 6},
                                  now=datetime(2026, 11, 8, tzinfo=timezone.utc))
        self.assertEqual(result.status, "fail")

    def test_future_timestamps_warn(self):
        rows = [{"order_ts": "2026-11-05T00:00:00Z"}]
        self.assertEqual(checks.freshness(rows, {"column": "order_ts", "max_lag_hours": 6}, now=NOW).status, "warn")

    def test_volume_uses_history_not_a_fixed_number(self):
        history = [1180, 1210, 1195, 1240, 1175]
        self.assertEqual(checks.volume([{}] * 1200, {}, history).status, "pass")
        self.assertEqual(checks.volume([{}] * 800, {}, history).status, "warn")
        self.assertEqual(checks.volume([{}] * 300, {}, history).status, "fail")
        self.assertEqual(checks.volume([], {}, history).status, "fail")

    def test_volume_without_history_falls_back_to_a_floor(self):
        self.assertEqual(checks.volume([{}] * 5, {"min_rows": 100}, []).status, "fail")

    def test_duplicate_key_is_named_in_the_message(self):
        result = checks.uniqueness(ORDERS, {"columns": ["order_id"]})
        self.assertEqual(result.status, "fail")
        self.assertIn("o-2", result.message)

    def test_new_status_warns_rather_than_failing(self):
        result = checks.accepted_values(ORDERS, {"column": "status", "values": ["paid", "shipped", "delivered"]})
        self.assertEqual(result.status, "warn")
        self.assertIn("on_hold", result.message)

    def test_orphan_customer_is_caught(self):
        result = checks.referential(ORDERS, {"column": "customer_id"}, CUSTOMERS)
        self.assertEqual(result.status, "fail")
        self.assertIn("c-99", result.message)

    def test_unknown_check_type_fails_instead_of_passing_quietly(self):
        results = run_checks({"checks": [{"type": "freshnes", "column": "order_ts"}]}, ORDERS)
        self.assertEqual(results[0].status, "fail")


if __name__ == "__main__":
    unittest.main()
