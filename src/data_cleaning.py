"""Reproducible, traceable transformations for Zippto order data."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from data_audit import CITY_ALIASES, load_inputs


IST = "Asia/Kolkata"
UTC_SUFFIX_PATTERN = re.compile(r"(?:Z|[+-]00:?00)$", re.IGNORECASE)
OFFSET_SUFFIX_PATTERN = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)

REQUIRED_ORDER_COLUMNS = (
    "order_id",
    "customer_id",
    "store_id",
    "rider_id",
    "city",
    "created_at",
    "source_system",
    "status",
    "gmv",
    "discount",
    "delivery_fee",
    "promised_minutes",
    "is_test",
)

CANONICAL_SOURCE_PRIORITY = {"app": 0, "legacy_pos": 1}
TIMESTAMP_NORMALIZED_COLUMNS = {
    "created_at_ist",
    "timestamp_status",
    "is_night_order",
}
DERIVED_CITY_COLUMNS = {"city_raw", "city_standardized"}


@dataclass
class CleaningResult:
    orders_cleaned: pd.DataFrame
    refunds_cleaned: pd.DataFrame
    orders_delivered: pd.DataFrame
    duplicate_conflicts: pd.DataFrame
    audit: dict[str, Any]


def _json_text(values: list[Any]) -> str:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def _is_missing_text(value: Any) -> bool:
    return pd.isna(value) or not str(value).strip()


def _test_flags(values: pd.Series) -> pd.Series:
    """Parse common boolean representations and preserve unknown flags as NA."""
    normalized = values.astype("string").str.strip().str.casefold()
    parsed = normalized.map(
        {
            "true": True,
            "1": True,
            "yes": True,
            "false": False,
            "0": False,
            "no": False,
        }
    )
    return parsed.astype("boolean")


def _city_standardization(values: pd.Series) -> tuple[pd.Series, dict[str, Any]]:
    raw = values.astype("string")
    standardized = raw.str.strip().str.casefold().map(CITY_ALIASES).astype("string")
    entries = []
    for raw_value, count in raw.value_counts(dropna=False).items():
        if pd.isna(raw_value):
            entries.append(
                {
                    "city_raw": None,
                    "city_standardized": None,
                    "row_count": int(count),
                    "mapping_status": "missing",
                }
            )
            continue
        mapped = CITY_ALIASES.get(str(raw_value).strip().casefold())
        entries.append(
            {
                "city_raw": str(raw_value),
                "city_standardized": mapped,
                "row_count": int(count),
                "mapping_status": "mapped" if mapped else "unknown",
            }
        )
    return standardized, {
        "observed_values": entries,
        "unknown_values": [
            item["city_raw"] for item in entries if item["mapping_status"] == "unknown"
        ],
        "missing_city_rows": sum(
            item["row_count"] for item in entries if item["mapping_status"] == "missing"
        ),
    }


def _timestamp_normalization(
    orders: pd.DataFrame,
) -> tuple[pd.Series, pd.Series, pd.Series, dict[str, Any]]:
    """Apply source-specific timezone rules without guessing unknown conventions."""
    raw_text = orders["created_at"].astype("string").str.strip()
    source = orders["source_system"].astype("string").str.strip().str.casefold()
    missing = orders["created_at"].isna() | raw_text.eq("")

    created_at_ist = pd.Series(
        pd.NaT, index=orders.index, dtype=f"datetime64[ns, {IST}]"
    )
    timestamp_status = pd.Series(
        "unsupported_source_system", index=orders.index, dtype="string"
    )
    timestamp_status.loc[missing] = "missing_timestamp"

    app_rows = source.eq("app").fillna(False)
    legacy_rows = source.eq("legacy_pos").fillna(False)
    nonmissing = ~missing

    app_explicit_zone = (
        app_rows
        & nonmissing
        & raw_text.str.contains(OFFSET_SUFFIX_PATTERN, na=False)
    )
    timestamp_status.loc[app_explicit_zone] = "unexpected_timezone_for_app"
    app_naive = app_rows & nonmissing & ~app_explicit_zone
    if app_naive.any():
        parsed_app = pd.to_datetime(
            raw_text.loc[app_naive], format="mixed", errors="coerce"
        )
        valid_app = parsed_app.notna()
        timestamp_status.loc[app_naive] = "invalid_app_timestamp"
        if valid_app.any():
            localized_app = parsed_app.loc[valid_app].dt.tz_localize(
                ZoneInfo(IST), ambiguous="raise", nonexistent="raise"
            )
            created_at_ist.loc[localized_app.index] = localized_app
            timestamp_status.loc[localized_app.index] = "app_naive_interpreted_as_ist"

    legacy_has_utc_suffix = (
        legacy_rows
        & nonmissing
        & raw_text.str.contains(UTC_SUFFIX_PATTERN, na=False)
    )
    legacy_has_other_offset = (
        legacy_rows
        & nonmissing
        & raw_text.str.contains(OFFSET_SUFFIX_PATTERN, na=False)
        & ~raw_text.str.contains(UTC_SUFFIX_PATTERN, na=False)
    )
    legacy_naive = (
        legacy_rows & nonmissing & ~raw_text.str.contains(OFFSET_SUFFIX_PATTERN, na=False)
    )
    timestamp_status.loc[legacy_naive] = "legacy_timestamp_missing_utc_offset"
    timestamp_status.loc[legacy_has_other_offset] = "legacy_timestamp_non_utc_offset"
    if legacy_has_utc_suffix.any():
        parsed_legacy = pd.to_datetime(
            raw_text.loc[legacy_has_utc_suffix],
            format="mixed",
            errors="coerce",
            utc=True,
        )
        valid_legacy = parsed_legacy.notna()
        timestamp_status.loc[legacy_has_utc_suffix] = "invalid_legacy_utc_timestamp"
        if valid_legacy.any():
            localized_legacy = parsed_legacy.loc[valid_legacy].dt.tz_convert(IST)
            created_at_ist.loc[localized_legacy.index] = localized_legacy
            timestamp_status.loc[localized_legacy.index] = "legacy_utc_converted_to_ist"

    valid_time = created_at_ist.notna()
    is_night_order = pd.Series(pd.NA, index=orders.index, dtype="boolean")
    if valid_time.any():
        is_night_order.loc[valid_time] = (
            created_at_ist.loc[valid_time].dt.hour < 4
        ).to_numpy()

    return created_at_ist, timestamp_status, is_night_order, {
        "source_system_rules": {
            "app": "Naive timestamps are interpreted as Asia/Kolkata; aware values are flagged, not reinterpreted.",
            "legacy_pos": "Only timestamps with an explicit zero UTC offset are parsed as UTC and converted to Asia/Kolkata.",
            "other_or_missing_source": "No timezone is inferred; timestamp is left missing and flagged.",
        },
        "row_counts_by_timestamp_status": {
            str(key): int(value)
            for key, value in timestamp_status.value_counts(dropna=False).items()
        },
        "invalid_or_unusable_timestamp_rows": int((~valid_time).sum()),
        "night_definition": "00:00:00 IST <= created_at_ist < 04:00:00 IST",
    }


def validate_timestamp_boundaries() -> dict[str, Any]:
    """Verify local midnight, the 04:00 cutoff, UTC conversion, and no DST shift."""
    app_midnight = pd.Timestamp("2026-09-28 00:00:00").tz_localize(ZoneInfo(IST))
    legacy_midnight = pd.Timestamp("2026-09-27T18:30:00Z").tz_convert(IST)
    app_cutoff = pd.Timestamp("2026-09-28 04:00:00").tz_localize(ZoneInfo(IST))
    legacy_cutoff = pd.Timestamp("2026-09-27T22:30:00Z").tz_convert(IST)

    offsets = {
        month: pd.Timestamp(f"2026-{month:02d}-15 12:00:00")
        .tz_localize(ZoneInfo(IST))
        .utcoffset()
        .total_seconds()
        for month in (1, 6, 12)
    }
    checks = {
        "app_midnight_is_night": app_midnight.hour < 4,
        "legacy_utc_converts_to_same_midnight": legacy_midnight == app_midnight,
        "app_0400_is_not_night": not (app_cutoff.hour < 4),
        "legacy_utc_converts_to_same_0400_cutoff": legacy_cutoff == app_cutoff,
        "asia_kolkata_has_no_observed_dst_offset_change": len(set(offsets.values())) == 1
        and set(offsets.values()) == {19_800.0},
    }
    if not all(checks.values()):
        raise AssertionError(f"IST boundary validation failed: {checks}")
    return {
        "timezone": IST,
        "checks": checks,
        "utc_offsets_seconds_by_month": offsets,
        "passed": True,
    }


def _values_equal(group: pd.DataFrame, column: str) -> bool:
    return group[column].nunique(dropna=False) <= 1


def _group_equivalence(
    group: pd.DataFrame, raw_columns: list[str]
) -> dict[str, Any]:
    raw_differences = [
        column for column in raw_columns if not _values_equal(group, column)
    ]
    transaction_columns = [
        column
        for column in raw_columns
        if column not in {"city", "created_at", "source_system"}
    ]
    transaction_fields_equal = all(
        _values_equal(group, column) for column in transaction_columns
    )
    city_values = group["city_standardized"].dropna().unique()
    city_equivalent = (
        group["city_standardized"].notna().all() and len(city_values) == 1
    )
    time_values = group["created_at_ist"].dropna().unique()
    timestamps_equivalent = (
        group["created_at_ist"].notna().all() and len(time_values) == 1
    )
    source_values = set(group["source_system"].dropna().astype(str).str.casefold())
    supported_sources = source_values.issubset(CANONICAL_SOURCE_PRIORITY)
    equivalent = (
        transaction_fields_equal
        and city_equivalent
        and timestamps_equivalent
        and supported_sources
    )
    return {
        "raw_differing_fields": raw_differences,
        "transaction_fields_equal": bool(transaction_fields_equal),
        "city_equivalent_after_mapping": bool(city_equivalent),
        "timestamps_equivalent_after_normalization": bool(timestamps_equivalent),
        "source_systems": sorted(source_values),
        "equivalent_after_normalization": bool(equivalent),
    }


def _select_canonical_record(group: pd.DataFrame) -> pd.Series:
    """Select representative metadata only after semantic equivalence is proven."""
    ordered = group.assign(
        _source_priority=group["source_system"]
        .astype("string")
        .str.strip()
        .str.casefold()
        .map(CANONICAL_SOURCE_PRIORITY)
        .fillna(len(CANONICAL_SOURCE_PRIORITY))
    ).sort_values(
        ["_source_priority", "source_row_number"],
        kind="stable",
    )
    return ordered.iloc[0].drop(labels="_source_priority")


def _annotate_record(
    record: pd.Series,
    original_group: pd.DataFrame,
    resolution: str,
    is_conflict: bool,
    exact_removed_count: int,
    semantic_removed_count: int,
) -> dict[str, Any]:
    output = record.to_dict()
    output.update(
        {
            "source_row_numbers": _json_text(
                sorted(int(value) for value in original_group["source_row_number"])
            ),
            "source_systems_seen": _json_text(
                sorted(
                    set(
                        original_group["source_system"]
                        .dropna()
                        .astype(str)
                        .tolist()
                    )
                )
            ),
            "source_cities_seen": _json_text(
                sorted(
                    set(
                        original_group["city_raw"]
                        .dropna()
                        .astype(str)
                        .tolist()
                    )
                )
            ),
            "canonical_source_row_number": int(record["source_row_number"]),
            "duplicate_resolution": resolution,
            "duplicate_group_raw_row_count": int(len(original_group)),
            "exact_duplicate_extra_copies_removed": int(exact_removed_count),
            "semantic_duplicate_extra_rows_collapsed": int(semantic_removed_count),
            "is_duplicate_conflict": bool(is_conflict),
        }
    )
    return output


def _build_conflict_report(
    enriched: pd.DataFrame,
    raw_columns: list[str],
    exact_duplicate_mask: pd.Series,
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Report every repeated-ID group with non-identical raw source records."""
    repeated_raw = enriched["order_id"].duplicated(keep=False)
    original_repeated = enriched.loc[repeated_raw]
    non_exact = enriched.loc[~exact_duplicate_mask]
    repeated_non_exact = non_exact["order_id"].duplicated(keep=False)
    original_groups = {
        order_id: group
        for order_id, group in original_repeated.groupby(
            "order_id", sort=False, dropna=False
        )
    }
    exact_removed_by_id = (
        enriched.loc[exact_duplicate_mask]
        .groupby("order_id", dropna=False)
        .size()
        .astype(int)
        .to_dict()
    )
    group_decisions: dict[str, dict[str, Any]] = {}
    conflict_rows: list[pd.DataFrame] = []

    for order_id, group in non_exact.loc[repeated_non_exact].groupby(
        "order_id", sort=False, dropna=False
    ):
        equivalence = _group_equivalence(group, raw_columns)
        if not equivalence["raw_differing_fields"]:
            continue
        resolved = equivalence["equivalent_after_normalization"]
        decision = {
            **equivalence,
            "normalized_statuses": sorted(
                group["status_normalized"].dropna().astype(str).unique().tolist()
            ),
            "classification": (
                "equivalent_after_normalization"
                if resolved
                else "unresolved_material_or_metadata_conflict"
            ),
            "canonical_source_row_number": None,
            "canonical_selection_policy": None,
            "exact_duplicate_extra_copies_removed": int(
                exact_removed_by_id.get(order_id, 0)
            ),
            "semantic_duplicate_extra_rows_collapsed": (
                int(len(group) - 1) if resolved else 0
            ),
        }
        if resolved:
            representative = _select_canonical_record(group)
            decision["canonical_source_row_number"] = int(
                representative["source_row_number"]
            )
            decision["canonical_selection_policy"] = (
                "Only after all transaction fields, standardized city, and IST instant "
                "match: prefer app as representative metadata, then earliest source row. "
                "This tie-break does not assert source authority; every source row and "
                "source system remains in provenance."
            )

        group_decisions[str(order_id)] = decision
        report_group = original_groups[order_id].copy()
        report_group["conflicting_raw_fields"] = _json_text(
            equivalence["raw_differing_fields"]
        )
        report_group["group_source_systems"] = _json_text(
            equivalence["source_systems"]
        )
        report_group["same_transaction_fields"] = equivalence[
            "transaction_fields_equal"
        ]
        report_group["same_city_after_mapping"] = equivalence[
            "city_equivalent_after_mapping"
        ]
        report_group["same_instant_after_timezone_normalization"] = equivalence[
            "timestamps_equivalent_after_normalization"
        ]
        report_group["conflict_classification"] = decision["classification"]
        report_group["canonical_source_row_number"] = decision[
            "canonical_source_row_number"
        ]
        report_group["canonical_selection_policy"] = decision[
            "canonical_selection_policy"
        ]
        report_group["exact_duplicate_extra_row"] = exact_duplicate_mask.loc[
            report_group.index
        ].to_numpy()
        conflict_rows.append(report_group)

    if conflict_rows:
        conflicts = pd.concat(conflict_rows, ignore_index=True)
        conflicts = conflicts.sort_values(
            ["order_id", "source_row_number"], kind="stable"
        ).reset_index(drop=True)
    else:
        conflicts = enriched.head(0).copy()
        for column, dtype in (
            ("conflicting_raw_fields", "string"),
            ("group_source_systems", "string"),
            ("same_transaction_fields", "bool"),
            ("same_city_after_mapping", "bool"),
            ("same_instant_after_timezone_normalization", "bool"),
            ("conflict_classification", "string"),
            ("canonical_source_row_number", "Int64"),
            ("canonical_selection_policy", "string"),
            ("exact_duplicate_extra_row", "bool"),
        ):
            conflicts[column] = pd.Series(dtype=dtype)

    return conflicts, group_decisions


