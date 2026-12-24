"""Reusable, non-destructive profiling helpers for the Zippto raw datasets."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


CSV_FILES = {
    "orders": "orders.csv",
    "customers": "customers.csv",
    "stores": "stores.csv",
    "riders": "riders.csv",
    "experiment_assignment": "experiment_assignment.csv",
    "cost_rider_by_hour": "cost_rider_by_hour.csv",
}
JSON_FILES = {"cost_sheet": "cost_sheet.json"}
REFERENCE_FILES = ("questions.md", "README.md")
REQUIRED_FILES = (
    tuple(CSV_FILES.values())
    + tuple(JSON_FILES.values())
    + REFERENCE_FILES
)

CANONICAL_CITIES = ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
CITY_ALIASES = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}

AUDIT_REFERENCE_COUNTS = (
    Path(__file__).resolve().parents[1] / "data" / "private" / "audit_reference_counts.json"
)


def locate_project_root(start: Path | None = None) -> Path:
    """Find the nearest directory containing the expected raw-data folder."""
    location = (start or Path.cwd()).resolve()
    for candidate in (location, *location.parents):
        if (candidate / "data" / "raw").is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not locate data/raw while searching from {location}. "
        "Run this notebook from the project or one of its subdirectories."
    )


def validate_required_files(raw_dir: Path) -> list[str]:
    """Return missing required file names without attempting to replace them."""
    return [name for name in REQUIRED_FILES if not (raw_dir / name).is_file()]


def load_inputs(raw_dir: Path) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Load source files strictly; malformed CSV rows and invalid JSON raise errors."""
    missing = validate_required_files(raw_dir)
    if missing:
        raise FileNotFoundError(
            "Required raw data files are missing: " + ", ".join(missing)
        )

    frames: dict[str, pd.DataFrame] = {}
    for dataset, filename in CSV_FILES.items():
        frames[dataset] = pd.read_csv(
            raw_dir / filename,
            encoding="utf-8-sig",
            encoding_errors="strict",
            low_memory=False,
            on_bad_lines="error",
        )

    with (raw_dir / JSON_FILES["cost_sheet"]).open(
        "r", encoding="utf-8-sig", errors="strict"
    ) as handle:
        cost_sheet = json.load(handle)
    return frames, cost_sheet


def _safe_value(value: Any) -> Any:
    """Convert common NumPy/Pandas values to JSON-compatible Python values."""
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if np.isnan(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_value(item) for item in value]
    if pd.isna(value):
        return None
    return value


