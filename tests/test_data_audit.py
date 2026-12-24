import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from src import data_audit


class AuditReferenceTests(unittest.TestCase):
    def setUp(self):
        self.frames = {"orders": pd.DataFrame({"value": [1, 2]})}
        self.statuses = {
            "category_counts": {
                "test_orders": 0,
                "refunded": 0,
                "cancelled": 0,
                "delivered": 2,
            }
        }
        self.duplicates = {
            "repeated_order_id_extra_rows": 0,
            "exact_duplicate_extra_rows": 0,
        }
        self.timestamps = {"orders_created_at": {"explicit_utc_rows": 1}}
        self.references = {
            "orders_raw_rows": 3,
            "repeated_order_id_extra_rows": 0,
            "exact_duplicate_extra_rows": 0,
            "utc_stamped_order_rows": 1,
            "test_order_rows": 0,
            "refunded_order_rows": 0,
            "cancelled_order_rows": 0,
            "delivered_order_rows": 2,
        }

    def build_summary(self):
        return data_audit.build_audit_summary(
            self.frames, {}, self.statuses, self.duplicates, self.timestamps, {}, {}, {}
        )

    def test_comparison_uses_private_references_without_changing_actual_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "references.json"
            path.write_text(json.dumps(self.references), encoding="utf-8")
            with patch.object(data_audit, "AUDIT_REFERENCE_COUNTS", path):
                comparison = self.build_summary()["preliminary_count_comparison"]
        self.assertEqual(comparison["orders_raw_rows"], {
            "preliminary": 3, "actual": 2, "difference_actual_minus_preliminary": -1,
            "matches": False,
        })
        self.assertTrue(comparison["utc_stamped_order_rows"]["matches"])

    def test_missing_and_invalid_references_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "references.json"
            with patch.object(data_audit, "AUDIT_REFERENCE_COUNTS", path):
                with self.assertRaisesRegex(FileNotFoundError, "not distributed"):
                    self.build_summary()
                path.write_text(json.dumps({"orders_raw_rows": True}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "expected nonnegative integer counts"):
                    self.build_summary()


if __name__ == "__main__":
    unittest.main()
