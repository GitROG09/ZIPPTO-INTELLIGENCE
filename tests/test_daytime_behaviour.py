import unittest
from pathlib import Path

import duckdb
import pandas as pd

from src.daytime_behaviour_analysis import filtered_daytime_comparison


ROOT = Path(__file__).resolve().parents[1]


class DaytimeCohortTests(unittest.TestCase):
    def setUp(self):
        self.orders = pd.DataFrame([
            {"order_id": "A1", "customer_id": "A", "daypart": "Night", "week_index": 0, "gmv": 100.0, "contribution_margin": 1.0},
            {"order_id": "A2", "customer_id": "A", "daypart": "Day", "week_index": 1, "gmv": 200.0, "contribution_margin": 20.0},
            {"order_id": "A3", "customer_id": "A", "daypart": "Day", "week_index": 1, "gmv": 300.0, "contribution_margin": 30.0},
            {"order_id": "B1", "customer_id": "B", "daypart": "Day", "week_index": 1, "gmv": 400.0, "contribution_margin": 40.0},
            {"order_id": "C1", "customer_id": "C", "daypart": "Night", "week_index": 0, "gmv": 100.0, "contribution_margin": 1.0},
        ])

    def test_cohorts_include_zero_day_customers_and_use_full_period_membership(self):
        summary, weekly = filtered_daytime_comparison(self.orders, self.orders)
        summary = summary.set_index("cohort")
        self.assertEqual(summary.loc["Night customer", "customers"], 2)
        self.assertEqual(summary.loc["Night customer", "daytime_orders_per_customer"], 1)
        self.assertEqual(summary.loc["Night customer", "daytime_gmv_per_customer"], 250)
        self.assertEqual(summary.loc["Night customer", "daytime_aov"], 250)
        self.assertEqual(summary.loc["Night customer", "daytime_margin_per_customer"], 25)
        self.assertEqual(summary.loc["No night order", "daytime_orders_per_customer"], 1)
        self.assertEqual(list(weekly["daytime_orders_per_customer"]), [0, 1])

        selected = self.orders.loc[self.orders["week_index"].eq(1)]
        filtered, weekly = filtered_daytime_comparison(selected, self.orders, (1, 0))
        filtered = filtered.set_index("cohort")
        self.assertEqual(filtered.loc["Night customer", "customers"], 1)
        self.assertEqual(filtered.loc["Night customer", "daytime_orders_per_customer"], 2)
        self.assertEqual(list(weekly["week_index"]), [0, 1])
        self.assertEqual(list(weekly["daytime_orders_per_customer"]), [0, 2])

    def test_empty_and_night_only_selections_are_explicit(self):
        summary, weekly = filtered_daytime_comparison(self.orders.iloc[0:0], self.orders)
        self.assertTrue(summary.empty)
        self.assertTrue(weekly.empty)
        selected = self.orders.loc[self.orders["daypart"].eq("Night")]
        summary, weekly = filtered_daytime_comparison(selected, self.orders)
        self.assertEqual(summary.iloc[0]["daytime_orders_per_customer"], 0)
        self.assertTrue(pd.isna(summary.iloc[0]["daytime_aov"]))
        self.assertTrue(weekly["daytime_orders"].eq(0).all())


class DaytimeWindowSqlTests(unittest.TestCase):
    def test_paired_window_boundaries_signup_and_first_observed_order(self):
        records = [
            ("A", "2026-09-01 12:00:00"),
            ("A", "2026-10-04 12:00:00"),
            ("A", "2026-10-05 12:00:00"),
            ("A", "2026-10-11 12:00:00"),
            ("A", "2026-10-12 03:59:59"),
            ("A", "2026-10-12 04:00:00"),
            ("A", "2026-10-13 12:00:00"),
            ("A", "2026-10-19 12:00:00"),
            ("A", "2026-10-20 12:00:00"),
            ("B", "2026-09-29 01:00:00"),
            ("C", "2026-10-12 01:00:00"),
            ("D", "2026-10-26 12:00:00"),
        ]
        orders = pd.DataFrame(records, columns=["customer_id", "timestamp"])
        orders["order_id"] = [f"O{i:02}" for i in range(len(orders))]
        orders["created_at_ist"] = pd.to_datetime(orders.pop("timestamp")).dt.tz_localize("Asia/Kolkata")
        orders["order_date_ist"] = orders["created_at_ist"].dt.tz_localize(None).dt.normalize()
        orders["is_night_order"] = orders["created_at_ist"].dt.hour.lt(4)
        orders["daypart"] = orders["is_night_order"].map({True: "Night", False: "Day"})
        orders["gmv"] = 100.0
        orders["contribution_margin"] = 10.0
        customers = pd.DataFrame({
            "customer_id": ["A", "B", "C", "D"],
            "signup_date": pd.to_datetime(["2026-08-01", "2026-08-01", "2026-10-10", "2026-08-01"]),
        })
        post = orders.loc[orders["order_date_ist"] >= pd.Timestamp("2026-09-28")].copy()
        with duckdb.connect() as connection:
            connection.register("orders_delivered", orders)
            connection.register("order_unit_economics", post)
            connection.register("customers", customers)
            connection.execute((ROOT / "sql" / "07_daytime_behaviour.sql").read_text(encoding="utf-8"))
            paired = connection.execute(
                "SELECT customer_id, before_daytime_orders, after_daytime_orders "
                "FROM daytime_before_after_customers ORDER BY customer_id"
            ).fetchall()
            profile = connection.execute(
                "SELECT first_observed_is_night, first_postlaunch_is_night "
                "FROM daytime_customer_profiles WHERE customer_id = 'A'"
            ).fetchone()
            night_first = connection.execute(
                "SELECT first_observed_is_night, first_postlaunch_is_night "
                "FROM daytime_customer_profiles WHERE customer_id = 'C'"
            ).fetchone()
        self.assertEqual(paired, [("A", 2, 2)])
        self.assertEqual(profile, (False, False))
        self.assertEqual(night_first, (True, True))


if __name__ == "__main__":
    unittest.main()
