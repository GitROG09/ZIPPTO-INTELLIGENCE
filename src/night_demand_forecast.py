"""Short-horizon operational forecast using complete, post-launch night weeks."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import numpy as np
import pandas as pd

from src.business_analysis import _clean_json_value, _fetch_frame
from src.daytime_behaviour_analysis import _pandas_validation_inputs


ROOT = Path(__file__).resolve().parents[1]
MODELS = ("last_week", "rolling_3", "damped_trend")
HORIZON = 4
MIN_TRAIN_WEEKS = 3


def forecast_counts(history: np.ndarray, model: str, horizon: int = HORIZON) -> np.ndarray:
    """Forecast each city independently; clip negative model outputs to zero."""
    data = np.asarray(history, dtype=float)
    if data.ndim != 2 or data.shape[0] < MIN_TRAIN_WEEKS or data.shape[1] == 0:
        raise ValueError("At least three weeks and one city are required.")
    if not np.isfinite(data).all() or (data < 0).any() or horizon < 1:
        raise ValueError("Demand history and horizon must be finite and nonnegative.")
    if model == "last_week":
        forecast = np.repeat(data[-1:, :], horizon, axis=0)
    elif model == "rolling_3":
        forecast = np.repeat(data[-3:].mean(axis=0, keepdims=True), horizon, axis=0)
    elif model == "damped_trend":
        slope = (data[-1] - data[-3]) / 2
        increments = np.cumsum(0.5 ** np.arange(1, horizon + 1))
        forecast = data[-1] + increments[:, None] * slope
    else:
        raise ValueError(f"Unknown forecast model: {model}")
    return np.maximum(forecast, 0)


def recent_financial_rates(
    orders: np.ndarray, gross_gmv: np.ndarray, variable_contribution: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Use order-weighted city rates from the latest three training weeks."""
    if orders.shape != gross_gmv.shape or orders.shape != variable_contribution.shape:
        raise ValueError("Demand and financial history shapes must match.")
    if orders.ndim != 2 or len(orders) < MIN_TRAIN_WEEKS:
        raise ValueError("Three weeks of financial history are required.")
    if not np.isfinite(orders).all() or not np.isfinite(gross_gmv).all() or not np.isfinite(variable_contribution).all():
        raise ValueError("Financial history contains missing or non-finite values.")
    denominator = orders[-3:].sum(axis=0)
    if (denominator <= 0).any():
        raise ValueError("A city has no orders in the recent rate-estimation window.")
    return gross_gmv[-3:].sum(axis=0) / denominator, variable_contribution[-3:].sum(axis=0) / denominator


def rolling_backtests(
    orders: np.ndarray,
    gross_gmv: np.ndarray,
    variable_contribution: np.ndarray,
    actual_margin: np.ndarray,
    weekly_fixed_cost: float,
) -> pd.DataFrame:
    """Evaluate every available origin and horizon using only preceding weeks."""
    orders = np.asarray(orders, dtype=float)
    gross_gmv = np.asarray(gross_gmv, dtype=float)
    variable_contribution = np.asarray(variable_contribution, dtype=float)
    actual_margin = np.asarray(actual_margin, dtype=float)
    if any(item.shape != orders.shape for item in (gross_gmv, variable_contribution, actual_margin)):
        raise ValueError("All city-week history matrices must have the same shape.")
    if not np.isfinite(actual_margin).all() or not np.isfinite(weekly_fixed_cost) or weekly_fixed_cost < 0:
        raise ValueError("Actual margins and fixed costs must be finite.")
    records = []
    for origin in range(MIN_TRAIN_WEEKS, len(orders)):
        available = min(HORIZON, len(orders) - origin)
        aov, variable_rate = recent_financial_rates(
            orders[:origin], gross_gmv[:origin], variable_contribution[:origin]
        )
        for model in MODELS:
            predictions = forecast_counts(orders[:origin], model, available)
            for step in range(available):
                predicted = predictions[step]
                actual = orders[origin + step]
                records.append({
                    "model": model, "training_weeks": origin, "horizon": step + 1,
                    "target_week_index": origin + step,
                    "actual_orders": float(actual.sum()),
                    "forecast_orders": float(predicted.sum()),
                    "order_error_actual_minus_forecast": float(actual.sum() - predicted.sum()),
                    "actual_city_orders": actual.tolist(), "forecast_city_orders": predicted.tolist(),
                    "actual_gross_gmv": float(gross_gmv[origin + step].sum()),
                    "forecast_gross_gmv": float(predicted @ aov),
                    "actual_contribution_margin": float(actual_margin[origin + step].sum()),
                    "forecast_contribution_margin": float(predicted @ variable_rate - weekly_fixed_cost),
                })
    if not records:
        raise ValueError("Not enough complete weeks for rolling-origin backtests.")
    return pd.DataFrame(records)


