"""Change real data in MySQL so the incremental pipeline has something to load.

Run from the fintrack folder:
    uv run python -m pipeline.simulate_changes
    uv run python -m pipeline.simulate_changes --updates 10 --inserts 5

What it does, in one transaction:
- updates N PENDING orders to SHIPPED (ON UPDATE CURRENT_TIMESTAMP moves
  their updated_at, so the next pipeline run picks them up)
- inserts M new PENDING orders dated now, each with 1-3 order items priced
  at the product's current price

Only real changes move updated_at: setting a column to the value it already
has changes 0 rows, which is why it only updates orders that are PENDING.
"""

import argparse
import random
from datetime import datetime

import mysql.connector

from app.config import settings


def get_connection():
    return mysql.connector.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_database,
    )


def ship_pending_orders(cur, count: int) -> int:
    # ORDER BY id: the same orders are picked every time, oldest first
    cur.execute(
        "UPDATE orders SET status = 'SHIPPED' "
        "WHERE status = 'PENDING' ORDER BY id LIMIT %s",
        (count,),
    )
    return cur.rowcount


def insert_new_orders(cur, count: int) -> tuple[int, int]:
    cur.execute("SELECT id FROM customers")
    customer_ids = [row[0] for row in cur.fetchall()]
    cur.execute("SELECT id, price FROM products")
    products = cur.fetchall()  # [(id, price), ...]

    now = datetime.now().replace(microsecond=0)
    items_inserted = 0
    for _ in range(count):
        cur.execute(
            "INSERT INTO orders (customer_id, order_date, status) "
            "VALUES (%s, %s, 'PENDING')",
            (random.choice(customer_ids), now),
        )
        order_id = cur.lastrowid

        # 1-3 different products per order
        for product_id, price in random.sample(products, k=random.randint(1, 3)):
            cur.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, "
                "purchase_price) VALUES (%s, %s, %s, %s)",
                (order_id, product_id, random.randint(1, 3), price),
            )
            items_inserted += 1

    return count, items_inserted


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--updates", type=int, default=50, help="PENDING -> SHIPPED")
    parser.add_argument("--inserts", type=int, default=20, help="new orders")
    args = parser.parse_args()

    conn = get_connection()
    cur = conn.cursor()
    try:
        shipped = ship_pending_orders(cur, args.updates)
        new_orders, new_items = insert_new_orders(cur, args.inserts)
        conn.commit()  # all changes land together, or none do
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

    if shipped < args.updates:
        print(f"Note: only {shipped} PENDING orders were left to ship.")
    print("Changes committed:")
    print(f"  orders updated (PENDING -> SHIPPED) {shipped:>5}")
    print(f"  orders inserted                     {new_orders:>5}")
    print(f"  order_items inserted                {new_items:>5}")
    print(f"Expect the next pipeline run to load orders = {shipped + new_orders}, ")
    print(f"order_items = {new_items}, and 0 for every other table.")


if __name__ == "__main__":
    main()
