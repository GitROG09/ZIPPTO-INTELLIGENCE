-- Depends on 01_create_views.sql and 04_unit_economics.sql.
-- All customers are post-launch purchasers; night status uses the full period.
CREATE OR REPLACE VIEW daytime_analysis_bounds AS
SELECT
    DATE '2026-09-28' AS period_start,
    MAX(order_date_ist) AS period_end
FROM order_unit_economics;

CREATE OR REPLACE VIEW daytime_customer_profiles AS
WITH historical_first AS (
    SELECT customer_id, is_night_order AS first_observed_is_night
    FROM orders_delivered
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY customer_id ORDER BY created_at_ist, order_id
    ) = 1
),
postlaunch_first AS (
    SELECT customer_id, is_night_order AS first_postlaunch_is_night
    FROM order_unit_economics
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY customer_id ORDER BY created_at_ist, order_id
    ) = 1
),
customer_totals AS (
    SELECT customer_id,
        COUNT(*) FILTER (WHERE daypart = 'Night') AS night_orders,
        COUNT(*) FILTER (WHERE daypart = 'Day') AS day_orders,
        COALESCE(SUM(gmv) FILTER (WHERE daypart = 'Day'), 0) AS day_gmv,
        COALESCE(SUM(contribution_margin) FILTER (WHERE daypart = 'Day'), 0)
            AS day_contribution_margin,
        MIN(order_date_ist) FILTER (WHERE daypart = 'Night') AS first_night_date
    FROM order_unit_economics
    GROUP BY customer_id
)
SELECT t.*, h.first_observed_is_night, p.first_postlaunch_is_night,
    c.signup_date
FROM customer_totals t
JOIN historical_first h USING (customer_id)
JOIN postlaunch_first p USING (customer_id)
LEFT JOIN customers c USING (customer_id);

CREATE OR REPLACE VIEW daytime_cohort_summary AS
SELECT
    CASE WHEN night_orders > 0 THEN 'Night customer' ELSE 'No night order' END AS cohort,
    COUNT(*) AS customers,
    SUM(day_orders) AS daytime_orders,
    COUNT(*) FILTER (WHERE day_orders > 0) AS customers_with_daytime_orders,
    SUM(day_gmv) AS daytime_gross_gmv,
    SUM(day_contribution_margin) AS daytime_contribution_margin,
    SUM(day_orders) * 1.0 / COUNT(*) AS daytime_orders_per_customer,
    SUM(day_gmv) / COUNT(*) AS daytime_gmv_per_customer,
    SUM(day_gmv) / NULLIF(SUM(day_orders), 0) AS daytime_aov,
    SUM(day_contribution_margin) / COUNT(*) AS daytime_margin_per_customer,
    100.0 * COUNT(*) FILTER (WHERE day_orders > 0) / COUNT(*) AS daytime_customer_pct,
    COUNT(*) FILTER (WHERE first_observed_is_night) AS first_observed_night_customers,
    100.0 * COUNT(*) FILTER (WHERE first_observed_is_night) / COUNT(*)
        AS first_observed_night_pct,
    COUNT(*) FILTER (WHERE first_postlaunch_is_night) AS first_postlaunch_night_customers,
    100.0 * COUNT(*) FILTER (WHERE first_postlaunch_is_night) / COUNT(*)
        AS first_postlaunch_night_pct
FROM daytime_customer_profiles
GROUP BY cohort;

