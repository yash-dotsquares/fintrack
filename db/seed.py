import argparse
import os
import random
import sys
import time
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import mysql.connector
from dotenv import load_dotenv
from faker import Faker

NUM_CUSTOMERS = 2_000
NUM_PRODUCTS = 500
NUM_ORDERS = 50_000
REFUND_RATE = 0.05
BATCH_SIZE = 1_000

ORDERS_START = date(2025, 1, 1)
ORDERS_END = date(2026, 12, 20)
SIGNUP_START = date(2023, 1, 1)
SIGNUP_END = date(2026, 12, 1)
PENDING_WINDOW_DAYS = 7

MONTH_WEIGHTS = {
    1: 0.8,
    2: 0.8,
    3: 0.9,
    4: 0.9,
    5: 1.0,
    6: 1.0,
    7: 1.0,
    8: 1.0,
    9: 1.0,
    10: 1.1,
    11: 1.6,
    12: 1.8,
}

CATEGORIES = {
    "Electronics": (
        2_000,
        80_000,
        ["Laptop", "Smartphone", "Tablet", "Monitor", "Camera"],
    ),
    "Accessories": (
        199,
        3_000,
        ["USB Cable", "Charger", "Mouse", "Keyboard", "Phone Case"],
    ),
    "Home & Kitchen": (
        299,
        15_000,
        ["Mixer", "Kettle", "Pan Set", "Air Fryer", "Toaster"],
    ),
    "Fashion": (399, 6_000, ["T-Shirt", "Jeans", "Jacket", "Sneakers", "Kurta"]),
    "Books": (149, 1_500, ["Novel", "Cookbook", "Biography", "Textbook", "Comic"]),
    "Beauty": (99, 3_500, ["Face Wash", "Perfume", "Lipstick", "Shampoo", "Serum"]),
    "Sports": (
        299,
        25_000,
        ["Yoga Mat", "Dumbbells", "Cricket Bat", "Cycle", "Football"],
    ),
    "Toys": (199, 5_000, ["Puzzle", "Board Game", "Lego Set", "Doll", "RC Car"]),
    "Grocery": (
        49,
        1_200,
        ["Coffee", "Green Tea", "Olive Oil", "Almonds", "Basmati Rice"],
    ),
    "Furniture": (
        1_500,
        60_000,
        ["Office Chair", "Desk", "Bookshelf", "Sofa", "Bed Frame"],
    ),
}

LOCATIONS = {
    "India": (
        0.55,
        ["Mumbai", "Delhi", "Bengaluru", "Jaipur", "Pune", "Hyderabad", "Chennai"],
    ),
    "United Kingdom": (0.15, ["London", "Manchester", "Birmingham", "Leeds"]),
    "United States": (0.15, ["New York", "Austin", "Seattle", "Chicago"]),
    "UAE": (0.10, ["Dubai", "Abu Dhabi"]),
    "Germany": (0.05, ["Berlin", "Munich", "Hamburg"]),
}

REFUND_REASONS = [
    "Damaged item",
    "Wrong item delivered",
    "Size issue",
    "Not as described",
    "Late delivery",
    "Changed mind",
]

random.seed(42)
Faker.seed(42)
fake = Faker()


def get_connection():
    load_dotenv()
    required = [
        "MYSQL_HOST",
        "MYSQL_PORT",
        "MYSQL_USER",
        "MYSQL_PASSWORD",
        "MYSQL_DATABASE",
    ]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}")

    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST"),
        port=int(os.getenv("MYSQL_PORT")),
        user=os.getenv("MYSQL_USER"),
        password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE"),
    )


def insert_in_batches(conn, cur, sql, rows):
    for start in range(0, len(rows), BATCH_SIZE):
        cur.executemany(sql, rows[start : start + BATCH_SIZE])
        conn.commit()


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def random_datetime_between(start_date, end_date):
    days = (end_date - start_date).days
    day = start_date + timedelta(days=random.randint(0, days))
    return datetime(
        day.year,
        day.month,
        day.day,
        random.randint(8, 23),
        random.randint(0, 59),
        random.randint(0, 59),
    )


def seasonal_order_datetime(earliest):
    max_weight = max(MONTH_WEIGHTS.values())
    while True:
        candidate = random_datetime_between(earliest, ORDERS_END)
        if random.random() < MONTH_WEIGHTS[candidate.month] / max_weight:
            return candidate


def already_seeded(cur):
    cur.execute("SELECT EXISTS (SELECT 1 FROM orders)")
    return cur.fetchone()[0] == 1


def clear_tables(conn, cur):
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    for table in ["refunds", "order_items", "orders", "products", "customers"]:
        cur.execute(f"TRUNCATE TABLE {table}")
    cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    conn.commit()


def seed_customers(conn, cur):
    countries = list(LOCATIONS)
    weights = [LOCATIONS[c][0] for c in countries]

    rows = []
    for _ in range(NUM_CUSTOMERS):
        country = random.choices(countries, weights)[0]
        city = random.choice(LOCATIONS[country][1])
        rows.append(
            (
                fake.name(),
                fake.unique.email(),
                city,
                country,
                fake.date_between(SIGNUP_START, SIGNUP_END),
            )
        )

    insert_in_batches(
        conn,
        cur,
        "INSERT INTO customers (full_name, email, city, country, signup_date) "
        "VALUES (%s, %s, %s, %s, %s)",
        rows,
    )

    cur.execute("SELECT id, signup_date FROM customers")
    return cur.fetchall()


