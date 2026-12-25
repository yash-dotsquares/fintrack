from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import text

from app.deps import DbConnection
from app.queries import ROLLING_REVENUE_SQL
from app.schemas import RollingRevenue

router = APIRouter(prefix="/categories", tags=["categories"])


# An unknown category returns 200 [] (not 404): it costs no extra query, and
# "no rows" is a valid answer. A category with no sales also returns [].
@router.get("/rolling-revenue", response_model=list[RollingRevenue])
async def get_rolling_revenue(
    conn: DbConnection,
    category: Annotated[str, Query(min_length=1)],
    # days=1 would just repeat daily_revenue, so a window needs at least 2 days
    days: Annotated[int, Query(ge=2, le=100)] = 7,
):
    preceding = days - 1
    result = await conn.execute(
        text(ROLLING_REVENUE_SQL),
        {
            "category": category,
            "preceding": preceding,
            "days": days,
        },
    )
    return result.mappings().all()
