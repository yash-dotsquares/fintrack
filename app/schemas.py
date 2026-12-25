from datetime import date

from pydantic import BaseModel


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