def seed_products(conn, cur):
    adjectives = [
        "Pro",
        "Classic",
        "Ultra",
        "Eco",
        "Smart",
        "Prime",
        "Lite",
        "Max",
        "Plus",
        "Essential",
    ]
    category_names = list(CATEGORIES)

    rows = []
    for _ in range(NUM_PRODUCTS):
        category = random.choice(category_names)
        low, high, nouns = CATEGORIES[category]
        brand = fake.company().split()[0]
        name = f"{brand} {random.choice(nouns)} {random.choice(adjectives)}"
        rows.append((name, category, money(random.uniform(low, high))))

    insert_in_batches(
        conn,
        cur,
        "INSERT INTO products (name, category, price) VALUES (%s, %s, %s)",
        rows,
    )

    cur.execute("SELECT id, price FROM products")
    return cur.fetchall()


def pick_status(order_dt):
    days_old = (datetime.combine(ORDERS_END, datetime.max.time()) - order_dt).days
    if days_old < PENDING_WINDOW_DAYS:
        return random.choices(["PENDING", "SHIPPED"], [0.6, 0.4])[0]
    return random.choices(["DELIVERED", "SHIPPED", "CANCELLED"], [0.85, 0.08, 0.07])[0]


def seed_orders(conn, cur, customers):
    rows = []
    for _ in range(NUM_ORDERS):
        customer_id, signup_date = random.choice(customers)
        earliest = max(ORDERS_START, signup_date)
        order_dt = seasonal_order_datetime(earliest)
        rows.append((customer_id, order_dt, pick_status(order_dt)))

    insert_in_batches(
        conn,
        cur,
        "INSERT INTO orders (customer_id, order_date, status) VALUES (%s, %s, %s)",
        rows,
    )

    cur.execute("SELECT id, order_date, status FROM orders")
    return cur.fetchall()


def seed_order_items(conn, cur, orders, products):
    rows = []
    order_totals = {}

    for order_id, _order_date, _status in orders:
        num_items = random.choices([1, 2, 3, 4, 5], [0.35, 0.30, 0.18, 0.11, 0.06])[0]
        total = Decimal("0.00")
        for product_id, list_price in random.sample(products, num_items):
            quantity = random.choices([1, 2, 3], [0.75, 0.20, 0.05])[0]
            purchase_price = money(float(list_price) * random.uniform(0.90, 1.10))
            rows.append((order_id, product_id, quantity, purchase_price))
            total += purchase_price * quantity
        order_totals[order_id] = total

    insert_in_batches(
        conn,
        cur,
        "INSERT INTO order_items (order_id, product_id, quantity, purchase_price) "
        "VALUES (%s, %s, %s, %s)",
        rows,
    )
    return order_totals


def seed_refunds(conn, cur, orders, order_totals):
    delivered = [(oid, odt) for oid, odt, status in orders if status == "DELIVERED"]
    refunded = random.sample(delivered, int(len(delivered) * REFUND_RATE))

    today = datetime.combine(ORDERS_END, datetime.max.time()).replace(microsecond=0)
    rows = []
    for order_id, order_dt in refunded:
        total = order_totals[order_id]
        if random.random() < 0.5:
            amount = total
        else:
            amount = money(float(total) * random.uniform(0.10, 0.90))
        refund_dt = min(
            order_dt
            + timedelta(days=random.randint(2, 30), hours=random.randint(0, 23)),
            today,
        )
        rows.append((order_id, amount, random.choice(REFUND_REASONS), refund_dt))

    insert_in_batches(
        conn,
        cur,
        "INSERT INTO refunds (order_id, refund_amount, reason, refund_date) "
        "VALUES (%s, %s, %s, %s)",
        rows,
    )
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description="Seed the FinTrack database.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="wipe all tables and seed again, even if data already exists",
    )
    args = parser.parse_args()

    overall = time.perf_counter()
    conn = get_connection()
    cur = conn.cursor()
    try:
        if already_seeded(cur) and not args.force:
            print("Already seeded, skipping (use --force to reseed)")
            return

        clear_tables(conn, cur)

        t = time.perf_counter()
        customers = seed_customers(conn, cur)
        print(f"customers   {len(customers):>7,}  ({time.perf_counter() - t:.1f}s)")

        t = time.perf_counter()
        products = seed_products(conn, cur)
        print(f"products    {len(products):>7,}  ({time.perf_counter() - t:.1f}s)")

        t = time.perf_counter()
        orders = seed_orders(conn, cur, customers)
        print(f"orders      {len(orders):>7,}  ({time.perf_counter() - t:.1f}s)")

        t = time.perf_counter()
        order_totals = seed_order_items(conn, cur, orders, products)
        cur.execute("SELECT COUNT(*) FROM order_items")
        print(f"order_items {cur.fetchone()[0]:>7,}  ({time.perf_counter() - t:.1f}s)")

        t = time.perf_counter()
        refund_count = seed_refunds(conn, cur, orders, order_totals)
        print(f"refunds     {refund_count:>7,}  ({time.perf_counter() - t:.1f}s)")
    finally:
        cur.close()
        conn.close()

    print(f"Done in {time.perf_counter() - overall:.1f}s")


if __name__ == "__main__":
    main()
