"""All SQL used by the API lives here, so routers stay short and readable."""

MONTHLY_REVENUE_SQL = """
    SELECT
        DATE_FORMAT(o.order_date, '%Y-%m') AS month,

        ROUND(
            SUM(oi.quantity * oi.purchase_price),
            2
        ) AS revenue,

        COUNT(DISTINCT o.id) AS orders,

        ROUND(
            SUM(oi.quantity * oi.purchase_price)
            / COUNT(DISTINCT o.id),
            2
        ) AS aov

    FROM orders o

    JOIN order_items oi
        ON o.id = oi.order_id

    WHERE
        o.order_date >= :start
        AND o.order_date < :end_plus_one_day
        AND o.status <> 'CANCELLED'

    GROUP BY DATE_FORMAT(o.order_date, '%Y-%m')

    ORDER BY month
"""


TOP_CUSTOMERS_SQL = """
WITH order_price AS (
    SELECT
        oi.order_id,
        oi.quantity * oi.purchase_price AS line_amount,
        o.customer_id
    FROM order_items oi
    JOIN orders o ON o.id = oi.order_id
    WHERE o.status <> 'CANCELLED'
      AND o.order_date >= :start
      AND o.order_date < :end
),

customer_summary AS (
    SELECT
        op.customer_id,
        c.full_name,
        SUM(op.line_amount) AS total_spent,
        COUNT(DISTINCT op.order_id) AS orders
    FROM order_price op
    JOIN customers c ON c.id = op.customer_id
    GROUP BY op.customer_id, c.full_name
),

ranked_customers AS (
    SELECT
        customer_id,
        full_name,
        total_spent,
        orders,
        RANK() OVER (
            ORDER BY total_spent DESC
        ) AS customer_rank
    FROM customer_summary
)

SELECT
    customer_rank,
    customer_id,
    full_name,
    total_spent,
    orders
FROM ranked_customers
WHERE customer_rank <= :limit
ORDER BY customer_rank, customer_id
"""


ROLLING_REVENUE_SQL = """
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
            AND p.category = :category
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
            PARTITION BY category
        ) + INTERVAL :preceding DAY
        THEN ROUND(
            SUM(daily_revenue) OVER (
                PARTITION BY category
                ORDER BY order_day
                RANGE BETWEEN INTERVAL :preceding DAY PRECEDING
                AND CURRENT ROW
            ) / :days,
            2
        )
    END AS rolling_avg
FROM
    daily_category
ORDER BY
    order_day
"""
