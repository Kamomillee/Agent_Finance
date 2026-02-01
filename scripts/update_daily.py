#!/usr/bin/env python3
"""
Daily Price Update Script

This script is designed to be run each morning (e.g., via cron) to update
the historical_prices table with the previous day's closing prices.

Usage:
    # Run directly
    python scripts/update_daily.py

    # With specific tickers
    python scripts/update_daily.py --tickers AAPL MSFT GOOGL

    # Dry run (check what would be updated)
    python scripts/update_daily.py --dry-run

    # Cron example (run at 7 AM every weekday)
    0 7 * * 1-5 cd /app && python scripts/update_daily.py >> /var/log/daily_update.log 2>&1

Environment Variables:
    DATABASE_URL: PostgreSQL connection string
    LOG_LEVEL: Logging level (default: INFO)
"""

import asyncio
import argparse
import logging
import sys
from datetime import date
from pathlib import Path

# Add project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from core.database import async_session_factory, engine, Base
from services.history_manager import HistoryManager
from schemas.historical_prices import DailyUpdateResponse

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


async def update_all_tracked_tickers(dry_run: bool = False) -> DailyUpdateResponse:
    """
    Update all tracked tickers with the latest daily prices.

    Args:
        dry_run: If True, only check what would be updated without making changes

    Returns:
        DailyUpdateResponse with update results
    """
    tickers_updated = 0
    tickers_failed = []

    async with async_session_factory() as db:
        history_manager = HistoryManager(db)

        # Get all active tracked tickers
        tracked_tickers = await history_manager.get_tracked_tickers(active_only=True)

        if not tracked_tickers:
            logger.warning("No tracked tickers found. Use backfill_ticker first.")
            return DailyUpdateResponse(
                tickers_updated=0,
                tickers_failed=[],
                last_update_date=date.today(),
                message="No tracked tickers found",
            )

        logger.info(f"Found {len(tracked_tickers)} tracked tickers to update")

        for tracked in tracked_tickers:
            ticker = tracked.ticker
            logger.info(f"Processing {ticker}...")

            if dry_run:
                logger.info(f"[DRY RUN] Would update {ticker}")
                tickers_updated += 1
                continue

            try:
                success = await history_manager.update_ticker_daily(ticker)
                if success:
                    tickers_updated += 1
                    logger.info(f"Successfully updated {ticker}")
                else:
                    tickers_failed.append(ticker)
                    logger.warning(f"Failed to update {ticker}")
            except Exception as e:
                tickers_failed.append(ticker)
                logger.error(f"Error updating {ticker}: {str(e)}")

        # Commit all changes
        if not dry_run:
            await db.commit()

    message = f"Updated {tickers_updated} tickers"
    if tickers_failed:
        message += f", {len(tickers_failed)} failed: {', '.join(tickers_failed)}"

    return DailyUpdateResponse(
        tickers_updated=tickers_updated,
        tickers_failed=tickers_failed,
        last_update_date=date.today(),
        message=message,
    )


async def update_specific_tickers(
    tickers: list[str],
    dry_run: bool = False,
) -> DailyUpdateResponse:
    """
    Update specific tickers with the latest daily prices.

    Args:
        tickers: List of ticker symbols to update
        dry_run: If True, only check what would be updated

    Returns:
        DailyUpdateResponse with update results
    """
    tickers_updated = 0
    tickers_failed = []

    async with async_session_factory() as db:
        history_manager = HistoryManager(db)

        for ticker in tickers:
            ticker = ticker.upper().strip()
            logger.info(f"Processing {ticker}...")

            if dry_run:
                logger.info(f"[DRY RUN] Would update {ticker}")
                tickers_updated += 1
                continue

            try:
                success = await history_manager.update_ticker_daily(ticker)
                if success:
                    tickers_updated += 1
                    logger.info(f"Successfully updated {ticker}")
                else:
                    tickers_failed.append(ticker)
                    logger.warning(f"Failed to update {ticker}")
            except Exception as e:
                tickers_failed.append(ticker)
                logger.error(f"Error updating {ticker}: {str(e)}")

        # Commit all changes
        if not dry_run:
            await db.commit()

    message = f"Updated {tickers_updated} tickers"
    if tickers_failed:
        message += f", {len(tickers_failed)} failed: {', '.join(tickers_failed)}"

    return DailyUpdateResponse(
        tickers_updated=tickers_updated,
        tickers_failed=tickers_failed,
        last_update_date=date.today(),
        message=message,
    )


async def backfill_new_ticker(
    ticker: str,
    years: int = 2,
) -> bool:
    """
    Backfill a new ticker with historical data.

    Args:
        ticker: The ticker symbol to backfill
        years: Number of years of history to download

    Returns:
        True if successful, False otherwise
    """
    async with async_session_factory() as db:
        history_manager = HistoryManager(db)

        logger.info(f"Backfilling {ticker} with {years} years of data...")
        result = await history_manager.backfill_ticker(ticker, years=years)

        if result.success:
            await db.commit()
            logger.info(f"Successfully backfilled {ticker}: {result.message}")
            return True
        else:
            logger.error(f"Failed to backfill {ticker}: {result.message}")
            return False


async def init_database():
    """Initialize database tables if they don't exist."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables initialized")


def parse_args():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Daily price update script for Agent Finance",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    parser.add_argument(
        "--tickers",
        nargs="+",
        help="Specific tickers to update (default: all tracked)",
    )

    parser.add_argument(
        "--backfill",
        metavar="TICKER",
        help="Backfill a new ticker with historical data",
    )

    parser.add_argument(
        "--years",
        type=int,
        default=2,
        help="Years of history for backfill (default: 2)",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Check what would be updated without making changes",
    )

    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Initialize database tables before running",
    )

    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )

    return parser.parse_args()


async def main():
    """Main entry point."""
    args = parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 60)
    logger.info("Agent Finance - Daily Price Update")
    logger.info(f"Date: {date.today()}")
    logger.info("=" * 60)

    # Initialize database if requested
    if args.init_db:
        await init_database()

    # Handle backfill request
    if args.backfill:
        success = await backfill_new_ticker(args.backfill, years=args.years)
        sys.exit(0 if success else 1)

    # Handle update request
    if args.tickers:
        result = await update_specific_tickers(args.tickers, dry_run=args.dry_run)
    else:
        result = await update_all_tracked_tickers(dry_run=args.dry_run)

    # Log results
    logger.info("-" * 60)
    logger.info(f"Update complete: {result.message}")
    logger.info(f"Tickers updated: {result.tickers_updated}")
    if result.tickers_failed:
        logger.warning(f"Tickers failed: {', '.join(result.tickers_failed)}")
    logger.info("=" * 60)

    # Exit with error code if any failures
    sys.exit(1 if result.tickers_failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