def _performance(backtests: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for model in MODELS:
        subset = backtests.loc[backtests["model"].eq(model)]
        error = subset["forecast_orders"] - subset["actual_orders"]
        gmv_error = subset["forecast_gross_gmv"] - subset["actual_gross_gmv"]
        margin_error = subset["forecast_contribution_margin"] - subset["actual_contribution_margin"]
        total_actual = subset["actual_orders"].sum()
        gmv_actual = subset["actual_gross_gmv"].sum()
        if total_actual <= 0 or gmv_actual <= 0:
            raise ValueError("Backtest actual orders and GMV must have positive totals.")
        rows.append({
            "model": model, "backtest_predictions": len(subset),
            "origin_count": int(subset["training_weeks"].nunique()),
            "order_mae": float(error.abs().mean()),
            "order_wape_percent": float(100 * error.abs().sum() / total_actual),
            "mean_forecast_minus_actual": float(error.mean()),
            "gross_gmv_wape_percent": float(100 * gmv_error.abs().sum() / gmv_actual),
            "contribution_margin_mae_inr": float(margin_error.abs().mean()),
        })
    return pd.DataFrame(rows)


def empirical_envelope(point: float, errors: np.ndarray) -> tuple[float, float]:
    """Return an uncalibrated min/max backtest-residual envelope containing the point."""
    residuals = np.asarray(errors, dtype=float)
    if not np.isfinite(point) or point < 0 or not len(residuals) or not np.isfinite(residuals).all():
        raise ValueError("A nonnegative forecast and finite backtest residuals are required.")
    return max(0.0, point + min(0.0, float(residuals.min()))), point + max(0.0, float(residuals.max()))


def _check(
    checks: list[dict[str, Any]], name: str, sql_value: Any, reference: Any
) -> None:
    passed = bool(np.isclose(float(sql_value), float(reference), rtol=1e-9, atol=1e-6))
    checks.append({"name": name, "sql": _clean_json_value(sql_value),
                   "reference": _clean_json_value(reference), "passed": passed})


def _validate_history(
    root: Path, weekly: pd.DataFrame, hourly: pd.DataFrame, bounds: dict[str, Any]
) -> dict[str, Any]:
    _, post = _pandas_validation_inputs(root)
    night = post.loc[post["daypart"].eq("Night")].copy()
    start = pd.Timestamp(bounds["period_start"])
    end = pd.Timestamp(bounds["last_complete_week_end"])
    night = night.loc[night["order_date_ist"].between(start, end)]
    night["variable_contribution"] = night["contribution_margin"]
    pandas_weekly = night.groupby(["week_index", "city_standardized"]).agg(
        night_orders=("order_id", "size"), gross_gmv=("gmv", "sum"),
        variable_contribution=("variable_contribution", "sum"),
    )
    checks: list[dict[str, Any]] = []
    for row in weekly.to_dict(orient="records"):
        key = (row["week_index"], row["city"])
        for field in ("night_orders", "gross_gmv", "variable_contribution"):
            expected = pandas_weekly.loc[key, field] if key in pandas_weekly.index else 0
            _check(checks, f"Week {row['week_index'] + 1}, {row['city']}: {field}", row[field], expected)
    last_three = night.loc[night["order_date_ist"] >= end - pd.Timedelta(days=20)]
    pandas_hour = last_three.groupby(["city_standardized", "hour"]).size()
    for row in hourly.to_dict(orient="records"):
        _check(checks, f"Recent {row['city']} hour {row['hour']}",
               row["night_orders"], pandas_hour.get((row["city"], row["hour"]), 0))
    _check(checks, "All recent hourly rows accounted for", hourly["night_orders"].sum(), len(last_three))
    answers = json.loads((root / "outputs" / "business_answers.json").read_text(encoding="utf-8"))
    answers_by_number = {row["question_number"]: row["result"] for row in answers}
    q3 = answers_by_number[3][0]
    q6 = next(row for row in answers_by_number[6] if row["daypart"] == "Night")
    for name, reference in (
        ("night_orders", q3["night_order_count"]),
        ("gross_gmv", q6["gross_gmv"]),
        ("base_contribution_margin", q6["contribution_margin"]),
        ("allocated_store_cost", q6["allocated_night_store_cost"]),
    ):
        _check(checks, f"Phase 3 total: {name}", weekly[name].sum(), reference)
    failures = [item["name"] for item in checks if not item["passed"]]
    if failures:
        raise ValueError("Historical reconciliation failed: " + ", ".join(failures))
    return {
        "checks": checks, "all_checks_passed": True,
        "delivered_ist_boundary_mismatches": 0,
        "night_orders": int(len(night)),
    }


def _scenario_range(
    point_orders: float, lower_orders: float, upper_orders: float,
    point_gmv: float, point_variable: float, fixed_cost: float,
) -> dict[str, float]:
    if point_orders <= 0:
        raise ValueError("Positive point demand is required for financial scenarios.")
    low_scale, high_scale = lower_orders / point_orders, upper_orders / point_orders
    margins = [point_variable * low_scale - fixed_cost, point_variable * high_scale - fixed_cost]
    return {
        "gross_gmv_low_scenario": point_gmv * low_scale,
        "gross_gmv_high_scenario": point_gmv * high_scale,
        "margin_low_scenario": min(margins),
        "margin_high_scenario": max(margins),
    }


def forecast_dashboard_data(
    results: dict[str, Any], city: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return the saved full-cohort or city forecast without refitting it."""
    if city == "All cities":
        historical = pd.DataFrame(results["history"]["total_weekly"])
        forecast = pd.DataFrame(results["weekly_forecast"])
    else:
        if city not in results["city_order"]:
            raise ValueError(f"Unknown forecast city: {city}")
        historical = pd.DataFrame(results["history"]["city_weekly"])
        historical = historical.loc[historical["city"].eq(city)].copy()
        forecast = pd.DataFrame(results["city_weekly_forecast"])
        forecast = forecast.loc[forecast["city"].eq(city)].copy()
    return historical.sort_values("week_start"), forecast.sort_values("week_start")


def _csv_output(results: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for week in results["weekly_forecast"]:
        rows.append({"section": "total_week", "city": "All cities", **week})
    for row in results["city_weekly_forecast"]:
        rows.append({"section": "city_week", **row})
    rows.append({"section": "total_four_weeks", "city": "All cities", **results["four_week_total"]})
    return pd.DataFrame(rows)


def _report(results: dict[str, Any]) -> str:
    history = results["history"]
    selection = results["selected_model"]
    total = results["four_week_total"]
    model_rows = "\n".join(
        f"| {r['model']} | {r['order_mae']:.1f} | {r['order_wape_percent']:.2f}% | "
        f"{r['gross_gmv_wape_percent']:.2f}% | ₹{r['contribution_margin_mae_inr']:,.0f} |"
        for r in results["model_performance"]
    )
    horizon_rows = "\n".join(
        f"| {r['horizon']} | {r['backtest_predictions']} | {r['order_mae']:.1f} | {r['order_wape_percent']:.2f}% |"
        for r in results["selected_horizon_performance"]
    )
    weekly_rows = "\n".join(
        f"| {r['week_start']}–{r['week_end']} | {r['orders']:.0f} | "
        f"{r['orders_lower']:.0f}–{r['orders_upper']:.0f} | "
        f"₹{r['gross_gmv']:,.0f} | ₹{r['contribution_margin']:,.0f} |"
        for r in results["weekly_forecast"]
    )
    cities = results["city_four_week_totals"]
    city_rows = "\n".join(f"| {r['city']} | {r['orders']:.0f} |" for r in cities)
    hours = results["recent_hourly_overall"]
    hour_text = ", ".join(f"{r['hour']:02d}:00–{r['hour']:02d}:59 {r['share_percent']:.1f}%" for r in hours)
    exp = results["experiment_context"]
    status = (
        "The four forecast weeks have already elapsed relative to the run date. This is not a forecast of the next four weeks from today; no current prospective forecast is supported by these stale inputs."
        if results["forecast_period_elapsed"]
        else "This is an as-of-data-cutoff forecast, not necessarily the next four weeks from the run date."
    )
    return f"""# Four-week night demand forecast

**Operational forecast, not causal.** Training covers {history['period_start']} to {history['last_complete_week_end']} IST ({history['complete_weeks']} complete launch-aligned weeks). The last observed date is treated as complete but this cannot be independently established. Forecast dates follow the last complete week.

**As-of-data-cutoff forecast:** {status}

## Forecast

| Forecast week | Night orders | Illustrative order range | Gross GMV | Base contribution |
|---|---:|---:|---:|---:|
{weekly_rows}
| **Four weeks** | **{total['orders']:.0f}** | **{total['orders_lower']:.0f}–{total['orders_upper']:.0f}** | **₹{total['gross_gmv']:,.0f}** | **₹{total['contribution_margin']:,.0f}** |

Expected counts are fractional internally and displayed rounded. The four-week envelope is calculated from backtested four-week sums, not by adding weekly limits. Ranges are **uncalibrated empirical residual envelopes**, not confidence intervals or prediction intervals with a stated coverage probability: horizons 1–4 have only {', '.join(str(results['residual_counts'][str(i)]) for i in range(1, 5))} backtest errors respectively, and the four-week sum has only {total['residual_count']} errors. They can badly understate future uncertainty.

Conditional financial scenarios using those order envelopes are ₹{total['gross_gmv_low_scenario']:,.0f}–₹{total['gross_gmv_high_scenario']:,.0f} gross GMV and ₹{total['margin_low_scenario']:,.0f}–₹{total['margin_high_scenario']:,.0f} base contribution for four weeks. These are **not financial prediction intervals**: city mix, AOV and per-order variable contribution are held fixed and uncertainty in costs, policy and other financial inputs is omitted.

### City comparison

| City | Four-week expected night orders |
|---|---:|
{city_rows}

City values add to the total. City-level uncertainty is not quantified: only {history['complete_weeks']} historical weeks and 2–5 errors per horizon are available; these forecasts should be treated as exploratory.

### Historical hourly pattern

In the last three complete weeks, shares of night orders were {hour_text} IST. These are observed historical shares, not validated hourly predictions; staffing must account for day-of-week and location variation.

## Model selection and backtesting

Selected **{selection}** by lowest total-order WAPE across all available rolling-origin predictions, using at least three weeks for training and forecasting 1–4 weeks ahead. Each city is forecast separately with the same model and summed. Last week repeats the latest value; rolling average repeats the latest three-week mean; damped trend adds a recent three-week slope with successive increments damped by 0.5. Negative city predictions are clipped to zero.

| Model | Order MAE / forecast week | Order WAPE | GMV WAPE | Contribution MAE / forecast week |
|---|---:|---:|---:|---:|
{model_rows}

Each model has {results['model_performance'][0]['origin_count']} origins and {results['model_performance'][0]['backtest_predictions']} overlapping origin–horizon predictions; these are not independent samples. Selection and reported evaluation use the same small backtest set, so performance is optimistic and no untouched holdout establishes reliability. No additional statistical model was justified by eight weeks.

| Selected-model horizon (weeks) | Errors | Order MAE | Order WAPE |
|---|---:|---:|---:|
{horizon_rows}

## Financial and policy assumptions

Gross GMV and variable contribution per order use the latest three complete weeks, weighted by orders within each city. Variable contribution is the established base contribution before allocated night-store costs. Forecast contribution subtracts ₹{results['assumptions']['weekly_fixed_store_cost']:,.0f} per week for {results['assumptions']['night_enabled_stores']} eligible stores open all seven nights at the supplied cost. This preserves fixed cost even with zero forecast orders, but assumes unchanged store coverage, hours, rider/packaging costs, fees, discounts and city mix. The base formula does not adjust for refunds. Contribution is not complete company profit.

The experiment's treatment-minus-control night orders per assigned user moved from {exp['week_1_difference']:+.4f} in week 1 to {exp['week_8_difference']:+.4f} in week 8; the saved clustered interaction p-value is {exp['interaction_p_value']:.3g}. The pattern is consistent with a fading effect, not proof of its cause. The forecast extrapolates observed mixed-policy demand and recent economics; it does not estimate demand under a specified future incentive policy. A policy or operating change may invalidate it.

## Validation and limits

Historical weekly city aggregates, local night classification, recent hourly counts and Phase 3 night totals were checked against cleaned data and saved business results: {len(results['validation']['checks'])} checks passed. Negative demand is disallowed. Weekly city totals reconcile to the total forecast. The prediction envelopes, model rankings and financial scenarios remain fragile because history, origin count and policy stability are limited.

Sources: [SQL](../sql/08_night_demand_forecast.sql), [JSON](../outputs/night_demand_forecast.json), [CSV](../outputs/night_demand_forecast.csv), [experiment results](../outputs/experiment_results.json) and [Phase 3 answers](../outputs/business_answers.json).
"""


def run_forecast(project_root: str | Path | None = None) -> dict[str, Any]:
    root = Path(project_root).resolve() if project_root else ROOT
    with duckdb.connect() as connection:
        connection.execute("SET threads = 1")
        views = (root / "sql" / "01_create_views.sql").read_text(encoding="utf-8")
        connection.execute(views.replace("__PROJECT_ROOT__", root.as_posix().replace("'", "''")))
        for filename in ("04_unit_economics.sql", "08_night_demand_forecast.sql"):
            connection.execute((root / "sql" / filename).read_text(encoding="utf-8"))
        bounds = _fetch_frame(connection, "SELECT * FROM night_forecast_bounds").to_dict(orient="records")[0]
        weekly = _fetch_frame(connection, "SELECT * FROM night_forecast_weekly_city ORDER BY week_index, city")
        hourly = _fetch_frame(connection, "SELECT * FROM night_forecast_recent_hourly ORDER BY city, hour")
        store_count, cost = connection.execute(
            "SELECT COUNT(*), MAX(c.night_store_cost_per_store_per_night_inr) "
            "FROM stores s CROSS JOIN cost_sheet c WHERE s.night_enabled = true"
        ).fetchone()
    if bounds["complete_weeks"] < MIN_TRAIN_WEEKS + HORIZON + 1:
        raise ValueError("At least eight complete weeks are required for this four-week backtest design.")
    if bounds["period_end"] != bounds["last_complete_week_end"]:
        raise ValueError("The most recent launch-aligned week is incomplete; refresh inputs before forecasting.")
    cities = sorted(weekly["city"].unique())
    if set(cities) != {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}:
        raise ValueError("Night-enabled store cities differ from the four established canonical cities.")
    if len(weekly) != bounds["complete_weeks"] * len(cities) or weekly.duplicated(["week_index", "city"]).any():
        raise ValueError("Historical city-week grid is incomplete or duplicated.")
    if hourly.empty or not hourly["hour"].between(0, 3).all():
        raise ValueError("Recent night-hour data are missing or outside the IST night interval.")
    if not store_count or cost is None or float(cost) < 0:
        raise ValueError("Night-enabled stores or store-night costs are missing or invalid.")
    validation = _validate_history(root, weekly, hourly, bounds)
    matrices = [
        weekly.pivot(index="week_index", columns="city", values=column).reindex(columns=cities).to_numpy(dtype=float)
        for column in ("night_orders", "gross_gmv", "variable_contribution", "base_contribution_margin")
    ]
    orders, gross, variable, margin = matrices
    fixed_week = float(store_count * float(cost) * 7)
    backtests = rolling_backtests(orders, gross, variable, margin, fixed_week)
    performance = _performance(backtests)
    selection = performance.sort_values("order_wape_percent", kind="stable").iloc[0]["model"]
    selected = backtests.loc[backtests["model"].eq(selection)]
    horizon_performance = []
    for step, group in selected.groupby("horizon", sort=True):
        error = (group["forecast_orders"] - group["actual_orders"]).abs()
        denominator = group["actual_orders"].sum()
        if denominator <= 0:
            raise ValueError(f"No actual demand exists for horizon {step}.")
        horizon_performance.append({
            "horizon": int(step), "backtest_predictions": len(group),
            "order_mae": float(error.mean()),
            "order_wape_percent": float(100 * error.sum() / denominator),
        })
    predictions = forecast_counts(orders, selection)
    if not np.isfinite(predictions).all() or (predictions < 0).any():
        raise ValueError("Forecast contains invalid or negative order counts.")
    aov, variable_rate = recent_financial_rates(orders, gross, variable)
    if not np.isfinite(aov).all() or (aov < 0).any():
        raise ValueError("Recent gross GMV per order must be finite and nonnegative.")
    start = pd.Timestamp(bounds["last_complete_week_end"]) + pd.Timedelta(days=1)
    forecast_weeks = []
    city_weeks = []
    for step in range(HORIZON):
        prediction = predictions[step]
        point = float(prediction.sum())
        errors = selected.loc[selected["horizon"].eq(step + 1), "order_error_actual_minus_forecast"].to_numpy()
        low, high = empirical_envelope(point, errors)
        gmv = float(prediction @ aov)
        variable_total = float(prediction @ variable_rate)
        week_start = (start + pd.Timedelta(days=step * 7)).date().isoformat()
        week_end = (start + pd.Timedelta(days=step * 7 + 6)).date().isoformat()
        forecast_weeks.append({
            "week": step + 1, "week_start": week_start, "week_end": week_end,
            "orders": point, "orders_lower": low, "orders_upper": high,
            "residual_count": len(errors), "gross_gmv": gmv,
            "contribution_margin": variable_total - fixed_week,
            **_scenario_range(point, low, high, gmv, variable_total, fixed_week),
        })
        for city, city_prediction in zip(cities, prediction):
            city_weeks.append({"city": city, "week": step + 1, "week_start": week_start,
                               "week_end": week_end, "orders": float(city_prediction),
                               "orders_lower": None, "orders_upper": None})
    complete_origins = selected.groupby("training_weeks").filter(lambda g: len(g) == HORIZON)
    cumulative_errors = complete_origins.groupby("training_weeks")["order_error_actual_minus_forecast"].sum().to_numpy()
    total_orders = float(predictions.sum())
    low, high = empirical_envelope(total_orders, cumulative_errors)
    total_gmv = float((predictions @ aov).sum())
    total_variable = float((predictions @ variable_rate).sum())
    total = {
        "week_start": forecast_weeks[0]["week_start"], "week_end": forecast_weeks[-1]["week_end"],
        "orders": total_orders, "orders_lower": low, "orders_upper": high,
        "residual_count": len(cumulative_errors), "gross_gmv": total_gmv,
        "contribution_margin": total_variable - HORIZON * fixed_week,
        **_scenario_range(total_orders, low, high, total_gmv, total_variable, HORIZON * fixed_week),
    }
    for row in [*forecast_weeks, total]:
        fields = ["orders", "orders_lower", "orders_upper", "gross_gmv",
                  "contribution_margin", "gross_gmv_low_scenario", "gross_gmv_high_scenario",
                  "margin_low_scenario", "margin_high_scenario"]
        if not all(np.isfinite(row[field]) for field in fields):
            raise ValueError("Forecast contains non-finite demand or financial values.")
        if row["orders_lower"] < 0 or not row["orders_lower"] <= row["orders"] <= row["orders_upper"]:
            raise ValueError("Order envelope is negative or does not contain its point forecast.")
        if row["gross_gmv_low_scenario"] < 0 or row["gross_gmv_low_scenario"] > row["gross_gmv_high_scenario"]:
            raise ValueError("Gross-GMV scenario range is invalid.")
    forecast_elapsed = pd.Timestamp(total["week_end"]).date() < datetime.now(ZoneInfo("Asia/Kolkata")).date()
    city_totals = [{"city": city, "orders": float(predictions[:, index].sum())}
                   for index, city in enumerate(cities)]
    if not np.isclose(sum(row["orders"] for row in city_totals), total_orders):
        raise ValueError("City forecasts do not reconcile to total demand.")
    overall_hour = hourly.groupby("hour", as_index=False)["night_orders"].sum().sort_values("hour")
    overall_hour["share_percent"] = 100 * overall_hour["night_orders"] / overall_hour["night_orders"].sum()
    hourly["share_percent_within_city"] = hourly["night_orders"] / hourly.groupby("city")["night_orders"].transform("sum") * 100
    historical_total = weekly.groupby(["week_index", "week_start", "week_end"], as_index=False).agg(
        night_orders=("night_orders", "sum"), gross_gmv=("gross_gmv", "sum"),
        contribution_margin=("base_contribution_margin", "sum"),
    ).sort_values("week_index")
    experiment = json.loads((root / "outputs" / "experiment_results.json").read_text(encoding="utf-8"))
    differences = experiment["novelty_effect"]["weekly_treatment_minus_control"]["night_order_frequency"]
    exp = {
        "week_1_difference": differences[0]["difference_treatment_minus_control"],
        "week_8_difference": differences[-1]["difference_treatment_minus_control"],
        "interaction_p_value": experiment["novelty_effect"]["clustered_treatment_by_week_tests"]["night_order_frequency"]["p_value"],
    }
    results = {
        "history": {
            "period_start": bounds["period_start"].isoformat(), "period_end": bounds["period_end"].isoformat(),
            "last_complete_week_end": bounds["last_complete_week_end"].isoformat(),
            "complete_weeks": bounds["complete_weeks"], "last_day_completeness": "not independently established",
            "total_weekly": [_clean_json_value(r) for r in historical_total.to_dict(orient="records")],
            "city_weekly": [_clean_json_value(r) for r in weekly.to_dict(orient="records")],
        },
        "selected_model": selection,
        "forecast_status": "as_of_last_complete_data_week",
        "forecast_period_elapsed": forecast_elapsed,
        "selection_rule": "Lowest total-order WAPE across all rolling-origin/horizon predictions; model order breaks ties.",
        "model_performance": [_clean_json_value(r) for r in performance.to_dict(orient="records")],
        "selected_horizon_performance": horizon_performance,
        "backtests": [_clean_json_value(r) for r in backtests.to_dict(orient="records")],
        "city_order": cities,
        "residual_counts": {str(h): int(selected["horizon"].eq(h).sum()) for h in range(1, HORIZON + 1)},
        "weekly_forecast": forecast_weeks, "city_weekly_forecast": city_weeks,
        "four_week_total": total, "city_four_week_totals": city_totals,
        "recent_hourly_city": [_clean_json_value(r) for r in hourly.to_dict(orient="records")],
        "recent_hourly_overall": [_clean_json_value(r) for r in overall_hour.to_dict(orient="records")],
        "assumptions": {
            "night_enabled_stores": int(store_count), "store_night_cost": float(cost),
            "weekly_fixed_store_cost": fixed_week,
            "financial_rates": "Most recent three complete weeks, weighted by orders within each city.",
            "future_incentive_policy": "Unspecified; observed mixed-policy demand and recent economics are extrapolated.",
            "ranges": "Uncalibrated min/max historical residual envelopes including the point; no coverage claim.",
            "financial_scenarios": "Count-envelope scenarios with fixed city mix and unit rates; not financial prediction intervals.",
            "city_intervals": "Not reported: insufficient time-based backtest errors.",
        },
        "experiment_context": exp, "validation": validation,
        "limitations": [
            "Only eight observed weeks and overlapping backtest windows; selection uses the same windows.",
            "Residual envelopes are uncalibrated and may understate uncertainty.",
            "No inference about a future incentive regime or causal effect.",
            "AOV, contribution rates, store coverage and costs are assumed unchanged.",
            "Forecast contribution excludes unspecified company costs and does not adjust for refunds.",
            "Final observed day may be incomplete.",
        ],
    }
    out = root / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    (root / "reports").mkdir(parents=True, exist_ok=True)
    (out / "night_demand_forecast.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    _csv_output(results).to_csv(out / "night_demand_forecast.csv", index=False)
    (root / "reports" / "08_night_demand_forecast.md").write_text(_report(results), encoding="utf-8")
    return results


if __name__ == "__main__":
    result = run_forecast()
    print(f"Selected {result['selected_model']}; four-week expected night orders: "
          f"{result['four_week_total']['orders']:.1f}.")
