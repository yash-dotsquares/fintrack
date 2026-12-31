"""Shared test setup: fake DB and LLM objects, and clients that use them.

These tests never touch MySQL or the Groq API. Endpoints get a FakeConnection
or a FakeGroq through app.dependency_overrides, so they test the Python side:
validation, what is sent to SQL or the LLM, error handling and the response
shape. The SQL itself is checked by running it in DBeaver.
"""

import os

# Settings() needs these at import time. Real env vars beat the .env file,
# so tests run the same on any machine, even one without a .env.
os.environ.setdefault("MYSQL_USER", "test")
os.environ.setdefault("MYSQL_PASSWORD", "test")
os.environ.setdefault("GROQ_API_KEY", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from tenacity import wait_none  # noqa: E402

from app.deps import get_connection, get_llm  # noqa: E402
from app.llm import classify_metric, start_answer_stream  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import FakeConnection, FakeGroq  # noqa: E402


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


@pytest.fixture
def fake_llm():
    """A fresh FakeGroq per test. Set fake_llm.replies to control what it returns."""
    return FakeGroq()


@pytest.fixture
def ask_client(fake_llm, monkeypatch):
    """TestClient whose /ask endpoints talk to fake_llm instead of Groq."""
    # Retries stay on (tests check them), but without the real 2 s + 4 s waits.
    for llm_call in (classify_metric, start_answer_stream):
        monkeypatch.setattr(llm_call.retry, "wait", wait_none())
    app.dependency_overrides[get_llm] = lambda: fake_llm
    yield TestClient(app)
    app.dependency_overrides.clear()
