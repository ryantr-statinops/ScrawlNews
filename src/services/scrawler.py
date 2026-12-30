import asyncio
import base64
import json
import logging
import re
from time import perf_counter
from urllib.parse import quote, urlparse

import httpx
import trafilatura
from lxml import etree
from lxml import html as lxml_html
from readability import Document
from urllib3.exceptions import HTTPError

from src.config import settings
from src.models.article import Article
from src.services.base import BaseService
from src.services.source_adapters import (
    DEFAULT_SOURCE_TIMEOUT,
    GoogleNewsAdapter,
    RssFeedAdapter,
    dedup_articles,
    resolve_source_adapter,
)
from src.utils.circuit_breaker import CircuitBreaker
from src.utils.errors import ScrawlerError

logger = logging.getLogger(__name__)

_source_breakers: dict[str, CircuitBreaker] = {}


def get_source_breaker(
    source_id: str,
    failure_threshold: int = 3,
    cooldown_seconds: float = 120.0,
) -> CircuitBreaker:
    """Return the per-source circuit breaker, creating one on first access."""
    breaker = _source_breakers.get(source_id)
    if breaker is None:
        breaker = CircuitBreaker(
            f"source:{source_id}",
            failure_threshold=failure_threshold,
            cooldown_seconds=cooldown_seconds,
        )
        _source_breakers[source_id] = breaker
    return breaker


def reset_source_breakers() -> None:
    """Clear all per-source circuit breakers (primarily for test isolation)."""
    _source_breakers.clear()


def get_source_breaker_states() -> dict[str, dict]:
    """Return a snapshot of all tracked per-source circuit breaker states."""
    return {source_id: breaker.to_dict() for source_id, breaker in _source_breakers.items()}


def _decode_legacy_google_news_url(token: str) -> str | None:
    """Decode legacy base64/protobuf Google News article tokens directly."""
    padded = token + "=" * (-len(token) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded)
    except (ValueError, UnicodeDecodeError):
        return None
    if b"AU_yqL" in raw:
        return None
    match = re.search(rb"https?://[^\x00-\x1f\x7f-\xff]+", raw)
    return match.group(0).decode("utf-8", errors="ignore") if match else None


