import logging
from contextlib import asynccontextmanager
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import engine
from app.schemas import MonthlyRevenue

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting fintrack API")

    yield

    logger.info("Shutting down fintrack API")
    await engine.dispose()


app = FastAPI(title="FinTrack API", lifespan=lifespan)


MONTHLY_REVENUE_SQL = """
    SELECT
        DATE_FORMAT(o.order_date, '%Y-%m') AS month,

        ROUND(
            SUM(oi.quantity * oi.purchase_price),
            2
        ) AS revenue,

        COUNT(DISTINCT o.id) AS orders,

        ROUND(
            SUM(oi.quantity * oi.purchase_price)
            / COUNT(DISTINCT o.id),
            2
        ) AS aov

    FROM orders o

    JOIN order_items oi
        ON o.id = oi.order_id

    WHERE
        o.order_date >= :start
        AND o.order_date < :end_plus_one_day
        AND o.status <> 'CANCELLED'

    GROUP BY DATE_FORMAT(o.order_date, '%Y-%m')

    ORDER BY month
"""


@app.get("/health")
async def health_check():
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

            return {"status": "ok", "database": "ok"}
    except SQLAlchemyError:
        logger.exception("Database health check failed")

        raise HTTPException(status_code=503, detail="Database unavailable") from None


@app.get("/metrics/revenue/monthly", response_model=list[MonthlyRevenue])
async def monthly_revenue(start: date, end: date):

    if start > end:
        raise HTTPException(
            status_code=422, detail="Start date cannot be after end date"
        )

    end_plus_one_day = end + timedelta(days=1)

    async with engine.connect() as conn:
        result = await conn.execute(
            text(MONTHLY_REVENUE_SQL),
            {"start": start, "end_plus_one_day": end_plus_one_day},
        )

        rows = result.mappings().all()

    return rows
