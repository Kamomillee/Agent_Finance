import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from models.news import News
from services.news_service import NewsService
from services.cache_service import CacheService

logger = logging.getLogger(__name__)


class NewsProcessor:
    """Service for processing and analyzing news articles."""

    SENTIMENT_LABELS = {
        "positive": (0.2, 1.0),
        "neutral": (-0.2, 0.2),
        "negative": (-1.0, -0.2),
    }

    def __init__(self, db: AsyncSession, cache: Optional[CacheService] = None):
        self.db = db
        self.news_service = NewsService(db)
        self.cache = cache

    async def process_news_batch(self, batch_size: int = 50) -> int:
        """Process a batch of unprocessed news articles."""
        unprocessed = await self.news_service.get_unprocessed_news(limit=batch_size)
        processed_count = 0

        for news in unprocessed:
            try:
                await self.process_single_news(news)
                processed_count += 1
            except Exception as e:
                logger.error(f"Error processing news {news.id}: {e}")

        return processed_count

    async def process_single_news(self, news: News) -> News:
        """Process a single news article (sentiment analysis, etc.)."""
        # Perform sentiment analysis
        sentiment_score, sentiment_label = await self.analyze_sentiment(
            news.title, news.content
        )

        # Update the news article
        news.sentiment_score = sentiment_score
        news.sentiment_label = sentiment_label
        news.is_processed = True
        news.processed_at = datetime.utcnow()

        await self.db.flush()
        await self.db.refresh(news)

        # Invalidate cache if needed
        if self.cache:
            await self.cache.invalidate_news_cache(news.id)

        logger.info(
            f"Processed news {news.id}: sentiment={sentiment_label} ({sentiment_score:.2f})"
        )

        return news

    async def analyze_sentiment(
        self, title: str, content: Optional[str] = None
    ) -> tuple[float, str]:
        """
        Analyze sentiment of news article.

        This is a placeholder implementation. In production, you would:
        - Use an ML model (e.g., transformers, OpenAI API)
        - Use financial-specific sentiment models (FinBERT, etc.)

        Returns:
            tuple: (sentiment_score, sentiment_label)
        """
        # Placeholder: Simple keyword-based sentiment (replace with real ML model)
        text = f"{title} {content or ''}".lower()

        positive_keywords = [
            "growth",
            "profit",
            "surge",
            "gain",
            "bullish",
            "rally",
            "record",
            "beat",
            "exceed",
            "strong",
            "optimistic",
            "upgrade",
        ]
        negative_keywords = [
            "loss",
            "decline",
            "drop",
            "fall",
            "bearish",
            "crash",
            "miss",
            "weak",
            "pessimistic",
            "downgrade",
            "recession",
            "layoff",
        ]

        positive_count = sum(1 for word in positive_keywords if word in text)
        negative_count = sum(1 for word in negative_keywords if word in text)

        total = positive_count + negative_count
        if total == 0:
            return 0.0, "neutral"

        score = (positive_count - negative_count) / total

        # Determine label based on score
        if score > 0.2:
            label = "positive"
        elif score < -0.2:
            label = "negative"
        else:
            label = "neutral"

        return score, label

    async def extract_entities(self, text: str) -> dict:
        """
        Extract named entities from text (companies, tickers, etc.).

        Placeholder implementation. Use NER models in production.
        """
        # Placeholder: Return empty dict
        # In production, use spaCy, transformers, or specialized financial NER
        return {
            "companies": [],
            "tickers": [],
            "people": [],
            "locations": [],
        }

    async def generate_summary(self, content: str, max_length: int = 200) -> str:
        """
        Generate a summary of the news content.

        Placeholder implementation. Use summarization models in production.
        """
        # Simple truncation as placeholder
        if len(content) <= max_length:
            return content

        return content[:max_length].rsplit(" ", 1)[0] + "..."
