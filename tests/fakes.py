"""Fake objects used by the tests in place of MySQL and the Groq API."""

import json
from types import SimpleNamespace

import httpx
from sqlalchemy.exc import OperationalError


class FakeResult:
    """Mimics what conn.execute() returns: .mappings().all() gives the rows."""

    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class FakeConnection:
    """Stands in for AsyncConnection. Returns `rows` and records every call."""

    def __init__(self, rows=None):
        self.rows = rows or []
        self.calls = []  # list of (sql_text, params)

    async def execute(self, statement, params=None):
        self.calls.append((str(statement), params))
        return FakeResult(self.rows)


class FakeEngine:
    """Stands in for the engine used by /health. fail=True simulates MySQL down."""

    def __init__(self, fail=False):
        self.fail = fail

    def connect(self):
        return self

    async def __aenter__(self):
        if self.fail:
            raise OperationalError("SELECT 1", {}, Exception("MySQL is down"))
        return FakeConnection()

    async def __aexit__(self, *exc_info):
        return False


# ---------- Groq ----------

FAKE_REQUEST = httpx.Request("POST", "https://api.groq.test/chat/completions")


def groq_error(cls, status_code, body=None, headers=None):
    """Build a Groq SDK error the way the SDK does (it needs an httpx.Response)."""
    response = httpx.Response(status_code, request=FAKE_REQUEST, headers=headers)
    return cls(f"fake {status_code}", response=response, body=body)


def metric_reply(**fields):
    """A complete MetricRequest JSON string: every field present, unused ones null."""
    reply = {
        "metric": "unsupported",
        "start": None,
        "end": None,
        "month": None,
        "limit": None,
        "category": None,
        "days": None,
    }
    reply.update(fields)
    return json.dumps(reply)


class FakeStream:
    """Stands in for groq.Stream: iterate it for chunks, use it with `with`.

    `chunks` holds text pieces (None for an empty chunk) or exceptions, which
    are raised at that point in the stream to simulate a failure midway.
    """

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.closed = False

    def __iter__(self):
        for item in self.chunks:
            if isinstance(item, Exception):
                raise item
            delta = SimpleNamespace(content=item)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.closed = True
        return False


class FakeGroq:
    """Stands in for the Groq client: client.chat.completions.create(**kwargs).

    Give it `replies` (strings, or exceptions to raise), used one per call; the
    last one repeats. With stream=True it returns a FakeStream of
    `stream_chunks` instead (an exception in `replies` is still raised first,
    as Groq does for a 429 before any text). Every call's kwargs are in `calls`.
    """

    def __init__(self, *replies):
        self.replies = list(replies) or [metric_reply()]
        self.stream_chunks = ["Use ", "top_customers."]
        self.streams = []  # every FakeStream handed out
        self.calls = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        if kwargs.get("stream"):
            self.streams.append(FakeStream(self.stream_chunks))
            return self.streams[-1]
        return SimpleNamespace(
            model="fake-model",
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
            usage=SimpleNamespace(
                prompt_tokens=100,
                completion_tokens=20,
                completion_tokens_details=SimpleNamespace(reasoning_tokens=5),
            ),
        )
