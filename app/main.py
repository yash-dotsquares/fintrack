import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import engine
from app.routers import categories, customers, health, metrics

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting fintrack API")
    yield
    logger.info("Shutting down fintrack API")
    await engine.dispose()


app = FastAPI(title="FinTrack API", lifespan=lifespan)

app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(customers.router)
app.include_router(categories.router)
