from datetime import date

import pytest

from app.routers import health
from tests.fakes import FakeEngine

# ---------- /health ----------


def test_health_ok(client, monkeypatch):
    monkeypatch.setattr(health, "engine", FakeEngine())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_returns_503_when_db_is_down(client, monkeypatch):
    monkeypatch.setattr(health, "engine", FakeEngine(fail=True))

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


# ---------- /metrics/revenue/monthly ----------


def test_monthly_revenue_shape_and_params(client, fake_conn):
    fake_conn.rows = [
        {"month": "2025-01", "revenue": 1000.5, "orders": 10, "aov": 100.05},
    ]

    response = client.get(
        "/metrics/revenue/monthly", params={"start": "2025-01-01", "end": "2025-01-31"}
    )

    assert response.status_code == 200
    assert response.json() == [
        {"month": "2025-01", "revenue": 1000.5, "orders": 10, "aov": 100.05}
    ]
    # `end` is inclusive, so SQL gets the day after it (orders on Jan 31 count)
    _, params = fake_conn.calls[0]
    assert params == {"start": date(2025, 1, 1), "end_plus_one_day": date(2025, 2, 1)}


# ---------- /customers/top ----------


def test_top_customers_shape(client, fake_conn):
    fake_conn.rows = [
        {
            "customer_rank": 1,
            "customer_id": 152,
            "full_name": "Heather Lane",
            "total_spent": 319470.87,
            "orders": 4,
        },
    ]

    response = client.get("/customers/top", params={"month": "2025-06", "limit": 5})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert set(body[0]) == {
        "customer_rank",
        "customer_id",
        "full_name",
        "total_spent",
        "orders",
    }


@pytest.mark.parametrize(
    ("month", "expected_start", "expected_end"),
    [
        ("2025-06", date(2025, 6, 1), date(2025, 7, 1)),
        ("2025-12", date(2025, 12, 1), date(2026, 1, 1)),  # December: next year
    ],
)
def test_top_customers_month_becomes_date_range(
    client, fake_conn, month, expected_start, expected_end
):
    response = client.get("/customers/top", params={"month": month})

    assert response.status_code == 200
    _, params = fake_conn.calls[0]
    assert params == {"start": expected_start, "end": expected_end, "limit": 10}


# ---------- /categories/rolling-revenue ----------


def test_rolling_revenue_shape_and_params(client, fake_conn):
    fake_conn.rows = [
        {
            "category": "Electronics",
            "order_day": date(2025, 1, 1),
            "daily_revenue": 212854.7,
            "rolling_avg": None,  # first days have no full window yet
        },
        {
            "category": "Electronics",
            "order_day": date(2025, 1, 7),
            "daily_revenue": 395901.14,
            "rolling_avg": 242819.43,
        },
    ]

    response = client.get(
        "/categories/rolling-revenue", params={"category": "Electronics", "days": 7}
    )

    assert response.status_code == 200
    body = response.json()
    assert body[0] == {
        "category": "Electronics",
        "order_day": "2025-01-01",
        "daily_revenue": 212854.7,
        "rolling_avg": None,
    }
    assert body[1]["rolling_avg"] == 242819.43
    # a 7-day window = this day + 6 before
    _, params = fake_conn.calls[0]
    assert params == {"category": "Electronics", "preceding": 6, "days": 7}


def test_rolling_revenue_unknown_category_returns_empty_list(client, fake_conn):
    fake_conn.rows = []  # the DB finds no rows for this category

    response = client.get("/categories/rolling-revenue", params={"category": "Nope"})

    assert response.status_code == 200
    assert response.json() == []


# ---------- bad inputs: 422 before the database is ever called ----------


@pytest.mark.parametrize(
    ("url", "params"),
    [
        # metrics
        ("/metrics/revenue/monthly", {"start": "2025-06-01", "end": "2025-01-01"}),
        ("/metrics/revenue/monthly", {"start": "2025-02-30", "end": "2025-03-01"}),
        ("/metrics/revenue/monthly", {"start": "2025-01-01"}),
        # customers
        ("/customers/top", {"month": "2025-06", "limit": 0}),
        ("/customers/top", {"month": "2025-06", "limit": 101}),
        ("/customers/top", {"month": "2025-13"}),
        ("/customers/top", {"month": "June"}),
        ("/customers/top", {"month": "2025-6"}),
        ("/customers/top", {}),
        # categories
        ("/categories/rolling-revenue", {"category": "Electronics", "days": 1}),
        ("/categories/rolling-revenue", {"category": "Electronics", "days": 101}),
        ("/categories/rolling-revenue", {"category": ""}),
        ("/categories/rolling-revenue", {"days": 7}),
    ],
)
def test_bad_input_returns_422(client, fake_conn, url, params):
    response = client.get(url, params=params)

    assert response.status_code == 422
    assert fake_conn.calls == []  # rejected before any SQL ran
