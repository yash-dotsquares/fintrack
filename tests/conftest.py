"""Shared test setup: fake DB objects and a client that uses them.

These tests never touch MySQL. Endpoints get a FakeConnection through
app.dependency_overrides, so they test the Python side: validation, the
parameters sent to SQL, and the response shape. The SQL itself is checked
by running it in DBeaver.
"""

import os

# Settings() needs these at import time. Real env vars beat the .env file,
# so tests run the same on any machine, even one without a .env.
os.environ.setdefault("MYSQL_USER", "test")
os.environ.setdefault("MYSQL_PASSWORD", "test")
os.environ.setdefault("GROQ_API_KEY", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.deps import get_connection  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import FakeConnection  # noqa: E402


@pytest.fixture
def fake_conn():
    """A fresh fake connection per test. Set fake_conn.rows to control results."""
    return FakeConnection()


@pytest.fixture
def client(fake_conn):
    """TestClient whose endpoints receive fake_conn instead of a real connection."""

    async def override_get_connection():
        yield fake_conn

    app.dependency_overrides[get_connection] = override_get_connection
    yield TestClient(app)
    app.dependency_overrides.clear()  # don't leak the fake into other tests
