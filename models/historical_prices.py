"""
Historical price data model for storing OHLCV data from financial markets.

This module provides the HistoricalPrice model for storing daily price data
retrieved from sources like yfinance or Alpha Vantage.
"""

from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, DateTime, Date, Float, BigInteger, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


class HistoricalPrice(Base):
    """
    Model representing historical OHLCV (Open, High, Low, Close, Volume) price data.

    This table stores daily price data for tickers, enabling:
    - Historical analysis and backtesting
    - Market context for news sentiment analysis
    - Correlation studies between news events and price movements
    """

    __tablename__ = "historical_prices"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # Ticker identification
    ticker: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    # Date of the trading day
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    # OHLCV data
    open_price: Mapped[float] = mapped_column(Float, nullable=False)
    high_price: Mapped[float] = mapped_column(Float, nullable=False)
    low_price: Mapped[float] = mapped_column(Float, nullable=False)
    close_price: Mapped[float] = mapped_column(Float, nullable=False)
    adj_close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # Calculated fields for quick access
    daily_return: Mapped[Optional[float]] = mapped_column(Float)  # (close - prev_close) / prev_close
    daily_range: Mapped[Optional[float]] = mapped_column(Float)   # (high - low) / low

    # Metadata
    data_source: Mapped[str] = mapped_column(String(50), default="yfinance")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Composite unique constraint: one entry per ticker per day
    __table_args__ = (
        UniqueConstraint("ticker", "trade_date", name="uq_ticker_trade_date"),
        Index("ix_historical_prices_ticker_date", "ticker", "trade_date"),
        Index("ix_historical_prices_date_range", "trade_date", "ticker"),
    )

    def __repr__(self) -> str:
        return (
            f"<HistoricalPrice(ticker='{self.ticker}', "
            f"date={self.trade_date}, close={self.close_price})>"
        )

    @property
    def ohlcv(self) -> dict:
        """Return OHLCV data as a dictionary."""
        return {
            "open": self.open_price,
            "high": self.high_price,
            "low": self.low_price,
            "close": self.close_price,
            "adj_close": self.adj_close,
            "volume": self.volume,
        }


class TrackedTicker(Base):
    """
    Model for tracking which tickers are being monitored for historical data.

    This helps manage the backfill and daily update processes by keeping
    track of which tickers need data fetching.
    """

    __tablename__ = "tracked_tickers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[Optional[str]] = mapped_column(String(255))
    sector: Mapped[Optional[str]] = mapped_column(String(100))
    industry: Mapped[Optional[str]] = mapped_column(String(100))

    # Tracking status
    is_active: Mapped[bool] = mapped_column(default=True)
    last_backfill_date: Mapped[Optional[date]] = mapped_column(Date)
    last_update_date: Mapped[Optional[date]] = mapped_column(Date)
    backfill_start_date: Mapped[Optional[date]] = mapped_column(Date)  # Earliest data available

    # Metadata
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return f"<TrackedTicker(ticker='{self.ticker}', active={self.is_active})>"
