"""Build privacy-reviewed public dashboard assets from internal analysis."""

from __future__ import annotations

import itertools
import json

import pandas as pd

from src.dashboard_data import (
    Filters as InternalFilters, city_metrics, customer_distribution, experiment_panel,
    load_data, select_orders, summary,
)
from src.daytime_behaviour_analysis import filtered_daytime_comparison
from src.public_dashboard_data import (
    AMOUNTS, CITIES, DIMENSIONS, MIN_RELEASE_COUNT, PUBLIC, ROOT, require_minimum_counts,
)


def records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", double_precision=15))


def aggregate_cube(orders: pd.DataFrame) -> pd.DataFrame:
    """Create the only interactive order cube: city × week × daypart."""
    source = orders.assign(
        on_time=orders["delivered_minutes"].le(orders["promised_minutes"]).astype(int)
    )
    cube = source.groupby(list(DIMENSIONS), as_index=False, observed=True).agg(
        order_count=("order_id", "size"), on_time=("on_time", "sum"),
        **{name: (name, "sum") for name in AMOUNTS},
    )
    validate_order_disclosure(orders, cube)
    return cube


def validate_order_disclosure(orders: pd.DataFrame, cube: pd.DataFrame) -> None:
    """Check every released roll-up, not only the finest published cells."""
    if tuple(cube.columns) != (*DIMENSIONS, "order_count", "on_time", *AMOUNTS):
        raise ValueError("Public cube has unexpected dimensions or measures.")
    if {"experiment_group", "order_hour_ist", "hour_band"} & set(cube.columns):
        raise ValueError("Public cube contains a prohibited group/hour intersection.")

    for width in range(1, len(DIMENSIONS) + 1):
        for dimensions in itertools.combinations(DIMENSIONS, width):
            grouped = orders.groupby(list(dimensions), observed=True).agg(
                order_count=("order_id", "size"),
                customers=("customer_id", "nunique"),
                on_time=("delivered_minutes", lambda values: int(
                    (values <= orders.loc[values.index, "promised_minutes"]).sum()
                )),
            )
            grouped["late_orders"] = grouped["order_count"] - grouped["on_time"]
            require_minimum_counts(
                grouped, ("order_count", "customers", "on_time", "late_orders"),
                f"Order release projection {dimensions}",
            )

            refunds = orders.loc[orders["refunded_gmv"].gt(0)]
            refund_customers = refunds.groupby(list(dimensions), observed=True)[
                "customer_id"
            ].nunique()
            refund_amounts = orders.groupby(list(dimensions), observed=True)[
                "refunded_gmv"
            ].sum()
            exposed_refund_cells = refund_amounts[refund_amounts.gt(0)].index
            if len(exposed_refund_cells):
                counts = refund_customers.reindex(exposed_refund_cells, fill_value=0)
                if (counts < MIN_RELEASE_COUNT).any():
                    raise ValueError(
                        f"Order release projection {dimensions} contains refunded GMV "
                        f"from fewer than {MIN_RELEASE_COUNT} customers."
                    )


def aggregate_hourly(orders: pd.DataFrame) -> pd.DataFrame:
    """Publish city × hour order counts only; no time-specific financials."""
    hourly = orders.groupby(
        ["city_standardized", "order_hour_ist"], as_index=False, observed=True
    ).agg(order_count=("order_id", "size"))
    customers = orders.groupby(
        ["city_standardized", "order_hour_ist"], observed=True
    )["customer_id"].nunique()
    require_minimum_counts(
        hourly.assign(customers=customers.to_numpy()),
        ("order_count", "customers"),
        "Full-period city/hour order profile",
    )
    return hourly


