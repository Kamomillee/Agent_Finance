import json
import logging
from typing import Optional, Any

from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class CacheService:
    """Service for caching data in Redis."""

    DEFAULT_TTL = 3600  # 1 hour

    def __init__(self, redis: Redis):
        self.redis = redis

    async def get(self, key: str) -> Optional[Any]:
        """Get a value from cache."""
        try:
            value = await self.redis.get(key)
            if value is not None:
                return json.loads(value)
            return None
        except Exception as e:
            logger.error(f"Cache get error for key {key}: {e}")
            return None

    async def set(
        self, key: str, value: Any, ttl: Optional[int] = None
    ) -> bool:
        """Set a value in cache with optional TTL."""
        try:
            ttl = ttl or self.DEFAULT_TTL
            serialized = json.dumps(value, default=str)
            await self.redis.setex(key, ttl, serialized)
            return True
        except Exception as e:
            logger.error(f"Cache set error for key {key}: {e}")
            return False

    async def delete(self, key: str) -> bool:
        """Delete a key from cache."""
        try:
            await self.redis.delete(key)
            return True
        except Exception as e:
            logger.error(f"Cache delete error for key {key}: {e}")
            return False

    async def delete_pattern(self, pattern: str) -> int:
        """Delete all keys matching a pattern."""
        try:
            keys = []
            async for key in self.redis.scan_iter(match=pattern):
                keys.append(key)
            if keys:
                return await self.redis.delete(*keys)
            return 0
        except Exception as e:
            logger.error(f"Cache delete pattern error for {pattern}: {e}")
            return 0

    # News-specific cache methods
    def _news_key(self, news_id: int) -> str:
        return f"news:{news_id}"

    def _news_list_key(
        self,
        page: int,
        size: int,
        category_id: Optional[int] = None,
        source_id: Optional[int] = None,
    ) -> str:
        return f"news:list:{page}:{size}:{category_id}:{source_id}"

    async def get_news(self, news_id: int) -> Optional[dict]:
        """Get cached news article."""
        return await self.get(self._news_key(news_id))

    async def set_news(self, news_id: int, news_data: dict) -> bool:
        """Cache a news article."""
        return await self.set(self._news_key(news_id), news_data)

    async def invalidate_news_cache(self, news_id: int) -> bool:
        """Invalidate cache for a news article."""
        # Delete the specific news cache
        await self.delete(self._news_key(news_id))
        # Also invalidate list caches that might contain this news
        await self.delete_pattern("news:list:*")
        return True

    async def get_news_list(
        self,
        page: int,
        size: int,
        category_id: Optional[int] = None,
        source_id: Optional[int] = None,
    ) -> Optional[dict]:
        """Get cached news list."""
        key = self._news_list_key(page, size, category_id, source_id)
        return await self.get(key)

    async def set_news_list(
        self,
        page: int,
        size: int,
        data: dict,
        category_id: Optional[int] = None,
        source_id: Optional[int] = None,
        ttl: int = 300,  # 5 minutes for list cache
    ) -> bool:
        """Cache a news list."""
        key = self._news_list_key(page, size, category_id, source_id)
        return await self.set(key, data, ttl)
