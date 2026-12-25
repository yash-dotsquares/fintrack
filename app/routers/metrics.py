from datetime import date, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.deps import DbConnection
from app.queries import MONTHLY_REVENUE_SQL
from app.schemas import MonthlyRevenue

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get("/revenue/monthly", response_model=list[MonthlyRevenue])
async def monthly_revenue(start: date, end: date, conn: DbConnection):
    if start > end:
        raise HTTPException(
            status_code=422, detail="Start date cannot be after end date"
        )

    end_plus_one_day = end + timedelta(days=1)

    result = await conn.execute(
        text(MONTHLY_REVENUE_SQL),
        {"start": start, "end_plus_one_day": end_plus_one_day},
    )
    return result.mappings().all()