async def resolve_google_news_url(url: str) -> str:
    """Resolve a news.google.com RSS article URL to its canonical publisher URL."""
    parsed = urlparse(url)
    if parsed.netloc != "news.google.com" or "/articles/" not in parsed.path:
        return url

    token = parsed.path.rsplit("/articles/", 1)[-1].split("?", 1)[0]
    if not token:
        return url

    legacy_url = _decode_legacy_google_news_url(token)
    if legacy_url:
        return legacy_url

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            if urlparse(str(resp.url)).netloc != "news.google.com":
                return str(resp.url)

            m_sg = re.search(r'data-n-a-sg="([^"]+)"', resp.text)
            m_ts = re.search(r'data-n-a-ts="([^"]+)"', resp.text)
            if not (m_sg and m_ts):
                return url

            m_id = re.search(r'data-n-a-id="([^"]+)"', resp.text)
            art_id = m_id.group(1) if m_id else token
            inner_req = json.dumps(
                [
                    "garturlreq",
                    [
                        ["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                        "X",
                        "X",
                        1,
                        [1, 1, 1],
                        1,
                        1,
                        None,
                        0,
                        0,
                        None,
                        0,
                    ],
                    art_id,
                    int(m_ts.group(1)) if m_ts.group(1).isdigit() else m_ts.group(1),
                    m_sg.group(1),
                ],
                separators=(",", ":"),
            )
            payload = [["Fbv4je", inner_req]]
            body = "f.req=" + quote(json.dumps([payload], separators=(",", ":")))
            batch_resp = await client.post(
                "https://news.google.com/_/DotsSplashUi/data/batchexecute",
                content=body,
                headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
            )
            batch_resp.raise_for_status()
            for line in batch_resp.text.splitlines():
                if "garturlres" not in line:
                    continue
                data = json.loads(line)
                inner = json.loads(data[0][2])
                if isinstance(inner, list) and len(inner) > 1 and isinstance(inner[1], str):
                    if inner[1].startswith(("http://", "https://")):
                        return inner[1]
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        logger.warning("Failed to resolve Google News URL; keeping original", exc_info=True)
    return url


def _extract_with_readability(html: str) -> str | None:
    """Fallback article text extractor using readability-lxml."""
    try:
        summary_html = Document(html).summary()
        if not summary_html:
            return None
        text = " ".join(lxml_html.fromstring(summary_html).text_content().split())
        return text or None
    except (ValueError, TypeError, etree.Error):
        logger.warning("Readability fallback failed", exc_info=True)
        return None


class ScrawlerService(BaseService):
    def __init__(self) -> None:
        self.fetch_events: list[dict] = []

    async def execute(self, limit: int = 20, categories: list[str] | None = None) -> list[Article]:
        self.fetch_events = []
        configured_sources = self._configured_sources()
        if configured_sources:
            return await self.fetch_sources(configured_sources, limit)
        cats = categories or self._configured_categories()
        if len(cats) <= 1:
            category = cats[0] if cats else "news"
            return await self._fetch_with_event(
                {"id": f"google-{category}", "name": f"Google News · {category}", "category": category},
                limit,
            )
        return await self.fetch_categories(cats, limit)

    def _configured_sources(self) -> list[dict]:
        from src.repositories.source_repo import NewsSourceRepository

        repository = NewsSourceRepository(settings.database_url)
        stored = repository.list()
        if not stored:
            return []
        stored_by_id = {source["id"]: source for source in stored}
        defaults = [
            source.__dict__.copy()
            for source in self._default_sources()
            if source.id not in stored_by_id
        ]
        return [source for source in defaults if source["enabled"]] + [
            source for source in stored if source["enabled"]
        ]

    @staticmethod
    def _default_sources():
        from src.services.source_catalog import DEFAULT_SOURCES

        return DEFAULT_SOURCES

    async def fetch_sources(self, sources: list[dict], limit: int = 20) -> list[Article]:
        limit_each = max(1, limit // max(1, len(sources)))
        results = await asyncio.gather(
            *[
                self._fetch_with_event(source, limit_each)
                for source in sources
            ],
            return_exceptions=True,
        )
        articles: list[Article] = []
        for source, result in zip(sources, results):
            if isinstance(result, BaseException):
                logger.warning("Skipping unavailable source %s", source["id"], exc_info=result)
                continue
            articles.extend(result)
        deduped = dedup_articles(articles, limit=limit)
        if not deduped and results and all(isinstance(result, Exception) for result in results):
            raise ScrawlerError("All configured news sources failed")
        return deduped

    async def _fetch_with_event(self, source: dict, limit: int) -> list[Article]:
        started = perf_counter()
        source_id = source["id"]
        adapter = resolve_source_adapter(source)
        breaker = get_source_breaker(source_id)
        if not breaker.allow_request():
            self.fetch_events.append(
                {
                    "source_id": source_id,
                    "source_name": source["name"],
                    "source_type": adapter.source_type,
                    "category": source.get("category"),
                    "country": source.get("country") or settings.news_country,
                    "status": "circuit_open",
                    "circuit_state": breaker.state.value,
                    "fetched_count": 0,
                    "article_urls": [],
                    "latency_ms": 0,
                    "error": "CircuitOpen",
                }
            )
            raise ScrawlerError(f"Source circuit breaker is open for {source_id}", retryable=False)
        try:
            if adapter.source_type in {"google_news", "rss", "custom_rss"}:
                articles = await self.fetch_rss(
                    limit,
                    query=source.get("category") or source["name"],
                    category=source.get("category"),
                    source_url=source.get("url"),
                    source_name=source["name"] if source.get("url") else None,
                )
            else:
                articles = await adapter.fetch(
                    source,
                    limit,
                    timeout=source.get("timeout", DEFAULT_SOURCE_TIMEOUT),
                    extract_content=self.extract_content,
                )
        except ScrawlerError as exc:
            breaker.record_failure()
            self.fetch_events.append(
                {
                    "source_id": source_id,
                    "source_name": source["name"],
                    "source_type": adapter.source_type,
                    "category": source.get("category"),
                    "country": source.get("country") or settings.news_country,
                    "status": "failed",
                    "circuit_state": breaker.state.value,
                    "fetched_count": 0,
                    "article_urls": [],
                    "latency_ms": round((perf_counter() - started) * 1000),
                    "error": type(exc).__name__,
                }
            )
            raise
        breaker.record_success()
        self.fetch_events.append(
            {
                "source_id": source_id,
                "source_name": source["name"],
                "source_type": adapter.source_type,
                "category": source.get("category"),
                "country": source.get("country") or settings.news_country,
                "status": "success",
                "circuit_state": breaker.state.value,
                "fetched_count": len(articles),
                "article_urls": [article.url for article in articles],
                "latency_ms": round((perf_counter() - started) * 1000),
                "error": None,
            }
        )
        return articles

    def _configured_categories(self) -> list[str]:
        from src.repositories.config_repo import ConfigRepository

        override = ConfigRepository(settings.database_url).get("news_categories")
        if override:
            return [c.strip().lower() for c in override.split(",") if c.strip()]
        return settings.news_categories_list

    async def fetch_categories(self, categories: list[str], limit: int = 20) -> list[Article]:
        limit_each = max(1, limit // max(1, len(categories)))
        articles: list[Article] = []
        failures: list[ScrawlerError] = []
        for category in categories:
            try:
                articles.extend(
                    await self._fetch_with_event(
                        {
                            "id": f"google-{category}",
                            "name": f"Google News · {category}",
                            "category": category,
                        },
                        limit_each,
                    )
                )
            except ScrawlerError as exc:
                failures.append(exc)
                logger.warning("Skipping unavailable news category", exc_info=True)
        if failures and len(failures) == len(categories):
            raise ScrawlerError(
                "All news categories failed", retryable=any(e.retryable for e in failures)
            ) from failures[-1]
        return articles[:limit]

    async def fetch_rss(
        self,
        limit: int = 20,
        query: str | None = None,
        category: str | None = None,
        source_url: str | None = None,
        source_name: str | None = None,
    ) -> list[Article]:
        source_desc = {
            "name": source_name or query or category or "news",
            "url": source_url or "",
            "category": category or query,
        }
        adapter = GoogleNewsAdapter() if (not source_url or GoogleNewsAdapter.matches(source_desc)) else RssFeedAdapter()
        return await adapter.fetch(
            source_desc,
            limit,
            timeout=DEFAULT_SOURCE_TIMEOUT,
            extract_content=self.extract_content,
        )

    async def extract_content(self, url: str) -> str | None:
        resolved_url = await resolve_google_news_url(url)
        try:
            downloaded = trafilatura.fetch_url(resolved_url)
            if downloaded is None:
                return None
            content = trafilatura.extract(downloaded, include_links=True)
            if content:
                return content
            return _extract_with_readability(downloaded)
        except (HTTPError, OSError):
            logger.warning("Article extraction unavailable; retaining title", exc_info=True)
            return None

    async def fetch_playwright_fallback(self, limit: int = 20) -> list[Article]:
        # Stage 2 stub: not implemented
        return []
