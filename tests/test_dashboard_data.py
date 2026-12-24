import io
import json
import unittest
from pathlib import Path

import pandas as pd

from src.dashboard_data import (
    Filters, city_metrics, experiment_panel, export_csv, load_data, select_orders, summary,
)
from src.daytime_behaviour_analysis import filtered_daytime_comparison

ROOT = Path(__file__).resolve().parents[1]


class DashboardDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_data()
        answers = json.loads((ROOT / "outputs" / "business_answers.json").read_text(encoding="utf-8"))
        cls.answers = {row["question_number"]: row["result"] for row in answers}

    def test_unfiltered_metrics_match_verified_phase_three(self):
        values = summary(select_orders(self.data, Filters()))
        q3 = self.answers[3][0]
        self.assertEqual(values["orders"], q3["delivered_order_count"])
        self.assertAlmostEqual(values["night_share"], q3["night_order_percentage"])
        self.assertAlmostEqual(values["repeat_rate"], self.answers[8][0]["night_repeat_rate_percentage"])
        self.assertAlmostEqual(
            values["net_gmv"], sum(city["net_gmv"] for city in self.answers[2]), places=5
        )
        self.assertAlmostEqual(
            city_metrics(self.data.orders).set_index("City").loc["Hyderabad", "Night margin/order"],
            self.answers[7][0]["contribution_margin_per_order"], places=8,
        )

    def test_assignment_denominator_includes_nonpurchasers(self):
        panel = experiment_panel(self.data, Filters())
        self.assertEqual(len(panel), len(self.data.assignments))
        group = panel.groupby("experiment_group")["night_orders"].mean()
        for result in self.answers[12]["groups"]:
            self.assertAlmostEqual(group[result["experiment_group"]], result["night_orders_per_assigned_user"])
        empty_slice = Filters(city="Bengaluru", hour_band="00-03", daypart="Day")
        self.assertTrue(select_orders(self.data, empty_slice).empty)
        filtered_panel = experiment_panel(self.data, empty_slice)
        self.assertEqual(len(filtered_panel), (self.data.assignments["customer_city"] == "Bengaluru").sum())
        self.assertEqual(filtered_panel["night_orders"].sum(), 0)

    def test_filtered_export_matches_filtered_order_slice(self):
        selected = select_orders(self.data, Filters(city="Bengaluru", weeks=(0,), daypart="Night"))
        exported = pd.read_csv(io.BytesIO(export_csv(selected)))
        self.assertEqual(len(exported), len(selected))
        self.assertTrue(exported["city_standardized"].eq("Bengaluru").all())
        self.assertTrue(exported["week_index"].eq(0).all())
        self.assertTrue(exported["daypart"].eq("Night").all())

    def test_daytime_cohort_charts_match_sql_and_respect_filters(self):
        results = json.loads((ROOT / "outputs" / "daytime_behaviour.json").read_text(encoding="utf-8"))
        cohort, weekly = filtered_daytime_comparison(self.data.orders, self.data.orders)
        cohort = cohort.set_index("cohort")
        for expected in results["cohorts"]:
            actual = cohort.loc[expected["cohort"]]
            self.assertEqual(actual["customers"], expected["customers"])
            self.assertAlmostEqual(actual["daytime_orders_per_customer"], expected["daytime_orders_per_customer"])
            self.assertAlmostEqual(actual["daytime_gmv_per_customer"], expected["daytime_gmv_per_customer"])
        for actual, expected in zip(weekly.to_dict("records"), results["weekly"]):
            self.assertEqual(actual["week_index"], expected["week_index"])
            self.assertAlmostEqual(actual["daytime_orders_per_customer"], expected["daytime_orders_per_customer"])

        selected = select_orders(self.data, Filters(city="Bengaluru", weeks=(0,), daypart="Night"))
        cohort, weekly = filtered_daytime_comparison(selected, self.data.orders, (0,))
        self.assertEqual(cohort["customers"].sum(), selected["customer_id"].nunique())
        self.assertEqual(cohort["daytime_orders"].sum(), 0)
        self.assertTrue(weekly["daytime_orders"].eq(0).all())


if __name__ == "__main__":
    unittest.main()
