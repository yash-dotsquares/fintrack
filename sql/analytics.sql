-- Q1: Monthly revenue (CTE)
-- Gross revenue = quantity * purchase_price, excluding CANCELLED orders
WITH
    order_price AS (
        SELECT
            oi.order_id,
            oi.quantity * oi.purchase_price AS line_amount,
            DATE_FORMAT (o.order_date, '%Y-%m') AS order_month
        FROM
            order_items oi
            JOIN orders o ON o.id = oi.order_id
        WHERE
            o.status <> 'CANCELLED'
    )
SELECT
    order_month,
    SUM(line_amount) AS monthly_revenue,
    COUNT(DISTINCT order_id) AS total_orders
FROM
    order_price
GROUP BY
    order_month
ORDER BY
    order_month;

-- Q2: Month-over-month revenue growth % (LAG)
WITH
    order_price AS (
        SELECT
            oi.order_id,
            oi.quantity * oi.purchase_price AS line_amount,
            DATE_FORMAT (o.order_date, '%Y-%m') AS order_month
        FROM
            order_items oi
            JOIN orders o ON o.id = oi.order_id
        WHERE
            o.status <> 'CANCELLED'
    ),
    order_with_previous AS (
        SELECT
            order_month,
            SUM(line_amount) AS monthly_revenue,
            COUNT(DISTINCT order_id) AS total_orders,
            LAG(SUM(line_amount)) OVER (
                ORDER BY
                    order_month
            ) AS previous_revenue
        FROM
            order_price
        GROUP BY
            order_month
    )
SELECT
    order_month,
    monthly_revenue,
    total_orders,
    ROUND(
        (monthly_revenue - previous_revenue) / NULLIF(previous_revenue, 0) * 100,
        2
    ) AS growth_rate
FROM
    order_with_previous
ORDER BY
    order_month;


-- Q3: Running total of revenue by day (SUM() OVER)
WITH
    order_price AS (
        SELECT
            oi.order_id,
            oi.quantity * oi.purchase_price AS line_amount,
            DATE_FORMAT (o.order_date, '%Y-%m-%d') AS order_day
        FROM
            order_items oi
            JOIN orders o ON o.id = oi.order_id
        WHERE
            o.status <> 'CANCELLED'
    ),
    daily_summary AS (
        SELECT
            order_day,
            SUM(line_amount) AS daily_revenue,
            COUNT(DISTINCT order_id) AS total_orders
        FROM
            order_price
        GROUP BY
            order_day
    ),
    daily_running AS (
        SELECT
            order_day,
            daily_revenue,
            total_orders,
            SUM(daily_revenue) OVER (
                ORDER BY
                    order_day ROWS BETWEEN UNBOUNDED PRECEDING
                    AND CURRENT ROW
            ) AS running_total
        FROM
            daily_summary
    )
SELECT
    order_day,
    daily_revenue,
    total_orders,
    running_total
FROM
    daily_running
ORDER BY
    order_day;