from datetime import datetime
from typing import Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from models.news import News, NewsSource, NewsCategory
from schemas.news import NewsCreate, NewsUpdate


class NewsService:
    """Service for managing news articles."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_news_by_id(self, news_id: int) -> Optional[News]:
        """Get a news article by ID."""
        result = await self.db.execute(select(News).where(News.id == news_id))
        return result.scalar_one_or_none()

    async def get_news_by_url(self, url: str) -> Optional[News]:
        """Get a news article by URL."""
        result = await self.db.execute(select(News).where(News.url == url))
        return result.scalar_one_or_none()

    async def get_news_list(
        self,
        page: int = 1,
        size: int = 20,
        category_id: Optional[int] = None,
        source_id: Optional[int] = None,
        sentiment_label: Optional[str] = None,
        is_processed: Optional[bool] = None,
    ) -> tuple[list[News], int]:
        """Get paginated list of news articles with filters."""
        query = select(News)

        # Apply filters
        if category_id is not None:
            query = query.where(News.category_id == category_id)
        if source_id is not None:
            query = query.where(News.source_id == source_id)
        if sentiment_label is not None:
            query = query.where(News.sentiment_label == sentiment_label)
        if is_processed is not None:
            query = query.where(News.is_processed == is_processed)

        # Get total count
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.db.execute(count_query)
        total = total_result.scalar() or 0

        # Apply pagination and ordering
        query = query.order_by(News.published_at.desc().nullslast())
        query = query.offset((page - 1) * size).limit(size)

        result = await self.db.execute(query)
        news_list = list(result.scalars().all())

        return news_list, total

    async def create_news(self, news_data: NewsCreate) -> News:
        """Create a new news article."""
        news = News(**news_data.model_dump())
        self.db.add(news)
        await self.db.flush()
        await self.db.refresh(news)
        return news

    async def update_news(self, news_id: int, news_data: NewsUpdate) -> Optional[News]:
        """Update an existing news article."""
        news = await self.get_news_by_id(news_id)
        if news is None:
            return None

        update_data = news_data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(news, field, value)

        await self.db.flush()
        await self.db.refresh(news)
        return news

    async def delete_news(self, news_id: int) -> bool:
        """Delete a news article."""
        news = await self.get_news_by_id(news_id)
        if news is None:
            return False

        await self.db.delete(news)
        await self.db.flush()
        return True

    async def get_unprocessed_news(self, limit: int = 100) -> list[News]:
        """Get news articles that haven't been processed yet."""
        query = (
            select(News)
            .where(News.is_processed == False)
            .order_by(News.fetched_at.asc())
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def mark_as_processed(
        self,
        news_id: int,
        sentiment_score: Optional[float] = None,
        sentiment_label: Optional[str] = None,
    ) -> Optional[News]:
        """Mark a news article as processed with sentiment data."""
        news = await self.get_news_by_id(news_id)
        if news is None:
            return None

        news.is_processed = True
        news.processed_at = datetime.utcnow()
        if sentiment_score is not None:
            news.sentiment_score = sentiment_score
        if sentiment_label is not None:
            news.sentiment_label = sentiment_label

        await self.db.flush()
        await self.db.refresh(news)
        return news


class NewsSourceService:
    """Service for managing news sources."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_sources(self, active_only: bool = True) -> list[NewsSource]:
        """Get all news sources."""
        query = select(NewsSource)
        if active_only:
            query = query.where(NewsSource.is_active == True)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_source_by_id(self, source_id: int) -> Optional[NewsSource]:
        """Get a news source by ID."""
        result = await self.db.execute(
            select(NewsSource).where(NewsSource.id == source_id)
        )
        return result.scalar_one_or_none()

    async def create_source(self, name: str, **kwargs) -> NewsSource:
        """Create a new news source."""
        source = NewsSource(name=name, **kwargs)
        self.db.add(source)
        await self.db.flush()
        await self.db.refresh(source)
        return source


class NewsCategoryService:
    """Service for managing news categories."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_categories(self) -> list[NewsCategory]:
        """Get all news categories."""
        result = await self.db.execute(select(NewsCategory))
        return list(result.scalars().all())

    async def get_category_by_id(self, category_id: int) -> Optional[NewsCategory]:
        """Get a news category by ID."""
        result = await self.db.execute(
            select(NewsCategory).where(NewsCategory.id == category_id)
        )
        return result.scalar_one_or_none()

    async def get_category_by_slug(self, slug: str) -> Optional[NewsCategory]:
        """Get a news category by slug."""
        result = await self.db.execute(
            select(NewsCategory).where(NewsCategory.slug == slug)
        )
        return result.scalar_one_or_none()

    async def create_category(
        self, name: str, slug: str, description: Optional[str] = None
    ) -> NewsCategory:
        """Create a new news category."""
        category = NewsCategory(name=name, slug=slug, description=description)
        self.db.add(category)
        await self.db.flush()
        await self.db.refresh(category)
        return category
