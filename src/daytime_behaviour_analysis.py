"""Observational daytime behaviour of post-launch night customers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from src.business_analysis import LAUNCH_DATE, _clean_json_value, _fetch_frame


ROOT = Path(__file__).resolve().parents[1]
COHORTS = ("Night customer", "No night order")


def filtered_daytime_comparison(
    selected_orders: pd.DataFrame,
    full_period_orders: pd.DataFrame,
    weeks: tuple[int, ...] = (),
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare selected purchasers, retaining full-period night-customer membership."""
    night_ids = set(full_period_orders.loc[
        full_period_orders["daypart"].eq("Night"), "customer_id"
    ])
    customers = pd.DataFrame({"customer_id": selected_orders["customer_id"].unique()})
    customers["cohort"] = np.where(
        customers["customer_id"].isin(night_ids), COHORTS[0], COHORTS[1]
    )
    day = selected_orders.loc[selected_orders["daypart"].eq("Day")]
    day_totals = day.groupby("customer_id").agg(
        daytime_orders=("order_id", "size"),
        daytime_gross_gmv=("gmv", "sum"),
        daytime_contribution_margin=("contribution_margin", "sum"),
    )
    panel = customers.join(day_totals, on="customer_id")
    fields = ["daytime_orders", "daytime_gross_gmv", "daytime_contribution_margin"]
    panel[fields] = panel[fields].fillna(0)
    if panel.empty:
        return pd.DataFrame(), pd.DataFrame()
    panel["has_daytime_order"] = panel["daytime_orders"].gt(0)
    summary = panel.groupby("cohort", as_index=False).agg(
        customers=("customer_id", "size"),
        daytime_orders=("daytime_orders", "sum"),
        customers_with_daytime_orders=("has_daytime_order", "sum"),
        daytime_gross_gmv=("daytime_gross_gmv", "sum"),
        daytime_contribution_margin=("daytime_contribution_margin", "sum"),
    )
    summary["daytime_orders_per_customer"] = summary["daytime_orders"] / summary["customers"]
    summary["daytime_gmv_per_customer"] = summary["daytime_gross_gmv"] / summary["customers"]
    summary["daytime_aov"] = summary["daytime_gross_gmv"] / summary["daytime_orders"].replace(0, np.nan)
    summary["daytime_margin_per_customer"] = summary["daytime_contribution_margin"] / summary["customers"]
    summary["daytime_customer_pct"] = (
        100 * summary["customers_with_daytime_orders"] / summary["customers"]
    )

    night_customers = set(customers.loc[customers["cohort"].eq(COHORTS[0]), "customer_id"])
    week_indices = sorted(weeks) if weeks else sorted(full_period_orders["week_index"].unique())
    weekly_rows = []
    if night_customers:
        grouped = day.loc[day["customer_id"].isin(night_customers)].groupby("week_index")
        for week in week_indices:
            if week in grouped.groups:
                group = grouped.get_group(week)
                count, active, gmv = len(group), group["customer_id"].nunique(), group["gmv"].sum()
            else:
                count, active, gmv = 0, 0, 0.0
            weekly_rows.append({
                "week_index": int(week),
                "night_customers": len(night_customers),
                "daytime_orders": count,
                "active_daytime_customers": active,
                "daytime_orders_per_customer": count / len(night_customers),
                "daytime_gross_gmv": float(gmv),
            })
    return summary, pd.DataFrame(weekly_rows)


