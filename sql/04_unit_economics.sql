CREATE OR REPLACE VIEW launch_period_bounds AS
SELECT
    DATE '2026-09-28' AS period_start,
    MAX(CAST(created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE)) AS period_end
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30';

CREATE OR REPLACE VIEW eligible_store_nights AS
SELECT
    s.store_id,
    CAST(calendar.night_date AS DATE) AS night_date,
    s.city AS city,
    c.night_store_cost_per_store_per_night_inr AS fixed_cost
FROM stores s
CROSS JOIN launch_period_bounds b
CROSS JOIN LATERAL generate_series(
    b.period_start::TIMESTAMP,
    b.period_end::TIMESTAMP,
    INTERVAL 1 DAY
) AS calendar(night_date)
CROSS JOIN cost_sheet c
WHERE s.night_enabled = true;

CREATE OR REPLACE VIEW night_orders_by_store_night AS
SELECT
    store_id,
    CAST(created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE) AS night_date,
    COUNT(*) AS night_order_count
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
  AND is_night_order
GROUP BY store_id, night_date;

CREATE OR REPLACE VIEW store_night_cost_detail AS
SELECT
    e.store_id,
    e.night_date,
    e.city,
    e.fixed_cost,
    COALESCE(o.night_order_count, 0) AS night_order_count,
    CASE WHEN COALESCE(o.night_order_count, 0) = 0 THEN e.fixed_cost ELSE 0 END
        AS zero_order_fixed_cost
FROM eligible_store_nights e
LEFT JOIN night_orders_by_store_night o
    ON o.store_id = e.store_id AND o.night_date = e.night_date;

CREATE OR REPLACE VIEW store_night_cost_totals AS
SELECT
    COUNT(*) AS eligible_store_night_count,
    COUNT(*) FILTER (WHERE night_order_count = 0) AS zero_order_store_night_count,
    SUM(fixed_cost) AS total_fixed_cost,
    SUM(zero_order_fixed_cost) AS zero_order_fixed_cost
FROM store_night_cost_detail;

CREATE OR REPLACE VIEW night_order_totals AS
SELECT COUNT(*) AS total_night_orders
FROM orders_delivered
WHERE created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
  AND is_night_order;

CREATE OR REPLACE VIEW order_unit_economics AS
WITH refund_totals AS (
    SELECT original_order_id, SUM(refunded_gmv) AS refunded_gmv
    FROM refunds_cleaned
    WHERE refund_suffix_valid AND matches_delivered_order AND NOT refund_quarantined
    GROUP BY original_order_id
),
night_order_costs AS (
    SELECT
        order_id,
        COALESCE(
            CASE WHEN n.night_order_count > 0
                THEN c.fixed_cost / n.night_order_count
                ELSE 0
            END,
            0
        ) AS own_store_night_cost
    FROM orders_delivered o
    LEFT JOIN night_orders_by_store_night n
        ON n.store_id = o.store_id
       AND n.night_date = CAST(o.created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE)
    LEFT JOIN eligible_store_nights c
        ON c.store_id = o.store_id
       AND c.night_date = CAST(o.created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE)
    WHERE o.created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
      AND o.is_night_order
)
SELECT
    o.*,
    CAST(o.created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE) AS order_date_ist,
    EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata')::INTEGER
        AS order_hour_ist,
    CASE
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 4
            THEN 'Night'
        ELSE 'Day'
    END AS daypart,
    CASE
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 4
            THEN '00-03'
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 8
            THEN '04-07'
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 12
            THEN '08-11'
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 16
            THEN '12-15'
        WHEN EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata') < 20
            THEN '16-19'
        ELSE '20-23'
    END AS hour_band,
    COALESCE(r.refunded_gmv, 0) AS refunded_gmv,
    (cs.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee)
        AS net_revenue,
    rh.rider_cost_per_order AS rider_cost,
    cs.packaging_cost_per_order AS packaging_cost,
    CASE WHEN o.is_night_order THEN
        COALESCE(nc.own_store_night_cost, 0)
        + CASE
            WHEN nt.total_night_orders > 0
                THEN st.zero_order_fixed_cost / nt.total_night_orders
            ELSE 0
          END
        ELSE 0
    END AS allocated_night_store_cost,
    (cs.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee)
        - rh.rider_cost_per_order
        - cs.packaging_cost_per_order
        - CASE WHEN o.is_night_order THEN
            COALESCE(nc.own_store_night_cost, 0)
            + CASE
                WHEN nt.total_night_orders > 0
                    THEN st.zero_order_fixed_cost / nt.total_night_orders
                ELSE 0
              END
          ELSE 0
          END AS contribution_margin,
    (cs.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee)
        - rh.rider_cost_per_order
        - cs.packaging_cost_per_order
        - CASE WHEN o.is_night_order THEN
            COALESCE(nc.own_store_night_cost, 0)
            + CASE
                WHEN nt.total_night_orders > 0
                    THEN st.zero_order_fixed_cost / nt.total_night_orders
                ELSE 0
              END
          ELSE 0
          END
        - cs.gross_margin_on_goods * COALESCE(r.refunded_gmv, 0)
        AS contribution_margin_after_refund_sensitivity
