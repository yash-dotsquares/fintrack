from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MonthlyRevenue(BaseModel):
    month: str
    revenue: float
    orders: int
    aov: float


class TopCustomer(BaseModel):
    customer_rank: int
    customer_id: int
    full_name: str
    total_spent: float
    orders: int


class RollingRevenue(BaseModel):
    category: str
    order_day: date
    daily_revenue: float
    rolling_avg: float | None  # None for the first (days - 1) days of history


class MetricRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal[
        "monthly_revenue",
        "top_customers",
        "rolling_revenue",
        "unsupported",
    ] = Field(description="The requested analytics metric.")

    start: date | None = Field(description="Start date for the requested range.")
    end: date | None = Field(description="End date for the requested range.")
    month: str | None = Field(
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Month in YYYY-MM format."
    )
    limit: int | None = Field(
        description="Maximum number of customers to return, from 1 to 100.",
        ge=1,
        le=100,
    )
    category: str | None = Field(description="Product category for rolling revenue.")
    days: int | None = Field(
        description="Rolling window size in days, from 2 to 100.",
        ge=2,
        le=100,
    )


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(
        min_length=1,
        max_length=500,
        description="Natural-language analytics question.",
    )