def _build_refunds(
    orders_cleaned: pd.DataFrame,
) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, Any]]:
    refund_mask = orders_cleaned["status_normalized"].eq("REFUNDED")
    refunds = orders_cleaned.loc[refund_mask].copy()
    refunds["refund_id_raw"] = refunds["order_id"].astype("string")
    has_suffix = refunds["refund_id_raw"].str.endswith("-R", na=False)
    refunds["refund_suffix_valid"] = has_suffix.astype("boolean")
    refunds["original_order_id"] = refunds["refund_id_raw"].where(
        has_suffix,
        pd.NA,
    ).str.replace(r"-R$", "", regex=True)

    numeric_gmv = pd.to_numeric(refunds["gmv"], errors="coerce")
    negative_amount = numeric_gmv.lt(0)
    refunds["refunded_gmv"] = (-numeric_gmv).where(negative_amount)
    refunds["refund_sign_status"] = "unexpected_nonnegative_gmv"
    refunds.loc[numeric_gmv.isna(), "refund_sign_status"] = "missing_or_invalid_gmv"
    refunds.loc[negative_amount, "refund_sign_status"] = "negative_gmv_confirmed"

    delivered_ids = set(
        orders_cleaned.loc[
            orders_cleaned["status_normalized"].eq("DELIVERED"), "order_id"
        ].dropna()
    )
    refunds["matches_delivered_order"] = refunds["original_order_id"].isin(
        delivered_ids
    ).astype("boolean")
    refunds["refund_quarantined"] = (
        refunds["is_duplicate_conflict"].fillna(False)
        | ~refunds["refund_suffix_valid"].fillna(False)
        | ~refunds["matches_delivered_order"].fillna(False)
        | ~refunds["refund_sign_status"].eq("negative_gmv_confirmed")
    ).astype("boolean")

    valid_ids = refunds["original_order_id"].notna()
    aggregates: list[dict[str, Any]] = []
    if valid_ids.any():
        grouped = refunds.loc[valid_ids].groupby(
            "original_order_id", sort=True, dropna=False
        )
        for original_order_id, group in grouped:
            valid_amounts = group.loc[
                group["refund_sign_status"].eq("negative_gmv_confirmed"),
                "refunded_gmv",
            ]
            aggregates.append(
                {
                    "original_order_id": str(original_order_id),
                    "refund_transaction_rows": int(len(group)),
                    "refunded_gmv_including_quarantined": float(
                        valid_amounts.sum(min_count=1)
                    )
                    if not valid_amounts.empty
                    else None,
                    "refunded_gmv_excluding_quarantined": float(
                        group.loc[
                            ~group["refund_quarantined"].fillna(True)
                            & group["refund_sign_status"].eq(
                                "negative_gmv_confirmed"
                            ),
                            "refunded_gmv",
                        ].sum(min_count=1)
                    )
                    if (
                        ~group["refund_quarantined"].fillna(True)
                        & group["refund_sign_status"].eq("negative_gmv_confirmed")
                    ).any()
                    else None,
                    "quarantined_refund_rows": int(
                        group["refund_quarantined"].fillna(True).sum()
                    ),
                    "matches_delivered_order": bool(
                        group["matches_delivered_order"].fillna(False).all()
                    ),
                    "quarantined": bool(
                        group["refund_quarantined"].fillna(True).any()
                    ),
                }
            )

    sign_counts = {
        str(key): int(value)
        for key, value in refunds["refund_sign_status"].value_counts().items()
    }
    unmatched_mask = ~refunds["matches_delivered_order"].fillna(False)
    unmatched_refunds = [
        {
            "refund_id_raw": (
                None if pd.isna(row["refund_id_raw"]) else str(row["refund_id_raw"])
            ),
            "original_order_id": (
                None
                if pd.isna(row["original_order_id"])
                else str(row["original_order_id"])
            ),
            "gmv": None if pd.isna(row["gmv"]) else float(row["gmv"]),
            "refunded_gmv": (
                None
                if pd.isna(row["refunded_gmv"])
                else float(row["refunded_gmv"])
            ),
        }
        for _, row in refunds.loc[unmatched_mask].iterrows()
    ]
    summary = {
        "refund_rows_after_duplicate_resolution": int(len(refunds)),
        "refund_rows_with_documented_terminal_suffix": int(has_suffix.sum()),
        "refund_rows_missing_documented_suffix": int((~has_suffix).sum()),
        "refund_rows_matching_delivered_orders": int(
            refunds["matches_delivered_order"].fillna(False).sum()
        ),
        "refund_rows_not_matching_delivered_orders": int(
            (~refunds["matches_delivered_order"].fillna(False)).sum()
        ),
        "unmatched_original_order_id_examples": [
            str(value)
            for value in refunds.loc[
                ~refunds["matches_delivered_order"].fillna(False),
                "original_order_id",
            ]
            .dropna()
            .drop_duplicates()
            .head(20)
        ],
        "unmatched_refunds_with_amounts": unmatched_refunds,
        "refund_gmv_sign_findings": sign_counts,
        "refund_rows_quarantined": int(
            refunds["refund_quarantined"].fillna(True).sum()
        ),
        "distinct_original_order_ids": int(
            refunds["original_order_id"].nunique(dropna=True)
        ),
        "original_orders_with_multiple_refund_rows": int(
            sum(item["refund_transaction_rows"] > 1 for item in aggregates)
        ),
        "total_refunded_gmv_including_quarantined": float(
            refunds["refunded_gmv"].sum(min_count=1)
        )
        if refunds["refunded_gmv"].notna().any()
        else None,
        "total_refunded_gmv_excluding_quarantined": float(
            refunds.loc[
                ~refunds["refund_quarantined"].fillna(True), "refunded_gmv"
            ].sum(min_count=1)
        )
        if (
            ~refunds["refund_quarantined"].fillna(True)
            & refunds["refunded_gmv"].notna()
        ).any()
        else None,
        "refunds_by_original_order": aggregates,
        "policy": (
            "Keep refund rows at transaction-row grain after exact/verified "
            "source-copy resolution; never deduplicate by original_order_id. "
            "Original IDs are preserved and only the documented terminal -R "
            "suffix is removed for linkage. Negative GMV is reported as a "
            "positive refunded amount. Unresolved duplicate groups remain "
            "available but their aggregates are marked quarantined."
        ),
    }
    return refunds, aggregates, summary