FROM orders_delivered o
CROSS JOIN cost_sheet cs
CROSS JOIN store_night_cost_totals st
CROSS JOIN night_order_totals nt
JOIN cost_rider_by_hour rh
    ON rh.hour = EXTRACT('hour' FROM o.created_at_ist AT TIME ZONE 'Asia/Kolkata')::INTEGER
LEFT JOIN refund_totals r ON r.original_order_id = o.order_id
LEFT JOIN night_order_costs nc ON nc.order_id = o.order_id
WHERE o.created_at_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30';

CREATE OR REPLACE VIEW unit_econ_daypart AS
SELECT
    daypart,
    COUNT(*) AS order_count,
    SUM(gmv) AS gross_gmv,
    SUM(discount) AS discounts,
    SUM(delivery_fee) AS delivery_fees,
    SUM(net_revenue) AS net_revenue,
    SUM(rider_cost) AS rider_cost,
    SUM(packaging_cost) AS packaging_cost,
    SUM(allocated_night_store_cost) AS allocated_night_store_cost,
    SUM(contribution_margin) AS contribution_margin,
    SUM(contribution_margin) / NULLIF(COUNT(*), 0) AS contribution_margin_per_order,
    SUM(refunded_gmv) AS refunded_gmv,
    SUM(contribution_margin_after_refund_sensitivity)
        AS contribution_margin_after_refund_sensitivity,
    SUM(contribution_margin_after_refund_sensitivity) / NULLIF(COUNT(*), 0)
        AS contribution_margin_after_refund_sensitivity_per_order
FROM order_unit_economics
GROUP BY daypart;

CREATE OR REPLACE VIEW unit_econ_city_daypart AS
SELECT
    city_standardized AS city,
    daypart,
    COUNT(*) AS order_count,
    SUM(contribution_margin) AS contribution_margin,
    SUM(contribution_margin) / NULLIF(COUNT(*), 0) AS contribution_margin_per_order,
    SUM(contribution_margin_after_refund_sensitivity)
        AS contribution_margin_after_refund_sensitivity,
    SUM(contribution_margin_after_refund_sensitivity) / NULLIF(COUNT(*), 0)
        AS contribution_margin_after_refund_sensitivity_per_order
FROM order_unit_economics
GROUP BY city_standardized, daypart;

CREATE OR REPLACE VIEW unit_econ_city_total AS
SELECT
    city_standardized AS city,
    COUNT(*) AS order_count,
    SUM(contribution_margin) AS contribution_margin,
    SUM(contribution_margin) / NULLIF(COUNT(*), 0) AS contribution_margin_per_order,
    SUM(contribution_margin_after_refund_sensitivity)
        AS contribution_margin_after_refund_sensitivity,
    SUM(contribution_margin_after_refund_sensitivity) / NULLIF(COUNT(*), 0)
        AS contribution_margin_after_refund_sensitivity_per_order
FROM order_unit_economics
GROUP BY city_standardized;

CREATE OR REPLACE VIEW unit_econ_hour_band AS
SELECT
    hour_band,
    daypart,
    COUNT(*) AS order_count,
    SUM(contribution_margin) AS contribution_margin,
    SUM(contribution_margin) / NULLIF(COUNT(*), 0) AS contribution_margin_per_order,
    SUM(contribution_margin_after_refund_sensitivity)
        AS contribution_margin_after_refund_sensitivity,
    SUM(contribution_margin_after_refund_sensitivity) / NULLIF(COUNT(*), 0)
        AS contribution_margin_after_refund_sensitivity_per_order
FROM order_unit_economics
GROUP BY hour_band, daypart;
