import tempfile
import unittest
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_cleaning import clean_orders, validate_timestamp_boundaries, write_cleaning_outputs


def order(
    order_id,
    created_at,
    *,
    source_system="app",
    city="Bengaluru",
    status="DELIVERED",
    gmv=100.0,
    is_test=False,
):
    return {
        "order_id": order_id,
        "customer_id": "C1",
        "store_id": "S1",
        "rider_id": "R1",
        "city": city,
        "created_at": created_at,
        "source_system": source_system,
        "status": status,
        "gmv": gmv,
        "discount": 0.0,
        "delivery_fee": 15.0,
        "promo_code": None,
        "promised_minutes": 10,
        "delivered_minutes": 9.0 if status == "DELIVERED" else None,
        "is_test": is_test,
    }


class CleanOrdersTests(unittest.TestCase):
    def setUp(self):
        app_copy = order("O2", "2026-09-28 03:00:00", city="Bengaluru")
        legacy_copy = order(
            "O2",
            "2026-09-27T21:30:00Z",
            source_system="legacy_pos",
            city="Bangalore",
        )
        self.raw = pd.DataFrame(
            [
                order("O1", "2026-09-28 00:00:00"),
                order("O1", "2026-09-28 00:00:00"),
                app_copy,
                legacy_copy,
                order("O3", "2026-09-28 03:05:00", gmv=100.0),
                order("O3", "2026-09-28 03:05:00", gmv=120.0),
                order("O4", "2026-09-28 01:00:00", is_test=True),
                order("O5", "2026-09-28 01:00:00", status="CANCELLED"),
                order("O1-R", "2026-09-28 02:00:00", status="REFUNDED", gmv=-20.0),
                order("O1-R", "2026-09-28 02:00:00", status="REFUNDED", gmv=-10.0),
                order(
                    "O6",
                    "not-a-timestamp",
                    city="Atlantis",
                ),
                order(
                    "O7",
                    "2026-09-28 03:00:00",
                    source_system="legacy_pos",
                ),
                order(
                    "O8",
                    "2026-09-28T00:00:00Z",
                    source_system="app",
                ),
                order(
                    "O9",
                    None,
                    city="Mumbai",
                ),
                order(
                    "O10",
                    "2026-09-28T03:00:00+05:30",
                    source_system="legacy_pos",
                ),
                order(
                    "O11",
                    "2026-09-28 03:00:00",
                    source_system="unknown_system",
                ),
                order(
                    "UNKNOWN-R",
                    "2026-09-28 02:00:00",
                    status="REFUNDED",
                    gmv=-5.0,
                ),
            ]
        )
        self.original = self.raw.copy(deep=True)
        self.result = clean_orders(self.raw)

    def test_only_exact_and_proven_equivalent_copies_are_collapsed(self):
        self.assertTrue(self.raw.equals(self.original))
        self.assertEqual(
            self.result.audit["rows_removed_by_transformation"][
                "exact_duplicate_extra_copies_removed"
            ],
            1,
        )
        self.assertEqual(
            self.result.audit["rows_removed_by_transformation"][
                "equivalent_duplicate_extra_rows_collapsed"
            ],
            1,
        )
        self.assertEqual(
            self.result.orders_cleaned["order_id"].value_counts()["O3"],
            2,
        )
        self.assertEqual(
            self.result.orders_cleaned["order_id"].value_counts()["O2"],
            1,
        )
        self.assertEqual(
            set(self.result.duplicate_conflicts["conflict_classification"]),
            {
                "equivalent_after_normalization",
                "unresolved_material_or_metadata_conflict",
            },
        )
        unresolved = self.result.orders_cleaned.loc[
            self.result.orders_cleaned["order_id"].eq("O3")
        ]
        self.assertTrue(unresolved["is_duplicate_conflict"].all())

    def test_source_specific_timezone_rules_and_local_night_boundary(self):
        cleaned = self.result.orders_cleaned.set_index("order_id")
        self.assertEqual(
            str(cleaned.loc["O1", "created_at_ist"].utcoffset()),
            "5:30:00",
        )
        self.assertTrue(bool(cleaned.loc["O1", "is_night_order"]))
        self.assertTrue(
            bool(
                cleaned.loc["O2", "created_at_ist"]
                == pd.Timestamp("2026-09-28 03:00:00", tz="Asia/Kolkata")
            )
        )
        self.assertEqual(
            cleaned.loc["O7", "timestamp_status"],
            "legacy_timestamp_missing_utc_offset",
        )
        self.assertTrue(pd.isna(cleaned.loc["O7", "created_at_ist"]))
        self.assertEqual(
            cleaned.loc["O8", "timestamp_status"],
            "unexpected_timezone_for_app",
        )
        self.assertTrue(pd.isna(cleaned.loc["O8", "created_at_ist"]))
        self.assertEqual(
            cleaned.loc["O6", "timestamp_status"],
            "invalid_app_timestamp",
        )
        self.assertEqual(cleaned.loc["O9", "timestamp_status"], "missing_timestamp")
        self.assertTrue(pd.isna(cleaned.loc["O9", "created_at_ist"]))
        self.assertEqual(
            cleaned.loc["O10", "timestamp_status"],
            "legacy_timestamp_non_utc_offset",
        )
        self.assertEqual(
            cleaned.loc["O11", "timestamp_status"],
            "unsupported_source_system",
        )

    def test_unknown_city_is_reported_without_guessing(self):
        cleaned = self.result.orders_cleaned.set_index("order_id")
        self.assertEqual(
            self.result.audit["city_standardization"]["unknown_values"],
            ["Atlantis"],
        )
        self.assertEqual(cleaned.loc["O6", "city_raw"], "Atlantis")
        self.assertTrue(pd.isna(cleaned.loc["O6", "city_standardized"]))
        self.assertEqual(cleaned.loc["O2", "city_standardized"], "Bengaluru")

    def test_delivered_view_excludes_test_non_delivered_and_conflicts(self):
        self.assertTrue(
            self.result.orders_delivered["status_normalized"].eq("DELIVERED").all()
        )
        self.assertFalse(self.result.orders_delivered["is_test_order"].any())
        self.assertFalse(self.result.orders_delivered["is_duplicate_conflict"].any())
        self.assertNotIn("O3", set(self.result.orders_delivered["order_id"]))
        self.assertNotIn("O4", set(self.result.orders_delivered["order_id"]))
        self.assertNotIn("O5", set(self.result.orders_delivered["order_id"]))
        self.assertNotIn("O1-R", set(self.result.orders_delivered["order_id"]))

    def test_refund_rows_and_quarantined_amounts_remain_reconcilable(self):
        refunds = self.result.refunds_cleaned
        self.assertEqual(len(refunds), 3)
        self.assertEqual(set(refunds["refund_id_raw"]), {"O1-R", "UNKNOWN-R"})
        self.assertEqual(set(refunds["original_order_id"]), {"O1", "UNKNOWN"})
        self.assertEqual(int(refunds["matches_delivered_order"].sum()), 2)
        self.assertTrue(refunds["refund_quarantined"].all())
        aggregate = next(
            item
            for item in self.result.audit["refund_reconciliation"][
                "refunds_by_original_order"
            ]
            if item["original_order_id"] == "O1"
        )
        self.assertEqual(aggregate["refund_transaction_rows"], 2)
        self.assertEqual(aggregate["refunded_gmv_including_quarantined"], 30.0)
        self.assertTrue(aggregate["quarantined"])
        unmatched = self.result.audit["refund_reconciliation"][
            "unmatched_refunds_with_amounts"
        ]
        self.assertEqual(unmatched[0]["refund_id_raw"], "UNKNOWN-R")
        self.assertEqual(unmatched[0]["gmv"], -5.0)
        self.assertEqual(unmatched[0]["refunded_gmv"], 5.0)

    def test_ist_boundary_and_no_daylight_saving_validation(self):
        validation = validate_timestamp_boundaries()
        self.assertTrue(validation["passed"])
        self.assertTrue(all(validation["checks"].values()))

    def test_parquet_outputs_round_trip_with_pyarrow(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            paths = write_cleaning_outputs(
                self.result, root / "processed", root / "outputs"
            )
            loaded = pd.read_parquet(paths["orders_delivered"], engine="pyarrow")
            self.assertEqual(len(loaded), len(self.result.orders_delivered))
            self.assertEqual(
                str(loaded["created_at_ist"].dt.tz),
                "Asia/Kolkata",
            )
            self.assertTrue(paths["duplicate_conflicts"].is_file())
            self.assertTrue(paths["cleaning_audit"].is_file())


if __name__ == "__main__":
    unittest.main()