def clean_orders(raw_orders: pd.DataFrame) -> CleaningResult:
    """Normalize order records, resolve proven copies, and retain unresolved groups."""
    missing_columns = [
        column for column in REQUIRED_ORDER_COLUMNS if column not in raw_orders
    ]
    if missing_columns:
        raise ValueError(f"Orders dataset is missing required columns: {missing_columns}")
    if raw_orders["order_id"].isna().any():
        raise ValueError("Orders contain missing order_id values; cannot deduplicate safely.")

    raw = raw_orders.copy(deep=True).reset_index(drop=True)
    raw_columns = list(raw.columns)
    raw.insert(0, "source_row_number", range(1, len(raw) + 1))
    raw["city_raw"] = raw["city"].copy()
    raw["city_standardized"], city_audit = _city_standardization(raw["city"])
    raw["status_normalized"] = (
        raw["status"].astype("string").str.strip().str.upper()
    )
    raw["is_test_order"] = _test_flags(raw["is_test"])
    (
        raw["created_at_ist"],
        raw["timestamp_status"],
        raw["is_night_order"],
        timestamp_audit,
    ) = _timestamp_normalization(raw)

    exact_duplicate_mask = raw[raw_columns].duplicated(keep="first")
    exact_removed = raw.loc[exact_duplicate_mask].copy()
    exact_removed_by_id = (
        exact_removed.groupby("order_id", sort=False).size().astype(int).to_dict()
    )
    exact_removed_source_rows = [
        int(value) for value in exact_removed["source_row_number"].tolist()
    ]

    conflict_report, group_decisions = _build_conflict_report(
        raw, raw_columns, exact_duplicate_mask
    )
    remaining = raw.loc[~exact_duplicate_mask].copy()
    repeated_raw = raw["order_id"].duplicated(keep=False)
    original_groups = {
        order_id: group
        for order_id, group in raw.loc[repeated_raw].groupby(
            "order_id", sort=False, dropna=False
        )
    }
    remaining_counts = remaining["order_id"].value_counts()
    repeated_remaining_ids = set(remaining_counts[remaining_counts > 1].index)
    single_records = remaining.loc[
        ~remaining["order_id"].isin(repeated_remaining_ids)
    ].copy()
    single_records["source_row_numbers"] = "[]"
    single_records["source_systems_seen"] = "[]"
    single_records["source_cities_seen"] = "[]"
    single_records["canonical_source_row_number"] = single_records[
        "source_row_number"
    ].astype("int64")
    single_records["duplicate_resolution"] = "no_duplicate"
    single_records["duplicate_group_raw_row_count"] = 1
    single_records["exact_duplicate_extra_copies_removed"] = 0
    single_records["semantic_duplicate_extra_rows_collapsed"] = 0
    single_records["is_duplicate_conflict"] = False

    single_index_by_id = {
        order_id: index
        for index, order_id in single_records["order_id"].items()
    }
    for order_id, count in exact_removed_by_id.items():
        index = single_index_by_id.get(order_id)
        if index is None:
            continue
        original_group = original_groups[order_id]
        single_records.at[index, "source_row_numbers"] = _json_text(
            sorted(int(value) for value in original_group["source_row_number"])
        )
        single_records.at[index, "source_systems_seen"] = _json_text(
            sorted(
                set(
                    original_group["source_system"]
                    .dropna()
                    .astype(str)
                    .tolist()
                )
            )
        )
        single_records.at[index, "source_cities_seen"] = _json_text(
            sorted(
                set(original_group["city_raw"].dropna().astype(str).tolist())
            )
        )
        single_records.at[index, "duplicate_resolution"] = (
            "exact_duplicate_extra_copies_removed"
        )
        single_records.at[index, "duplicate_group_raw_row_count"] = len(
            original_group
        )
        single_records.at[index, "exact_duplicate_extra_copies_removed"] = int(
            count
        )

    duplicate_records: list[dict[str, Any]] = []
    semantic_copies_collapsed = 0
    semantic_removed_by_status: dict[str, int] = {}
    unresolved_conflict_rows = 0

    repeated_records = remaining.loc[
        remaining["order_id"].isin(repeated_remaining_ids)
    ]
    for order_id, group in repeated_records.groupby(
        "order_id", sort=False, dropna=False
    ):
        original_group = original_groups[order_id]
        exact_removed_count = int(exact_removed_by_id.get(order_id, 0))
        decision = group_decisions.get(str(order_id))
        if decision and decision["equivalent_after_normalization"]:
            chosen = _select_canonical_record(group)
            semantic_removed_count = len(group) - 1
            semantic_copies_collapsed += semantic_removed_count
            group_status = str(chosen["status_normalized"])
            semantic_removed_by_status[group_status] = (
                semantic_removed_by_status.get(group_status, 0)
                + semantic_removed_count
            )
            duplicate_records.append(
                _annotate_record(
                    chosen,
                    original_group,
                    "equivalent_records_collapsed_after_normalization",
                    False,
                    exact_removed_count,
                    semantic_removed_count,
                )
            )
        elif decision:
            unresolved_conflict_rows += len(group)
            for _, row in group.iterrows():
                duplicate_records.append(
                    _annotate_record(
                        row,
                        original_group,
                        "unresolved_conflict_quarantined",
                        True,
                        exact_removed_count,
                        0,
                    )
                )

    orders_cleaned = pd.concat(
        [single_records, pd.DataFrame.from_records(duplicate_records)],
        ignore_index=True,
        sort=False,
    ).sort_values("source_row_number", kind="stable").reset_index(drop=True)

    conflict_rows = orders_cleaned["is_duplicate_conflict"].fillna(False)
    known_test = orders_cleaned["is_test_order"].eq(True).fillna(False)
    unknown_test = orders_cleaned["is_test_order"].isna()
    status_is_delivered = orders_cleaned["status_normalized"].eq("DELIVERED")
    eligible = (
        ~conflict_rows
        & orders_cleaned["is_test_order"].eq(False).fillna(False)
        & status_is_delivered
    )
    orders_delivered = orders_cleaned.loc[eligible].copy().reset_index(drop=True)

    refunds_cleaned, _, refund_audit = _build_refunds(orders_cleaned)
    cleaned_nonconflict = orders_cleaned.loc[~conflict_rows]
    test_excluded_after_conflict = int(
        cleaned_nonconflict["is_test_order"].eq(True).fillna(False).sum()
    )
    unknown_test_excluded_after_conflict = int(
        cleaned_nonconflict["is_test_order"].isna().sum()
    )
    after_known_test = cleaned_nonconflict.loc[
        cleaned_nonconflict["is_test_order"].eq(False).fillna(False)
    ]
    non_delivered_excluded = int(
        (~after_known_test["status_normalized"].eq("DELIVERED")).sum()
    )

    timestamp_validation = validate_timestamp_boundaries()
    duplicate_classifications: dict[str, int] = {}
    differing_field_counts: dict[str, int] = {}
    source_system_combinations: dict[str, int] = {}
    groups_with_equal_transaction_fields = 0
    groups_with_equivalent_cities = 0
    groups_with_equivalent_instants = 0
    for decision in group_decisions.values():
        classification = decision["classification"]
        duplicate_classifications[classification] = (
            duplicate_classifications.get(classification, 0) + 1
        )
        for field in decision["raw_differing_fields"]:
            differing_field_counts[field] = differing_field_counts.get(field, 0) + 1
        source_label = "|".join(decision["source_systems"]) or "MISSING"
        source_system_combinations[source_label] = (
            source_system_combinations.get(source_label, 0) + 1
        )
        groups_with_equal_transaction_fields += int(
            decision["transaction_fields_equal"]
        )
        groups_with_equivalent_cities += int(
            decision["city_equivalent_after_mapping"]
        )
        groups_with_equivalent_instants += int(
            decision["timestamps_equivalent_after_normalization"]
        )

    exact_removed_by_status = {
        str(key): int(value)
        for key, value in exact_removed["status_normalized"].value_counts(
            dropna=False
        ).items()
    }

    audit = {
        "project": "Zippto Night Owl",
        "scope": "Non-destructive Phase 2 cleaning and transformation; no business answers, contribution margins, or experiment analysis.",
        "original_order_row_count": int(len(raw_orders)),
        "rows_removed_by_transformation": {
            "exact_duplicate_extra_copies_removed": int(exact_duplicate_mask.sum()),
            "exact_duplicate_source_row_numbers_removed": exact_removed_source_rows,
            "equivalent_duplicate_extra_rows_collapsed": int(
                semantic_copies_collapsed
            ),
            "unresolved_conflict_rows_retained_in_orders_cleaned": int(
                unresolved_conflict_rows
            ),
            "unresolved_conflict_rows_quarantined_from_orders_delivered": int(
                unresolved_conflict_rows
            ),
            "test_rows_excluded_from_orders_delivered_after_conflict_filter": (
                test_excluded_after_conflict
            ),
            "unknown_test_flag_rows_excluded_from_orders_delivered": (
                unknown_test_excluded_after_conflict
            ),
            "non_delivered_rows_excluded_after_conflict_and_test_filters": (
                non_delivered_excluded
            ),
        },
        "duplicate_decisions": {
            "exact_duplicate_extra_rows_removed": int(exact_duplicate_mask.sum()),
            "exact_duplicate_extra_rows_removed_by_status": exact_removed_by_status,
            "exact_duplicate_order_ids_affected": int(
                sum(count > 0 for count in exact_removed_by_id.values())
            ),
            "conflicting_order_ids_investigated": int(len(group_decisions)),
            "conflict_classifications": duplicate_classifications,
            "raw_differing_fields_group_frequency": differing_field_counts,
            "source_system_combinations": source_system_combinations,
            "groups_with_equal_transaction_fields": groups_with_equal_transaction_fields,
            "groups_with_equivalent_standardized_cities": groups_with_equivalent_cities,
            "groups_with_equivalent_normalized_instants": groups_with_equivalent_instants,
            "equivalent_duplicate_extra_rows_collapsed_by_status": (
                semantic_removed_by_status
            ),
            "unresolved_conflict_order_ids": [
                order_id
                for order_id, decision in group_decisions.items()
                if not decision["equivalent_after_normalization"]
            ],
            "unresolved_conflict_rows": int(unresolved_conflict_rows),
            "canonical_policy": (
                "Remove only full-row exact extra copies. For repeated IDs, collapse "
                "a group only when all non-metadata transaction fields are identical, "
                "the standardized city is identical, and all timestamps normalize to "
                "the same valid IST instant. Use app as representative metadata when "
                "present, otherwise legacy_pos; tie-break by earliest source row. This "
                "is a deterministic representative choice, not a claim of source "
                "authority. "
                "Retain every source row number, source system, source city, and the "
                "full raw conflict group in duplicate_conflicts.csv. Groups failing "
                "any equivalence check remain in orders_cleaned and are quarantined "
                "from orders_delivered."
            ),
        },
        "timestamp_conversions": {
            **timestamp_audit,
            "boundary_and_daylight_validation": timestamp_validation,
            "raw_created_at_preserved": True,
            "raw_source_system_preserved": True,
        },
        "city_standardization": {
            **city_audit,
            "mapping_source": "Explicit aliases from src/data_audit.py; unknown values are left null.",
            "raw_city_preserved_in_city_raw": True,
        },
        "test_and_status_handling": {
            "raw_test_flagged_rows": int(raw["is_test_order"].eq(True).fillna(False).sum()),
            "raw_test_rows_by_status": {
                str(key): int(value)
                for key, value in raw.loc[
                    raw["is_test_order"].eq(True).fillna(False), "status_normalized"
                ]
                .value_counts(dropna=False)
                .items()
            },
            "analysis_ready_policy": (
                "orders_delivered contains only normalized DELIVERED records with an "
                "explicit false test flag and no unresolved duplicate conflict. Rows "
                "with invalid timestamps or unknown cities remain present with flags "
                "rather than being silently discarded."
            ),
        },
        "refund_reconciliation": refund_audit,
        "final_row_counts": {
            "orders_cleaned": int(len(orders_cleaned)),
            "refunds_cleaned": int(len(refunds_cleaned)),
            "orders_delivered": int(len(orders_delivered)),
            "duplicate_conflicts_csv_rows": int(len(conflict_report)),
        },
        "raw_data_modified": False,
    }
    return CleaningResult(
        orders_cleaned=orders_cleaned,
        refunds_cleaned=refunds_cleaned.reset_index(drop=True),
        orders_delivered=orders_delivered,
        duplicate_conflicts=conflict_report,
        audit=audit,
    )


