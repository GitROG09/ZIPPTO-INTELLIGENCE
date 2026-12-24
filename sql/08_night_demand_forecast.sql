-- Depends on 01_create_views.sql and 04_unit_economics.sql.
-- Only complete launch-aligned seven-date weeks enter model training.
CREATE OR REPLACE VIEW night_forecast_bounds AS
SELECT period_start, period_end,
    CAST(FLOOR((DATE_DIFF('day', period_start, period_end) + 1) / 7.0) AS INTEGER)
        AS complete_weeks,
    CAST(period_start + CAST(
        FLOOR((DATE_DIFF('day', period_start, period_end) + 1) / 7.0) * 7 - 1
        AS INTEGER
    ) AS DATE) AS last_complete_week_end
FROM launch_period_bounds;

CREATE OR REPLACE VIEW night_forecast_weekly_city AS
WITH weeks AS (
    SELECT range AS week_index
    FROM night_forecast_bounds b, LATERAL range(0, b.complete_weeks)
),
cities AS (
    SELECT DISTINCT city FROM stores WHERE night_enabled = true
),
aggregates AS (
    SELECT CAST(FLOOR(DATE_DIFF('day', b.period_start, o.order_date_ist) / 7.0) AS INTEGER)
        AS week_index,
        o.city_standardized AS city,
        COUNT(*) AS night_orders,
        SUM(o.gmv) AS gross_gmv,
        SUM(o.contribution_margin) AS base_contribution_margin,
        SUM(o.contribution_margin + o.allocated_night_store_cost) AS variable_contribution,
        SUM(o.allocated_night_store_cost) AS allocated_store_cost
    FROM order_unit_economics o
    CROSS JOIN night_forecast_bounds b
    WHERE o.daypart = 'Night' AND o.order_date_ist <= b.last_complete_week_end
    GROUP BY 1, 2
)
SELECT w.week_index,
    CAST(b.period_start + CAST(w.week_index * 7 AS INTEGER) AS DATE) AS week_start,
    CAST(b.period_start + CAST(w.week_index * 7 + 6 AS INTEGER) AS DATE) AS week_end,
    c.city,
    COALESCE(a.night_orders, 0) AS night_orders,
    COALESCE(a.gross_gmv, 0) AS gross_gmv,
    COALESCE(a.base_contribution_margin, 0) AS base_contribution_margin,
    COALESCE(a.variable_contribution, 0) AS variable_contribution,
    COALESCE(a.allocated_store_cost, 0) AS allocated_store_cost
FROM weeks w CROSS JOIN cities c CROSS JOIN night_forecast_bounds b
LEFT JOIN aggregates a ON a.week_index = w.week_index AND a.city = c.city;

-- Historical hourly mix from the last three complete weeks; not an hourly forecast.
CREATE OR REPLACE VIEW night_forecast_recent_hourly AS
SELECT o.city_standardized AS city, o.order_hour_ist AS hour,
    COUNT(*) AS night_orders
FROM order_unit_economics o CROSS JOIN night_forecast_bounds b
WHERE o.daypart = 'Night'
  AND o.order_date_ist <= b.last_complete_week_end
  AND o.order_date_ist >= b.last_complete_week_end - INTERVAL 20 DAY
GROUP BY 1, 2;
