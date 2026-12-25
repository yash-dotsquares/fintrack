"""Fake DB objects used by the tests in place of MySQL."""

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
