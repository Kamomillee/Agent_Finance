"""
Historical Price Data Manager

This module provides functionality to:
1. Download historical OHLCV data from yfinance (or Alpha Vantage as fallback)
2. Store and manage historical price data in PostgreSQL
3. Provide market context for AI sentiment analysis

The market context helps Claude understand the price action before a news event,
preventing interpretation errors by providing objective data about market conditions.
"""

import logging
from datetime import datetime, date, timedelta
from typing import Optional
import statistics

import yfinance as yf
from sqlalchemy import select, func, and_, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert

from models.historical_prices import HistoricalPrice, TrackedTicker
from schemas.historical_prices import (
    MarketContextResponse,
    BackfillResponse,
)

logger = logging.getLogger(__name__)


class HistoryManager:
    """
    Service for managing historical price data.

    This service handles:
    - Backfilling historical data for tickers (2 years of daily OHLCV)
    - Daily updates to keep the data current
    - Providing market context for AI analysis
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def backfill_ticker(
        self,
        ticker: str,
        years: int = 2,
        force: bool = False,
    ) -> BackfillResponse:
        """
        Download and store historical price data for a ticker.

        Args:
            ticker: The stock ticker symbol (e.g., "AAPL", "MSFT")
            years: Number of years of history to download (default: 2)
            force: If True, delete existing data and re-download

        Returns:
            BackfillResponse with operation results
        """
        ticker = ticker.upper().strip()
        logger.info(f"Starting backfill for {ticker}, years={years}, force={force}")

        try:
            # Check if data already exists
            existing_count = await self._get_ticker_data_count(ticker)

            if existing_count > 0 and not force:
                logger.info(f"Data already exists for {ticker} ({existing_count} rows)")
                return BackfillResponse(
                    ticker=ticker,
                    success=True,
                    rows_inserted=0,
                    message=f"Data already exists ({existing_count} rows). Use force=True to re-download.",
                )

            # Delete existing data if force is True
            if force and existing_count > 0:
                await self._delete_ticker_data(ticker)
                logger.info(f"Deleted {existing_count} existing rows for {ticker}")

            # Download data from yfinance
            end_date = datetime.now()
            start_date = end_date - timedelta(days=years * 365)

            logger.info(f"Downloading {ticker} data from {start_date.date()} to {end_date.date()}")

            stock = yf.Ticker(ticker)
            df = stock.history(start=start_date, end=end_date, interval="1d")

            if df.empty:
                logger.warning(f"No data returned from yfinance for {ticker}")
                return BackfillResponse(
                    ticker=ticker,
                    success=False,
                    rows_inserted=0,
                    message=f"No data available for ticker {ticker}",
                )

            # Process and insert data
            rows_inserted = await self._insert_historical_data(ticker, df)

            # Update or create tracked ticker entry
            await self._update_tracked_ticker(
                ticker=ticker,
                info=stock.info,
                backfill_date=date.today(),
                start_date=df.index[0].date() if len(df) > 0 else None,
            )

            logger.info(f"Successfully inserted {rows_inserted} rows for {ticker}")

            return BackfillResponse(
                ticker=ticker,
                success=True,
                rows_inserted=rows_inserted,
                start_date=df.index[0].date() if len(df) > 0 else None,
                end_date=df.index[-1].date() if len(df) > 0 else None,
                message=f"Successfully backfilled {rows_inserted} days of data",
            )

        except Exception as e:
            logger.error(f"Error backfilling {ticker}: {str(e)}")
            return BackfillResponse(
                ticker=ticker,
                success=False,
                rows_inserted=0,
                message=f"Error: {str(e)}",
            )

    async def get_market_context(
        self,
        ticker: str,
        reference_date: date,
        days_before: int = 7,
    ) -> Optional[MarketContextResponse]:
        """
        Get market context for a ticker around a specific date.

        This function provides the price history and statistics for the period
        before a news event, allowing Claude to understand market conditions
        when analyzing sentiment.

        Args:
            ticker: The stock ticker symbol
            reference_date: The date of the news event
            days_before: Number of trading days to look back (default: 7)

        Returns:
            MarketContextResponse with price history and analysis
        """
        ticker = ticker.upper().strip()

        # Calculate date range (add buffer for non-trading days)
        period_end = reference_date
        period_start = reference_date - timedelta(days=days_before + 5)  # Buffer for weekends/holidays

        # Fetch historical data
        query = (
            select(HistoricalPrice)
            .where(
                and_(
                    HistoricalPrice.ticker == ticker,
                    HistoricalPrice.trade_date >= period_start,
                    HistoricalPrice.trade_date < period_end,
                )
            )
            .order_by(HistoricalPrice.trade_date.desc())
            .limit(days_before)
        )

        result = await self.db.execute(query)
        prices = list(result.scalars().all())

        if not prices:
            logger.warning(f"No historical data found for {ticker} before {reference_date}")
            return None

        # Sort by date ascending for analysis
        prices.sort(key=lambda x: x.trade_date)

        # Calculate statistics
        closes = [p.close_price for p in prices]
        volumes = [p.volume for p in prices]
        daily_returns = []

        for i in range(1, len(closes)):
            ret = (closes[i] - closes[i - 1]) / closes[i - 1]
            daily_returns.append(ret)

        start_price = closes[0]
        end_price = closes[-1]
        period_return = (end_price - start_price) / start_price

        # Calculate volatility (standard deviation of daily returns)
        volatility = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0

        # Determine trend direction
        trend_direction = self._determine_trend(daily_returns, period_return)

        # Count consecutive up/down days
        consecutive_up, consecutive_down = self._count_consecutive_days(daily_returns)

        # Build daily data for detailed analysis
        daily_data = []
        prev_close = None
        for p in prices:
            day_return = None
            if prev_close is not None:
                day_return = (p.close_price - prev_close) / prev_close
            daily_data.append({
                "date": p.trade_date.isoformat(),
                "open": p.open_price,
                "high": p.high_price,
                "low": p.low_price,
                "close": p.close_price,
                "volume": p.volume,
                "return": round(day_return * 100, 2) if day_return is not None else None,
            })
            prev_close = p.close_price

        # Generate context summary for AI
        context_summary = self._generate_context_summary(
            ticker=ticker,
            period_return=period_return,
            volatility=volatility,
            trend_direction=trend_direction,
            start_price=start_price,
            end_price=end_price,
            days=len(prices),
        )

        return MarketContextResponse(
            ticker=ticker,
            reference_date=reference_date,
            period_start=prices[0].trade_date,
            period_end=prices[-1].trade_date,
            start_price=start_price,
            end_price=end_price,
            period_return=round(period_return * 100, 2),  # As percentage
            period_high=max(p.high_price for p in prices),
            period_low=min(p.low_price for p in prices),
            period_volatility=round(volatility * 100, 2),  # As percentage
            avg_volume=sum(volumes) / len(volumes),
            total_volume=sum(volumes),
            trend_direction=trend_direction,
            consecutive_up_days=consecutive_up,
            consecutive_down_days=consecutive_down,
            daily_data=daily_data,
            context_summary=context_summary,
        )

    async def update_ticker_daily(self, ticker: str) -> bool:
        """
        Update a ticker with the latest daily price.

        Args:
            ticker: The stock ticker symbol

        Returns:
            True if update was successful, False otherwise
        """
        ticker = ticker.upper().strip()

        try:
            # Get the last date we have data for
            last_date_query = select(func.max(HistoricalPrice.trade_date)).where(
                HistoricalPrice.ticker == ticker
            )
            result = await self.db.execute(last_date_query)
            last_date = result.scalar()

            if last_date is None:
                logger.warning(f"No existing data for {ticker}, use backfill_ticker instead")
                return False

            # Download data from the day after last_date
            start_date = last_date + timedelta(days=1)
            end_date = datetime.now()

            # If start_date is today or in the future, no update needed
            if start_date >= end_date.date():
                logger.info(f"{ticker} is already up to date")
                return True

            stock = yf.Ticker(ticker)
            df = stock.history(start=start_date, end=end_date, interval="1d")

            if df.empty:
                logger.info(f"No new data for {ticker} since {last_date}")
                return True

            # Insert new data
            rows_inserted = await self._insert_historical_data(ticker, df)

            # Update tracked ticker
            await self._update_last_update_date(ticker, date.today())

            logger.info(f"Updated {ticker} with {rows_inserted} new rows")
            return True

        except Exception as e:
            logger.error(f"Error updating {ticker}: {str(e)}")
            return False

    async def get_tracked_tickers(self, active_only: bool = True) -> list[TrackedTicker]:
        """Get all tracked tickers."""
        query = select(TrackedTicker)
        if active_only:
            query = query.where(TrackedTicker.is_active == True)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def add_tracked_ticker(self, ticker: str) -> TrackedTicker:
        """Add a new ticker to tracking."""
        ticker = ticker.upper().strip()

        # Check if already exists
        existing = await self._get_tracked_ticker(ticker)
        if existing:
            return existing

        tracked = TrackedTicker(ticker=ticker)
        self.db.add(tracked)
        await self.db.flush()
        await self.db.refresh(tracked)
        return tracked

    async def get_price_at_date(
        self,
        ticker: str,
        target_date: date,
    ) -> Optional[HistoricalPrice]:
        """Get the historical price for a specific date."""
        query = select(HistoricalPrice).where(
            and_(
                HistoricalPrice.ticker == ticker.upper(),
                HistoricalPrice.trade_date == target_date,
            )
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def get_price_range(
        self,
        ticker: str,
        start_date: date,
        end_date: date,
    ) -> list[HistoricalPrice]:
        """Get historical prices for a date range."""
        query = (
            select(HistoricalPrice)
            .where(
                and_(
                    HistoricalPrice.ticker == ticker.upper(),
                    HistoricalPrice.trade_date >= start_date,
                    HistoricalPrice.trade_date <= end_date,
                )
            )
            .order_by(HistoricalPrice.trade_date)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # -------------------------------------------------------------------------
    # Private helper methods
    # -------------------------------------------------------------------------

    async def _get_ticker_data_count(self, ticker: str) -> int:
        """Get the count of existing data rows for a ticker."""
        query = select(func.count()).where(HistoricalPrice.ticker == ticker)
        result = await self.db.execute(query)
        return result.scalar() or 0

    async def _delete_ticker_data(self, ticker: str) -> None:
        """Delete all historical data for a ticker."""
        await self.db.execute(
            delete(HistoricalPrice).where(HistoricalPrice.ticker == ticker)
        )
        await self.db.flush()

    async def _insert_historical_data(self, ticker: str, df) -> int:
        """Insert historical data from a pandas DataFrame."""
        if df.empty:
            return 0

        rows_to_insert = []
        prev_close = None

        for idx, row in df.iterrows():
            trade_date = idx.date() if hasattr(idx, 'date') else idx

            # Calculate daily return and range
            daily_return = None
            if prev_close is not None and prev_close > 0:
                daily_return = (row["Close"] - prev_close) / prev_close

            daily_range = None
            if row["Low"] > 0:
                daily_range = (row["High"] - row["Low"]) / row["Low"]

            rows_to_insert.append({
                "ticker": ticker,
                "trade_date": trade_date,
                "open_price": float(row["Open"]),
                "high_price": float(row["High"]),
                "low_price": float(row["Low"]),
                "close_price": float(row["Close"]),
                "adj_close": float(row.get("Adj Close", row["Close"])),
                "volume": int(row["Volume"]),
                "daily_return": daily_return,
                "daily_range": daily_range,
                "data_source": "yfinance",
            })

            prev_close = row["Close"]

        # Use PostgreSQL upsert (INSERT ... ON CONFLICT)
        stmt = insert(HistoricalPrice).values(rows_to_insert)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_ticker_trade_date",
            set_={
                "open_price": stmt.excluded.open_price,
                "high_price": stmt.excluded.high_price,
                "low_price": stmt.excluded.low_price,
                "close_price": stmt.excluded.close_price,
                "adj_close": stmt.excluded.adj_close,
                "volume": stmt.excluded.volume,
                "daily_return": stmt.excluded.daily_return,
                "daily_range": stmt.excluded.daily_range,
                "updated_at": datetime.utcnow(),
            },
        )

        await self.db.execute(stmt)
        await self.db.flush()

        return len(rows_to_insert)

    async def _get_tracked_ticker(self, ticker: str) -> Optional[TrackedTicker]:
        """Get a tracked ticker by symbol."""
        query = select(TrackedTicker).where(TrackedTicker.ticker == ticker)
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def _update_tracked_ticker(
        self,
        ticker: str,
        info: dict,
        backfill_date: date,
        start_date: Optional[date],
    ) -> None:
        """Update or create a tracked ticker entry."""
        existing = await self._get_tracked_ticker(ticker)

        if existing:
            existing.last_backfill_date = backfill_date
            existing.backfill_start_date = start_date
            existing.last_update_date = backfill_date
            if info:
                existing.name = info.get("longName") or info.get("shortName")
                existing.sector = info.get("sector")
                existing.industry = info.get("industry")
        else:
            tracked = TrackedTicker(
                ticker=ticker,
                name=info.get("longName") or info.get("shortName") if info else None,
                sector=info.get("sector") if info else None,
                industry=info.get("industry") if info else None,
                last_backfill_date=backfill_date,
                backfill_start_date=start_date,
                last_update_date=backfill_date,
            )
            self.db.add(tracked)

        await self.db.flush()

    async def _update_last_update_date(self, ticker: str, update_date: date) -> None:
        """Update the last update date for a tracked ticker."""
        tracked = await self._get_tracked_ticker(ticker)
        if tracked:
            tracked.last_update_date = update_date
            await self.db.flush()

    def _determine_trend(self, daily_returns: list[float], period_return: float) -> str:
        """Determine the trend direction based on returns."""
        if not daily_returns:
            return "sideways"

        # Count positive and negative days
        up_days = sum(1 for r in daily_returns if r > 0)
        down_days = sum(1 for r in daily_returns if r < 0)

        # Determine trend based on period return and consistency
        if period_return > 0.02 and up_days > down_days:  # >2% gain
            return "bullish"
        elif period_return < -0.02 and down_days > up_days:  # >2% loss
            return "bearish"
        else:
            return "sideways"

    def _count_consecutive_days(self, daily_returns: list[float]) -> tuple[int, int]:
        """Count consecutive up and down days at the end of the period."""
        if not daily_returns:
            return 0, 0

        consecutive_up = 0
        consecutive_down = 0

        # Count from the end
        for ret in reversed(daily_returns):
            if ret > 0:
                if consecutive_down == 0:
                    consecutive_up += 1
                else:
                    break
            elif ret < 0:
                if consecutive_up == 0:
                    consecutive_down += 1
                else:
                    break
            else:
                break

        return consecutive_up, consecutive_down

    def _generate_context_summary(
        self,
        ticker: str,
        period_return: float,
        volatility: float,
        trend_direction: str,
        start_price: float,
        end_price: float,
        days: int,
    ) -> str:
        """
        Generate a human-readable context summary for AI analysis.

        This summary provides Claude with the key market information needed
        to properly contextualize news sentiment analysis.
        """
        period_pct = period_return * 100
        vol_pct = volatility * 100

        # Describe the price movement
        if period_return > 0:
            movement = f"gained {abs(period_pct):.1f}%"
        elif period_return < 0:
            movement = f"lost {abs(period_pct):.1f}%"
        else:
            movement = "remained flat"

        # Describe volatility
        if vol_pct > 3:
            vol_desc = "high volatility"
        elif vol_pct > 1.5:
            vol_desc = "moderate volatility"
        else:
            vol_desc = "low volatility"

        # Build the summary
        summary = (
            f"Market Context for {ticker} (past {days} trading days): "
            f"The stock {movement}, moving from ${start_price:.2f} to ${end_price:.2f}. "
            f"The trend was {trend_direction} with {vol_desc} "
            f"(daily volatility: {vol_pct:.1f}%). "
        )

        # Add trend-specific context
        if trend_direction == "bullish":
            summary += "This upward momentum should be considered when evaluating news impact."
        elif trend_direction == "bearish":
            summary += "This downward pressure provides context for interpreting news sentiment."
        else:
            summary += "The sideways movement suggests the market was awaiting a catalyst."

        return summary