def customer_snapshot(data, city: str) -> dict:
    orders = select_orders(data, InternalFilters(city=city))
    counts = orders.groupby(["customer_id", "daypart"]).size().unstack(fill_value=0)
    frequency = orders.groupby("daypart").agg(
        orders=("order_id", "size"), customers=("customer_id", "nunique")
    ).reset_index()
    frequency["orders_per_customer"] = frequency["orders"] / frequency["customers"]
    cohort, weekly = filtered_daytime_comparison(orders, data.orders)
    distribution = customer_distribution(orders)
    require_minimum_counts(distribution, ("customers",), f"{city} customer-frequency distribution")
    require_minimum_counts(cohort, ("customers", "customers_with_daytime_orders"),
                           f"{city} daytime customer cohorts")
    city_repeat = city_metrics(orders)[["City", "Night repeat %"]]
    return {
        "repeat_rate": summary(orders)["repeat_rate"],
        "customers": int(orders["customer_id"].nunique()),
        "orders": len(orders),
        "both_dayparts": int(
            ((counts.get("Night", 0) > 0) & (counts.get("Day", 0) > 0)).sum()
        ) if {"Night", "Day"}.issubset(counts.columns) else 0,
        "frequency": records(frequency),
        "distribution": records(distribution),
        "cohort": records(cohort[["cohort", "customers", "customers_with_daytime_orders",
                                  "daytime_orders_per_customer", "daytime_gmv_per_customer"]]),
        "weekly": records(weekly[["week_index", "daytime_orders_per_customer"]]),
        "city_repeat": records(city_repeat),
    }


def experiment_snapshot(data) -> dict:
    """Publish experiment outcomes at full-cohort scope only."""
    panel = experiment_panel(data, InternalFilters())
    group = panel.groupby("experiment_group", as_index=False).agg(
        assigned_users=("customer_id", "size"),
        night_orders=("night_orders", "sum"),
        night_customers=("night_conversion", "sum"),
        net_gmv_per_user=("net_gmv", "mean"),
        margin_per_user=("contribution_margin", "mean"),
        night_conversion=("night_conversion", "mean"),
    )
    group["night_orders_per_user"] = group["night_orders"] / group["assigned_users"]
    group["night_conversion"] *= 100
    require_minimum_counts(
        group, ("assigned_users", "night_customers"),
        "Full-cohort experiment group outcomes",
    )
    group["non_converting_users"] = group["assigned_users"] - group["night_customers"]
    require_minimum_counts(group, ("non_converting_users",), "Full-cohort experiment non-converters")

    nights = data.orders.loc[data.orders["daypart"].eq("Night")]
    weekly_counts = nights.groupby(
        ["week_index", "experiment_group"], observed=True
    ).agg(
        night_orders=("order_id", "size"),
        night_customers=("customer_id", "nunique"),
    ).reset_index()
    require_minimum_counts(
        weekly_counts, ("night_orders", "night_customers"),
        "All-city week/experiment trend",
    )
    assigned = panel.groupby("experiment_group").size()
    weekly = [
        {"week": f"W{int(row.week_index) + 1}", "group": row.experiment_group,
         "night orders / user": float(row.night_orders / assigned[row.experiment_group])}
        for row in weekly_counts.itertuples(index=False)
    ]
    return {"groups": records(group.drop(columns=["night_customers", "non_converting_users"])),
            "weekly": weekly}


def read_output(name: str) -> dict:
    return json.loads((ROOT / "outputs" / name).read_text(encoding="utf-8"))


def pick(data: dict, keys: tuple[str, ...]) -> dict:
    return {key: data[key] for key in keys}


