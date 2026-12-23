# FinTrack Star Schema

This document describes the analytics model for FinTrack. The source data lives in the
MySQL database (`db/schema.sql`), which is built for recording orders. This model
reorganises the same data so that reporting questions need fewer joins.

## Questions this model must answer

- Revenue by month, day and category
- Month-over-month growth and rolling averages
- Top customers by lifetime value
- Refund rate per category
- Average order value (AOV) per month
- Customers with no recent orders

## Grain

**One row in `fact_orders` = one order line**, i.e. one row of `order_items`
(one product within one order).

This is the lowest level the source data has. Order totals, customer totals and
category totals can all be built by summing order lines, but not the other way round.

## Diagram

```mermaid
erDiagram
    dim_customers ||--o{ fact_orders : "customer_key"
    dim_products  ||--o{ fact_orders : "product_key"
    dim_date      ||--o{ fact_orders : "date_key"

    fact_orders {
        int order_item_id PK
        int order_id
        int date_key FK
        int customer_key FK
        int product_key FK
        string order_status
        int quantity
        decimal unit_price
        decimal line_amount
        decimal refund_amount
    }
    dim_customers {
        int customer_key PK
        int customer_id
        string full_name
        string city
        string country
        date signup_date
    }
    dim_products {
        int product_key PK
        int product_id
        string product_name
        string category
        decimal list_price
    }
    dim_date {
        int date_key PK
        date full_date
        int year
        int quarter
        int month
        string month_name
        string year_month
        int day_of_month
        string day_name
        boolean is_weekend
    }
```

## fact_orders

| Column | Type | Kind | Source / rule |
|---|---|---|---|
| `order_item_id` | INT | key (PK) | `order_items.id` |
| `order_id` | INT | key | `order_items.order_id`. Kept to group lines back into orders (e.g. for AOV). |
| `date_key` | INT | key → `dim_date` | `orders.order_date` as `YYYYMMDD`, e.g. `20250614` |
| `customer_key` | INT | key → `dim_customers` | looked up from `orders.customer_id` |
| `product_key` | INT | key → `dim_products` | looked up from `order_items.product_id` |
| `order_status` | VARCHAR | attribute | `orders.status`. Lets reports exclude `CANCELLED` orders. |
| `quantity` | INT | measure | `order_items.quantity` |
| `unit_price` | DECIMAL(10,2) | measure | `order_items.purchase_price`, the price actually paid |
| `line_amount` | DECIMAL(10,2) | measure | `quantity * unit_price` |
| `refund_amount` | DECIMAL(10,2) | measure | the order's refund split across its lines (see Design decisions). `0` if not refunded. |

## dim_customers

One row per customer.

| Column | Type | Source |
|---|---|---|
| `customer_key` | INT (PK) | generated in the warehouse |
| `customer_id` | INT | `customers.id` |
| `full_name` | VARCHAR | `customers.full_name` |
| `city` | VARCHAR | `customers.city` |
| `country` | VARCHAR | `customers.country` |
| `signup_date` | DATE | `customers.signup_date` |

`email` is left out: no report groups by email, and leaving it out keeps personal
data out of the analytics layer.

## dim_products

One row per product.

| Column | Type | Source |
|---|---|---|
| `product_key` | INT (PK) | generated in the warehouse |
| `product_id` | INT | `products.id` |
| `product_name` | VARCHAR | `products.name` |
| `category` | VARCHAR | `products.category` |
| `list_price` | DECIMAL(10,2) | `products.price`, the current catalogue price |

## dim_date

One row per calendar day, covering the full date range of the orders.
It has no source table; it is generated from a list of dates.

| Column | Type | Example |
|---|---|---|
| `date_key` | INT (PK) | `20250614` |
| `full_date` | DATE | `2025-06-14` |
| `year` | INT | `2025` |
| `quarter` | INT | `2` |
| `month` | INT | `6` |
| `month_name` | VARCHAR | `June` |
| `year_month` | CHAR(7) | `2025-06` |
| `day_of_month` | INT | `14` |
| `day_name` | VARCHAR | `Saturday` |
| `is_weekend` | BOOLEAN | `1` |

## Sources

| Target table | Built from |
|---|---|
| `fact_orders` | `order_items` + `orders` (date, customer, status) + `refunds` (amount) |
| `dim_customers` | `customers` |
| `dim_products` | `products` |
| `dim_date` | generated |

## Design decisions

**1. Refunds are split across order lines.**
In the source, a refund belongs to a whole order (`refunds.order_id`); there is no
`order_item_id`. The fact table's grain is one order line, so each refund is split
across the order's lines in proportion to their `line_amount`. Example: an order with
lines of ₹600 and ₹400 and a ₹500 refund gives `refund_amount` of ₹300 and ₹200.
This keeps refund rate per category possible. Rounding differences go to the last line
of the order so the split adds up exactly.
*Rejected alternative:* a separate `fact_refunds` table (one row per refund). It would
be better for analysing refunds by refund date, and can be added later if needed.

**2. Two prices, two places.**
`unit_price` in the fact table is what the customer actually paid on that day.
`list_price` in `dim_products` is today's catalogue price. Revenue always uses
`unit_price`, so changing a product's price later does not change past revenue.

**3. Surrogate keys.**
Dimensions get their own `*_key` instead of reusing the MySQL `id`. For now each key
maps one-to-one to a source id. They keep the model independent of the source system
and leave room to keep history of customer or product changes later.

**4. Cancelled orders are kept.**
All orders are loaded, including `CANCELLED`. Reports filter on `order_status`, so the
cancellation rate can still be measured.