def profile_datasets(
    frames: dict[str, pd.DataFrame],
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Create one CSV profile row per dataset column and dataset-level details."""
    profile_rows: list[dict[str, Any]] = []
    dataset_details: dict[str, dict[str, Any]] = {}

    for dataset, frame in frames.items():
        dataset_memory = int(frame.memory_usage(index=True, deep=True).sum())
        column_profiles: dict[str, dict[str, Any]] = {}
        for column in frame.columns:
            series = frame[column]
            missing_count = int(series.isna().sum())
            sample_values = [_safe_value(value) for value in series.dropna().head(5)]
            column_profile = {
                "dtype": str(series.dtype),
                "missing_count": missing_count,
                "missing_percentage": (
                    round(100 * missing_count / len(frame), 4) if len(frame) else 0.0
                ),
                "unique_count": int(series.nunique(dropna=True)),
                "memory_usage_bytes": int(series.memory_usage(index=False, deep=True)),
                "sample_values": sample_values,
            }
            column_profiles[str(column)] = column_profile
            profile_rows.append(
                {
                    "dataset": dataset,
                    "row_count": int(len(frame)),
                    "column_count": int(len(frame.columns)),
                    "dataset_memory_usage_bytes": dataset_memory,
                    "column_name": str(column),
                    "dtype": column_profile["dtype"],
                    "missing_count": missing_count,
                    "missing_percentage": column_profile["missing_percentage"],
                    "unique_count": column_profile["unique_count"],
                    "column_memory_usage_bytes": column_profile["memory_usage_bytes"],
                    "sample_values": json.dumps(sample_values, ensure_ascii=False),
                }
            )

        dataset_details[dataset] = {
            "row_count": int(len(frame)),
            "column_count": int(len(frame.columns)),
            "column_names": [str(column) for column in frame.columns],
            "dtypes": {str(column): str(dtype) for column, dtype in frame.dtypes.items()},
            "missing_values": {
                str(column): {
                    "count": detail["missing_count"],
                    "percentage": detail["missing_percentage"],
                }
                for column, detail in column_profiles.items()
                if detail["missing_count"]
            },
            "unique_counts": {
                str(column): detail["unique_count"]
                for column, detail in column_profiles.items()
            },
            "memory_usage_bytes": dataset_memory,
        }

    return pd.DataFrame(profile_rows), dataset_details


def analyze_order_status(orders: pd.DataFrame) -> dict[str, Any]:
    """Report status counts and test-order counts, without filtering source rows."""
    status = orders["status"].astype("string").str.strip().str.upper()
    denominator = len(orders)
    status_counts = status.value_counts(dropna=False)
    counts = {
        str(key) if not pd.isna(key) else "MISSING": int(value)
        for key, value in status_counts.items()
    }
    categories = {
        "delivered": int(status.eq("DELIVERED").sum()),
        "cancelled": int(status.eq("CANCELLED").sum()),
        "refunded": int(status.eq("REFUNDED").sum()),
        "other_or_missing": int((~status.isin(["DELIVERED", "CANCELLED", "REFUNDED"])).sum()),
        "test_orders": int(orders["is_test"].fillna(False).astype(bool).sum()),
    }
    return {
        "status_counts": counts,
        "status_percentages": {
            key: round(100 * value / denominator, 4) if denominator else 0.0
            for key, value in counts.items()
        },
        "category_counts": categories,
        "category_percentages": {
            key: round(100 * value / denominator, 4) if denominator else 0.0
            for key, value in categories.items()
        },
        "denominator_rows": int(denominator),
    }


def analyze_duplicates(orders: pd.DataFrame) -> dict[str, Any]:
    """Distinguish exact duplicate rows from repeated order IDs and conflicts."""
    exact_extra_rows = int(orders.duplicated(keep="first").sum())
    id_counts = orders["order_id"].value_counts(dropna=False)
    repeated_ids = id_counts[id_counts > 1]
    repeated_mask = orders["order_id"].isin(repeated_ids.index)
    non_id_columns = [column for column in orders.columns if column != "order_id"]
    distinct_records_per_id = (
        orders.loc[repeated_mask, ["order_id", *non_id_columns]]
        .drop_duplicates()
        .groupby("order_id", dropna=False)
        .size()
    )
    conflicting_ids = distinct_records_per_id[distinct_records_per_id > 1]
    consistent_ids = distinct_records_per_id[distinct_records_per_id == 1]
    return {
        "exact_duplicate_extra_rows": exact_extra_rows,
        "repeated_order_id_rows": int(repeated_mask.sum()),
        "distinct_repeated_order_ids": int(len(repeated_ids)),
        "repeated_order_id_extra_rows": int((repeated_ids - 1).sum()),
        "repeated_ids_with_consistent_non_id_values": int(len(consistent_ids)),
        "repeated_ids_with_conflicting_non_id_values": int(len(conflicting_ids)),
        "conflicting_repeated_order_id_examples": [
            str(value) for value in conflicting_ids.index[:10]
        ],
        "repeated_order_ids_by_source_system": (
            orders.loc[repeated_mask, "source_system"]
            .fillna("MISSING")
            .value_counts()
            .astype(int)
            .to_dict()
        ),
    }


def _timestamp_kind(value: Any) -> str:
    text = str(value).strip()
    if re.search(r"(?:Z|[+-]00:00)$", text, flags=re.IGNORECASE):
        return "explicit_utc"
    if re.search(r"[+-]\d{2}:?\d{2}$", text):
        return "explicit_non_utc_offset"
    return "timezone_naive"


def analyze_timestamps(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Profile timestamp-like fields without assigning or changing timezones."""
    timestamp_details: dict[str, Any] = {}
    for dataset, frame in frames.items():
        for column in frame.columns:
            name = str(column).lower()
            if not (name.endswith("_at") or "timestamp" in name or name.endswith("_date")):
                continue
            values = frame[column].astype("string")
            nonmissing = values.dropna().str.strip()
            parsed = pd.to_datetime(
                nonmissing, format="mixed", errors="coerce", utc=True
            )
            kinds = nonmissing.map(_timestamp_kind)
            detail = {
                "rows": int(len(frame)),
                "missing_values": int(values.isna().sum()),
                "nonmissing_values": int(len(nonmissing)),
                "invalid_nonmissing_values": int(parsed.isna().sum()),
                "explicit_utc_rows": int(kinds.eq("explicit_utc").sum()),
                "explicit_non_utc_offset_rows": int(
                    kinds.eq("explicit_non_utc_offset").sum()
                ),
                "timezone_naive_rows": int(kinds.eq("timezone_naive").sum()),
                "format_examples": [str(value) for value in nonmissing.drop_duplicates().head(5)],
            }
            if dataset == "orders" and column == "created_at" and "source_system" in frame:
                detail["created_at_kind_by_source_system"] = (
                    pd.DataFrame(
                        {
                            "kind": kinds,
                            "source_system": frame.loc[nonmissing.index, "source_system"]
                            .fillna("MISSING")
                            .astype(str),
                        }
                    )
                    .groupby(["source_system", "kind"])
                    .size()
                    .unstack(fill_value=0)
                    .astype(int)
                    .to_dict(orient="index")
                )
            timestamp_details[f"{dataset}.{column}"] = detail

    orders_created = timestamp_details.get("orders.created_at", {})
    return {
        "timestamp_columns": timestamp_details,
        "orders_created_at": orders_created,
        "timezone_normalization_note": (
            "Orders contain timezone-explicit UTC values and timezone-naive values. "
            "Timezone-naive values must be interpreted using verified source-system "
            "conventions (expected to represent IST), while explicit UTC values must "
            "be converted to Asia/Kolkata before classifying 00:00-04:00 IST orders. "
            "This audit only classifies timestamp strings; it does not modify them."
        ),
    }


def analyze_cities(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """List original city values and propose mappings without rewriting source data."""
    city_fields: dict[str, Any] = {}
    all_values: set[str] = set()
    for dataset, frame in frames.items():
        if "city" not in frame.columns:
            continue
        series = frame["city"].dropna().astype(str)
        counts = series.value_counts(dropna=False)
        values = [str(value) for value in counts.index]
        all_values.update(values)
        city_fields[dataset] = {
            "unique_values": values,
            "counts": {str(key): int(value) for key, value in counts.items()},
            "case_inconsistent_values": [
                value for value in values if value.strip().casefold() in
                {canonical.casefold() for canonical in CANONICAL_CITIES}
                and value.strip() not in CANONICAL_CITIES
            ],
            "leading_or_trailing_whitespace_values": [
                value for value in values if value != value.strip()
            ],
        }

    proposed_mapping = {
        value: CITY_ALIASES.get(value.strip().casefold())
        for value in sorted(all_values, key=str.casefold)
    }
    unclassified = [
        value for value, mapped in proposed_mapping.items() if mapped is None
    ]
    return {
        "canonical_cities": list(CANONICAL_CITIES),
        "unique_raw_city_values": sorted(all_values, key=str.casefold),
        "fields": city_fields,
        "proposed_mapping": proposed_mapping,
        "unclassified_values": unclassified,
        "note": "Proposed mapping only; no source city values were changed.",
    }


def validate_relationships(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Measure unmatched dimension keys and refund linkage to delivered orders."""
    orders = frames["orders"]
    relationships = (
        ("orders.customer_id", "customers.customer_id", "customer_id"),
        ("orders.store_id", "stores.store_id", "store_id"),
        ("orders.rider_id", "riders.rider_id", "rider_id"),
        (
            "orders.customer_id",
            "experiment_assignment.customer_id",
            "customer_id",
        ),
    )
    results: dict[str, Any] = {}
    for source_label, target_label, key in relationships:
        source_dataset = source_label.split(".", 1)[0]
        target_dataset = target_label.split(".", 1)[0]
        source = frames[source_dataset][key]
        target_values = set(frames[target_dataset][key].dropna())
        nonmissing = source.dropna()
        unmatched_mask = ~nonmissing.isin(target_values)
        unmatched_values = nonmissing.loc[unmatched_mask].drop_duplicates()
        results[f"{source_label} -> {target_label}"] = {
            "source_rows": int(len(source)),
            "null_source_keys": int(source.isna().sum()),
            "unmatched_nonnull_rows": int(unmatched_mask.sum()),
            "distinct_unmatched_keys": int(len(unmatched_values)),
            "unmatched_key_examples": [
                str(value) for value in unmatched_values.head(10)
            ],
        }

    status = orders["status"].astype("string").str.strip().str.upper()
    refund_rows = orders.loc[status.eq("REFUNDED")]
    delivered_ids = set(orders.loc[status.eq("DELIVERED"), "order_id"].dropna())
    refund_ids = refund_rows["order_id"].dropna()
    exact_linked_mask = refund_ids.isin(delivered_ids)
    base_refund_ids = refund_ids.astype("string").str.replace(r"-R$", "", regex=True)
    base_linked_mask = base_refund_ids.isin(delivered_ids)
    results["refund_to_delivered_orders"] = {
        "refund_rows": int(len(refund_rows)),
        "refund_rows_with_negative_gmv": int(
            pd.to_numeric(refund_rows["gmv"], errors="coerce").lt(0).sum()
        ),
        "refund_rows_with_nonnegative_or_missing_gmv": int(
            (
                ~pd.to_numeric(refund_rows["gmv"], errors="coerce").lt(0)
            ).sum()
        ),
        "refund_rows_linked_by_exact_order_id": int(exact_linked_mask.sum()),
        "refund_rows_not_linked_by_exact_order_id": int(
            (~exact_linked_mask).sum()
        ),
        "refund_rows_linked_after_removing_terminal_refund_suffix": int(
            base_linked_mask.sum()
        ),
        "refund_rows_not_linked_after_removing_terminal_refund_suffix": int(
            (~base_linked_mask).sum()
        ),
        "distinct_refund_order_ids": int(refund_ids.nunique()),
        "distinct_refund_base_order_ids": int(base_refund_ids.nunique()),
        "distinct_refund_base_order_ids_linked": int(
            base_refund_ids.loc[base_linked_mask].nunique()
        ),
        "unlinked_refund_base_order_id_examples": [
            str(value)
            for value in base_refund_ids.loc[~base_linked_mask]
            .drop_duplicates()
            .head(10)
        ],
        "linkage_note": (
            "Refund IDs may carry a terminal '-R' suffix. Both exact raw-ID "
            "matches and suffix-stripped comparison matches are reported; raw IDs "
            "are not changed."
        ),
    }
    return results


def inspect_costs(
    cost_sheet: dict[str, Any], hourly_costs: pd.DataFrame
) -> dict[str, Any]:
    """Return visible cost configuration values without calculating margins."""
    return {
        "gross_margin_on_goods": _safe_value(
            cost_sheet.get("gross_margin_on_goods")
        ),
        "packaging_cost_per_order": _safe_value(
            cost_sheet.get("packaging_cost_per_order")
        ),
        "night_store_cost_per_store_per_night_inr": _safe_value(
            cost_sheet.get("night_store_cost_per_store_per_night_inr")
        ),
        "notes": _safe_value(cost_sheet.get("notes")),
        "hourly_rider_costs": [
            {
                "hour": _safe_value(row["hour"]),
                "rider_cost_per_order": _safe_value(row["rider_cost_per_order"]),
            }
            for row in hourly_costs.to_dict(orient="records")
        ],
    }


def build_audit_summary(
    frames: dict[str, pd.DataFrame],
    dataset_profiles: dict[str, dict[str, Any]],
    statuses: dict[str, Any],
    duplicates: dict[str, Any],
    timestamps: dict[str, Any],
    cities: dict[str, Any],
    relationships: dict[str, Any],
    costs: dict[str, Any],
) -> dict[str, Any]:
    """Assemble machine-readable audit evidence and preliminary comparisons."""
    actual_counts = {
        "orders_raw_rows": len(frames["orders"]),
        "repeated_order_id_extra_rows": duplicates["repeated_order_id_extra_rows"],
        "exact_duplicate_extra_rows": duplicates["exact_duplicate_extra_rows"],
        "utc_stamped_order_rows": timestamps["orders_created_at"].get(
            "explicit_utc_rows", 0
        ),
        "test_order_rows": statuses["category_counts"]["test_orders"],
        "refunded_order_rows": statuses["category_counts"]["refunded"],
        "cancelled_order_rows": statuses["category_counts"]["cancelled"],
        "delivered_order_rows": statuses["category_counts"]["delivered"],
    }
    try:
        preliminary_counts = json.loads(AUDIT_REFERENCE_COUNTS.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            "Private preliminary audit references are not distributed. "
            "Provide data/private/audit_reference_counts.json before building the audit summary."
        ) from exc
    if (
        not isinstance(preliminary_counts, dict)
        or set(preliminary_counts) != set(actual_counts)
        or any(type(value) is not int or value < 0 for value in preliminary_counts.values())
    ):
        raise ValueError("Private preliminary audit references must contain the expected nonnegative integer counts.")
    comparison = {
        metric: {
            "preliminary": preliminary,
            "actual": int(actual_counts[metric]),
            "difference_actual_minus_preliminary": int(actual_counts[metric] - preliminary),
            "matches": bool(actual_counts[metric] == preliminary),
        }
        for metric, preliminary in preliminary_counts.items()
    }

    identified_risks = [
        "Duplicate order IDs may represent exact copies or conflicting source-system records; do not remove them until each case is understood.",
        "Mixed timezone-aware UTC and timezone-naive order timestamps can misclassify night orders unless source-system timezone semantics are confirmed.",
        "City values vary in spelling, casing, or whitespace and can split city-level reporting.",
        "Unmatched foreign keys and refund links require business interpretation; they are not automatically data errors.",
        "Missing field values and invalid timestamp strings should be resolved using documented source rules before analysis.",
    ]
    recommended_actions = [
        "Preserve raw files and create versioned derived datasets for all cleaning.",
        "Review repeated order IDs, distinguishing exact duplicated rows from conflicting records before applying a documented retention rule.",
        "Confirm timestamp semantics by source_system; then convert explicit UTC timestamps and consistently represent naive IST values in a derived timestamp field.",
        "Apply an explicit, reviewed alias map to city values while retaining each original value.",
        "Investigate unmatched dimension keys and refund links with business owners, documenting accepted exceptions.",
        "Keep test, cancellation, and refund rows available; apply analysis-specific inclusion rules only in later analytical layers.",
    ]
    return {
        "project": "Zippto Night Owl",
        "audit_scope": "Initial non-destructive data audit only; no business answers or margin calculations.",
        "dataset_profiles": dataset_profiles,
        "order_status_analysis": statuses,
        "duplicate_analysis": duplicates,
        "timestamp_findings": timestamps,
        "city_findings": cities,
        "referential_integrity_findings": relationships,
        "cost_configuration": costs,
        "preliminary_count_comparison": comparison,
        "identified_risks": identified_risks,
        "recommended_cleaning_actions": recommended_actions,
        "raw_data_modified": False,
    }


def save_audit_outputs(
    summary: dict[str, Any], profile: pd.DataFrame, outputs_dir: Path
) -> tuple[Path, Path]:
    """Write the requested derived audit artifacts, leaving source files untouched."""
    outputs_dir.mkdir(parents=True, exist_ok=True)
    summary_path = outputs_dir / "data_audit_summary.json"
    profile_path = outputs_dir / "data_profile.csv"
    with summary_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    profile.to_csv(profile_path, index=False, encoding="utf-8")
    return summary_path, profile_path
