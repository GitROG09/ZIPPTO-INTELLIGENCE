import ast
import io
import itertools
import json
import os
import runpy
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from src import dashboard_data as internal
from src import prepare_public_dashboard as preparation
from src import public_dashboard_data as public
from src.daytime_behaviour_analysis import filtered_daytime_comparison


class PublicDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public = public.load_data()
        cls.internal = internal.load_data()

    def test_filtered_additive_metrics_reconcile_with_internal_orders(self):
        cases = [
            public.Filters(),
            public.Filters(city="Bengaluru", weeks=(0,), daypart="Night"),
            public.Filters(city="Mumbai", weeks=(0, 3, 7), daypart="Day"),
            public.Filters(city="Hyderabad", daypart="Day"),
            public.Filters(weeks=(0, 1, 2, 3, 4, 5, 6, 7), daypart="Night"),
        ]
        for filters in cases:
            with self.subTest(filters=filters):
                cube = public.select_orders(self.public, filters)
                source = internal.select_orders(self.internal, internal.Filters(**vars(filters)))
                actual = public.summary(cube)
                expected = internal.summary(source)
                self.assertEqual(actual["orders"], len(source))
                for name in ("net_gmv", "aov", "margin_per_order", "night_share", "on_time"):
                    if expected[name] is None:
                        self.assertIsNone(actual[name])
                    else:
                        self.assertAlmostEqual(actual[name], expected[name], places=6)
                for name in public.AMOUNTS:
                    self.assertAlmostEqual(cube[name].sum(), source[name].sum(), places=6)

    def test_all_coarsened_cube_cells_match_internal_aggregates(self):
        source = self.internal.orders.assign(
            on_time=self.internal.orders["delivered_minutes"].le(
                self.internal.orders["promised_minutes"]
            ).astype(int)
        )
        dimensions = list(public.DIMENSIONS)
        expected = source.groupby(dimensions, observed=True).agg(
            order_count=("order_id", "size"), on_time=("on_time", "sum"),
            **{name: (name, "sum") for name in public.AMOUNTS},
        ).sort_index()
        actual = self.public.cube.set_index(dimensions).sort_index()
        pd.testing.assert_frame_equal(actual, expected, check_dtype=False, rtol=1e-12, atol=1e-8)

    def test_city_snapshots_preserve_full_period_metrics_without_group_splits(self):
        for city in public.CITIES:
            with self.subTest(city=city):
                filters = internal.Filters(city=city)
                orders = internal.select_orders(self.internal, filters)
                snap = public.snapshot(self.public, public.Filters(city=city, weeks=(0,)))
                self.assertEqual(snap["customers"], orders["customer_id"].nunique())
                self.assertEqual(snap["orders"], len(orders))
                self.assertAlmostEqual(snap["repeat_rate"], internal.summary(orders)["repeat_rate"])
                expected_distribution = internal.customer_distribution(orders).set_index("orders")["customers"]
                actual_distribution = pd.DataFrame(snap["distribution"]).set_index("orders")["customers"]
                self.assertEqual(actual_distribution.to_dict(), expected_distribution.to_dict())
                repeat = internal.city_metrics(orders).set_index("City")["Night repeat %"]
                actual_repeat = pd.DataFrame(snap["city_repeat"]).set_index("City")["Night repeat %"]
                pd.testing.assert_series_equal(
                    actual_repeat.sort_index(), repeat.sort_index(),
                    check_dtype=False, check_exact=False,
                )
                cohort, weekly = filtered_daytime_comparison(orders, self.internal.orders)
                observed = pd.DataFrame(snap["cohort"]).set_index("cohort")
                for row in cohort.itertuples():
                    self.assertAlmostEqual(
                        observed.loc[row.cohort, "daytime_orders_per_customer"],
                        row.daytime_orders_per_customer,
                    )
                    self.assertAlmostEqual(
                        observed.loc[row.cohort, "daytime_gmv_per_customer"],
                        row.daytime_gmv_per_customer,
                    )
                self.assertEqual(len(snap["weekly"]), len(weekly))
                actual_weekly = pd.DataFrame(snap["weekly"]).set_index("week_index")
                for row in weekly.itertuples():
                    self.assertAlmostEqual(
                        actual_weekly.loc[row.week_index, "daytime_orders_per_customer"],
                        row.daytime_orders_per_customer,
                    )
                self.assertNotIn("experiment", snap)
                self.assertNotIn("experiment_weekly", snap)

    def test_full_cohort_experiment_and_weekly_rates_match_internal_data(self):
        dashboard = self.public.metadata["experiment"]["dashboard"]
        panel = internal.experiment_panel(self.internal, internal.Filters())
        actual = pd.DataFrame(dashboard["groups"]).set_index("experiment_group")
        for group, assigned in panel.groupby("experiment_group"):
            self.assertEqual(actual.loc[group, "assigned_users"], len(assigned))
            self.assertAlmostEqual(
                actual.loc[group, "night_orders_per_user"], assigned["night_orders"].mean()
            )
            self.assertAlmostEqual(
                actual.loc[group, "night_conversion"], assigned["night_conversion"].mean() * 100
            )
            self.assertAlmostEqual(actual.loc[group, "net_gmv_per_user"], assigned["net_gmv"].mean())
            self.assertAlmostEqual(
                actual.loc[group, "margin_per_user"], assigned["contribution_margin"].mean()
            )

        weekly = pd.DataFrame(dashboard["weekly"])
        self.assertEqual(set(weekly.columns), {"week", "group", "night orders / user"})
        for _, row in weekly.iterrows():
            week_index = int(row["week"][1:]) - 1
            assigned_users = panel.loc[
                panel["experiment_group"].eq(row["group"]), "customer_id"
            ].nunique()
            order_count = self.internal.orders.loc[
                self.internal.orders["week_index"].eq(week_index)
                & self.internal.orders["experiment_group"].eq(row["group"])
                & self.internal.orders["daypart"].eq("Night")
            ].shape[0]
            self.assertAlmostEqual(row["night orders / user"], order_count / assigned_users)

    def test_hourly_counts_are_coarsened_and_match_internal_data(self):
        expected = self.internal.orders.groupby(
            ["city_standardized", "order_hour_ist"], as_index=False
        ).agg(order_count=("order_id", "size"))
        actual = self.public.hourly.sort_values(list(public.HOURLY_COLUMNS[:2])).reset_index(drop=True)
        expected = expected.sort_values(list(public.HOURLY_COLUMNS[:2])).reset_index(drop=True)
        pd.testing.assert_frame_equal(actual, expected, check_dtype=False)
        self.assertEqual(tuple(actual.columns), public.HOURLY_COLUMNS)
        self.assertGreaterEqual(actual["order_count"].min(), public.MIN_RELEASE_COUNT)
        self.assertEqual(
            int(public.select_hourly(self.public, "All cities")["order_count"].sum()),
            len(self.internal.orders),
        )

    def test_every_cube_projection_meets_order_person_and_sensitive_event_floors(self):
        orders = self.internal.orders.copy()
        orders["on_time"] = orders["delivered_minutes"].le(orders["promised_minutes"])
        dimensions = public.DIMENSIONS
        for width in range(1, len(dimensions) + 1):
            for projection in itertools.combinations(dimensions, width):
                with self.subTest(projection=projection):
                    grouped = orders.groupby(list(projection), observed=True).agg(
                        orders=("order_id", "size"),
                        people=("customer_id", "nunique"),
                        on_time=("on_time", "sum"),
                    )
                    grouped["late"] = grouped["orders"] - grouped["on_time"]
                    for column in ("orders", "people", "on_time", "late"):
                        self.assertGreaterEqual(
                            int(grouped[column].min()), public.MIN_RELEASE_COUNT, column
                        )
                    refund_amount = orders.groupby(list(projection), observed=True)[
                        "refunded_gmv"
                    ].sum()
                    refund_people = orders.loc[orders["refunded_gmv"].gt(0)].groupby(
                        list(projection), observed=True
                    )["customer_id"].nunique()
                    exposed = refund_amount[refund_amount.gt(0)].index
                    if len(exposed):
                        self.assertGreaterEqual(
                            int(refund_people.reindex(exposed, fill_value=0).min()),
                            public.MIN_RELEASE_COUNT,
                        )

    def test_small_cell_release_gate_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "below the 10-person release floor"):
            public.require_minimum_counts(
                pd.DataFrame({"orders": [10, 9], "people": [10, 10]}),
                ("orders", "people"),
                "synthetic adversarial table",
            )
        public.require_minimum_counts(
            pd.DataFrame({"orders": [10, 11], "people": [10, 11]}),
            ("orders", "people"),
            "synthetic safe table",
        )
        source = self.internal.orders.assign(
            on_time=self.internal.orders["delivered_minutes"].le(
                self.internal.orders["promised_minutes"]
            )
        )
        candidate = source.groupby(list(public.DIMENSIONS), observed=True).agg(
            on_time=("on_time", "sum"), orders=("order_id", "size")
        )
        candidate["late"] = candidate["orders"] - candidate["on_time"]
        key = candidate.loc[candidate["on_time"].ge(10) & candidate["late"].ge(10)].index[0]
        mask = pd.Series(True, index=self.internal.orders.index)
        for dimension, value in zip(public.DIMENSIONS, key):
            mask &= self.internal.orders[dimension].eq(value)
        tiny_refund = self.internal.orders.loc[mask].copy()
        tiny_refund["refunded_gmv"] = 0.0
        tiny_refund.loc[tiny_refund.index[0], "refunded_gmv"] = 1.0
        with self.assertRaisesRegex(ValueError, "fewer than 10 customers"):
            preparation.validate_order_disclosure(
                tiny_refund,
                pd.DataFrame(columns=public.CUBE_COLUMNS),
            )

    def test_complementary_group_subtraction_is_unavailable_after_coarsening(self):
        dimension_names = {field.name for field in fields(public.Filters)}
        self.assertEqual(dimension_names, {"city", "weeks", "daypart"})
        self.assertNotIn("experiment_group", public.DIMENSIONS)
        self.assertNotIn("order_hour_ist", public.DIMENSIONS)
        self.assertNotIn("hour_band", public.DIMENSIONS)
        self.assertEqual(tuple(self.public.cube.columns), public.CUBE_COLUMNS)
        self.assertEqual(tuple(self.public.hourly.columns), public.HOURLY_COLUMNS)
        self.assertEqual(len(self.public.metadata["snapshots"]), len(public.CITIES))
        self.assertFalse(any(
            {"experiment", "experiment_weekly"} & set(snapshot)
            for snapshot in self.public.metadata["snapshots"].values()
        ))
        weekly_groups = self.public.metadata["experiment"]["dashboard"]["weekly"]
        self.assertTrue(all(set(row) == {"week", "group", "night orders / user"} for row in weekly_groups))
        self.assertNotIn("city", self.public.metadata["experiment"]["dashboard"])
        with self.assertRaises(TypeError):
            public.Filters(city="Bengaluru", weeks=(0,), group="control")
        with self.assertRaises(TypeError):
            public.Filters(city="Bengaluru", weeks=(0,), hour_band="00-03")

    def test_overlapping_rollups_and_exports_cannot_query_removed_dimensions(self):
        # Every allowed filter combination resolves to a union of validated cells.
        cases = [
            public.Filters(),
            public.Filters(city="Bengaluru", weeks=(0,), daypart="Night"),
            public.Filters(city="Mumbai", weeks=(0, 3, 7), daypart="Day"),
            public.Filters(city="Hyderabad", daypart="Night"),
        ]
        for filters in cases:
            with self.subTest(filters=filters):
                result = pd.read_csv(io.BytesIO(public.export_csv(self.public, filters)))
                self.assertEqual(tuple(result.columns), public.EXPORT_COLUMNS)
                self.assertEqual(len(result), 1)
                selected = public.select_orders(self.public, filters)
                self.assertEqual(int(result.loc[0, "delivered_orders"]), int(selected["order_count"].sum()))
                self.assertEqual(int(result.loc[0, "on_time_orders"]), int(selected["on_time"].sum()))
                self.assertGreaterEqual(int(result.loc[0, "delivered_orders"]), public.MIN_RELEASE_COUNT)
                self.assertGreaterEqual(
                    int(result.loc[0, "delivered_orders"] - result.loc[0, "on_time_orders"]),
                    public.MIN_RELEASE_COUNT,
                )
        forbidden = {"experiment_group", "hour_band", "order_hour_ist", "customer_id",
                     "order_id", "rider_id", "store_id", "email", "phone"}
        self.assertTrue(forbidden.isdisjoint(public.EXPORT_COLUMNS))

        tree = ast.parse((public.ROOT / "dashboard" / "app.py").read_text(encoding="utf-8"))
        downloads = [
            node for node in ast.walk(tree) if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute) and node.func.attr == "download"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "ui"
        ]
        self.assertEqual(len(downloads), 1)
        self.assertIsInstance(downloads[0].args[0], ast.Call)
        self.assertEqual(downloads[0].args[0].func.id, "export_csv")

    def test_saved_forecast_and_experiment_inference_are_preserved(self):
        forecast = json.loads(
            (public.ROOT / "outputs" / "night_demand_forecast.json").read_text(encoding="utf-8")
        )
        actual = self.public.metadata["forecast"]
        self.assertEqual(actual["selected_model"], forecast["selected_model"])
        for key in ("orders", "orders_lower", "orders_upper", "gross_gmv", "contribution_margin"):
            self.assertEqual(actual["four_week_total"][key], forecast["four_week_total"][key])
        for actual_row, expected_row in zip(actual["city_weekly_forecast"], forecast["city_weekly_forecast"]):
            self.assertEqual(actual_row["city"], expected_row["city"])
            self.assertEqual(actual_row["week_start"], expected_row["week_start"])
            self.assertEqual(actual_row["orders"], expected_row["orders"])
        results = json.loads(
            (public.ROOT / "outputs" / "experiment_results.json").read_text(encoding="utf-8")
        )
        expected_outcomes = results["outcomes"]["primary_user_level_outcomes"]
        for name, row in self.public.metadata["experiment"]["outcomes"].items():
            for key, value in row.items():
                self.assertEqual(value, expected_outcomes[name][key])

    def test_all_public_exports_are_allowlisted_and_match_dashboard_data(self):
        cases = [
            public.Filters(),
            public.Filters(city="Bengaluru", weeks=(0,), daypart="Night"),
            public.Filters(weeks=(1, 2), daypart="Day"),
        ]
        for filters in cases:
            with self.subTest(filters=filters):
                result = pd.read_csv(io.BytesIO(public.export_csv(self.public, filters)))
                self.assertEqual(tuple(result.columns), public.EXPORT_COLUMNS)
                self.assertEqual(len(result), 1)
                count = int(public.select_orders(self.public, filters)["order_count"].sum())
                self.assertEqual(int(result.loc[0, "delivered_orders"]), count)
                self.assertGreaterEqual(count, public.MIN_RELEASE_COUNT)

    def test_public_assets_have_no_direct_identifiers_or_disallowed_grains(self):
        forbidden = {"customer_id", "order_id", "rider_id", "store_id", "email", "phone"}
        self.assertTrue(forbidden.isdisjoint(self.public.cube.columns))
        self.assertTrue(forbidden.isdisjoint(self.public.hourly.columns))
        self.assertFalse({"experiment_group", "order_hour_ist", "hour_band"} & set(self.public.cube.columns))
        self.assertGreaterEqual(self.public.cube["order_count"].min(), public.MIN_RELEASE_COUNT)

        def check_keys(value):
            if isinstance(value, dict):
                self.assertTrue(forbidden.isdisjoint(value))
                for child in value.values():
                    check_keys(child)
            elif isinstance(value, list):
                for child in value:
                    check_keys(child)

        check_keys(self.public.metadata)
        self.assertEqual(
            {p.name for p in public.PUBLIC.iterdir() if p.is_file()},
            {"aggregates.csv", "hourly.csv", "metadata.json"},
        )

    def test_missing_small_and_malformed_assets_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(public, "PUBLIC", root):
                public.load_data.cache_clear()
                with self.assertRaisesRegex(FileNotFoundError, "aggregates.csv"):
                    public.load_data()
                self.public.cube.to_csv(root / "aggregates.csv", index=False)
                with self.assertRaisesRegex(FileNotFoundError, "hourly.csv"):
                    public.load_data()
                self.public.hourly.to_csv(root / "hourly.csv", index=False)
                (root / "metadata.json").write_text(
                    json.dumps(self.public.metadata), encoding="utf-8"
                )

                cube = self.public.cube.copy()
                cube.loc[cube.index[0], "order_count"] = 9
                cube.to_csv(root / "aggregates.csv", index=False)
                with self.assertRaisesRegex(ValueError, "order, on-time or late-count floor"):
                    public.load_data()

                self.public.cube.to_csv(root / "aggregates.csv", index=False)
                hourly = self.public.hourly.copy()
                hourly.loc[hourly.index[0], "order_count"] = 9
                hourly.to_csv(root / "hourly.csv", index=False)
                with self.assertRaisesRegex(ValueError, "minimum-count policy"):
                    public.load_data()

                self.public.hourly.to_csv(root / "hourly.csv", index=False)
                incomplete = dict(self.public.metadata)
                incomplete["forecast"] = {}
                (root / "metadata.json").write_text(
                    json.dumps(incomplete), encoding="utf-8"
                )
                with self.assertRaisesRegex(ValueError, "Incomplete public metadata"):
                    public.load_data()

                incomplete = json.loads(json.dumps(self.public.metadata))
                incomplete["snapshots"]["All cities"]["distribution"][0]["customers"] = 9
                (root / "metadata.json").write_text(
                    json.dumps(incomplete), encoding="utf-8"
                )
                with self.assertRaisesRegex(ValueError, "customer distribution.*below"):
                    public.load_data()
        public.load_data.cache_clear()

    def test_host_port_configuration_and_safe_health_error(self):
        with patch.dict(os.environ, {"HOST": "127.0.0.1", "PORT": "18772"}):
            with patch("nicegui.ui.run") as run:
                app = runpy.run_path(str(public.ROOT / "dashboard" / "app.py"), run_name="__main__")
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(run.call_args.kwargs["port"], 18772)
        with patch.dict(os.environ, {}, clear=True):
            with patch("nicegui.ui.run") as run:
                runpy.run_path(str(public.ROOT / "dashboard" / "app.py"), run_name="__main__")
        self.assertEqual(run.call_args.kwargs["host"], "0.0.0.0")
        self.assertEqual(run.call_args.kwargs["port"], 8080)
        with patch.dict(app["health"].__globals__, {"load_data": lambda: (_ for _ in ()).throw(
                FileNotFoundError("sensitive absolute path"))}):
            with self.assertLogs("__main__", level="ERROR"):
                response = app["health"]()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b"sensitive absolute path", response.body)


if __name__ == "__main__":
    unittest.main()