-- Each week uses the same full-period night-customer denominator, including zeros.
CREATE OR REPLACE VIEW daytime_night_customer_weekly AS
WITH weeks AS (
    SELECT range AS week_index
    FROM daytime_analysis_bounds b,
        LATERAL range(0, CAST(FLOOR(DATE_DIFF('day', b.period_start, b.period_end) / 7.0) AS BIGINT) + 1)
),
night_customers AS (
    SELECT customer_id FROM daytime_customer_profiles WHERE night_orders > 0
),
weekly_orders AS (
    SELECT o.customer_id,
        CAST(FLOOR(DATE_DIFF('day', b.period_start, o.order_date_ist) / 7.0) AS INTEGER)
            AS week_index,
        COUNT(*) AS daytime_orders,
        SUM(o.gmv) AS daytime_gross_gmv
    FROM order_unit_economics o
    JOIN night_customers n USING (customer_id)
    CROSS JOIN daytime_analysis_bounds b
    WHERE o.daypart = 'Day'
    GROUP BY o.customer_id, week_index
)
SELECT w.week_index,
    CAST(b.period_start + CAST(w.week_index * 7 AS INTEGER) AS DATE) AS week_start,
    LEAST(CAST(b.period_start + CAST(w.week_index * 7 + 6 AS INTEGER) AS DATE), b.period_end)
        AS week_end,
    COUNT(*) AS night_customers,
    COALESCE(SUM(o.daytime_orders), 0) AS daytime_orders,
    COUNT(*) FILTER (WHERE COALESCE(o.daytime_orders, 0) > 0) AS active_daytime_customers,
    COALESCE(SUM(o.daytime_orders), 0) * 1.0 / COUNT(*) AS daytime_orders_per_customer,
    COALESCE(SUM(o.daytime_gross_gmv), 0) AS daytime_gross_gmv
FROM weeks w
CROSS JOIN night_customers n
CROSS JOIN daytime_analysis_bounds b
LEFT JOIN weekly_orders o ON o.customer_id = n.customer_id AND o.week_index = w.week_index
GROUP BY w.week_index, b.period_start, b.period_end;

-- Require seven observed calendar dates on each side and signup before the first.
-- The first-night date itself is excluded from both windows.
CREATE OR REPLACE VIEW daytime_before_after_customers AS
SELECT p.customer_id, p.first_night_date,
    COUNT(o.order_id) FILTER (
        WHERE o.order_date_ist >= p.first_night_date - INTERVAL 7 DAY
          AND o.order_date_ist < p.first_night_date
    ) AS before_daytime_orders,
    COUNT(o.order_id) FILTER (
        WHERE o.order_date_ist > p.first_night_date
          AND o.order_date_ist <= p.first_night_date + INTERVAL 7 DAY
    ) AS after_daytime_orders
FROM daytime_customer_profiles p
CROSS JOIN daytime_analysis_bounds b
LEFT JOIN order_unit_economics o
    ON o.customer_id = p.customer_id AND o.daypart = 'Day'
    AND o.order_date_ist >= p.first_night_date - INTERVAL 7 DAY
    AND o.order_date_ist <= p.first_night_date + INTERVAL 7 DAY
WHERE p.night_orders > 0
  AND p.first_night_date - INTERVAL 7 DAY >= b.period_start
  AND p.first_night_date + INTERVAL 7 DAY <= b.period_end
  AND p.signup_date <= p.first_night_date - INTERVAL 7 DAY
GROUP BY p.customer_id, p.first_night_date;

CREATE OR REPLACE VIEW daytime_before_after_summary AS
SELECT COUNT(*) AS eligible_customers,
    SUM(before_daytime_orders) AS before_daytime_orders,
    SUM(after_daytime_orders) AS after_daytime_orders,
    AVG(before_daytime_orders) AS before_orders_per_customer,
    AVG(after_daytime_orders) AS after_orders_per_customer,
    AVG(after_daytime_orders - before_daytime_orders) AS difference_per_customer,
    COUNT(*) FILTER (WHERE after_daytime_orders > before_daytime_orders) AS customers_increased,
    COUNT(*) FILTER (WHERE after_daytime_orders = before_daytime_orders) AS customers_unchanged,
    COUNT(*) FILTER (WHERE after_daytime_orders < before_daytime_orders) AS customers_decreased
FROM daytime_before_after_customers;