def _pandas_validation_inputs(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    orders = pd.read_parquet(root / "data" / "processed" / "orders_delivered.parquet")
    if (
        orders.empty
        or orders["order_id"].duplicated().any()
        or orders["customer_id"].isna().any()
        or orders["created_at_ist"].isna().any()
        or orders["is_night_order"].isna().any()
        or orders["is_test_order"].isna().any()
        or orders["is_test_order"].any()
        or orders["is_duplicate_conflict"].any()
        or not orders["status_normalized"].eq("DELIVERED").all()
    ):
        raise ValueError("Delivered inputs contain missing, duplicate, test, conflicting or invalid rows.")
    if str(orders["created_at_ist"].dt.tz) != "Asia/Kolkata":
        raise ValueError("Delivered timestamps must be normalized to Asia/Kolkata.")
    local_night = orders["created_at_ist"].dt.hour.lt(4)
    if not local_night.eq(orders["is_night_order"]).all():
        raise ValueError("Night flags do not match the [00:00, 04:00) IST definition.")

    customers = pd.read_csv(root / "data" / "raw" / "customers.csv")
    customers["signup_date"] = pd.to_datetime(customers["signup_date"], errors="raise")
    if customers["customer_id"].isna().any() or customers["customer_id"].duplicated().any() or customers["signup_date"].isna().any():
        raise ValueError("Customer IDs and signup dates must be unique and nonmissing.")

    post = orders.loc[orders["created_at_ist"] >= LAUNCH_DATE].copy()
    if post.empty:
        raise ValueError("No delivered orders exist in the post-launch window.")
    if post[["gmv", "discount", "delivery_fee"]].isna().any().any():
        raise ValueError("Post-launch orders contain missing financial inputs.")
    post["order_date_ist"] = post["created_at_ist"].dt.tz_localize(None).dt.normalize()
    post["week_index"] = ((post["order_date_ist"] - LAUNCH_DATE.tz_localize(None)).dt.days // 7).astype(int)
    post["daypart"] = np.where(post["created_at_ist"].dt.hour.lt(4), "Night", "Day")
    post = post.merge(customers[["customer_id", "signup_date"]], on="customer_id", how="left", validate="many_to_one")
    if post["signup_date"].isna().any():
        raise ValueError("Post-launch delivered orders have unmatched customers.")
    costs = pd.read_csv(root / "data" / "raw" / "cost_rider_by_hour.csv")
    if costs["hour"].duplicated().any() or costs["rider_cost_per_order"].isna().any():
        raise ValueError("Hourly rider costs are not unique and complete.")
    post["hour"] = post["created_at_ist"].dt.hour
    post = post.merge(costs[["hour", "rider_cost_per_order"]], on="hour", how="left", validate="many_to_one")
    if post["rider_cost_per_order"].isna().any():
        raise ValueError("Some order hours have no rider cost.")
    config = json.loads((root / "data" / "raw" / "cost_sheet.json").read_text(encoding="utf-8-sig"))
    post["contribution_margin"] = (
        config["gross_margin_on_goods"] * (post["gmv"] - post["discount"])
        + post["delivery_fee"] - post["rider_cost_per_order"] - config["packaging_cost_per_order"]
    )
    # Only daytime margin is used: the established allocation assigns store-night costs to night orders.
    return orders, post


def _compare(
    comparisons: list[dict[str, Any]], name: str, actual: Any, expected: Any
) -> None:
    if pd.isna(actual) and pd.isna(expected):
        passed = True
    elif pd.isna(actual) or pd.isna(expected):
        passed = False
    else:
        passed = bool(np.isclose(float(actual), float(expected), rtol=1e-9, atol=1e-6))
    comparisons.append({
        "name": name, "sql": _clean_json_value(actual),
        "pandas": _clean_json_value(expected), "passed": passed,
    })


def _independent_validation(
    root: Path, sql: dict[str, pd.DataFrame]
) -> dict[str, Any]:
    history, post = _pandas_validation_inputs(root)
    summary, weekly = filtered_daytime_comparison(post, post)
    first_history = history.sort_values(["created_at_ist", "order_id"]).drop_duplicates("customer_id")
    first_post = post.sort_values(["created_at_ist", "order_id"]).drop_duplicates("customer_id")
    night_ids = set(post.loc[post["daypart"].eq("Night"), "customer_id"])
    comparisons: list[dict[str, Any]] = []
    sql_summary = sql["cohorts"].set_index("cohort")
    py_summary = summary.set_index("cohort")
    if set(sql_summary.index) != set(py_summary.index):
        raise ValueError("SQL and Pandas produced different customer cohorts.")
    for cohort in sql_summary.index:
        for field in py_summary.columns:
            _compare(comparisons, f"{cohort}: {field}", sql_summary.loc[cohort, field], py_summary.loc[cohort, field])
        ids = night_ids if cohort == COHORTS[0] else set(post["customer_id"]) - night_ids
        for name, first in (("first_observed", first_history), ("first_postlaunch", first_post)):
            count = int((first["customer_id"].isin(ids) & first["is_night_order"]).sum())
            _compare(comparisons, f"{cohort}: {name} night customers", sql_summary.loc[cohort, f"{name}_night_customers"], count)
            _compare(comparisons, f"{cohort}: {name} night percentage", sql_summary.loc[cohort, f"{name}_night_pct"], 100 * count / len(ids))

    sql_weekly = sql["weekly"].set_index("week_index")
    py_weekly = weekly.set_index("week_index")
    if set(sql_weekly.index) != set(py_weekly.index):
        raise ValueError("SQL and Pandas produced different weekly coverage.")
    for week in sql_weekly.index:
        for field in py_weekly.columns:
            _compare(comparisons, f"Week {week + 1}: {field}", sql_weekly.loc[week, field], py_weekly.loc[week, field])

    first_nights = (
        post.loc[post["daypart"].eq("Night")]
        .groupby("customer_id", as_index=False)
        .agg(first_night_date=("order_date_ist", "min"), signup_date=("signup_date", "first"))
    )
    period_start = LAUNCH_DATE.tz_localize(None)
    period_end = post["order_date_ist"].max()
    eligible = first_nights.loc[
        (first_nights["first_night_date"] - pd.Timedelta(days=7) >= period_start)
        & (first_nights["first_night_date"] + pd.Timedelta(days=7) <= period_end)
        & (first_nights["signup_date"] <= first_nights["first_night_date"] - pd.Timedelta(days=7))
    ].copy()
    day = post.loc[post["daypart"].eq("Day"), ["customer_id", "order_date_ist"]]
    windows = day.merge(eligible[["customer_id", "first_night_date"]], on="customer_id", how="inner", validate="many_to_one")
    offset = (windows["order_date_ist"] - windows["first_night_date"]).dt.days
    before = windows.loc[offset.between(-7, -1)].groupby("customer_id").size()
    after = windows.loc[offset.between(1, 7)].groupby("customer_id").size()
    eligible = eligible.set_index("customer_id")
    eligible["before"] = before.reindex(eligible.index, fill_value=0)
    eligible["after"] = after.reindex(eligible.index, fill_value=0)
    sql_paired = sql["paired_customers"].set_index("customer_id").sort_index()
    py_paired = eligible[["first_night_date", "before", "after"]].rename(columns={
        "before": "before_daytime_orders", "after": "after_daytime_orders",
    }).sort_index()
    sql_paired["first_night_date"] = pd.to_datetime(sql_paired["first_night_date"])
    try:
        pd.testing.assert_frame_equal(sql_paired, py_paired, check_dtype=False, check_names=False)
    except AssertionError as exc:
        raise ValueError("SQL/Pandas paired-customer windows differ.") from exc
    delta = eligible["after"] - eligible["before"]
    expected = {
        "eligible_customers": len(eligible),
        "before_daytime_orders": eligible["before"].sum(),
        "after_daytime_orders": eligible["after"].sum(),
        "before_orders_per_customer": eligible["before"].mean(),
        "after_orders_per_customer": eligible["after"].mean(),
        "difference_per_customer": delta.mean(),
        "customers_increased": delta.gt(0).sum(),
        "customers_unchanged": delta.eq(0).sum(),
        "customers_decreased": delta.lt(0).sum(),
    }
    for field, value in expected.items():
        _compare(comparisons, f"Before/after: {field}", sql["before_after"].iloc[0][field], value)
    _compare(comparisons, "Post-launch delivered orders", sql["postlaunch_order_count"], len(post))
    _compare(comparisons, "Post-launch purchasing customers", sql["profile_count"], post["customer_id"].nunique())
    failures = [item["name"] for item in comparisons if not item["passed"]]
    if failures:
        raise ValueError("SQL/Pandas validation failed: " + ", ".join(failures))
    return {
        "checks": comparisons,
        "all_sql_pandas_checks_passed": True,
        "night_boundary_mismatches": 0,
        "pandas_postlaunch_order_count": len(post),
        "pandas_postlaunch_purchasing_customers": int(post["customer_id"].nunique()),
        "paired_customer_rows_match": True,
        "night_customers_excluded_from_paired_windows": len(first_nights) - len(eligible),
    }


def _csv_rows(results: dict[str, Any]) -> pd.DataFrame:
    metadata = {
        "customers": ("customers", "post-launch purchasers"),
        "daytime_orders": ("orders", "none"),
        "customers_with_daytime_orders": ("customers", "none"),
        "daytime_gross_gmv": ("INR", "none"),
        "daytime_contribution_margin": ("INR", "none"),
        "daytime_orders_per_customer": ("orders/customer", "cohort customers"),
        "daytime_gmv_per_customer": ("INR/customer", "cohort customers"),
        "daytime_aov": ("INR/order", "daytime orders"),
        "daytime_margin_per_customer": ("INR/customer", "cohort customers"),
        "daytime_customer_pct": ("percent", "cohort customers"),
        "first_observed_night_customers": ("customers", "none"),
        "first_observed_night_pct": ("percent", "cohort customers"),
        "first_postlaunch_night_customers": ("customers", "none"),
        "first_postlaunch_night_pct": ("percent", "cohort customers"),
        "night_customers": ("customers", "none"),
        "active_daytime_customers": ("customers", "none"),
        "eligible_customers": ("customers", "none"),
        "before_daytime_orders": ("orders", "none"),
        "after_daytime_orders": ("orders", "none"),
        "before_orders_per_customer": ("orders/customer", "eligible paired customers"),
        "after_orders_per_customer": ("orders/customer", "eligible paired customers"),
        "difference_per_customer": ("orders/customer", "eligible paired customers"),
        "customers_increased": ("customers", "none"),
        "customers_unchanged": ("customers", "none"),
        "customers_decreased": ("customers", "none"),
    }
    rows = []
    for cohort in results["cohorts"]:
        for metric, value in cohort.items():
            if metric != "cohort":
                rows.append({"section": "cohort", "cohort": cohort["cohort"], "period": "full post-launch",
                             "metric": metric, "value": value})
    for week in results["weekly"]:
        for metric, value in week.items():
            if metric not in {"week_index", "week_start", "week_end"}:
                rows.append({"section": "weekly", "cohort": COHORTS[0],
                             "period": f"{week['week_start']} to {week['week_end']}", "metric": metric, "value": value})
    for metric, value in results["before_after"].items():
        rows.append({"section": "before_after", "cohort": "eligible night customers",
                     "period": "7 calendar days before vs after first night, excluding index day",
                     "metric": metric, "value": value})
    for row in rows:
        row["unit"], row["denominator"] = metadata[row["metric"]]
        if row["section"] == "weekly" and row["metric"] == "daytime_orders_per_customer":
            row["denominator"] = "full-period night customers"
    return pd.DataFrame(rows, columns=["section", "cohort", "period", "metric", "value", "unit", "denominator"])


def _report(results: dict[str, Any]) -> str:
    cohorts = {row["cohort"]: row for row in results["cohorts"]}
    night, other = cohorts[COHORTS[0]], cohorts[COHORTS[1]]
    paired = results["before_after"]
    direction = (
        "higher" if paired["difference_per_customer"] > 0
        else "lower" if paired["difference_per_customer"] < 0
        else "unchanged"
    )
    rows = "\n".join(
        f"| {w['week_start']} to {w['week_end']} | {w['daytime_orders']:,} | "
        f"{w['active_daytime_customers']:,} | {w['daytime_orders_per_customer']:.3f} |"
        for w in results["weekly"]
    )
    start, end = results["period"]["start"], results["period"]["end"]
    return f"""# Daytime behaviour of night customers

**Observation:** {start} through {end}, inclusive, local IST. This is descriptive and observational, not a causal estimate.

## Cohort comparison

The population is customers with at least one cleaned, delivered, non-test order after launch. A night customer has at least one post-launch order from 00:00 inclusive to 04:00 exclusive IST; all other post-launch purchasers are the comparison cohort. Customers with no daytime orders remain in their cohort's customer denominator. Gross GMV is before refunds; AOV is total daytime gross GMV / daytime orders, not an average of customer-level AOVs. Daytime contribution uses the existing supplied-formula base case, not full company profit.

| Metric | Night customer | No night order |
|---|---:|---:|
| Customers | {night['customers']:,} | {other['customers']:,} |
| Daytime orders / customer | {night['daytime_orders_per_customer']:.3f} | {other['daytime_orders_per_customer']:.3f} |
| Daytime gross GMV / customer | ₹{night['daytime_gmv_per_customer']:,.2f} | ₹{other['daytime_gmv_per_customer']:,.2f} |
| Daytime AOV | ₹{night['daytime_aov']:,.2f} | ₹{other['daytime_aov']:,.2f} |
| Daytime contribution / customer | ₹{night['daytime_margin_per_customer']:,.2f} | ₹{other['daytime_margin_per_customer']:,.2f} |
| Customers with a daytime order | {night['daytime_customer_pct']:.2f}% | {other['daytime_customer_pct']:.2f}% |

The no-night cohort consists only of purchasers with no night orders, so all of its members necessarily ordered in the daytime; its 100% is a consequence of the cohort definition, not a conversion comparison.

Among night customers, {night['first_observed_night_pct']:.2f}% ({night['first_observed_night_customers']:,} / {night['customers']:,}) placed their earliest **observed** delivered order at night across all available cleaned history; {night['first_postlaunch_night_pct']:.2f}% had their earliest **post-launch** order at night. Earliest observed is not necessarily the customer's first lifetime order.

## Weekly daytime activity of the full-period night cohort

The denominator is the same {night['customers']:,} night customers every week, including customers with zero orders and those whose first night order occurs later. Week dates are local, launch-aligned calendar weeks. The final observed date is treated as the end of the observation window; completeness of that last date is not independently established.

| Week | Daytime orders | Daytime-active customers | Orders / night customer |
|---|---:|---:|---:|
{rows}

## Before and after first post-launch night order

For {paired['eligible_customers']:,} night customers with seven observed post-launch calendar days on both sides and signup no later than the first pre-window date, mean daytime orders were {paired['before_orders_per_customer']:.3f} in the seven days before versus {paired['after_orders_per_customer']:.3f} in the seven days after (difference {paired['difference_per_customer']:+.3f} orders/customer). The observed after-window mean was {direction}; this is a descriptive result, not a test of statistical or business significance. The first-night calendar date is excluded from both windows. {paired['customers_increased']:,} customers increased, {paired['customers_unchanged']:,} were unchanged, and {paired['customers_decreased']:,} decreased. {results['validation']['night_customers_excluded_from_paired_windows']:,} night customers lacked eligibility under these rules.

This is a paired descriptive comparison, not a causal effect or a significance test. Calendar trends, promotions, selection into night ordering, customer tenure, partial observation and regression to the mean can explain differences; equal calendar exposure and signup screening do not eliminate these biases. The weekly cohort is defined using future as well as earlier orders, so it is not an acquisition or retention curve. No conclusion about long-term retention or incremental profitability is justified.

## Verification

SQL customer, weekly and paired results were compared with an independent Pandas calculation on cleaned Parquet and original cost inputs: {len(results['validation']['checks'])} checks passed. Unique delivered IDs, IST night boundaries, customer and cost joins, and post-launch order and purchaser counts were validated. See [machine-readable results](../outputs/daytime_behaviour.json), [CSV](../outputs/daytime_behaviour.csv), and [SQL](../sql/07_daytime_behaviour.sql). The existing cost definitions may omit other costs; the final date may be incomplete.
"""


def run_analysis(project_root: str | Path | None = None) -> dict[str, Any]:
    root = Path(project_root).resolve() if project_root else ROOT
    with duckdb.connect() as connection:
        connection.execute("SET threads = 1")
        views = (root / "sql" / "01_create_views.sql").read_text(encoding="utf-8")
        connection.execute(views.replace("__PROJECT_ROOT__", root.as_posix().replace("'", "''")))
        for filename in ("04_unit_economics.sql", "07_daytime_behaviour.sql"):
            connection.execute((root / "sql" / filename).read_text(encoding="utf-8"))
        sql = {
            "bounds": _fetch_frame(connection, "SELECT * FROM daytime_analysis_bounds"),
            "cohorts": _fetch_frame(connection, "SELECT * FROM daytime_cohort_summary ORDER BY cohort"),
            "weekly": _fetch_frame(connection, "SELECT * FROM daytime_night_customer_weekly ORDER BY week_index"),
            "before_after": _fetch_frame(connection, "SELECT * FROM daytime_before_after_summary"),
            "paired_customers": _fetch_frame(connection, "SELECT * FROM daytime_before_after_customers"),
            "postlaunch_order_count": connection.execute("SELECT COUNT(*) FROM order_unit_economics").fetchone()[0],
            "postlaunch_distinct_orders": connection.execute("SELECT COUNT(DISTINCT order_id) FROM order_unit_economics").fetchone()[0],
            "profile_count": connection.execute("SELECT COUNT(*) FROM daytime_customer_profiles").fetchone()[0],
        }
    if sql["postlaunch_order_count"] != sql["postlaunch_distinct_orders"]:
        raise ValueError("Unit-economics joins produced duplicate delivered order IDs.")
    if sql["cohorts"].empty or sql["before_after"].iloc[0]["eligible_customers"] == 0:
        raise ValueError("Night-customer cohorts or eligible before/after observations are missing.")
    validation = _independent_validation(root, sql)
    period = sql["bounds"].iloc[0]
    paired = _clean_json_value(sql["before_after"].to_dict(orient="records")[0])
    results = {
        "period": {
            "start": period["period_start"].isoformat(), "end": period["period_end"].isoformat(),
            "timezone": "Asia/Kolkata", "last_date_completeness": "not independently established",
        },
        "definitions": {
            "population": "Post-launch delivered, non-test, conflict-resolved purchasing customers.",
            "night_customer": "At least one post-launch delivered order from 00:00 inclusive to 04:00 exclusive IST.",
            "cohort_denominator": "All post-launch purchasers in the cohort, including those with no daytime orders.",
            "daytime_aov": "Total daytime gross GMV divided by daytime order count.",
            "first_observed": "Earliest delivered order in available cleaned history; ties resolved by order ID.",
            "before_after": "Seven post-launch local calendar dates before and after the first night date; index date excluded; signup before or on pre-window start.",
            "weekly_denominator": "All full-period night customers in each week, including zero-order customers.",
            "contribution_margin": "Existing base formula; daytime orders have no allocated night-store cost.",
        },
        "cohorts": [_clean_json_value(row) for row in sql["cohorts"].to_dict(orient="records")],
        "weekly": [_clean_json_value(row) for row in sql["weekly"].to_dict(orient="records")],
        "before_after": paired,
        "validation": validation,
        "limitations": [
            "Observational comparisons do not establish causality or retention.",
            "Night cohorts are selected using the entire post-launch window.",
            "Equal seven-day windows do not remove selection, tenure or calendar effects.",
            "Final observed date completeness is not independently established.",
            "Supplied contribution costs may not cover full company profitability.",
        ],
    }
    output = root / "outputs"
    output.mkdir(parents=True, exist_ok=True)
    (root / "reports").mkdir(parents=True, exist_ok=True)
    (output / "daytime_behaviour.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    _csv_rows(results).to_csv(output / "daytime_behaviour.csv", index=False)
    (root / "reports" / "07_daytime_behaviour.md").write_text(_report(results), encoding="utf-8")
    return results


if __name__ == "__main__":
    result = run_analysis()
    print(f"Analyzed {result['validation']['pandas_postlaunch_purchasing_customers']:,} post-launch purchasers; "
          f"{len(result['validation']['checks'])} SQL/Pandas checks passed.")
