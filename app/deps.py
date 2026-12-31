from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from groq import Groq
from sqlalchemy.ext.asyncio import AsyncConnection

from app.config import settings
from app.db import engine


async def get_connection() -> AsyncIterator[AsyncConnection]:
    """Open a connection for one request and close it when the request ends."""
    async with engine.connect() as conn:
        yield conn


DbConnection = Annotated[AsyncConnection, Depends(get_connection)]


@lru_cache
def get_llm() -> Groq:
    return Groq(
        api_key=settings.groq_api_key,
        max_retries=0,
    )


LLMClient = Annotated[Groq, Depends(get_llm)]