def main() -> None:
    data = load_data()
    orders = data.orders
    cube = aggregate_cube(orders)
    hourly = aggregate_hourly(orders)

    audit = data.audit
    duplicate = audit["rows_removed_by_transformation"]
    refund = audit["refund_reconciliation"]
    quality = {
        "raw_rows": audit["original_order_row_count"],
        "cleaned_rows": audit["final_row_counts"]["orders_cleaned"],
        "exact_duplicates": duplicate["exact_duplicate_extra_copies_removed"],
        "equivalent_duplicates": duplicate["equivalent_duplicate_extra_rows_collapsed"],
        "conflicts": duplicate["unresolved_conflict_rows_quarantined_from_orders_delivered"],
        "utc_converted": audit["timestamp_conversions"]["row_counts_by_timestamp_status"]["legacy_utc_converted_to_ist"],
        "invalid_timestamps": audit["timestamp_conversions"]["invalid_or_unusable_timestamp_rows"],
        "test_rows": audit["test_and_status_handling"]["raw_test_flagged_rows"],
        "matched_refunds": refund["refund_rows_matching_delivered_orders"],
        "unmatched_refunds": refund["refund_rows_not_matching_delivered_orders"],
        "quarantined_refunds": refund["refund_rows_quarantined"],
        "unknown_cities": len(audit["city_standardization"]["unknown_values"]),
        "missing_cities": audit["city_standardization"]["missing_city_rows"],
        "quality_checks": [
            pick(q, ("name", "passed", "expectation")) for q in data.validation["quality_checks"]
        ],
        "comparisons_passed": sum(c["passed"] for c in data.validation["sql_vs_pandas_comparisons"]),
        "comparisons_total": len(data.validation["sql_vs_pandas_comparisons"]),
        "raw_hashes_unchanged": data.validation["all_raw_hashes_unchanged"],
    }
    results = data.experiment
    outcomes = results["outcomes"]["primary_user_level_outcomes"]
    outcome_keys = (
        "night_conversion", "night_order_frequency", "night_aov_conditional_on_night_purchasing",
        "net_gmv_per_assigned_user", "contribution_margin_per_assigned_user", "daytime_order_frequency",
    )
    outcome_fields = (
        "difference_treatment_minus_control", "bootstrap_95_percent_confidence_interval",
        "holm_adjusted_p_value_across_primary_outcomes",
        "statistically_significant_after_holm_0_05",
    )
    experiment = {
        "outcomes": {name: pick(outcomes[name], outcome_fields) for name in outcome_keys},
        "interaction_p": {
            name: results["novelty_effect"]["clustered_treatment_by_week_tests"][name]["p_value"]
            for name in ("night_order_frequency", "night_conversion")
        },
        "dashboard": experiment_snapshot(data),
    }
    forecast = read_output("night_demand_forecast.json")
    public_forecast = {
        "history": {
            "complete_weeks": forecast["history"]["complete_weeks"],
            "total_weekly": [pick(r, ("week_start", "night_orders")) for r in forecast["history"]["total_weekly"]],
            "city_weekly": [pick(r, ("city", "week_start", "night_orders")) for r in forecast["history"]["city_weekly"]],
        },
        "selected_model": forecast["selected_model"],
        "model_performance": [
            pick(r, ("model", "backtest_predictions", "origin_count", "order_mae", "order_wape_percent",
                     "mean_forecast_minus_actual", "gross_gmv_wape_percent", "contribution_margin_mae_inr"))
            for r in forecast["model_performance"]
        ],
        "residual_counts": forecast["residual_counts"],
        "weekly_forecast": [
            pick(r, ("week_start", "week_end", "orders", "orders_lower", "orders_upper"))
            for r in forecast["weekly_forecast"]
        ],
        "city_weekly_forecast": [
            pick(r, ("city", "week_start", "orders")) for r in forecast["city_weekly_forecast"]
        ],
        "four_week_total": pick(forecast["four_week_total"],
                                ("orders", "orders_lower", "orders_upper", "gross_gmv", "contribution_margin")),
        "city_four_week_totals": [
            pick(r, ("city", "orders")) for r in forecast["city_four_week_totals"]
        ],
    }
    metadata = {
        "period_start": str(orders["order_date_ist"].min().date()),
        "period_end": str(orders["order_date_ist"].max().date()),
        "allocation": pick(data.allocation, ("eligible_store_night_count", "zero_order_store_night_count")),
        "quality": quality,
        "experiment": experiment,
        "forecast": public_forecast,
        "snapshots": {city: customer_snapshot(data, city) for city in CITIES},
    }
    metadata_json = json.dumps(metadata, indent=2, allow_nan=False) + "\n"
    PUBLIC.mkdir(parents=True, exist_ok=True)
    cube.to_csv(PUBLIC / "aggregates.csv", index=False)
    hourly.to_csv(PUBLIC / "hourly.csv", index=False)
    (PUBLIC / "metadata.json").write_text(metadata_json, encoding="utf-8")
    print(
        f"Wrote {len(cube)} coarsened order cells, {len(hourly)} city/hour count cells, "
        f"and {len(CITIES)} city snapshots (minimum release count {MIN_RELEASE_COUNT}) to {PUBLIC}."
    )


if __name__ == "__main__":
    main()