def sha256_raw_files(raw_dir: Path) -> dict[str, str]:
    """Hash raw files for before/after immutability verification."""
    hashes: dict[str, str] = {}
    for path in sorted(raw_dir.iterdir(), key=lambda item: item.name.casefold()):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            hashes[path.name] = digest
    return hashes


def write_cleaning_outputs(
    result: CleaningResult, processed_dir: Path, outputs_dir: Path
) -> dict[str, Path]:
    """Write all requested Parquet and audit outputs with explicit PyArrow use."""
    processed_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "orders_cleaned": processed_dir / "orders_cleaned.parquet",
        "refunds_cleaned": processed_dir / "refunds_cleaned.parquet",
        "orders_delivered": processed_dir / "orders_delivered.parquet",
        "duplicate_conflicts": outputs_dir / "duplicate_conflicts.csv",
        "cleaning_audit": outputs_dir / "cleaning_audit.json",
    }
    result.orders_cleaned.to_parquet(
        paths["orders_cleaned"], engine="pyarrow", compression="snappy", index=False
    )
    result.refunds_cleaned.to_parquet(
        paths["refunds_cleaned"], engine="pyarrow", compression="snappy", index=False
    )
    result.orders_delivered.to_parquet(
        paths["orders_delivered"], engine="pyarrow", compression="snappy", index=False
    )
    result.duplicate_conflicts.to_csv(
        paths["duplicate_conflicts"], index=False, encoding="utf-8"
    )
    with paths["cleaning_audit"].open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(result.audit, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    return paths


def run_cleaning(
    raw_dir: Path, processed_dir: Path, outputs_dir: Path
) -> tuple[CleaningResult, dict[str, Path]]:
    """Load source files, transform orders, and write all requested artifacts."""
    before_hashes = sha256_raw_files(raw_dir)
    frames, _ = load_inputs(raw_dir)
    result = clean_orders(frames["orders"])
    after_load_hashes = sha256_raw_files(raw_dir)
    if before_hashes != after_load_hashes:
        raise RuntimeError("Raw files changed while loading; refusing to continue.")

    result.audit["raw_file_sha256"] = before_hashes
    paths = write_cleaning_outputs(result, processed_dir, outputs_dir)
    after_write_hashes = sha256_raw_files(raw_dir)
    if before_hashes != after_write_hashes:
        raise RuntimeError("Raw files changed during cleaning; verify source integrity.")
    result.audit["raw_files_unchanged_after_write"] = True
    with paths["cleaning_audit"].open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(result.audit, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    return result, paths
