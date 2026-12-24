"""Reproducible Phase 3 business and randomized-experiment analysis."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import scipy.stats as stats
import statsmodels.formula.api as smf
from statsmodels.stats.multitest import multipletests


LAUNCH_DATE = pd.Timestamp("2026-09-28", tz="Asia/Kolkata")
UTC_SUFFIX_PATTERN = re.compile(r"(?:Z|[+-]00:?00)$", re.IGNORECASE)
BOOTSTRAP_REPLICATES = 1500
RANDOM_SEED = 20260928


def _read_marked_queries(path: Path, pattern: str) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    markers = list(re.finditer(pattern, text, re.MULTILINE))
    queries: dict[str, str] = {}
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        query = text[marker.end() : end].strip().rstrip(";").strip()
        queries[marker.group(1)] = query
    return queries


def _fetch_frame(connection: duckdb.DuckDBPyConnection, query: str) -> pd.DataFrame:
    cursor = connection.execute(query)
    columns = [column[0] for column in cursor.description]
    return pd.DataFrame(cursor.fetchall(), columns=columns)


def _clean_json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _clean_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json_value(item) for item in value]
    if isinstance(value, np.generic):
        return _clean_json_value(value.item())
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(float(value)) else None
    if pd.isna(value):
        return None
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [_clean_json_value(row) for row in frame.to_dict(orient="records")]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check(
    checks: list[dict[str, Any]],
    name: str,
    passed: bool,
    observed: Any,
    expectation: str,
    severity: str = "error",
) -> None:
    checks.append(
        {
            "name": name,
            "passed": bool(passed),
            "observed": _clean_json_value(observed),
            "expectation": expectation,
            "severity": severity,
        }
    )


def _run_quality_checks(
    connection: duckdb.DuckDBPyConnection, project_root: Path
) -> tuple[dict[str, pd.DataFrame], list[dict[str, Any]]]:
    queries = _read_marked_queries(
        project_root / "sql" / "02_data_quality_checks.sql",
        r"^-- CHECK: ([^\r\n]+)",
    )
    results = {name: _fetch_frame(connection, query) for name, query in queries.items()}
    values = {name: frame.iloc[0].to_dict() for name, frame in results.items()}
    checks: list[dict[str, Any]] = []

    delivered = values["delivered_population"]
    _check(
        checks,
        "delivered_population_unique_and_eligible",
        delivered["row_count"] == delivered["distinct_order_ids"]
        and delivered["non_delivered_rows"] == 0
        and delivered["test_or_unknown_rows"] == 0
        and delivered["conflict_rows"] == 0
        and delivered["missing_normalized_timestamps"] == 0,
        delivered,
        "One unique, delivered, non-test, conflict-resolved row per order with a valid IST timestamp.",
    )

    night = values["local_night_classification"]["mismatch_rows"]
    _check(
        checks,
        "night_classification_uses_ist",
        night == 0,
        night,
        "Every normalized timestamp's <04:00 IST classification agrees with is_night_order.",
    )
    city = values["city_standardization"]["unknown_or_missing_city_rows"]
    _check(
        checks,
        "canonical_order_cities",
        city == 0,
        city,
        "Every delivered order city is one of Bengaluru, Mumbai, Gurugram, or Hyderabad.",
    )

    assignment = values["assignment_integrity"]
    _check(
        checks,
        "assignment_rows_unique_and_valid",
        assignment["assignment_rows"] == assignment["distinct_assigned_customers"]
        and assignment["invalid_group_rows"] == 0
        and assignment["missing_assignment_dates"] == 0,
        assignment,
        "One valid, dated assignment per customer with a known experiment group.",
    )
    for name in (
        "assigned_customer_coverage",
        "delivered_customer_assignment_coverage",
        "night_store_eligibility",
    ):
        observed = results[name].iloc[0, 0]
        _check(checks, name, observed == 0, observed, "Expected count is zero.")

    hourly_cost = values["rider_cost_hour_coverage"]
    _check(
        checks,
        "rider_cost_has_one_valid_row_per_hour",
        hourly_cost["cost_rows"] == 24
        and hourly_cost["distinct_hours"] == 24
        and hourly_cost["minimum_hour"] == 0
        and hourly_cost["maximum_hour"] == 23
        and hourly_cost["invalid_cost_rows"] == 0,
        hourly_cost,
        "Hourly rider cost is defined exactly once for each local hour 0 through 23.",
    )

    refund = values["refund_integrity"]
    _check(
        checks,
        "refund_records_valid_and_reconciled",
        refund["invalid_suffix_rows"] == 0
        and refund["unmatched_refund_rows"] == 0
        and refund["quarantined_refund_rows"] == 0
        and refund["invalid_refund_amount_rows"] == 0,
        refund,
        "Refund suffix, original delivered-order link, quarantine flag, and positive amount are valid.",
    )
    reconciliation = values["refund_reconciliation"]
    _check(
        checks,
        "refund_join_preserves_order_cardinality",
        reconciliation["delivered_order_rows"]
        == reconciliation["distinct_delivered_order_ids"],
        reconciliation,
        "Aggregated refund linkage leaves one row per delivered order.",
    )
    joins = values["dimension_join_cardinality"]
    _check(
        checks,
        "dimension_joins_do_not_amplify_orders",
        joins["source_order_rows"] == joins["joined_rows"]
        and joins["joined_rows"] == joins["joined_distinct_order_ids"],
        joins,
        "Customer, store, and rider joins preserve order row count and uniqueness.",
    )

    audit = values["duplicate_removal_audit"]
    _check(
        checks,
        "cleaning_audit_matches_processed_rows",
        audit["cleaned_rows"] == audit["orders_cleaned_actual"]
        and audit["delivered_rows"] == delivered["row_count"]
        and not audit["raw_data_modified"]
        and audit["raw_files_unchanged_after_write"],
        audit,
        "Cleaning audit agrees with the delivered Parquet population and says raw data is unchanged.",
    )

    phase_one_audit = json.loads(
        (project_root / "outputs" / "data_audit_summary.json").read_text(encoding="utf-8")
    )
    expected_utc_count = phase_one_audit["timestamp_findings"]["orders_created_at"][
        "explicit_utc_rows"
    ]
    observed_utc_count = values["raw_utc_timestamp_count"]["explicit_utc_timestamp_rows"]
    _check(
        checks,
        "raw_utc_timestamp_count_matches_phase_one_audit",
        observed_utc_count == expected_utc_count,
        {"sql_count": observed_utc_count, "phase_one_count": expected_utc_count},
        "Count explicit UTC suffixes in raw timestamp text and match the original audit.",
    )

    critical_failures = [
        check
        for check in checks
        if not check["passed"] and check["severity"] == "error"
    ]
    if critical_failures:
        names = ", ".join(item["name"] for item in critical_failures)
        raise ValueError(f"Data-quality validation failed: {names}")
    return results, checks


def _build_pandas_unit_economics(
    project_root: Path,
    orders: pd.DataFrame,
    refunds: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    raw_cost = json.loads((project_root / "data" / "raw" / "cost_sheet.json").read_text(encoding="utf-8"))
    rider_costs = pd.read_csv(project_root / "data" / "raw" / "cost_rider_by_hour.csv")
    stores = pd.read_csv(project_root / "data" / "raw" / "stores.csv")
    eligible_stores = stores.loc[stores["night_enabled"].astype(bool), ["store_id", "city"]]

    valid_refunds = refunds.loc[
        refunds["refund_suffix_valid"].fillna(False)
        & refunds["matches_delivered_order"].fillna(False)
        & ~refunds["refund_quarantined"].fillna(True)
    ]
    refund_totals = valid_refunds.groupby("original_order_id")["refunded_gmv"].sum()
    refund_unique = refund_totals.rename("refunded_gmv")

    post = orders.loc[orders["created_at_ist"] >= LAUNCH_DATE].copy()
    post["order_date_ist"] = post["created_at_ist"].dt.date
    post["order_hour_ist"] = post["created_at_ist"].dt.hour
    post["daypart"] = np.where(post["is_night_order"], "Night", "Day")
    post["hour_band"] = np.select(
        [
            post["order_hour_ist"] < 4,
            post["order_hour_ist"] < 8,
            post["order_hour_ist"] < 12,
            post["order_hour_ist"] < 16,
            post["order_hour_ist"] < 20,
        ],
        ["00-03", "04-07", "08-11", "12-15", "16-19"],
        default="20-23",
    )
    post = post.merge(
        refund_unique,
        how="left",
        left_on="order_id",
        right_index=True,
        validate="one_to_one",
    )
    post["refunded_gmv"] = post["refunded_gmv"].fillna(0.0)

    period_end = post["order_date_ist"].max()
    calendar = pd.date_range(LAUNCH_DATE.date(), period_end, freq="D").date
    store_nights = (
        pd.MultiIndex.from_product(
            [eligible_stores["store_id"].tolist(), calendar],
            names=["store_id", "order_date_ist"],
        )
        .to_frame(index=False)
        .merge(eligible_stores, on="store_id", how="left", validate="many_to_one")
    )
    night_orders = post.loc[post["is_night_order"]].copy()
    night_counts = (
        night_orders.groupby(["store_id", "order_date_ist"], as_index=False)
        .size()
        .rename(columns={"size": "night_order_count"})
    )
    store_nights = store_nights.merge(
        night_counts,
        on=["store_id", "order_date_ist"],
        how="left",
        validate="one_to_one",
    )
    store_nights["night_order_count"] = store_nights["night_order_count"].fillna(0).astype(int)
    store_nights["fixed_cost"] = raw_cost["night_store_cost_per_store_per_night_inr"]
    zero_order_fixed_cost = float(
        store_nights.loc[store_nights["night_order_count"] == 0, "fixed_cost"].sum()
    )
    total_fixed_cost = float(store_nights["fixed_cost"].sum())
    night_order_total = len(night_orders)

    order_store_nights = night_orders.merge(
        store_nights[["store_id", "order_date_ist", "night_order_count", "fixed_cost"]],
        on=["store_id", "order_date_ist"],
        how="left",
        validate="many_to_one",
    )
    order_store_nights["allocated_night_store_cost"] = (
        order_store_nights["fixed_cost"] / order_store_nights["night_order_count"]
        + zero_order_fixed_cost / night_order_total
    )
    post = post.merge(
        order_store_nights[["order_id", "allocated_night_store_cost"]],
        on="order_id",
        how="left",
        validate="one_to_one",
    )
    post["allocated_night_store_cost"] = post["allocated_night_store_cost"].fillna(0.0)

    hour_cost_map = rider_costs.set_index("hour")["rider_cost_per_order"]
    post["rider_cost"] = post["order_hour_ist"].map(hour_cost_map)
    if post["rider_cost"].isna().any():
        raise ValueError("Hourly rider-cost lookup failed for one or more IST order hours.")
    post["packaging_cost"] = raw_cost["packaging_cost_per_order"]
    post["net_revenue"] = (
        raw_cost["gross_margin_on_goods"] * (post["gmv"] - post["discount"])
        + post["delivery_fee"]
    )
    post["contribution_margin"] = (
        post["net_revenue"]
        - post["rider_cost"]
        - post["packaging_cost"]
        - post["allocated_night_store_cost"]
    )
    post["contribution_margin_after_refund_sensitivity"] = (
        post["contribution_margin"]
        - raw_cost["gross_margin_on_goods"] * post["refunded_gmv"]
    )

    city_economics = (
        post.groupby(["city_standardized", "daypart"], as_index=False)
        .agg(
            order_count=("order_id", "size"),
            contribution_margin=("contribution_margin", "sum"),
            contribution_margin_after_refund_sensitivity=(
                "contribution_margin_after_refund_sensitivity",
                "sum",
            ),
        )
        .rename(columns={"city_standardized": "city"})
    )
    city_economics["contribution_margin_per_order"] = (
        city_economics["contribution_margin"] / city_economics["order_count"]
    )
    city_economics["contribution_margin_after_refund_sensitivity_per_order"] = (
        city_economics["contribution_margin_after_refund_sensitivity"]
        / city_economics["order_count"]
    )
    store_cost_summary = {
        "eligible_store_night_count": int(len(store_nights)),
        "zero_order_store_night_count": int((store_nights["night_order_count"] == 0).sum()),
        "total_fixed_cost_inr": total_fixed_cost,
        "zero_order_fixed_cost_inr": zero_order_fixed_cost,
        "allocated_fixed_cost_inr": float(order_store_nights["allocated_night_store_cost"].sum()),
        "night_order_count": int(night_order_total),
        "unallocated_fixed_cost_inr": float(
            total_fixed_cost - order_store_nights["allocated_night_store_cost"].sum()
        ),
    }
    return post, city_economics, store_cost_summary


def _add_comparison(
    comparisons: list[dict[str, Any]],
    name: str,
    sql_value: Any,
    pandas_value: Any,
    *,
    exact: bool = False,
) -> None:
    if exact:
        passed = sql_value == pandas_value
        difference: Any = 0 if passed else None
    else:
        sql_number = float(sql_value)
        pandas_number = float(pandas_value)
        passed = math.isclose(sql_number, pandas_number, rel_tol=1e-9, abs_tol=1e-6)
        difference = sql_number - pandas_number
    comparisons.append(
        {
            "name": name,
            "sql_value": _clean_json_value(sql_value),
            "pandas_value": _clean_json_value(pandas_value),
            "difference": _clean_json_value(difference),
            "passed": bool(passed),
        }
    )


def _validate_with_pandas(
    project_root: Path,
    business_results: dict[str, pd.DataFrame],
    user_panel: pd.DataFrame,
) -> tuple[list[dict[str, Any]], pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    orders = pd.read_parquet(project_root / "data" / "processed" / "orders_delivered.parquet")
    refunds = pd.read_parquet(project_root / "data" / "processed" / "refunds_cleaned.parquet")
    comparisons: list[dict[str, Any]] = []
    post, city_economics, store_cost_summary = _build_pandas_unit_economics(
        project_root, orders, refunds
    )
    since_launch = orders.loc[orders["created_at_ist"] >= LAUNCH_DATE].copy()

    _add_comparison(comparisons, "Q1 delivered order count", business_results["1"].iloc[0]["delivered_order_count"], len(orders), exact=True)

    q2_sql = business_results["2"].set_index("city")
    q2_pandas = post.groupby("city_standardized").agg(
        gmv=("gmv", "sum"), refunded_gmv=("refunded_gmv", "sum")
    )
    q2_pandas["net_gmv"] = q2_pandas["gmv"] - q2_pandas["refunded_gmv"]
    for city, row in q2_pandas.iterrows():
        if city not in q2_sql.index:
            comparisons.append({"name": f"Q2 city {city} present", "passed": False})
            continue
        for field in ("gmv", "refunded_gmv", "net_gmv"):
            _add_comparison(
                comparisons,
                f"Q2 {city} {field}",
                q2_sql.loc[city, field],
                row[field],
            )

    q3 = business_results["3"].iloc[0]
    night_count = int(since_launch["is_night_order"].sum())
    _add_comparison(comparisons, "Q3 night order count", q3["night_order_count"], night_count, exact=True)
    _add_comparison(comparisons, "Q3 delivered order denominator", q3["delivered_order_count"], len(since_launch), exact=True)
    _add_comparison(
        comparisons,
        "Q3 night share percentage",
        q3["night_order_percentage"],
        100.0 * night_count / len(since_launch),
    )

    for _, sql_row in business_results["4"].iterrows():
        subset = since_launch.loc[since_launch["is_night_order"] == (sql_row["daypart"] == "Night")]
        _add_comparison(comparisons, f"Q4 {sql_row['daypart']} order count", sql_row["order_count"], len(subset), exact=True)
        _add_comparison(comparisons, f"Q4 {sql_row['daypart']} AOV", sql_row["aov"], subset["gmv"].mean())

    for _, sql_row in business_results["5"].iterrows():
        subset = since_launch.loc[since_launch["is_night_order"] == (sql_row["daypart"] == "Night")]
        on_time_count = int((subset["delivered_minutes"] <= subset["promised_minutes"]).sum())
        _add_comparison(comparisons, f"Q5 {sql_row['daypart']} on-time count", sql_row["on_time_order_count"], on_time_count, exact=True)
        _add_comparison(
            comparisons,
            f"Q5 {sql_row['daypart']} on-time percentage",
            sql_row["on_time_percentage"],
            100.0 * on_time_count / len(subset),
        )

    sql_economics = business_results["6"].set_index("daypart")
    pandas_economics = post.groupby("daypart").agg(
        order_count=("order_id", "size"),
        gross_gmv=("gmv", "sum"),
        discounts=("discount", "sum"),
        delivery_fees=("delivery_fee", "sum"),
        net_revenue=("net_revenue", "sum"),
        rider_cost=("rider_cost", "sum"),
        packaging_cost=("packaging_cost", "sum"),
        allocated_night_store_cost=("allocated_night_store_cost", "sum"),
        contribution_margin=("contribution_margin", "sum"),
        refunded_gmv=("refunded_gmv", "sum"),
        contribution_margin_after_refund_sensitivity=(
            "contribution_margin_after_refund_sensitivity",
            "sum",
        ),
    )
    for daypart, sql_row in sql_economics.iterrows():
        for field in pandas_economics.columns:
            _add_comparison(
                comparisons,
                f"Q6 {daypart} {field}",
                sql_row[field],
                pandas_economics.loc[daypart, field],
                exact=field == "order_count",
            )

    sql_q7 = business_results["7"].iloc[0]
    pandas_night_city = city_economics.loc[city_economics["daypart"] == "Night"].sort_values(
        ["contribution_margin_per_order", "city"]
    )
    _add_comparison(comparisons, "Q7 worst city", sql_q7["city"], pandas_night_city.iloc[0]["city"], exact=True)
    _add_comparison(comparisons, "Q7 worst city margin per order", sql_q7["contribution_margin_per_order"], pandas_night_city.iloc[0]["contribution_margin_per_order"])

    night_customer_counts = since_launch.loc[since_launch["is_night_order"]].groupby("customer_id").size()
    q8 = business_results["8"].iloc[0]
    _add_comparison(comparisons, "Q8 repeat customers", q8["repeat_night_customers"], int((night_customer_counts >= 2).sum()), exact=True)
    _add_comparison(comparisons, "Q8 eligible night customers", q8["customers_with_night_order"], len(night_customer_counts), exact=True)

    refunds_linkable = refunds.loc[
        refunds["refund_suffix_valid"].fillna(False)
        & refunds["matches_delivered_order"].fillna(False)
        & ~refunds["refund_quarantined"].fillna(True)
    ]
    refund_totals = refunds_linkable.groupby("original_order_id")["refunded_gmv"].sum()
    launch_with_refunds = since_launch.merge(
        refund_totals.rename("refunded_gmv"),
        how="left",
        left_on="order_id",
        right_index=True,
        validate="one_to_one",
    )
    launch_with_refunds["refunded_gmv"] = launch_with_refunds["refunded_gmv"].fillna(0)
    q9_pandas = launch_with_refunds.assign(
        daypart=np.where(launch_with_refunds["is_night_order"], "Night", "Day")
    ).groupby("daypart").agg(
        refunded_gmv=("refunded_gmv", "sum"),
        gmv=("gmv", "sum"),
    )
    q9_sql = business_results["9"].set_index("daypart")
    for daypart, row in q9_pandas.iterrows():
        for field in ("refunded_gmv", "gmv"):
            _add_comparison(comparisons, f"Q9 {daypart} {field}", q9_sql.loc[daypart, field], row[field])
        _add_comparison(
            comparisons,
            f"Q9 {daypart} refund rate",
            q9_sql.loc[daypart, "refund_rate_percentage"],
            100.0 * row["refunded_gmv"] / row["gmv"],
        )

    audit = json.loads((project_root / "outputs" / "cleaning_audit.json").read_text(encoding="utf-8"))
    q10 = business_results["10"].iloc[0]
    exact_removed = audit["rows_removed_by_transformation"]["exact_duplicate_extra_copies_removed"]
    equivalent_removed = audit["rows_removed_by_transformation"]["equivalent_duplicate_extra_rows_collapsed"]
    _add_comparison(comparisons, "Q10 exact duplicate extra rows", q10["exact_duplicate_extra_rows_removed"], exact_removed, exact=True)
    _add_comparison(comparisons, "Q10 equivalent duplicate extra rows", q10["verified_equivalent_extra_rows_collapsed"], equivalent_removed, exact=True)

    raw_created_at = pd.read_csv(
        project_root / "data" / "raw" / "orders.csv",
        usecols=["created_at"],
        dtype={"created_at": "string"},
    )["created_at"]
    utc_count = int(raw_created_at.str.contains(UTC_SUFFIX_PATTERN, na=False).sum())
    q11 = business_results["11"].iloc[0]
    _add_comparison(comparisons, "Q11 explicit raw UTC timestamps", q11["explicit_utc_timestamp_rows"], utc_count, exact=True)

    assignments = pd.read_csv(project_root / "data" / "raw" / "experiment_assignment.csv")
    pandas_night_counts = (
        since_launch.loc[since_launch["is_night_order"]]
        .groupby("customer_id")
        .size()
        .rename("night_order_count")
    )
    pandas_assigned_users = assignments.merge(
        pandas_night_counts,
        how="left",
        left_on="customer_id",
        right_index=True,
        validate="one_to_one",
    )
    pandas_assigned_users["night_order_count"] = (
        pandas_assigned_users["night_order_count"].fillna(0).astype(int)
    )
    pandas_user_counts = pandas_assigned_users.assign(
        night_conversion=pandas_assigned_users["night_order_count"].gt(0).astype(int)
    ).groupby("experiment_group").agg(
        assigned_user_count=("customer_id", "nunique"),
        night_order_count=("night_order_count", "sum"),
        night_orders_per_assigned_user=("night_order_count", "mean"),
        night_conversion_rate=("night_conversion", "mean"),
    )
    q12_sql = business_results["12"].set_index("experiment_group")
    for group, row in pandas_user_counts.iterrows():
        for field in ("assigned_user_count", "night_order_count"):
            _add_comparison(comparisons, f"Q12 {group} {field}", q12_sql.loc[group, field], row[field], exact=True)
        _add_comparison(
            comparisons,
            f"Q12 {group} night orders per assigned user",
            q12_sql.loc[group, "night_orders_per_assigned_user"],
            row["night_orders_per_assigned_user"],
        )
        _add_comparison(
            comparisons,
            f"Q12 {group} night conversion",
            q12_sql.loc[group, "night_conversion_rate"],
            row["night_conversion_rate"],
        )
    sql_free_rate = q12_sql.loc["free_delivery", "night_orders_per_assigned_user"]
    sql_control_rate = q12_sql.loc["control", "night_orders_per_assigned_user"]
    pandas_free_rate = pandas_user_counts.loc[
        "free_delivery", "night_orders_per_assigned_user"
    ]
    pandas_control_rate = pandas_user_counts.loc[
        "control", "night_orders_per_assigned_user"
    ]
    _add_comparison(
        comparisons,
        "Q12 percentage lift",
        (sql_free_rate / sql_control_rate - 1) * 100,
        (pandas_free_rate / pandas_control_rate - 1) * 100,
    )
    if len(assignments) != len(user_panel):
        raise ValueError("Pandas assigned-user panel changed the assignment denominator.")

    return comparisons, post, city_economics, store_cost_summary


def _welch_comparison(
    treatment: np.ndarray,
    control: np.ndarray,
    *,
    bootstrap_replicates: int = 0,
    rng: np.random.Generator | None = None,
) -> dict[str, Any]:
    treatment = np.asarray(treatment, dtype=float)
    control = np.asarray(control, dtype=float)
    treatment = treatment[np.isfinite(treatment)]
    control = control[np.isfinite(control)]
    if len(treatment) < 2 or len(control) < 2:
        raise ValueError("Welch comparisons require at least two observations in each group.")
    t_mean = float(treatment.mean())
    c_mean = float(control.mean())
    difference = t_mean - c_mean
    t_var = float(treatment.var(ddof=1))
    c_var = float(control.var(ddof=1))
    t_term = t_var / len(treatment)
    c_term = c_var / len(control)
    standard_error = math.sqrt(t_term + c_term)
    if standard_error == 0:
        degrees_freedom = None
        statistic = None
        p_value = None
        interval = [difference, difference]
    else:
        test = stats.ttest_ind(treatment, control, equal_var=False, nan_policy="omit")
        degrees_freedom = (t_term + c_term) ** 2 / (
            (t_term**2 / (len(treatment) - 1)) + (c_term**2 / (len(control) - 1))
        )
        margin = float(stats.t.ppf(0.975, degrees_freedom) * standard_error)
        statistic = float(test.statistic)
        p_value = float(test.pvalue)
        interval = [difference - margin, difference + margin]
    pooled_sd = math.sqrt(
        ((len(treatment) - 1) * t_var + (len(control) - 1) * c_var)
        / (len(treatment) + len(control) - 2)
    )
    output: dict[str, Any] = {
        "treatment_n": int(len(treatment)),
        "control_n": int(len(control)),
        "treatment_mean": t_mean,
        "control_mean": c_mean,
        "difference_treatment_minus_control": difference,
        "welch_t_statistic": statistic,
        "welch_degrees_freedom": degrees_freedom,
        "welch_p_value": p_value,
        "welch_95_percent_confidence_interval": interval,
        "cohens_d": difference / pooled_sd if pooled_sd > 0 else None,
    }
    if bootstrap_replicates and rng is not None:
        bootstrap_differences = np.empty(bootstrap_replicates, dtype=float)
        for index in range(bootstrap_replicates):
            treatment_sample = treatment[rng.integers(0, len(treatment), len(treatment))]
            control_sample = control[rng.integers(0, len(control), len(control))]
            bootstrap_differences[index] = treatment_sample.mean() - control_sample.mean()
        output["bootstrap_95_percent_confidence_interval"] = [
            float(np.quantile(bootstrap_differences, 0.025)),
            float(np.quantile(bootstrap_differences, 0.975)),
        ]
        output["bootstrap_replicates"] = bootstrap_replicates
    return output


def _randomization_checks(panel: pd.DataFrame) -> dict[str, Any]:
    treatment = panel.loc[panel["experiment_group"] == "free_delivery"]
    control = panel.loc[panel["experiment_group"] == "control"]
    city_table = pd.crosstab(panel["experiment_group"], panel["customer_city"])
    chi2, city_p, city_df, expected = stats.chi2_contingency(city_table)
    cramers_v = math.sqrt(
        chi2 / (len(panel) * min(city_table.shape[0] - 1, city_table.shape[1] - 1))
    )
    numeric_covariates = [
        "signup_tenure_days",
        "prelaunch_order_count",
        "prelaunch_night_order_count",
        "prelaunch_day_order_count",
        "prelaunch_gmv",
        "prelaunch_aov",
    ]
    covariates: dict[str, Any] = {}
    for column in numeric_covariates:
        left = treatment[column].dropna().to_numpy(dtype=float)
        right = control[column].dropna().to_numpy(dtype=float)
        comparison = _welch_comparison(left, right)
        pooled_sd = math.sqrt(
            (
                (len(left) - 1) * np.var(left, ddof=1)
                + (len(right) - 1) * np.var(right, ddof=1)
            )
            / (len(left) + len(right) - 2)
        )
        comparison["standardized_mean_difference"] = (
            comparison["difference_treatment_minus_control"] / pooled_sd
            if pooled_sd > 0
            else None
        )
        covariates[column] = comparison
    return {
        "group_sizes": {
            group: int(count)
            for group, count in panel["experiment_group"].value_counts().items()
        },
        "assignment_date_counts": {
            str(date): int(count)
            for date, count in panel["assigned_at"].value_counts().items()
        },
        "city_distribution": {
            "counts": {
                str(index): {str(column): int(value) for column, value in row.items()}
                for index, row in city_table.iterrows()
            },
            "chi_square_statistic": float(chi2),
            "degrees_freedom": int(city_df),
            "p_value": float(city_p),
            "cramers_v": float(cramers_v),
            "expected_cell_counts": expected.tolist(),
        },
        "baseline_covariates": covariates,
        "interpretation": (
            "Balance tests are diagnostics, not proof of successful randomization. "
            "Absolute standardized mean differences below 0.10 are shown as a common "
            "descriptive heuristic, not a business acceptance threshold."
        ),
    }


def _experiment_outcomes(panel: pd.DataFrame) -> dict[str, Any]:
    rng = np.random.default_rng(RANDOM_SEED)
    panel = panel.copy()
    panel["treated"] = panel["experiment_group"].eq("free_delivery").astype(int)
    comparisons = {
        "night_conversion": "night_conversion",
        "night_order_frequency": "night_order_count",
        "night_aov_conditional_on_night_purchasing": "night_aov",
        "net_gmv_per_assigned_user": "net_gmv",
        "contribution_margin_per_assigned_user": "contribution_margin",
        "daytime_order_frequency": "day_order_count",
    }
    outcome_results: dict[str, Any] = {}
    for key, column in comparisons.items():
        treated = panel.loc[panel["treated"] == 1, column].dropna().to_numpy(dtype=float)
        control = panel.loc[panel["treated"] == 0, column].dropna().to_numpy(dtype=float)
        outcome_results[key] = _welch_comparison(
            treated,
            control,
            bootstrap_replicates=BOOTSTRAP_REPLICATES,
            rng=rng,
        )

    raw_p_values = [
        outcome_results[key]["welch_p_value"] for key in comparisons
    ]
    _, adjusted_p_values, _, _ = multipletests(raw_p_values, method="holm")
    for key, adjusted in zip(comparisons, adjusted_p_values):
        outcome_results[key]["holm_adjusted_p_value_across_primary_outcomes"] = float(adjusted)
        outcome_results[key]["statistically_significant_after_holm_0_05"] = bool(adjusted < 0.05)

    adjusted_models: dict[str, Any] = {}
    formula_covariates = (
        "C(customer_city) + signup_tenure_days + prelaunch_order_count "
        "+ prelaunch_gmv"
    )
    for key, column in comparisons.items():
        model_frame = panel[
            [
                column,
                "treated",
                "customer_city",
                "signup_tenure_days",
                "prelaunch_order_count",
                "prelaunch_gmv",
            ]
        ].dropna()
        model = smf.ols(f"{column} ~ treated + {formula_covariates}", data=model_frame).fit(
            cov_type="HC3"
        )
        interval = model.conf_int().loc["treated"]
        adjusted_models[key] = {
            "observations": int(model.nobs),
            "treatment_coefficient": float(model.params["treated"]),
            "robust_standard_error_hc3": float(model.bse["treated"]),
            "robust_95_percent_confidence_interval": [
                float(interval.iloc[0]),
                float(interval.iloc[1]),
            ],
            "robust_p_value": float(model.pvalues["treated"]),
            "covariates": [
                "city",
                "signup tenure at assignment",
                "pre-launch delivered order count",
                "pre-launch GMV",
            ],
        }
    return {
        "primary_user_level_outcomes": outcome_results,
        "covariate_adjusted_robust_ols": adjusted_models,
        "method": (
            "One row per assigned customer; non-purchasers contribute zero orders, GMV, "
            "net GMV, and contribution margin. AOV is conditional on customers with at "
            "least one night order. Welch tests use customer-level observations; percentile "
            "bootstrap intervals resample customers within group. Holm correction covers "
            "the six primary outcomes."
        ),
    }


def _weekly_novelty(weekly: pd.DataFrame) -> dict[str, Any]:
    weekly = weekly.copy()
    weekly["treated"] = weekly["experiment_group"].eq("free_delivery").astype(int)
    measures = {
        "night_order_frequency": "night_order_count",
        "night_conversion": "night_conversion",
        "net_gmv_per_assigned_user": "net_gmv",
        "contribution_margin_per_assigned_user": "contribution_margin",
        "daytime_order_frequency": "day_order_count",
    }
    weekly_tables: dict[str, Any] = {}
    for key, column in measures.items():
        week_results = []
        week_p_values = []
        for week_index, group_frame in weekly.groupby("week_index", sort=True):
            treated = group_frame.loc[group_frame["treated"] == 1, column].to_numpy(dtype=float)
            control = group_frame.loc[group_frame["treated"] == 0, column].to_numpy(dtype=float)
            comparison = _welch_comparison(treated, control)
            comparison["week_index"] = int(week_index)
            comparison["treatment_group"] = "free_delivery"
            comparison["control_group"] = "control"
            week_results.append(comparison)
            week_p_values.append(
                comparison["welch_p_value"]
                if comparison["welch_p_value"] is not None
                else 1.0
            )
        _, adjusted, _, _ = multipletests(week_p_values, method="holm")
        for row, adjusted_p in zip(week_results, adjusted):
            row["holm_adjusted_p_value_across_weeks"] = float(adjusted_p)
        weekly_tables[key] = week_results

    interaction_models: dict[str, Any] = {}
    for key, column in (
        ("night_order_frequency", "night_order_count"),
        ("night_conversion", "night_conversion"),
    ):
        model = smf.ols(
            f"{column} ~ C(experiment_group) * C(week_index) + C(customer_city)",
            data=weekly,
        ).fit(
            cov_type="cluster",
            cov_kwds={"groups": weekly["customer_id"]},
        )
        term_tests = model.wald_test_terms(skip_single=False).table
        matching = [
            term
            for term in term_tests.index
            if "experiment_group" in str(term) and "week_index" in str(term)
        ]
        if not matching:
            raise RuntimeError(f"No treatment-by-week interaction test was produced for {key}.")
        term = term_tests.loc[matching[0]]
        interaction_models[key] = {
            "observations": int(model.nobs),
            "customer_clusters": int(weekly["customer_id"].nunique()),
            "interaction_term": str(matching[0]),
            "wald_statistic": float(np.asarray(term["statistic"]).squeeze()),
            "numerator_degrees_freedom": _clean_json_value(term["df_constraint"]),
            "p_value": float(term["pvalue"]),
            "covariance": "customer-clustered robust covariance",
            "interpretation": (
                "The joint interaction tests whether the treatment effect varies across "
                "the eight weeks; this is the primary novelty-effect test."
            ),
        }
    return {
        "weeks": sorted(int(value) for value in weekly["week_index"].unique()),
        "weekly_treatment_minus_control": weekly_tables,
        "clustered_treatment_by_week_tests": interaction_models,
        "method": (
            "The weekly panel includes every assigned customer in each week, including zero "
            "outcomes. Treatment-by-categorical-week regressions use customer-clustered "
            "robust standard errors to account for repeated observations."
        ),
    }


def _write_business_answers(
    project_root: Path,
    question_results: dict[str, pd.DataFrame],
    pandas_checks: list[dict[str, Any]],
    cleaning_audit: dict[str, Any],
) -> list[dict[str, Any]]:
    metadata = {
        "1": (
            "Count cleaned delivered orders across the full cleaned 16-week dataset.",
            "delivered orders",
            "Count rows in the Phase 2 analysis-ready delivered dataset; duplicate policy is already applied.",
        ),
        "2": (
            "Rank cities by net GMV since launch (gross GMV minus reconciled refunded GMV).",
            "INR",
            "Aggregate post-launch delivered orders by standardized city; aggregate matching valid refunds by original order before joining.",
        ),
        "3": (
            "Night orders as a percentage of all delivered orders since launch.",
            "percent of delivered orders",
            "Night is the Phase 2 local-IST classification 00:00 inclusive through 04:00 exclusive.",
        ),
        "4": (
            "Night and day AOV using gross GMV.",
            "INR per order",
            "Gross GMV divided by delivered order count in each daypart; refunds do not alter this gross AOV definition.",
        ),
        "5": (
            "On-time delivery percentage separately for night and day.",
            "percent of delivered orders",
            "An order is on time when delivered_minutes is no greater than promised_minutes.",
        ),
        "6": (
            "Contribution margin per order for night and day.",
            "INR per order",
            "Supplied revenue formula less rider, packaging, and allocated eligible store-night costs; refund sensitivity is reported separately.",
        ),
        "7": (
            "City with the most negative contribution margin per night order.",
            "city and INR per night order",
            "Rank city-level night contribution margin per night order ascending using the base formula.",
        ),
        "8": (
            "Night repeat rate among customers with at least one night order.",
            "percent of night customers",
            "Customers with two or more post-launch night orders divided by customers with at least one.",
        ),
        "9": (
            "Refunded GMV divided by GMV for night and day.",
            "percent of GMV",
            "Refunds are attributed to the original order by the documented -R relationship and classified by the original order's IST timestamp.",
        ),
        "10": (
            "Number of duplicate order rows removed.",
            "rows",
            "Use cleaning-audit accounting and report exact duplicate copies separately from verified equivalent repeated-ID copies.",
        ),
        "11": (
            "Raw rows with timestamps explicitly marked UTC.",
            "rows",
            "Count only explicit UTC suffixes in the unmodified raw created_at text.",
        ),
        "12": (
            "Night orders per assigned user by experiment group and free-delivery percentage lift.",
            "night orders per assigned user; percent lift",
            "Use every assigned customer in each group as the denominator; lift is (free-delivery rate / control rate - 1) × 100.",
        ),
    }
    validations_by_question: dict[str, list[str]] = {}
    for item in pandas_checks:
        match = re.match(r"Q(\d+)", item["name"])
        if match:
            validations_by_question.setdefault(match.group(1), []).append(item["name"])
    answers: list[dict[str, Any]] = []
    q12_rows = question_results["12"].set_index("experiment_group")
    q12_free = float(q12_rows.loc["free_delivery", "night_orders_per_assigned_user"])
    q12_control = float(q12_rows.loc["control", "night_orders_per_assigned_user"])
    q12_lift = (q12_free / q12_control - 1) * 100 if q12_control else None
    q10_expected = (
        cleaning_audit["rows_removed_by_transformation"]["exact_duplicate_extra_copies_removed"]
        + cleaning_audit["rows_removed_by_transformation"]["equivalent_duplicate_extra_rows_collapsed"]
    )

    for number in map(str, range(1, 13)):
        frame = question_results[number]
        result: Any = _records(frame)
        if number == "1":
            result = int(frame.iloc[0]["delivered_order_count"])
        elif number == "10":
            result = {
                **_records(frame)[0],
                "total_verified_duplicate_extra_rows_removed": int(q10_expected),
            }
        elif number == "12":
            result = {
                "groups": _records(frame),
                "free_delivery_rate": q12_free,
                "control_rate": q12_control,
                "percentage_lift": q12_lift,
            }
        question, unit, notes = metadata[number]
        checks = validations_by_question.get(number, [])
        if number == "12":
            answer_text = (
                f"free_delivery={q12_free:.6f}; control={q12_control:.6f}; "
                f"lift={q12_lift:.2f}%"
            )
        elif number in {"1", "10", "11"}:
            answer_text = json.dumps(_clean_json_value(result), ensure_ascii=False)
        else:
            answer_text = json.dumps(_clean_json_value(result), ensure_ascii=False)
        answers.append(
            {
                "question_number": int(number),
                "business_question": question,
                "answer": answer_text,
                "result": _clean_json_value(result),
                "sql_query": _read_marked_queries(
                    project_root / "sql" / "03_business_questions.sql",
                    r"^-- Q(\d+):[^\r\n]*",
                )[number],
                "unit": unit,
                "calculation_notes": notes,
                "validation_check": "; ".join(checks),
            }
        )
    outputs = project_root / "outputs"
    pd.DataFrame(
        [
            {key: value for key, value in item.items() if key != "result"}
            for item in answers
        ]
    ).to_csv(outputs / "business_answers.csv", index=False)
    (outputs / "business_answers.json").write_text(
        json.dumps(_clean_json_value(answers), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return answers


def run_analysis(project_root: str | Path | None = None) -> dict[str, Any]:
    """Run SQL/Pandas validation, business questions, unit economics, and experiment tests."""
    root = Path(project_root).resolve() if project_root else Path(__file__).resolve().parents[1]
    required_paths = [
        root / "data" / "processed" / "orders_cleaned.parquet",
        root / "data" / "processed" / "refunds_cleaned.parquet",
        root / "data" / "processed" / "orders_delivered.parquet",
        root / "outputs" / "cleaning_audit.json",
        root / "data" / "raw" / "orders.csv",
        root / "data" / "raw" / "cost_sheet.json",
        root / "outputs" / "data_audit_summary.json",
    ]
    missing = [str(path) for path in required_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError("Required analysis inputs are missing: " + ", ".join(missing))

    outputs = root / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(database=":memory:")
    try:
        create_views = (root / "sql" / "01_create_views.sql").read_text(encoding="utf-8")
        escaped_root = root.as_posix().replace("'", "''")
        connection.execute(create_views.replace("__PROJECT_ROOT__", escaped_root))
        connection.execute((root / "sql" / "04_unit_economics.sql").read_text(encoding="utf-8"))
        connection.execute((root / "sql" / "05_experiment_analysis.sql").read_text(encoding="utf-8"))

        quality_results, quality_checks = _run_quality_checks(connection, root)
        question_queries = _read_marked_queries(
            root / "sql" / "03_business_questions.sql",
            r"^-- Q(\d+):[^\r\n]*",
        )
        question_results = {
            number: _fetch_frame(connection, query)
            for number, query in question_queries.items()
        }
        if set(question_results) != set(map(str, range(1, 13))):
            raise ValueError("Business SQL must contain exactly the 12 requested questions.")

        panel = _fetch_frame(connection, "SELECT * FROM experiment_user_outcomes")
        weekly = _fetch_frame(connection, "SELECT * FROM experiment_weekly_user_outcomes")
        comparisons, pandas_post, city_economics, store_cost_summary = _validate_with_pandas(
            root, question_results, panel
        )
        pandas_failures = [item for item in comparisons if not item["passed"]]
        if pandas_failures:
            names = ", ".join(item["name"] for item in pandas_failures)
            raise ValueError(f"SQL/Pandas analytical validation failed: {names}")

        cleaning_audit = json.loads((outputs / "cleaning_audit.json").read_text(encoding="utf-8"))
        answers = _write_business_answers(root, question_results, comparisons, cleaning_audit)

        daypart_economics = _fetch_frame(
            connection,
            "SELECT * FROM unit_econ_daypart ORDER BY daypart",
        )
        city_econ_sql = _fetch_frame(
            connection,
            "SELECT * FROM unit_econ_city_daypart ORDER BY city, daypart",
        )
        city_total_economics = _fetch_frame(
            connection,
            "SELECT * FROM unit_econ_city_total ORDER BY city",
        )
        hour_economics = _fetch_frame(
            connection,
            "SELECT * FROM unit_econ_hour_band ORDER BY hour_band",
        )
        city_pandas = city_economics.set_index(["city", "daypart"])
        for _, sql_row in city_econ_sql.iterrows():
            key = (sql_row["city"], sql_row["daypart"])
            for field in (
                "order_count",
                "contribution_margin",
                "contribution_margin_per_order",
                "contribution_margin_after_refund_sensitivity",
                "contribution_margin_after_refund_sensitivity_per_order",
            ):
                _add_comparison(
                    comparisons,
                    f"City/daypart economics {key} {field}",
                    sql_row[field],
                    city_pandas.loc[key, field],
                    exact=field == "order_count",
                )

        city_total_pandas = pandas_post.groupby("city_standardized").agg(
            order_count=("order_id", "size"),
            contribution_margin=("contribution_margin", "sum"),
            contribution_margin_after_refund_sensitivity=(
                "contribution_margin_after_refund_sensitivity",
                "sum",
            ),
        )
        city_total_pandas["contribution_margin_per_order"] = (
            city_total_pandas["contribution_margin"] / city_total_pandas["order_count"]
        )
        city_total_pandas["contribution_margin_after_refund_sensitivity_per_order"] = (
            city_total_pandas["contribution_margin_after_refund_sensitivity"]
            / city_total_pandas["order_count"]
        )
        for _, sql_row in city_total_economics.iterrows():
            for field in (
                "order_count",
                "contribution_margin",
                "contribution_margin_per_order",
                "contribution_margin_after_refund_sensitivity",
                "contribution_margin_after_refund_sensitivity_per_order",
            ):
                _add_comparison(
                    comparisons,
                    f"City total economics {sql_row['city']} {field}",
                    sql_row[field],
                    city_total_pandas.loc[sql_row["city"], field],
                    exact=field == "order_count",
                )

        hour_pandas = pandas_post.groupby(["hour_band", "daypart"]).agg(
            order_count=("order_id", "size"),
            contribution_margin=("contribution_margin", "sum"),
            contribution_margin_after_refund_sensitivity=(
                "contribution_margin_after_refund_sensitivity",
                "sum",
            ),
        )
        hour_pandas["contribution_margin_per_order"] = (
            hour_pandas["contribution_margin"] / hour_pandas["order_count"]
        )
        hour_pandas["contribution_margin_after_refund_sensitivity_per_order"] = (
            hour_pandas["contribution_margin_after_refund_sensitivity"]
            / hour_pandas["order_count"]
        )
        for _, sql_row in hour_economics.iterrows():
            key = (sql_row["hour_band"], sql_row["daypart"])
            for field in (
                "order_count",
                "contribution_margin",
                "contribution_margin_per_order",
                "contribution_margin_after_refund_sensitivity",
                "contribution_margin_after_refund_sensitivity_per_order",
            ):
                _add_comparison(
                    comparisons,
                    f"Hour-band economics {key} {field}",
                    sql_row[field],
                    hour_pandas.loc[key, field],
                    exact=field == "order_count",
                )
        econ_output = pd.concat(
            [
                daypart_economics.assign(breakdown_type="daypart").rename(
                    columns={"daypart": "dimension"}
                ),
                city_total_economics.assign(breakdown_type="city_total").rename(
                    columns={"city": "dimension"}
                ),
                city_econ_sql.assign(breakdown_type="city").rename(
                    columns={"city": "dimension"}
                ),
                hour_economics.assign(breakdown_type="hour").rename(
                    columns={"hour_band": "dimension"}
                ),
            ],
            ignore_index=True,
            sort=False,
        )
        econ_output.to_csv(outputs / "unit_economics.csv", index=False)

        randomization = _randomization_checks(panel)
        experiment_outcomes = _experiment_outcomes(panel)
        novelty = _weekly_novelty(weekly)
        experiment_results = {
            "population": {
                "assigned_users": int(panel["customer_id"].nunique()),
                "treatment_users": int((panel["experiment_group"] == "free_delivery").sum()),
                "control_users": int((panel["experiment_group"] == "control").sum()),
                "weekly_panel_rows": int(len(weekly)),
                "weeks": sorted(int(value) for value in weekly["week_index"].unique()),
            },
            "randomization_checks": randomization,
            "outcomes": experiment_outcomes,
            "novelty_effect": novelty,
            "business_significance": (
                "Report effect sizes in their natural units alongside statistical tests. "
                "No pre-specified minimum economically meaningful effect or contribution "
                "margin hurdle was supplied, so statistical significance is not treated as "
                "proof of business significance."
            ),
        }
        (outputs / "experiment_results.json").write_text(
            json.dumps(_clean_json_value(experiment_results), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        sql_store_cost = _fetch_frame(
            connection,
            "SELECT * FROM store_night_cost_totals",
        ).iloc[0].to_dict()
        sql_econ_total = _fetch_frame(
            connection,
            "SELECT SUM(allocated_night_store_cost) AS allocated_cost FROM order_unit_economics",
        ).iloc[0]["allocated_cost"]
        _add_comparison(
            comparisons,
            "Eligible store-night fixed cost fully allocated",
            sql_store_cost["total_fixed_cost"],
            store_cost_summary["allocated_fixed_cost_inr"],
        )
        _add_comparison(
            comparisons,
            "SQL and Pandas zero-order store-night counts",
            sql_store_cost["zero_order_store_night_count"],
            store_cost_summary["zero_order_store_night_count"],
            exact=True,
        )
        _add_comparison(
            comparisons,
            "SQL and Pandas night store-night allocated cost",
            sql_econ_total if sql_econ_total is not None else 0,
            float(pandas_post["allocated_night_store_cost"].sum()),
        )
        if any(not item["passed"] for item in comparisons):
            raise ValueError("A post-analysis store-night allocation validation failed.")

        audit_json = json.loads((outputs / "cleaning_audit.json").read_text(encoding="utf-8"))
        current_hashes = {
            name: _sha256(root / "data" / "raw" / name)
            for name in audit_json["raw_file_sha256"]
        }
        raw_hash_results = {
            name: {
                "expected_sha256": expected,
                "current_sha256": current_hashes[name],
                "unchanged": current_hashes[name] == expected,
            }
            for name, expected in audit_json["raw_file_sha256"].items()
        }

        validation = {
            "quality_checks": quality_checks,
            "sql_vs_pandas_comparisons": comparisons,
            "all_sql_vs_pandas_comparisons_passed": all(
                item["passed"] for item in comparisons
            ),
            "row_counts": {
                "orders_cleaned": int(quality_results["duplicate_removal_audit"].iloc[0]["cleaned_rows"]),
                "orders_delivered_all_weeks": int(question_results["1"].iloc[0]["delivered_order_count"]),
                "orders_delivered_since_launch": int(question_results["3"].iloc[0]["delivered_order_count"]),
                "refund_transactions": int(quality_results["refund_integrity"].iloc[0]["refund_rows"]),
                "assigned_users": int(panel["customer_id"].nunique()),
            },
            "raw_file_sha256_unchanged_vs_phase_one_audit": raw_hash_results,
            "all_raw_hashes_unchanged": all(
                item["unchanged"] for item in raw_hash_results.values()
            ),
            "store_night_cost_allocation": {
                "sql": _clean_json_value(sql_store_cost),
                "pandas": store_cost_summary,
                "allocation_method": (
                    "Allocate each active store-night's configured fixed cost evenly across its night orders. "
                    "Any zero-order store-night cost is pooled and spread evenly across all "
                    "post-launch night orders. This preserves the full fixed-cost total and "
                    "does not omit zero-order nights."
                ),
                "sql_allocated_cost_total": _clean_json_value(sql_econ_total),
            },
            "refund_treatment": {
                "primary_case": (
                    "Use the configured gross margin × (GMV - discount) + delivery fee without "
                    "a refund adjustment."
                ),
                "sensitivity": (
                    "Subtract the configured gross margin × refunded GMV from the primary contribution margin. This is "
                    "a transparent sensitivity, not a replacement for the supplied formula; "
                    "refund effects on discounts, delivery fees, and other costs are unspecified."
                ),
                "total_valid_refunded_gmv_inr": float(
                    quality_results["refund_integrity"].iloc[0]["total_refunded_gmv"]
                ),
            },
            "timestamp_cutoff_validation": {
                "launch_inclusive_ist": "2026-09-28 00:00:00+05:30",
                "night_interval_ist": "[00:00, 04:00)",
                "local_timestamp_classification_mismatches": int(
                    quality_results["local_night_classification"].iloc[0]["mismatch_rows"]
                ),
            },
            "city_economics_pandas_validation_rows": len(city_economics),
            "business_questions_answered": len(answers),
        }
        (outputs / "analytical_validation.json").write_text(
            json.dumps(_clean_json_value(validation), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        if not validation["all_raw_hashes_unchanged"]:
            raise ValueError("At least one raw-file SHA-256 differs from the Phase 1 audit.")
        return {
            "business_answers": answers,
            "validation": validation,
            "experiment_results": experiment_results,
            "unit_economics": econ_output,
        }
    finally:
        connection.close()


if __name__ == "__main__":
    results = run_analysis()
    print(
        f"Completed {len(results['business_answers'])} business questions; "
        f"{len(results['validation']['sql_vs_pandas_comparisons'])} independent checks passed."
    )
