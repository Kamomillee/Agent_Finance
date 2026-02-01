from datetime import datetime
from typing import Optional
from pydantic import BaseModel, HttpUrl, Field, ConfigDict


# NewsSource Schemas
class NewsSourceBase(BaseModel):
    """Base schema for news source."""

    name: str = Field(..., max_length=255)
    url: Optional[str] = Field(None, max_length=500)
    description: Optional[str] = None
    is_active: bool = True
    reliability_score: Optional[float] = Field(None, ge=0, le=1)


class NewsSourceCreate(NewsSourceBase):
    """Schema for creating a news source."""

    pass


class NewsSourceResponse(NewsSourceBase):
    """Schema for news source response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


# NewsCategory Schemas
class NewsCategoryBase(BaseModel):
    """Base schema for news category."""

    name: str = Field(..., max_length=100)
    slug: str = Field(..., max_length=100)
    description: Optional[str] = None


class NewsCategoryCreate(NewsCategoryBase):
    """Schema for creating a news category."""

    pass


class NewsCategoryResponse(NewsCategoryBase):
    """Schema for news category response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


# News Schemas
class NewsBase(BaseModel):
    """Base schema for news article."""

    title: str = Field(..., max_length=500)
    content: Optional[str] = None
    summary: Optional[str] = None
    url: str = Field(..., max_length=1000)
    image_url: Optional[str] = Field(None, max_length=1000)
    author: Optional[str] = Field(None, max_length=255)
    source_id: Optional[int] = None
    category_id: Optional[int] = None
    published_at: Optional[datetime] = None


class NewsCreate(NewsBase):
    """Schema for creating a news article."""

    pass


class NewsUpdate(BaseModel):
    """Schema for updating a news article."""

    title: Optional[str] = Field(None, max_length=500)
    content: Optional[str] = None
    summary: Optional[str] = None
    image_url: Optional[str] = Field(None, max_length=1000)
    author: Optional[str] = Field(None, max_length=255)
    source_id: Optional[int] = None
    category_id: Optional[int] = None
    sentiment_score: Optional[float] = Field(None, ge=-1, le=1)
    sentiment_label: Optional[str] = Field(None, max_length=50)
    is_processed: Optional[bool] = None


class NewsResponse(NewsBase):
    """Schema for news article response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sentiment_score: Optional[float] = None
    sentiment_label: Optional[str] = None
    fetched_at: datetime
    processed_at: Optional[datetime] = None
    is_processed: bool
    source: Optional[NewsSourceResponse] = None
    category: Optional[NewsCategoryResponse] = None


class NewsList(BaseModel):
    """Schema for paginated news list."""

    items: list[NewsResponse]
    total: int
    page: int
    size: int
    pages: int
