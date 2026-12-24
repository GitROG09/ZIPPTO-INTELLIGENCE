"""Read and filter coarsened public dashboard aggregates."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "data" / "public"
MIN_RELEASE_COUNT = 10
CITIES = ("All cities", "Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
DAYPARTS = ("Both", "Night", "Day")
DIMENSIONS = ("city_standardized", "week_index", "daypart")
AMOUNTS = (
    "gmv", "discount", "delivery_fee", "refunded_gmv", "net_revenue", "rider_cost",
    "packaging_cost", "allocated_night_store_cost", "contribution_margin",
    "contribution_margin_after_refund_sensitivity",
)
CUBE_COLUMNS = (*DIMENSIONS, "order_count", "on_time", *AMOUNTS)
HOURLY_COLUMNS = ("city_standardized", "order_hour_ist", "order_count")
EXPORT_COLUMNS = (
    "city", "weeks", "daypart", "delivered_orders", "gross_gmv", "refunded_gmv",
    "net_gmv", "discounts", "delivery_fees", "net_revenue", "rider_cost",
    "packaging_cost", "allocated_night_store_cost", "base_contribution_margin",
    "refund_sensitivity_contribution_margin", "on_time_orders",
)


@dataclass(frozen=True)
class Filters:
    city: str = "All cities"
    weeks: tuple[int, ...] = ()
    daypart: str = "Both"


@dataclass
class PublicData:
    cube: pd.DataFrame
    hourly: pd.DataFrame
    metadata: dict


def require_minimum_counts(frame: pd.DataFrame, columns: tuple[str, ...], context: str) -> None:
    """Fail closed if any released count is below the small-cell floor."""
    if frame.empty:
        raise ValueError(f"{context} has no rows.")
    for column in columns:
        if column not in frame or frame[column].isna().any() or (frame[column] < MIN_RELEASE_COUNT).any():
            raise ValueError(
                f"{context} contains a {column} count below the "
                f"{MIN_RELEASE_COUNT}-person release floor."
            )


def validate_metadata_disclosure(metadata: dict) -> None:
    """Fail closed on small participant and outcome groups in public metadata."""
    for city, snapshot in metadata["snapshots"].items():
        require_minimum_counts(
            pd.DataFrame([snapshot]), ("customers", "orders", "both_dayparts"),
            f"{city} full-period customer snapshot",
        )
        for key, columns in (
            ("frequency", ("customers", "orders")),
            ("distribution", ("customers",)),
            ("cohort", ("customers", "customers_with_daytime_orders")),
        ):
            require_minimum_counts(
                pd.DataFrame(snapshot[key]), columns, f"{city} customer {key}",
            )

    groups = pd.DataFrame(metadata["experiment"]["dashboard"]["groups"])
    require_minimum_counts(
        groups, ("assigned_users", "night_orders"),
        "Full-cohort experiment groups",
    )
    conversion_counts = groups["assigned_users"] * groups["night_conversion"] / 100
    if (conversion_counts < MIN_RELEASE_COUNT).any() or (
        groups["assigned_users"] - conversion_counts < MIN_RELEASE_COUNT
    ).any():
        raise ValueError("Full-cohort experiment metadata contains a small conversion group.")
    weekly = pd.DataFrame(metadata["experiment"]["dashboard"]["weekly"])
    if weekly.empty or set(weekly["group"]) != {"free_delivery", "control"}:
        raise ValueError("Full-cohort experiment weekly series is incomplete.")
    if weekly.duplicated(["week", "group"]).any() or weekly["week"].nunique() < 1:
        raise ValueError("Full-cohort experiment weekly series has invalid dimensions.")

    forecast = metadata["forecast"]
    for rows, column, context in (
        (forecast["history"]["city_weekly"], "night_orders", "Historical city/week demand"),
        (forecast["city_weekly_forecast"], "orders", "Forecast city/week demand"),
        (forecast["city_four_week_totals"], "orders", "Forecast city totals"),
    ):
        require_minimum_counts(pd.DataFrame(rows), (column,), context)


@lru_cache(maxsize=1)
def load_data() -> PublicData:
    """Load allowlisted public assets; do not fall back to internal records."""
    required_files = ("aggregates.csv", "hourly.csv", "metadata.json")
    for name in required_files:
        if not (PUBLIC / name).is_file():
            raise FileNotFoundError(
                f"Missing data/public/{name}. Include approved coarsened dashboard assets and restart."
            )
    cube = pd.read_csv(PUBLIC / "aggregates.csv")
    if tuple(cube.columns) != CUBE_COLUMNS:
        raise ValueError("Invalid public aggregate schema; regenerate and review the public assets.")
    numeric = ("week_index", "order_count", "on_time", *AMOUNTS)
    if cube.empty or cube[list(numeric)].isna().any().any():
        raise ValueError("Public aggregate data is empty or contains missing values.")
    if not cube[list(numeric)].map(
        lambda value: isinstance(value, (int, float)) and math.isfinite(value)
    ).all().all():
        raise ValueError("Public aggregate data contains invalid numeric values.")
    if ((cube["order_count"] < MIN_RELEASE_COUNT).any()
            or (cube["on_time"] < MIN_RELEASE_COUNT).any()
            or ((cube["order_count"] - cube["on_time"]) < MIN_RELEASE_COUNT).any()):
        raise ValueError("Public aggregate cells violate the order, on-time or late-count floor.")
    if any((cube[name] % 1 != 0).any() for name in ("week_index", "order_count", "on_time")):
        raise ValueError("Public aggregate counts and weeks must be whole numbers.")
    if (not cube["city_standardized"].isin(CITIES[1:]).all()
            or not cube["daypart"].isin(("Night", "Day")).all()
            or (cube["week_index"] < 0).any()):
        raise ValueError("Public aggregate dimensions contain unsupported values.")
    if cube.duplicated(list(DIMENSIONS)).any():
        raise ValueError("Public aggregate dimensions are not unique.")

    hourly = pd.read_csv(PUBLIC / "hourly.csv")
    if tuple(hourly.columns) != HOURLY_COLUMNS:
        raise ValueError("Invalid public hourly schema; regenerate and review the public assets.")
    if (hourly.empty or hourly["order_count"].isna().any()
            or (hourly["order_count"] < MIN_RELEASE_COUNT).any()
            or not hourly["order_hour_ist"].between(0, 23).all()
            or not hourly["city_standardized"].isin(CITIES[1:]).all()
            or hourly.duplicated(["city_standardized", "order_hour_ist"]).any()):
        raise ValueError("Public hourly data violates its schema or minimum-count policy.")
    if any((hourly[name] % 1 != 0).any() for name in ("order_hour_ist", "order_count")):
        raise ValueError("Public hourly counts and hours must be whole numbers.")

    metadata = json.loads((PUBLIC / "metadata.json").read_text(encoding="utf-8"))
    required = {"period_start", "period_end", "allocation", "quality", "experiment", "forecast", "snapshots"}
    if not isinstance(metadata, dict) or set(metadata) != required:
        raise ValueError("Invalid public metadata schema; regenerate and review the public assets.")
    try:
        if set(metadata["snapshots"]) != set(CITIES):
            raise ValueError("Incomplete public customer snapshot set.")
        for city in CITIES:
            data = metadata["snapshots"][city]
            for name in ("repeat_rate", "customers", "orders", "both_dayparts", "frequency",
                         "distribution", "cohort", "weekly", "city_repeat"):
                data[name]
            if set(data) & {"experiment", "experiment_weekly"}:
                raise ValueError("Customer snapshots must not contain city-specific experiment splits.")
        experiment = metadata["experiment"]
        experiment["outcomes"]
        experiment["interaction_p"]
        experiment["dashboard"]["groups"]
        experiment["dashboard"]["weekly"]
        for name in ("quality_checks", "comparisons_passed", "comparisons_total", "raw_hashes_unchanged"):
            metadata["quality"][name]
        forecast = metadata["forecast"]
        for name in ("history", "selected_model", "model_performance", "residual_counts",
                     "weekly_forecast", "city_weekly_forecast", "four_week_total", "city_four_week_totals"):
            forecast[name]
        forecast["weekly_forecast"][-1]["week_end"]
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Incomplete public metadata; regenerate and review the public assets.") from exc
    validate_metadata_disclosure(metadata)
    return PublicData(cube=cube, hourly=hourly, metadata=metadata)


def select_orders(data: PublicData, filters: Filters) -> pd.DataFrame:
    if (filters.city not in CITIES or filters.daypart not in DAYPARTS
            or not set(filters.weeks).issubset(set(data.cube["week_index"].unique()))):
        raise ValueError("Invalid dashboard filter selection.")
    cube = data.cube
    mask = pd.Series(True, index=cube.index)
    if filters.city != "All cities":
        mask &= cube["city_standardized"].eq(filters.city)
    if filters.weeks:
        mask &= cube["week_index"].isin(filters.weeks)
    if filters.daypart != "Both":
        mask &= cube["daypart"].eq(filters.daypart)
    return cube.loc[mask].copy()


def select_hourly(data: PublicData, city: str) -> pd.DataFrame:
    if city not in CITIES:
        raise ValueError("Invalid dashboard city selection.")
    hourly = data.hourly
    if city != "All cities":
        hourly = hourly.loc[hourly["city_standardized"].eq(city)]
    return hourly.groupby("order_hour_ist", as_index=False)["order_count"].sum()


def snapshot(data: PublicData, filters: Filters) -> dict:
    return data.metadata["snapshots"][filters.city]


def summary(cube: pd.DataFrame) -> dict:
    count = int(cube["order_count"].sum())
    return {
        "orders": count,
        "net_gmv": float(cube["gmv"].sum() - cube["refunded_gmv"].sum()),
        "aov": float(cube["gmv"].sum() / count) if count else None,
        "margin_per_order": float(cube["contribution_margin"].sum() / count) if count else None,
        "night_share": float(cube.loc[cube["daypart"].eq("Night"), "order_count"].sum() / count * 100)
        if count else None,
        "on_time": float(cube["on_time"].sum() / count * 100) if count else None,
    }


def export_csv(data: PublicData, filters: Filters) -> bytes:
    """Export one allowlisted total over the same coarsened cells shown in charts."""
    cube = select_orders(data, filters)
    row = {
        "city": filters.city,
        "weeks": ", ".join(f"Week {i + 1}" for i in sorted(filters.weeks)) or "All weeks",
        "daypart": filters.daypart,
        "delivered_orders": int(cube["order_count"].sum()),
        "gross_gmv": cube["gmv"].sum(),
        "refunded_gmv": cube["refunded_gmv"].sum(),
        "net_gmv": cube["gmv"].sum() - cube["refunded_gmv"].sum(),
        "discounts": cube["discount"].sum(),
        "delivery_fees": cube["delivery_fee"].sum(),
        "net_revenue": cube["net_revenue"].sum(),
        "rider_cost": cube["rider_cost"].sum(),
        "packaging_cost": cube["packaging_cost"].sum(),
        "allocated_night_store_cost": cube["allocated_night_store_cost"].sum(),
        "base_contribution_margin": cube["contribution_margin"].sum(),
        "refund_sensitivity_contribution_margin": cube[
            "contribution_margin_after_refund_sensitivity"
        ].sum(),
        "on_time_orders": int(cube["on_time"].sum()),
    }
    return pd.DataFrame([row], columns=EXPORT_COLUMNS).to_csv(index=False).encode("utf-8-sig")
