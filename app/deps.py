from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import engine


async def get_connection() -> AsyncIterator[AsyncConnection]:
    """Open a connection for one request and close it when the request ends."""
    async with engine.connect() as conn:
        yield conn


# Use as a parameter type: `conn: DbConnection`
DbConnection = Annotated[AsyncConnection, Depends(get_connection)]
