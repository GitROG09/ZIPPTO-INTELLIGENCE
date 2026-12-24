import json
import unittest
from pathlib import Path

import numpy as np

from src.night_demand_forecast import (
    MODELS,
    _scenario_range,
    empirical_envelope,
    forecast_counts,
    forecast_dashboard_data,
    rolling_backtests,
)


ROOT = Path(__file__).resolve().parents[1]


class ForecastModelTests(unittest.TestCase):
    def test_baselines_and_damped_trend_are_nonnegative(self):
        history = np.array([[10, 100], [20, 70], [30, 40]], dtype=float)
        np.testing.assert_allclose(forecast_counts(history, "last_week", 2), [[30, 40], [30, 40]])
        np.testing.assert_allclose(forecast_counts(history, "rolling_3", 2), [[20, 70], [20, 70]])
        np.testing.assert_allclose(forecast_counts(history, "damped_trend", 2), [[35, 25], [37.5, 17.5]])
        falling = np.array([[100], [1], [0]], dtype=float)
        self.assertTrue((forecast_counts(falling, "damped_trend") >= 0).all())
        with self.assertRaises(ValueError):
            forecast_counts(history[:2], "last_week")
        with self.assertRaises(ValueError):
            forecast_counts(history, "unknown")

    def test_rolling_origins_never_train_on_future_values(self):
        orders = np.array([[10 + i, 20 + i] for i in range(8)], dtype=float)
        gross = orders * 5
        variable = orders * 2
        margin = variable - 3
        baseline = rolling_backtests(orders, gross, variable, margin, 6)
        changed = orders.copy()
        changed[3:] *= 10
        altered = rolling_backtests(changed, changed * 5, changed * 2, changed * 2 - 3, 6)
        for model in MODELS:
            first = baseline.loc[(baseline["model"] == model) & (baseline["training_weeks"] == 3)]
            second = altered.loc[(altered["model"] == model) & (altered["training_weeks"] == 3)]
            np.testing.assert_allclose(first["forecast_orders"], second["forecast_orders"])
            self.assertEqual(len(baseline.loc[baseline["model"] == model]), 14)
            self.assertEqual(
                baseline.loc[baseline["model"] == model].groupby("horizon").size().to_dict(),
                {1: 5, 2: 4, 3: 3, 4: 2},
            )

    def test_residual_envelopes_and_financial_scenarios_handle_edges(self):
        self.assertEqual(empirical_envelope(10, np.array([-20, -3])), (0, 10))
        self.assertEqual(empirical_envelope(10, np.array([3, 5])), (10, 15))
        with self.assertRaises(ValueError):
            empirical_envelope(10, np.array([]))
        scenario = _scenario_range(10, 5, 20, 100, -20, 30)
        self.assertEqual(scenario["gross_gmv_low_scenario"], 50)
        self.assertEqual(scenario["gross_gmv_high_scenario"], 200)
        self.assertEqual(scenario["margin_low_scenario"], -70)
        self.assertEqual(scenario["margin_high_scenario"], -40)


class ForecastOutputTests(unittest.TestCase):
    def test_saved_forecast_and_city_dashboard_views_reconcile(self):
        result = json.loads((ROOT / "outputs" / "night_demand_forecast.json").read_text(encoding="utf-8"))
        historical, forecast = forecast_dashboard_data(result, "All cities")
        self.assertEqual(len(historical), result["history"]["complete_weeks"])
        self.assertEqual(len(forecast), 4)
        self.assertAlmostEqual(forecast["orders"].sum(), result["four_week_total"]["orders"])
        self.assertAlmostEqual(sum(c["orders"] for c in result["city_four_week_totals"]), forecast["orders"].sum())
        for row in result["weekly_forecast"]:
            self.assertGreaterEqual(row["orders_lower"], 0)
            self.assertLessEqual(row["orders_lower"], row["orders"])
            self.assertGreaterEqual(row["orders_upper"], row["orders"])
        city_history, city_forecast = forecast_dashboard_data(result, "Bengaluru")
        self.assertEqual(len(city_history), result["history"]["complete_weeks"])
        self.assertEqual(len(city_forecast), 4)
        self.assertTrue(city_forecast["orders_lower"].isna().all())
        self.assertTrue(city_forecast["orders_upper"].isna().all())
        with self.assertRaises(ValueError):
            forecast_dashboard_data(result, "Unknown city")


if __name__ == "__main__":
    unittest.main()
