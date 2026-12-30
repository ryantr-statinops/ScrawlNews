import calendar
import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import feedparser
import httpx

from src.config import settings
from src.config_validation import validate_custom_rss_url
from src.models.article import Article
from src.utils.errors import ScrawlerError

DEFAULT_SOURCE_TIMEOUT = 30.0
ContentExtractor = Callable[[str], Awaitable[str | None]]


def canonicalize_url(url: str) -> str:
    """Normalize an article or feed URL for consistent hashing and dedup."""
    return url.strip()


def entry_datetime(entry: Any) -> datetime | None:
    """Extract a UTC-aware datetime from a feedparser entry."""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(parsed), tz=UTC)
    except (TypeError, ValueError):
        return None


def map_entry_to_article(
    url: str,
    title: str,
    *,
    source_name: str | None = None,
    category: str | None = None,
    content: str | None = None,
    published_at: datetime | None = None,
    fetched_at: datetime | None = None,
) -> Article:
    """Map raw feed fields into the canonical Article contract."""
    clean_url = canonicalize_url(url)
    article_id = hashlib.sha256(clean_url.encode()).hexdigest()[:16] if clean_url else ""
    return Article(
        id=article_id,
        url=clean_url,
        title=title.strip() if isinstance(title, str) else "",
        source=source_name,
        category=category,
        content=content,
        fetched_at=fetched_at or datetime.utcnow(),
        published_at=published_at,
        summarized=0,
    )


def dedup_articles(articles: list[Article], limit: int | None = None) -> list[Article]:
    """Deduplicate articles by canonical URL while preserving order."""
    deduped: list[Article] = []
    seen_urls: set[str] = set()
    for article in articles:
        key = canonicalize_url(article.url)
        if key and key in seen_urls:
            continue
        if key:
            seen_urls.add(key)
        deduped.append(article)
        if limit is not None and len(deduped) >= limit:
            break
    return deduped[:limit] if limit is not None else deduped


async def fetch_feed_text(
    url: str,
    *,
    timeout: float = DEFAULT_SOURCE_TIMEOUT,
    headers: dict[str, str] | None = None,
) -> str:
    """Fetch a remote feed with standard retryable error classification."""
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            return resp.text
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise ScrawlerError(
            "RSS request rejected", retryable=status in (408, 429) or status >= 500
        ) from exc
    except httpx.RequestError as exc:
        raise ScrawlerError(
            "RSS transport failed",
            retryable=isinstance(
                exc,
                (
                    httpx.TimeoutException,
                    httpx.NetworkError,
                    httpx.RemoteProtocolError,
                    httpx.ProxyError,
                ),
            ),
        ) from exc


def parse_rss_feed(text: str, limit: int | None = None) -> list[Any]:
    """Parse RSS/Atom XML into feedparser entries, raising on malformed empty feeds."""
    feed = feedparser.parse(text)
    if feed.bozo and not feed.entries:
        raise ScrawlerError("Invalid RSS response")
    return list(feed.entries[:limit]) if limit is not None else list(feed.entries)


