import logging
from contextlib import asynccontextmanager

import groq
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db import engine
from app.llm import LLMResponseError
from app.routers import ask, categories, customers, health, metrics

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting fintrack API")
    yield
    logger.info("Shutting down fintrack API")
    await engine.dispose()


app = FastAPI(title="FinTrack API", lifespan=lifespan)


@app.exception_handler(LLMResponseError)
async def llm_response_error_handler(request: Request, exc: LLMResponseError):
    return JSONResponse(
        status_code=502,
        content={
            "detail": "The language model returned an invalid answer. Try rephrasing."
        },
    )


@app.exception_handler(groq.RateLimitError)
async def rate_limit_error_handler(request: Request, exc: groq.RateLimitError):
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "30"},
        content={"detail": "The language model is temporarily busy. Try again later."},
    )


async def groq_unavailable_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=502,
        content={"detail": "The language model is currently unavailable."},
    )


app.add_exception_handler(groq.InternalServerError, groq_unavailable_handler)
app.add_exception_handler(groq.APIConnectionError, groq_unavailable_handler)


app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(customers.router)
app.include_router(categories.router)
app.include_router(ask.router)
