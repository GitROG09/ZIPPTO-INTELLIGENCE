-- CHECK: delivered_population
SELECT
    COUNT(*) AS row_count,
    COUNT(DISTINCT order_id) AS distinct_order_ids,
    COUNT(*) FILTER (WHERE status_normalized <> 'DELIVERED') AS non_delivered_rows,
    COUNT(*) FILTER (WHERE is_test_order IS DISTINCT FROM false) AS test_or_unknown_rows,
    COUNT(*) FILTER (WHERE is_duplicate_conflict IS DISTINCT FROM false) AS conflict_rows,
    COUNT(*) FILTER (WHERE created_at_ist IS NULL) AS missing_normalized_timestamps
FROM orders_delivered;

-- CHECK: local_night_classification
SELECT COUNT(*) AS mismatch_rows
FROM orders_cleaned
WHERE created_at_ist IS NOT NULL
  AND is_night_order IS DISTINCT FROM
      (EXTRACT('hour' FROM created_at_ist AT TIME ZONE 'Asia/Kolkata') < 4);

-- CHECK: city_standardization
SELECT
    COUNT(*) FILTER (
        WHERE city_standardized IS NULL
           OR city_standardized NOT IN ('Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad')
    ) AS unknown_or_missing_city_rows
FROM orders_delivered;

-- CHECK: assignment_integrity
SELECT
    COUNT(*) AS assignment_rows,
    COUNT(DISTINCT customer_id) AS distinct_assigned_customers,
    COUNT(*) FILTER (WHERE experiment_group NOT IN ('free_delivery', 'control')) AS invalid_group_rows,
    COUNT(*) FILTER (WHERE assigned_at IS NULL) AS missing_assignment_dates
FROM experiment_assignments;

-- CHECK: assigned_customer_coverage
SELECT COUNT(*) AS assignments_without_customer
FROM experiment_assignments a
LEFT JOIN customers c USING (customer_id)
WHERE c.customer_id IS NULL;

-- CHECK: delivered_customer_assignment_coverage
SELECT COUNT(DISTINCT o.customer_id) AS delivered_customers_without_assignment
FROM orders_delivered o
LEFT JOIN experiment_assignments a USING (customer_id)
WHERE a.customer_id IS NULL;

-- CHECK: refund_integrity
SELECT
    COUNT(*) AS refund_rows,
    COUNT(*) FILTER (WHERE refund_suffix_valid IS DISTINCT FROM true) AS invalid_suffix_rows,
    COUNT(*) FILTER (WHERE matches_delivered_order IS DISTINCT FROM true) AS unmatched_refund_rows,
    COUNT(*) FILTER (WHERE refund_quarantined IS DISTINCT FROM false) AS quarantined_refund_rows,
    COUNT(*) FILTER (WHERE refunded_gmv < 0 OR refunded_gmv IS NULL) AS invalid_refund_amount_rows,
    SUM(refunded_gmv) AS total_refunded_gmv
FROM refunds_cleaned;

-- CHECK: refund_reconciliation
WITH refund_totals AS (
    SELECT original_order_id, SUM(refunded_gmv) AS refunded_gmv
    FROM refunds_cleaned
    WHERE refund_suffix_valid AND matches_delivered_order AND NOT refund_quarantined
    GROUP BY original_order_id
)
SELECT
    COUNT(*) AS delivered_order_rows,
    COUNT(DISTINCT order_id) AS distinct_delivered_order_ids,
    COUNT(*) FILTER (WHERE r.original_order_id IS NOT NULL) AS delivered_orders_with_refunds,
    COALESCE(SUM(r.refunded_gmv), 0) AS reconciled_refunded_gmv
FROM orders_delivered o
LEFT JOIN refund_totals r ON r.original_order_id = o.order_id;

-- CHECK: dimension_join_cardinality
SELECT
    (SELECT COUNT(*) FROM orders_delivered) AS source_order_rows,
    COUNT(*) AS joined_rows,
    COUNT(DISTINCT o.order_id) AS joined_distinct_order_ids
FROM orders_delivered o
LEFT JOIN customers c USING (customer_id)
LEFT JOIN stores s USING (store_id)
LEFT JOIN riders r USING (rider_id);

-- CHECK: night_store_eligibility
SELECT COUNT(*) AS night_orders_at_ineligible_or_unknown_stores
FROM orders_delivered o
LEFT JOIN stores s USING (store_id)
WHERE o.is_night_order
  AND s.night_enabled IS DISTINCT FROM true;

-- CHECK: rider_cost_hour_coverage
SELECT
    COUNT(*) AS cost_rows,
    COUNT(DISTINCT hour) AS distinct_hours,
    MIN(hour) AS minimum_hour,
    MAX(hour) AS maximum_hour,
    COUNT(*) FILTER (WHERE hour < 0 OR hour > 23 OR rider_cost_per_order IS NULL)
        AS invalid_cost_rows
FROM cost_rider_by_hour;

-- CHECK: raw_utc_timestamp_count
SELECT COUNT(*) AS explicit_utc_timestamp_rows
FROM raw_orders
WHERE regexp_matches(CAST(created_at AS VARCHAR), '(?i)(Z|[+-]00:?00)$');

-- CHECK: duplicate_removal_audit
SELECT
    original_order_row_count,
    rows_removed_by_transformation.exact_duplicate_extra_copies_removed
        AS exact_duplicate_extra_rows_removed,
    rows_removed_by_transformation.equivalent_duplicate_extra_rows_collapsed
        AS equivalent_duplicate_extra_rows_collapsed,
    rows_removed_by_transformation.unresolved_conflict_rows_quarantined_from_orders_delivered
        AS unresolved_conflict_rows_quarantined,
    final_row_counts.orders_cleaned AS cleaned_rows,
    (SELECT COUNT(*) FROM orders_cleaned) AS orders_cleaned_actual,
    final_row_counts.orders_delivered AS delivered_rows,
    raw_data_modified,
    raw_files_unchanged_after_write
FROM cleaning_audit;
