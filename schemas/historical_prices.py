"""
Pydantic schemas for historical price data validation and serialization.
"""

from datetime import datetime, date
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


# HistoricalPrice Schemas
class HistoricalPriceBase(BaseModel):
    """Base schema for historical price data."""

    ticker: str = Field(..., max_length=20)
    trade_date: date
    open_price: float = Field(..., ge=0)
    high_price: float = Field(..., ge=0)
    low_price: float = Field(..., ge=0)
    close_price: float = Field(..., ge=0)
    adj_close: float = Field(..., ge=0)
    volume: int = Field(..., ge=0)


class HistoricalPriceCreate(HistoricalPriceBase):
    """Schema for creating a historical price entry."""

    daily_return: Optional[float] = None
    daily_range: Optional[float] = None
    data_source: str = Field(default="yfinance", max_length=50)


class HistoricalPriceResponse(HistoricalPriceBase):
    """Schema for historical price response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    daily_return: Optional[float] = None
    daily_range: Optional[float] = None
    data_source: str
    fetched_at: datetime
    updated_at: datetime


class HistoricalPriceList(BaseModel):
    """Schema for paginated historical price list."""

    items: list[HistoricalPriceResponse]
    total: int
    page: int
    size: int
    pages: int


# TrackedTicker Schemas
class TrackedTickerBase(BaseModel):
    """Base schema for tracked ticker."""

    ticker: str = Field(..., max_length=20)
    name: Optional[str] = Field(None, max_length=255)
    sector: Optional[str] = Field(None, max_length=100)
    industry: Optional[str] = Field(None, max_length=100)
    is_active: bool = True


class TrackedTickerCreate(TrackedTickerBase):
    """Schema for creating a tracked ticker."""

    pass


class TrackedTickerResponse(TrackedTickerBase):
    """Schema for tracked ticker response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    last_backfill_date: Optional[date] = None
    last_update_date: Optional[date] = None
    backfill_start_date: Optional[date] = None
    created_at: datetime
    updated_at: datetime


# Market Context Schema (for AI analysis)
class MarketContextResponse(BaseModel):
    """
    Schema for market context data sent to Claude for sentiment analysis.

    This provides the 7-day price history before a news event, allowing
    the AI to understand the market conditions when analyzing news sentiment.
    """

    ticker: str
    reference_date: date
    period_start: date
    period_end: date

    # Summary statistics for the 7-day period
    start_price: float
    end_price: float
    period_return: float  # Percentage change over the period
    period_high: float
    period_low: float
    period_volatility: float  # Standard deviation of daily returns
    avg_volume: float
    total_volume: int

    # Trend analysis
    trend_direction: str  # "bullish", "bearish", "sideways"
    consecutive_up_days: int
    consecutive_down_days: int

    # Daily breakdown for detailed analysis
    daily_data: list[dict]  # List of {date, open, high, low, close, volume, return}

    # Context summary for AI prompt
    context_summary: str


class BackfillRequest(BaseModel):
    """Schema for requesting a backfill operation."""

    ticker: str = Field(..., max_length=20)
    years: int = Field(default=2, ge=1, le=10)
    force: bool = Field(default=False, description="Force re-download even if data exists")


class BackfillResponse(BaseModel):
    """Schema for backfill operation response."""

    ticker: str
    success: bool
    rows_inserted: int
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    message: str


class DailyUpdateResponse(BaseModel):
    """Schema for daily update operation response."""

    tickers_updated: int
    tickers_failed: list[str]
    last_update_date: date
    message: str
