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

-- Q4 pre-check: does every category have sales on every day?
-- missing_days = 0 for every category means there are no gaps.
SELECT
    p.category,
    COUNT(DISTINCT DATE(o.order_date)) AS days_with_sales,
    DATEDIFF(MAX(o.order_date), MIN(o.order_date)) + 1 AS total_days,
    DATEDIFF(MAX(o.order_date), MIN(o.order_date)) + 1 - COUNT(DISTINCT DATE(o.order_date)) AS missing_days
FROM
    orders o
    JOIN order_items oi ON oi.order_id = o.id
    JOIN products p ON p.id = oi.product_id
WHERE
    o.status <> 'CANCELLED'
GROUP BY
    p.category
ORDER BY
    missing_days DESC;

-- Q4: 7-day rolling average of daily revenue per category (SUM() OVER, RANGE)
-- Window = the 7 calendar days ending on order_day (that day + the 6 before).
-- RANGE ... INTERVAL 6 DAY, not ROWS 6 PRECEDING: ROWS counts rows, so a day
--   with no sales (no row) would stretch the window past 7 calendar days.
-- SUM / 7, not AVG: a day with no sales counts as 0 revenue. AVG would divide
--   only by the days that had sales and overstate the average.
-- First 6 days of each category -> NULL (CASE has no ELSE): there are not
--   7 days of history yet, so a "7-day" average would be misleading.
WITH
    order_price AS (
        SELECT
            p.category,
            DATE(o.order_date) AS order_day,
            oi.quantity * oi.purchase_price AS line_amount
        FROM
            orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN products p ON p.id = oi.product_id
        WHERE
            o.status <> 'CANCELLED'
    ),
    daily_category AS (
        SELECT
            op.category,
            op.order_day,
            SUM(op.line_amount) AS daily_revenue
        FROM
            order_price op
        GROUP BY
            op.category,
            op.order_day
    )
SELECT
    category,
    order_day,
    daily_revenue,
    CASE
        WHEN order_day >= MIN(order_day) OVER (
            PARTITION BY
                category
        ) + INTERVAL 6 DAY THEN ROUND(
            SUM(daily_revenue) OVER (
                PARTITION BY
                    category
                ORDER BY
                    order_day RANGE BETWEEN INTERVAL 6 DAY PRECEDING
                    AND CURRENT ROW
            ) / 7,
            2
        )
    END AS rolling_7_day_avg
FROM
    daily_category
ORDER BY
    category,
    order_day;

-- Q5: Top 10 customers by spend in June 2025 (RANK)
-- RANK + "<= 10" keeps ties, so more than 10 rows can come back
-- when customers tie for 10th place (LIMIT 10 would cut them off)
WITH
    order_price AS (
        SELECT
            oi.order_id,
            oi.quantity * oi.purchase_price AS line_amount,
            o.customer_id
        FROM
            order_items oi
            JOIN orders o ON o.id = oi.order_id
        WHERE
            o.status <> 'CANCELLED'
            AND o.order_date >= '2025-06-01'
            AND o.order_date < '2025-07-01'
    ),
    customer_summary AS (
        SELECT
            op.customer_id,
            c.full_name,
            SUM(op.line_amount) AS total_spent,
            COUNT(DISTINCT op.order_id) AS orders
        FROM
            order_price op
            JOIN customers c ON c.id = op.customer_id
        GROUP BY
            op.customer_id,
            c.full_name
    ),
    ranked_customers AS (
        SELECT
            customer_id,
            full_name,
            total_spent,
            orders,
            RANK() OVER (
                ORDER BY
                    total_spent DESC
            ) AS customer_rank
        FROM
            customer_summary
    )
SELECT
    customer_rank,
    customer_id,
    full_name,
    total_spent,
    orders
FROM
    ranked_customers
WHERE
    customer_rank <= 10
ORDER BY
    customer_rank,
    customer_id;

-- Q6: Each customer's first and latest order (ROW_NUMBER)
-- Excludes CANCELLED orders. Inner join: customers with no orders are left out.
-- Tiebreaker o.id: if two orders share an order_date, the result is still stable.
WITH
    numbered AS (
        SELECT
            c.id AS customer_id,
            o.order_date,
            o.id AS order_id,
            c.full_name,
            ROW_NUMBER() OVER (
                PARTITION BY
                    c.id
                ORDER BY
                    o.order_date ASC,
                    o.id ASC
            ) AS rn_first,
            ROW_NUMBER() OVER (
                PARTITION BY
                    c.id
                ORDER BY
                    o.order_date DESC,
                    o.id DESC
            ) AS rn_latest
        FROM
            orders o
            JOIN customers c ON c.id = o.customer_id
        WHERE
            o.status <> 'CANCELLED'
    ),
    row_per_customer AS (
        SELECT
            customer_id,
            full_name,
            MAX(
                CASE
                    WHEN rn_first = 1 THEN order_id
                END
            ) AS first_order_id,
            MAX(
                CASE
                    WHEN rn_first = 1 THEN order_date
                END
            ) AS first_order_date,
            MAX(
                CASE
                    WHEN rn_latest = 1 THEN order_id
                END
            ) AS latest_order_id,
            MAX(
                CASE
                    WHEN rn_latest = 1 THEN order_date
                END
            ) AS latest_order_date,
            COUNT(*) AS total_orders
        FROM
            numbered
        GROUP BY
            customer_id,
            full_name
    )
SELECT
    customer_id,
    full_name,
    first_order_id,
    first_order_date,
    latest_order_id,
    latest_order_date,
    total_orders
