from datetime import datetime
from typing import Optional
from sqlalchemy import String, Text, DateTime, ForeignKey, Boolean, Float, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class NewsSource(Base):
    """Model representing a news source/provider."""

    __tablename__ = "news_sources"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    url: Mapped[Optional[str]] = mapped_column(String(500))
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    reliability_score: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    news_articles: Mapped[list["News"]] = relationship(
        "News", back_populates="source", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<NewsSource(id={self.id}, name='{self.name}')>"


class NewsCategory(Base):
    """Model representing news categories (e.g., stocks, crypto, forex)."""

    __tablename__ = "news_categories"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )

    # Relationships
    news_articles: Mapped[list["News"]] = relationship(
        "News", back_populates="category", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<NewsCategory(id={self.id}, name='{self.name}')>"


class News(Base):
    """Model representing a financial news article."""

    __tablename__ = "news"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    url: Mapped[str] = mapped_column(String(1000), unique=True, nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(String(1000))
    author: Mapped[Optional[str]] = mapped_column(String(255))

    # Foreign keys
    source_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("news_sources.id", ondelete="SET NULL")
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("news_categories.id", ondelete="SET NULL")
    )

    # Sentiment analysis results
    sentiment_score: Mapped[Optional[float]] = mapped_column(Float)
    sentiment_label: Mapped[Optional[str]] = mapped_column(String(50))

    # Metadata
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    is_processed: Mapped[bool] = mapped_column(Boolean, default=False)

    # Relationships
    source: Mapped[Optional["NewsSource"]] = relationship(
        "NewsSource", back_populates="news_articles"
    )
    category: Mapped[Optional["NewsCategory"]] = relationship(
        "NewsCategory", back_populates="news_articles"
    )

    # Indexes for common queries
    __table_args__ = (
        Index("ix_news_published_at", "published_at"),
        Index("ix_news_sentiment_label", "sentiment_label"),
        Index("ix_news_is_processed", "is_processed"),
    )

    def __repr__(self) -> str:
        return f"<News(id={self.id}, title='{self.title[:50]}...')>"
