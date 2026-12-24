-- Q1: Count cleaned delivered orders across all 16 weeks.
SELECT COUNT(*) AS delivered_order_count
FROM orders_delivered;

-- Q2: Net GMV by city since launch, ranked by net GMV.
WITH refund_totals AS (
    SELECT original_order_id, SUM(refunded_gmv) AS refunded_gmv
    FROM refunds_cleaned
    WHERE refund_suffix_valid AND matches_delivered_order AND NOT refund_quarantined
    GROUP BY original_order_id
),
city_totals AS (
    SELECT
        o.city_standardized AS city,
        SUM(o.gmv) AS gmv,
        SUM(COALESCE(r.refunded_gmv, 0)) AS refunded_gmv
    FROM orders_delivered o
    LEFT JOIN refund_totals r ON r.original_order_id = o.order_id
    WHERE o.created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
    GROUP BY o.city_standardized
)
SELECT
    city,
    gmv,
    refunded_gmv,
    gmv - refunded_gmv AS net_gmv,
    RANK() OVER (ORDER BY gmv - refunded_gmv DESC) AS net_gmv_rank
FROM city_totals
ORDER BY net_gmv_rank, city;

-- Q3: Night orders as a percentage of delivered orders since launch.
SELECT
    COUNT(*) FILTER (WHERE is_night_order) AS night_order_count,
    COUNT(*) AS delivered_order_count,
    100.0 * COUNT(*) FILTER (WHERE is_night_order) / NULLIF(COUNT(*), 0) AS night_order_percentage
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30';

-- Q4: Night and day AOV using gross merchandise value.
SELECT
    CASE WHEN is_night_order THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS order_count,
    SUM(gmv) AS gmv,
    AVG(gmv) AS aov
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY daypart
ORDER BY daypart;

-- Q5: On-time percentage by night and day.
SELECT
    CASE WHEN is_night_order THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS delivered_order_count,
    COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes) AS on_time_order_count,
    100.0 * COUNT(*) FILTER (WHERE delivered_minutes <= promised_minutes)
        / NULLIF(COUNT(*), 0) AS on_time_percentage
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY daypart
ORDER BY daypart;

-- Q6: Contribution margin per order by daypart, before refund sensitivity.
SELECT
    daypart,
    order_count,
    gross_gmv,
    discounts,
    delivery_fees,
    net_revenue,
    rider_cost,
    packaging_cost,
    allocated_night_store_cost,
    contribution_margin,
    contribution_margin_per_order,
    refunded_gmv,
    contribution_margin_after_refund_sensitivity,
    contribution_margin_after_refund_sensitivity_per_order
FROM unit_econ_daypart
ORDER BY daypart;

-- Q7: City with the most negative contribution margin per night order.
SELECT city, order_count AS night_order_count, contribution_margin, contribution_margin_per_order
FROM unit_econ_city_daypart
WHERE daypart = 'Night'
ORDER BY contribution_margin_per_order ASC, city
LIMIT 1;

-- Q8: Night repeat rate among customers with at least one night order.
WITH customer_night_orders AS (
    SELECT customer_id, COUNT(*) AS night_order_count
    FROM orders_delivered
    WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
      AND is_night_order
    GROUP BY customer_id
)
SELECT
    COUNT(*) FILTER (WHERE night_order_count >= 2) AS repeat_night_customers,
    COUNT(*) AS customers_with_night_order,
    100.0 * COUNT(*) FILTER (WHERE night_order_count >= 2) / NULLIF(COUNT(*), 0)
        AS night_repeat_rate_percentage
FROM customer_night_orders;

-- Q9: Refunded GMV divided by GMV, classified by original order timestamp.
WITH refund_totals AS (
    SELECT original_order_id, SUM(refunded_gmv) AS refunded_gmv
    FROM refunds_cleaned
    WHERE refund_suffix_valid AND matches_delivered_order AND NOT refund_quarantined
    GROUP BY original_order_id
)
SELECT
    CASE WHEN o.is_night_order THEN 'Night' ELSE 'Day' END AS daypart,
    SUM(COALESCE(r.refunded_gmv, 0)) AS refunded_gmv,
    SUM(o.gmv) AS gmv,
    100.0 * SUM(COALESCE(r.refunded_gmv, 0)) / NULLIF(SUM(o.gmv), 0)
        AS refund_rate_percentage
FROM orders_delivered o
LEFT JOIN refund_totals r ON r.original_order_id = o.order_id
WHERE o.created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY daypart
ORDER BY daypart;

-- Q10: Duplicate order rows removed using cleaning audit accounting.
SELECT
    rows_removed_by_transformation.exact_duplicate_extra_copies_removed
        AS exact_duplicate_extra_rows_removed,
    rows_removed_by_transformation.equivalent_duplicate_extra_rows_collapsed
        AS verified_equivalent_extra_rows_collapsed,
    rows_removed_by_transformation.exact_duplicate_extra_copies_removed
        + rows_removed_by_transformation.equivalent_duplicate_extra_rows_collapsed
        AS total_verified_duplicate_extra_rows_removed
FROM cleaning_audit;

-- Q11: Raw rows with timestamps explicitly marked UTC.
SELECT COUNT(*) AS explicit_utc_timestamp_rows
FROM raw_orders
WHERE regexp_matches(CAST(created_at AS VARCHAR), '(?i)(Z|[+-]00:?00)$');

-- Q12: Night orders per assigned user and free-delivery lift.
SELECT
    experiment_group,
    COUNT(*) AS assigned_user_count,
    SUM(night_order_count) AS night_order_count,
    AVG(night_order_count) AS night_orders_per_assigned_user,
    AVG(night_conversion) AS night_conversion_rate
FROM experiment_user_outcomes
GROUP BY experiment_group
ORDER BY experiment_group;
