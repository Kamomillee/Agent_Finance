from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.redis import get_redis
from schemas.news import (
    NewsCreate,
    NewsUpdate,
    NewsResponse,
    NewsList,
    NewsSourceCreate,
    NewsSourceResponse,
    NewsCategoryCreate,
    NewsCategoryResponse,
)
from services.news_service import NewsService, NewsSourceService, NewsCategoryService
from services.news_processor import NewsProcessor
from services.cache_service import CacheService

router = APIRouter()


# Dependency to get cache service
async def get_cache_service() -> CacheService:
    redis = await get_redis()
    return CacheService(redis)


# News endpoints
@router.get("", response_model=NewsList)
async def list_news(
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Items per page"),
    category_id: Optional[int] = Query(None, description="Filter by category ID"),
    source_id: Optional[int] = Query(None, description="Filter by source ID"),
    sentiment: Optional[str] = Query(None, description="Filter by sentiment label"),
    processed: Optional[bool] = Query(None, description="Filter by processed status"),
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Get paginated list of news articles."""
    # Try cache first
    cached = await cache.get_news_list(page, size, category_id, source_id)
    if cached and sentiment is None and processed is None:
        return cached

    service = NewsService(db)
    news_list, total = await service.get_news_list(
        page=page,
        size=size,
        category_id=category_id,
        source_id=source_id,
        sentiment_label=sentiment,
        is_processed=processed,
    )

    pages = (total + size - 1) // size

    result = {
        "items": news_list,
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
    }

    # Cache the result (only if no special filters)
    if sentiment is None and processed is None:
        await cache.set_news_list(page, size, result, category_id, source_id)

    return result


@router.get("/{news_id}", response_model=NewsResponse)
async def get_news(
    news_id: int,
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Get a specific news article by ID."""
    # Try cache first
    cached = await cache.get_news(news_id)
    if cached:
        return cached

    service = NewsService(db)
    news = await service.get_news_by_id(news_id)

    if news is None:
        raise HTTPException(status_code=404, detail="News article not found")

    # Cache the result
    await cache.set_news(news_id, NewsResponse.model_validate(news).model_dump())

    return news


@router.post("", response_model=NewsResponse, status_code=201)
async def create_news(
    news_data: NewsCreate,
    db: AsyncSession = Depends(get_db),
):
    """Create a new news article."""
    service = NewsService(db)

    # Check if URL already exists
    existing = await service.get_news_by_url(news_data.url)
    if existing:
        raise HTTPException(
            status_code=409, detail="News article with this URL already exists"
        )

    news = await service.create_news(news_data)
    return news


@router.patch("/{news_id}", response_model=NewsResponse)
async def update_news(
    news_id: int,
    news_data: NewsUpdate,
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Update a news article."""
    service = NewsService(db)
    news = await service.update_news(news_id, news_data)

    if news is None:
        raise HTTPException(status_code=404, detail="News article not found")

    # Invalidate cache
    await cache.invalidate_news_cache(news_id)

    return news


@router.delete("/{news_id}", status_code=204)
async def delete_news(
    news_id: int,
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Delete a news article."""
    service = NewsService(db)
    deleted = await service.delete_news(news_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="News article not found")

    # Invalidate cache
    await cache.invalidate_news_cache(news_id)


@router.post("/{news_id}/process", response_model=NewsResponse)
async def process_news(
    news_id: int,
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Process a news article (run sentiment analysis)."""
    service = NewsService(db)
    news = await service.get_news_by_id(news_id)

    if news is None:
        raise HTTPException(status_code=404, detail="News article not found")

    processor = NewsProcessor(db, cache)
    processed_news = await processor.process_single_news(news)

    return processed_news


@router.post("/process-batch")
async def process_news_batch(
    batch_size: int = Query(50, ge=1, le=500, description="Number of articles to process"),
    db: AsyncSession = Depends(get_db),
    cache: CacheService = Depends(get_cache_service),
):
    """Process a batch of unprocessed news articles."""
    processor = NewsProcessor(db, cache)
    processed_count = await processor.process_news_batch(batch_size)

    return {"processed_count": processed_count}


# News Source endpoints
@router.get("/sources/", response_model=list[NewsSourceResponse])
async def list_sources(
    active_only: bool = Query(True, description="Only return active sources"),
    db: AsyncSession = Depends(get_db),
):
    """Get all news sources."""
    service = NewsSourceService(db)
    return await service.get_all_sources(active_only=active_only)


@router.post("/sources/", response_model=NewsSourceResponse, status_code=201)
async def create_source(
    source_data: NewsSourceCreate,
    db: AsyncSession = Depends(get_db),
):
    """Create a new news source."""
    service = NewsSourceService(db)
    return await service.create_source(**source_data.model_dump())


# News Category endpoints
@router.get("/categories/", response_model=list[NewsCategoryResponse])
async def list_categories(db: AsyncSession = Depends(get_db)):
    """Get all news categories."""
    service = NewsCategoryService(db)
    return await service.get_all_categories()


@router.post("/categories/", response_model=NewsCategoryResponse, status_code=201)
async def create_category(
    category_data: NewsCategoryCreate,
    db: AsyncSession = Depends(get_db),
):
    """Create a new news category."""
    service = NewsCategoryService(db)
    return await service.create_category(**category_data.model_dump())
