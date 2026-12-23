from pydantic import BaseModel


class MonthlyRevenue(BaseModel):
    month: str
    revenue: float
    orders: int
    aov: float
