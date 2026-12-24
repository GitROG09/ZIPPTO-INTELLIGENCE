"""Dashboard data access based on the verified Phase 3 DuckDB views."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import duckdb
import pandas as pd

from src.business_analysis import _fetch_frame

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Filters:
    city: str = "All cities"
    weeks: tuple[int, ...] = ()
    hour_band: str = "All hours"
    daypart: str = "Both"
    group: str = "Both groups"


@dataclass
class DashboardData:
    orders: pd.DataFrame
    assignments: pd.DataFrame
    audit: dict
    validation: dict
    experiment: dict
    allocation: dict


@lru_cache(maxsize=1)
def load_data() -> DashboardData:
    """Materialize established analytical views once per server process."""
    with duckdb.connect() as connection:
        views = (ROOT / "sql" / "01_create_views.sql").read_text(encoding="utf-8")
        connection.execute(views.replace("__PROJECT_ROOT__", ROOT.as_posix().replace("'", "''")))
        for name in ("04_unit_economics.sql", "05_experiment_analysis.sql"):
            connection.execute((ROOT / "sql" / name).read_text(encoding="utf-8"))
        orders = _fetch_frame(
            connection,
            """
            SELECT o.order_id, o.customer_id, o.store_id, o.city_standardized,
                   o.order_date_ist, o.order_hour_ist, o.hour_band, o.daypart,
                   o.gmv, o.discount, o.delivery_fee, o.refunded_gmv,
                   o.net_revenue, o.rider_cost, o.packaging_cost,
                   o.allocated_night_store_cost, o.contribution_margin,
                   o.contribution_margin_after_refund_sensitivity,
                   o.promised_minutes, o.delivered_minutes,
                   a.experiment_group,
                   CAST(FLOOR(DATE_DIFF('day', DATE '2026-09-28', o.order_date_ist)
                              / 7.0) AS INTEGER) AS week_index
            FROM order_unit_economics o
            LEFT JOIN experiment_assignments a USING (customer_id)
            """,
        )
        assignments = _fetch_frame(
            connection,
            "SELECT customer_id, experiment_group, customer_city FROM experiment_assigned_users",
        )
        allocation = _fetch_frame(connection, "SELECT * FROM store_night_cost_totals").iloc[0].to_dict()
    if orders["order_id"].duplicated().any() or assignments["customer_id"].duplicated().any():
        raise ValueError("Phase 3 order or assignment keys are not unique.")
    if orders["experiment_group"].isna().any():
        raise ValueError("Some delivered orders are missing experiment assignments.")
    orders["order_date_ist"] = pd.to_datetime(orders["order_date_ist"])
    outputs = ROOT / "outputs"
    def read_json(name: str) -> dict:
        return json.loads((outputs / name).read_text(encoding="utf-8"))

    return DashboardData(
        orders=orders,
        assignments=assignments,
        audit=read_json("cleaning_audit.json"),
        validation=read_json("analytical_validation.json"),
        experiment=read_json("experiment_results.json"),
        allocation=allocation,
    )


def select_orders(data: DashboardData, filters: Filters) -> pd.DataFrame:
    orders = data.orders
    mask = pd.Series(True, index=orders.index)
    if filters.city != "All cities":
        mask &= orders["city_standardized"].eq(filters.city)
    if filters.weeks:
        mask &= orders["week_index"].isin(filters.weeks)
    if filters.hour_band != "All hours":
        mask &= orders["hour_band"].eq(filters.hour_band)
    if filters.daypart != "Both":
        mask &= orders["daypart"].eq(filters.daypart)
    if filters.group != "Both groups":
        mask &= orders["experiment_group"].eq(filters.group)
    return orders.loc[mask].copy()


def select_assignments(data: DashboardData, filters: Filters) -> pd.DataFrame:
    """Filter assignment cohorts by customer city and group, never by purchasing."""
    assignments = data.assignments
    mask = pd.Series(True, index=assignments.index)
    if filters.city != "All cities":
        mask &= assignments["customer_city"].eq(filters.city)
    if filters.group != "Both groups":
        mask &= assignments["experiment_group"].eq(filters.group)
    return assignments.loc[mask].copy()


def experiment_panel(data: DashboardData, filters: Filters) -> pd.DataFrame:
    """Keep all assigned users; treat orders outside the selected slice as zero."""
    assignments = select_assignments(data, filters)
    orders = select_orders(data, filters)
    # A city cohort is based on the pre-assignment customer city, not purchasing.
    orders = orders.loc[orders["customer_id"].isin(assignments["customer_id"])]
    night = orders.loc[orders["daypart"].eq("Night")]
    counts = night.groupby("customer_id").size().rename("night_orders")
    totals = orders.assign(net_gmv=orders["gmv"] - orders["refunded_gmv"]).groupby(
        "customer_id"
    ).agg(net_gmv=("net_gmv", "sum"), contribution_margin=("contribution_margin", "sum"))
    panel = assignments.join(counts, on="customer_id").join(totals, on="customer_id")
    panel[["night_orders", "net_gmv", "contribution_margin"]] = panel[
        ["night_orders", "net_gmv", "contribution_margin"]
    ].fillna(0)
    panel["night_conversion"] = panel["night_orders"].gt(0).astype(int)
    return panel


def summary(orders: pd.DataFrame) -> dict[str, float | int | None]:
    count = len(orders)
    night_customers = orders.loc[orders["daypart"].eq("Night")].groupby("customer_id").size()
    return {
        "orders": count,
        "net_gmv": float((orders["gmv"] - orders["refunded_gmv"]).sum()),
        "aov": float(orders["gmv"].mean()) if count else None,
        "margin_per_order": float(orders["contribution_margin"].mean()) if count else None,
        "night_share": float(orders["daypart"].eq("Night").mean() * 100) if count else None,
        "repeat_rate": float(night_customers.ge(2).mean() * 100) if len(night_customers) else None,
        "on_time": float((orders["delivered_minutes"] <= orders["promised_minutes"]).mean() * 100)
        if count else None,
    }


def customer_distribution(orders: pd.DataFrame) -> pd.DataFrame:
    counts = orders.groupby("customer_id").size()
    bands = pd.cut(counts, bins=[0, 1, 2, 4, 9, float("inf")],
                   labels=["1", "2", "3–4", "5–9", "10+"])
    return bands.value_counts(sort=False).rename_axis("orders").reset_index(name="customers")


def city_metrics(orders: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for city, city_orders in orders.groupby("city_standardized", sort=True):
        night = city_orders[city_orders["daypart"].eq("Night")]
        day = city_orders[city_orders["daypart"].eq("Day")]
        night_counts = night.groupby("customer_id").size()
        gross = city_orders["gmv"].sum()
        rows.append({
            "City": city, "Orders": len(city_orders),
            "Net GMV": (city_orders["gmv"] - city_orders["refunded_gmv"]).sum(),
            "AOV": city_orders["gmv"].mean(),
            "Night margin/order": night["contribution_margin"].mean() if len(night) else None,
            "Day margin/order": day["contribution_margin"].mean() if len(day) else None,
            "Refund rate %": city_orders["refunded_gmv"].sum() / gross * 100 if gross else None,
            "Night repeat %": night_counts.ge(2).mean() * 100 if len(night_counts) else None,
        })
    return pd.DataFrame(rows)


def export_csv(orders: pd.DataFrame) -> bytes:
    """Export the same filtered order-level data used by the dashboard."""
    return orders.to_csv(index=False).encode("utf-8-sig")
