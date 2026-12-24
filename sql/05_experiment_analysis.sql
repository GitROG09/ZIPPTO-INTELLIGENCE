CREATE OR REPLACE VIEW experiment_assigned_users AS
SELECT
    a.customer_id,
    a.experiment_group,
    a.assigned_at,
    c.city AS customer_city,
    c.signup_date,
    DATE_DIFF('day', c.signup_date, a.assigned_at) AS signup_tenure_days
FROM experiment_assignments a
JOIN customers c USING (customer_id);

CREATE OR REPLACE VIEW prelaunch_user_metrics AS
SELECT
    customer_id,
    COUNT(*) AS prelaunch_order_count,
    COUNT(*) FILTER (WHERE is_night_order) AS prelaunch_night_order_count,
    COUNT(*) FILTER (WHERE NOT is_night_order) AS prelaunch_day_order_count,
    SUM(gmv) AS prelaunch_gmv,
    AVG(gmv) AS prelaunch_aov
FROM orders_delivered
WHERE created_at_ist < TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY customer_id;

CREATE OR REPLACE VIEW postlaunch_user_metrics AS
SELECT
    customer_id,
    COUNT(*) AS postlaunch_order_count,
    COUNT(*) FILTER (WHERE daypart = 'Night') AS night_order_count,
    COUNT(*) FILTER (WHERE daypart = 'Day') AS day_order_count,
    COUNT(*) FILTER (WHERE daypart = 'Night' AND refunded_gmv > 0)
        AS night_orders_with_refunds,
    SUM(gmv) FILTER (WHERE daypart = 'Night') AS night_gmv,
    SUM(gmv) FILTER (WHERE daypart = 'Day') AS day_gmv,
    SUM(refunded_gmv) FILTER (WHERE daypart = 'Night') AS night_refunded_gmv,
    SUM(refunded_gmv) FILTER (WHERE daypart = 'Day') AS day_refunded_gmv,
    SUM(contribution_margin) FILTER (WHERE daypart = 'Night') AS night_contribution_margin,
    SUM(contribution_margin) FILTER (WHERE daypart = 'Day') AS day_contribution_margin,
    AVG(gmv) FILTER (WHERE daypart = 'Night') AS night_aov,
    AVG(gmv) FILTER (WHERE daypart = 'Day') AS day_aov
FROM order_unit_economics
GROUP BY customer_id;

CREATE OR REPLACE VIEW experiment_user_outcomes AS
SELECT
    a.customer_id,
    a.experiment_group,
    a.assigned_at,
    a.customer_city,
    a.signup_date,
    a.signup_tenure_days,
    COALESCE(pre.prelaunch_order_count, 0) AS prelaunch_order_count,
    COALESCE(pre.prelaunch_night_order_count, 0) AS prelaunch_night_order_count,
    COALESCE(pre.prelaunch_day_order_count, 0) AS prelaunch_day_order_count,
    COALESCE(pre.prelaunch_gmv, 0) AS prelaunch_gmv,
    pre.prelaunch_aov,
    COALESCE(post.postlaunch_order_count, 0) AS postlaunch_order_count,
    COALESCE(post.night_order_count, 0) AS night_order_count,
    COALESCE(post.day_order_count, 0) AS day_order_count,
    CASE WHEN COALESCE(post.night_order_count, 0) > 0 THEN 1 ELSE 0 END
        AS night_conversion,
    COALESCE(post.night_gmv, 0) AS night_gmv,
    COALESCE(post.day_gmv, 0) AS day_gmv,
    COALESCE(post.night_refunded_gmv, 0) AS night_refunded_gmv,
    COALESCE(post.day_refunded_gmv, 0) AS day_refunded_gmv,
    COALESCE(post.night_gmv, 0) - COALESCE(post.night_refunded_gmv, 0)
        AS night_net_gmv,
    COALESCE(post.day_gmv, 0) - COALESCE(post.day_refunded_gmv, 0)
        AS day_net_gmv,
    COALESCE(post.night_gmv, 0) + COALESCE(post.day_gmv, 0)
        - COALESCE(post.night_refunded_gmv, 0) - COALESCE(post.day_refunded_gmv, 0)
        AS net_gmv,
    COALESCE(post.night_contribution_margin, 0) AS night_contribution_margin,
    COALESCE(post.day_contribution_margin, 0) AS day_contribution_margin,
    COALESCE(post.night_contribution_margin, 0) + COALESCE(post.day_contribution_margin, 0)
        AS contribution_margin,
    post.night_aov,
    post.day_aov
FROM experiment_assigned_users a
LEFT JOIN prelaunch_user_metrics pre USING (customer_id)
LEFT JOIN postlaunch_user_metrics post USING (customer_id);

CREATE OR REPLACE VIEW experiment_weekly_user_outcomes AS
WITH weeks AS (
    SELECT range AS week_index
    FROM range(0, 8)
),
user_weeks AS (
    SELECT
        u.customer_id,
        u.experiment_group,
        u.customer_city,
        w.week_index
    FROM experiment_assigned_users u
    CROSS JOIN weeks w
),
weekly_orders AS (
    SELECT
        customer_id,
        FLOOR(
            DATE_DIFF(
                'day',
                DATE '2026-09-28',
                CAST(created_at_ist AT TIME ZONE 'Asia/Kolkata' AS DATE)
            ) / 7.0
        )::INTEGER AS week_index,
        COUNT(*) FILTER (WHERE is_night_order) AS night_order_count,
        COUNT(*) FILTER (WHERE NOT is_night_order) AS day_order_count,
        SUM(gmv - refunded_gmv) AS net_gmv,
        SUM(contribution_margin) AS contribution_margin
    FROM order_unit_economics
    GROUP BY customer_id, week_index
)
SELECT
    uw.customer_id,
    uw.experiment_group,
    uw.customer_city,
    uw.week_index,
    COALESCE(wo.night_order_count, 0) AS night_order_count,
    CASE WHEN COALESCE(wo.night_order_count, 0) > 0 THEN 1 ELSE 0 END
        AS night_conversion,
    COALESCE(wo.day_order_count, 0) AS day_order_count,
    COALESCE(wo.net_gmv, 0) AS net_gmv,
    COALESCE(wo.contribution_margin, 0) AS contribution_margin
FROM user_weeks uw
LEFT JOIN weekly_orders wo
    ON wo.customer_id = uw.customer_id AND wo.week_index = uw.week_index;