class SourceAdapter(ABC):
    """Canonical contract for all news source adapters."""

    source_type: str = "rss"
    default_timeout: float = DEFAULT_SOURCE_TIMEOUT

    @classmethod
    @abstractmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        """Return True if this adapter handles the given source descriptor."""

    @abstractmethod
    async def fetch(
        self,
        source: dict[str, Any],
        limit: int,
        *,
        timeout: float | None = None,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        """Fetch and map up to `limit` canonical Article items."""


class RssFeedAdapter(SourceAdapter):
    """Shared RSS/Atom adapter implementing canonical mapping and URL dedup."""

    source_type = "rss"

    @classmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        return True

    def build_url(self, source: dict[str, Any]) -> str:
        return str(source.get("url") or "")

    async def fetch(
        self,
        source: dict[str, Any],
        limit: int,
        *,
        timeout: float | None = None,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        if limit <= 0:
            return []
        feed_url = self.build_url(source)
        text = await fetch_feed_text(feed_url, timeout=timeout or self.default_timeout)
        entries = parse_rss_feed(text)
        articles: list[Article] = []
        seen_urls: set[str] = set()
        source_name = source.get("name") if source.get("url") else None
        category = source.get("category")
        for entry in entries:
            url = canonicalize_url(entry.get("link", ""))
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            title = entry.get("title", "")
            entry_source = source_name or (
                entry.get("source", {}).get("title")
                if isinstance(entry.get("source"), dict)
                else None
            )
            content = await extract_content(url) if (url and extract_content) else None
            articles.append(
                map_entry_to_article(
                    url=url,
                    title=title,
                    source_name=entry_source,
                    category=category,
                    content=content,
                    published_at=entry_datetime(entry),
                )
            )
            if len(articles) >= limit:
                break
        return dedup_articles(articles, limit=limit)


class GoogleNewsAdapter(RssFeedAdapter):
    """Adapter for google-news:// virtual URLs and Google News RSS."""

    source_type = "google_news"

    @classmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        url = str(source.get("url") or "")
        return (
            source.get("source_type") == "google_news"
            or url.startswith("google-news://")
            or "news.google.com/rss" in url
        )

    def build_url(self, source: dict[str, Any]) -> str:
        raw_url = str(source.get("url") or "")
        query = source.get("category") or source.get("name") or "news"
        if not raw_url:
            return f"https://news.google.com/rss/search?q={query}&hl=vi&gl=VN&ceid=VN:vi"
        if raw_url.startswith("google-news://"):
            google_query = raw_url.removeprefix("google-news://") or query
            country = settings.news_country.lower()
            language = "vi" if country == "vn" else "en"
            return (
                f"https://news.google.com/rss/search?q={google_query}"
                f"&hl={language}&gl={country}&ceid={country}:{language}"
            )
        return raw_url


class HackerNewsAdapter(RssFeedAdapter):
    """Adapter for Hacker News RSS and hnrss.org feeds."""

    source_type = "hacker_news"
    default_timeout = 20.0

    @classmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        url = str(source.get("url") or "").lower()
        return (
            source.get("source_type") == "hacker_news"
            or url.startswith("hacker-news://")
            or "news.ycombinator.com/rss" in url
            or "hnrss.org/" in url
        )

    def build_url(self, source: dict[str, Any]) -> str:
        raw_url = str(source.get("url") or "")
        if raw_url.startswith("hacker-news://"):
            feed = raw_url.removeprefix("hacker-news://").strip("/") or "frontpage"
            if feed in {"top", "news"}:
                return "https://news.ycombinator.com/rss"
            return f"https://hnrss.org/{feed}"
        return raw_url

    async def fetch(
        self,
        source: dict[str, Any],
        limit: int,
        *,
        timeout: float | None = None,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        normalized = {
            **source,
            "name": source.get("name") or "Hacker News",
            "category": source.get("category") or "technology",
        }
        return await super().fetch(
            normalized,
            limit,
            timeout=timeout or self.default_timeout,
            extract_content=extract_content,
        )


class RedditAdapter(RssFeedAdapter):
    """Adapter for Reddit subreddit RSS/Atom and JSON feeds."""

    source_type = "reddit"
    default_timeout = 20.0
    user_agent = "ScrawlNews/1.2 (+https://github.com/ryantran-statinops/ScrawlNews)"

    @classmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        url = str(source.get("url") or "").lower()
        return (
            source.get("source_type") == "reddit"
            or url.startswith("reddit://")
            or "reddit.com/r/" in url
        )

    @staticmethod
    def _extract_subreddit(raw_url: str) -> str:
        if raw_url.startswith("reddit://"):
            sub = raw_url.removeprefix("reddit://").strip("/")
            return sub.removeprefix("r/").split("/")[0] or "technology"
        parts = [p for p in urlsplit(raw_url).path.split("/") if p]
        if "r" in parts:
            idx = parts.index("r")
            if idx + 1 < len(parts):
                return parts[idx + 1]
        return "technology"

    def build_url(self, source: dict[str, Any]) -> str:
        raw_url = str(source.get("url") or "").strip()
        if raw_url.startswith("reddit://"):
            subreddit = self._extract_subreddit(raw_url)
            return f"https://www.reddit.com/r/{subreddit}/.rss"
        parsed = urlsplit(raw_url)
        if not parsed.path.endswith((".rss", ".json")):
            return raw_url.rstrip("/") + "/.rss"
        return raw_url

    async def fetch(
        self,
        source: dict[str, Any],
        limit: int,
        *,
        timeout: float | None = None,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        if limit <= 0:
            return []
        feed_url = self.build_url(source)
        subreddit = self._extract_subreddit(str(source.get("url") or ""))
        source_name = source.get("name") or f"Reddit · r/{subreddit}"
        category = source.get("category") or "technology"
        text = await fetch_feed_text(
            feed_url,
            timeout=timeout or self.default_timeout,
            headers={"User-Agent": self.user_agent},
        )
        if urlsplit(feed_url).path.endswith(".json"):
            return await self._parse_json_feed(
                text,
                limit,
                source_name=source_name,
                category=category,
                extract_content=extract_content,
            )
        entries = parse_rss_feed(text)
        articles: list[Article] = []
        seen_urls: set[str] = set()
        for entry in entries:
            url = canonicalize_url(entry.get("link", ""))
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            content = await extract_content(url) if (url and extract_content) else None
            articles.append(
                map_entry_to_article(
                    url=url,
                    title=entry.get("title", ""),
                    source_name=source_name,
                    category=category,
                    content=content,
                    published_at=entry_datetime(entry),
                )
            )
            if len(articles) >= limit:
                break
        return dedup_articles(articles, limit=limit)

    async def _parse_json_feed(
        self,
        text: str,
        limit: int,
        *,
        source_name: str,
        category: str,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        try:
            payload = json.loads(text)
            children = payload["data"]["children"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ScrawlerError("Invalid Reddit JSON response") from exc
        articles: list[Article] = []
        seen_urls: set[str] = set()
        for item in children:
            data = item.get("data") if isinstance(item, dict) else None
            if not isinstance(data, dict):
                continue
            url = canonicalize_url(str(data.get("url") or ""))
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            created_utc = data.get("created_utc")
            published_at = (
                datetime.fromtimestamp(float(created_utc), tz=UTC)
                if isinstance(created_utc, (int, float))
                else None
            )
            selftext = str(data.get("selftext") or "").strip() or None
            content = selftext or (await extract_content(url) if extract_content else None)
            articles.append(
                map_entry_to_article(
                    url=url,
                    title=str(data.get("title") or ""),
                    source_name=source_name,
                    category=category,
                    content=content,
                    published_at=published_at,
                )
            )
            if len(articles) >= limit:
                break
        return dedup_articles(articles, limit=limit)


class CustomRssAdapter(RssFeedAdapter):
    """Adapter for user-configured custom HTTP/HTTPS RSS and Atom feeds."""

    source_type = "custom_rss"
    default_timeout = 25.0

    @classmethod
    def matches(cls, source: dict[str, Any]) -> bool:
        if source.get("source_type") == "custom_rss":
            return True
        url = str(source.get("url") or "").strip()
        return url.startswith(("http://", "https://"))

    def build_url(self, source: dict[str, Any]) -> str:
        raw_url = str(source.get("url") or "").strip()
        try:
            return validate_custom_rss_url(raw_url)
        except ValueError as exc:
            raise ScrawlerError("Invalid custom RSS URL") from exc

    async def fetch(
        self,
        source: dict[str, Any],
        limit: int,
        *,
        timeout: float | None = None,
        extract_content: ContentExtractor | None = None,
    ) -> list[Article]:
        feed_url = self.build_url(source)
        normalized = {
            **source,
            "url": feed_url,
            "name": source.get("name") or urlsplit(feed_url).hostname or "Custom RSS",
        }
        return await super().fetch(
            normalized,
            limit,
            timeout=timeout or self.default_timeout,
            extract_content=extract_content,
        )


ADAPTER_REGISTRY: list[type[SourceAdapter]] = [
    GoogleNewsAdapter,
    HackerNewsAdapter,
    RedditAdapter,
    CustomRssAdapter,
    RssFeedAdapter,
]


def resolve_source_adapter(source: dict[str, Any]) -> SourceAdapter:
    """Select the first matching SourceAdapter for a source descriptor."""
    for adapter_cls in ADAPTER_REGISTRY:
        if adapter_cls.matches(source):
            return adapter_cls()
    return RssFeedAdapter()
