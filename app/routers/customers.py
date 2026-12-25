from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import text

from app.deps import DbConnection
from app.queries import TOP_CUSTOMERS_SQL
from app.schemas import TopCustomer

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("/top", response_model=list[TopCustomer])
async def get_top_customers(
    conn: DbConnection,
    month: Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    start = date.fromisoformat(f"{month}-01")

    if start.month == 12:
        end = date(start.year + 1, 1, 1)
    else:
        end = date(start.year, start.month + 1, 1)

    result = await conn.execute(
        text(TOP_CUSTOMERS_SQL),
        {"start": start, "end": end, "limit": limit},
    )
    return result.mappings().all()