FROM
    row_per_customer
ORDER BY
    customer_id;

-- Q7: Refund rate per category
-- Definition: (Number of refunded orders / Total non-cancelled orders) * 100.
-- An order is counted once per category if it has at least one refund.
-- If an order contains multiple categories, it is counted in each category.
-- Caveat: refunds link to order_id, not to an order item, so a refund counts
--   against every category in the order, even if only one item was refunded.
-- Multiple refund records for the same order count as one refunded order.
-- CANCELLED orders are excluded.
WITH
    category_orders AS (
        SELECT
            p.category,
            o.id AS order_id
        FROM
            orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN products p ON oi.product_id = p.id
        WHERE
            o.status <> 'CANCELLED'
    ),
    category_refunds AS (
        SELECT
            co.category,
            COUNT(DISTINCT co.order_id) AS refunded_orders
        FROM
            category_orders co
            JOIN refunds r ON r.order_id = co.order_id
        GROUP BY
            co.category
    )
SELECT
    co.category,
    COUNT(DISTINCT co.order_id) AS total_orders,
    COALESCE(cr.refunded_orders, 0) AS refunded_orders,
    ROUND(
        COALESCE(cr.refunded_orders, 0) * 100.0 / NULLIF(COUNT(DISTINCT co.order_id), 0),
        2
    ) AS refund_rate_percentage
FROM
    category_orders co
    LEFT JOIN category_refunds cr ON cr.category = co.category
GROUP BY
    co.category,
    cr.refunded_orders
ORDER BY
    co.category;

-- Q8: Average order value (AOV) per month
-- First calculate one total per order, then average those order totals by month.
-- This makes the order-level grain explicit and reusable.
-- Gross AOV: refunds are not subtracted. CANCELLED orders are excluded.
WITH
    order_totals AS (
        SELECT
            o.id AS order_id,
            DATE_FORMAT (o.order_date, '%Y-%m') AS order_month,
            SUM(oi.quantity * oi.purchase_price) AS order_total
        FROM
            orders o
            JOIN order_items oi ON oi.order_id = o.id
        WHERE
            o.status <> 'CANCELLED'
        GROUP BY
            o.id,
            DATE_FORMAT (o.order_date, '%Y-%m')
    )
SELECT
    order_month,
    SUM(order_total) AS revenue,
    COUNT(*) AS orders,
    ROUND(AVG(order_total), 2) AS aov
FROM
    order_totals
GROUP BY
    order_month
ORDER BY
    order_month;

-- Q9: Rank categories by monthly order volume (DENSE_RANK)
-- Order volume = distinct orders containing the category, not items or units sold.
-- An order counts in every category it contains. CANCELLED orders are excluded.
-- DENSE_RANK keeps tied order counts at the same rank without skipping the next rank.
WITH
    category_orders AS (
        SELECT
            p.category,
            o.id AS order_id,
            DATE_FORMAT (o.order_date, '%Y-%m') AS order_month
        FROM
            orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN products p ON oi.product_id = p.id
        WHERE
            o.status <> 'CANCELLED'
    ),
    monthly_order AS (
        SELECT
            category,
            order_month,
            COUNT(DISTINCT co.order_id) AS total_orders
        FROM
            category_orders co
        GROUP BY
            order_month,
            category
    )
SELECT
    category,
    order_month,
    total_orders,
    DENSE_RANK() OVER (
        PARTITION BY
            order_month
        ORDER BY
            total_orders DESC
    ) AS category_rank
FROM
    monthly_order
ORDER BY
    order_month,
    category_rank,
    category;

-- Q10: Customers with no non-cancelled order in the last 90 days.
-- Reference date: CURDATE() because this report models live customer inactivity.
-- Caveat: the seeded data ends on 2026-12-20, so every day after that is a day
-- with no orders. On 2026-12-31 this gives 26 customers; counting back from
-- MAX(order_date) gives 20. Switch to MAX(order_date) for a repeatable result.
-- Only customers with at least one non-cancelled order are included, so customers
-- who never ordered and customers whose only orders were cancelled are left out
-- (both are 0 in the seeded data).
-- Recently signed-up customers are not excluded in this version.
WITH
    ref AS (
        SELECT
            CURDATE() AS ref_date
    ),
    numbered AS (
        SELECT
            c.id AS customer_id,
            o.order_date,
            o.id AS order_id,
            c.full_name,
            -- Counted here, before rn_latest = 1 keeps one row per customer:
            -- WHERE runs before window functions, so counting after it gives 1.
            COUNT(*) OVER (
                PARTITION BY
                    c.id
            ) AS lifetime_orders,
            ROW_NUMBER() OVER (
                PARTITION BY
                    c.id
                ORDER BY
                    o.order_date DESC,
                    o.id DESC
            ) AS rn_latest
        FROM
            orders o
            JOIN customers c ON c.id = o.customer_id
        WHERE
            o.status <> 'CANCELLED'
    ),
    customer_summary AS (
        SELECT
            customer_id,
            full_name,
            order_date AS last_order_date,
            lifetime_orders
        FROM
            numbered
        WHERE
            rn_latest = 1
    )
SELECT
    cs.customer_id,
    cs.full_name,
    cs.last_order_date,
    DATEDIFF(r.ref_date, cs.last_order_date) AS days_since_last_order,
    cs.lifetime_orders
FROM
    customer_summary cs
    CROSS JOIN ref r
WHERE
    cs.last_order_date < DATE_SUB(r.ref_date, INTERVAL 90 DAY)
ORDER BY
    days_since_last_order DESC,
    cs.customer_id;