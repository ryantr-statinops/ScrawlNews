from unittest.mock import AsyncMock, patch

import pytest

from src.services.scrawler import ScrawlerService, reset_source_breakers
from src.services.source_adapters import HackerNewsAdapter, resolve_source_adapter
from src.utils.errors import ScrawlerError

HN_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Hacker News</title>
    <item>
      <title>Show HN: Fast SQLite Vector Index</title>
      <link>https://example.com/sqlite-vector</link>
      <pubDate>Mon, 29 Dec 2026 10:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Duplicate Story</title>
      <link>https://example.com/sqlite-vector</link>
    </item>
    <item>
      <title>Rust Async Traits Deep Dive</title>
      <link>https://example.com/rust-async</link>
    </item>
  </channel>
</rss>
"""


@pytest.fixture(autouse=True)
def _clean_breakers():
    reset_source_breakers()
    yield
    reset_source_breakers()


@pytest.mark.parametrize(
    ("url", "expected_resolved"),
    [
        ("hacker-news://top", "https://news.ycombinator.com/rss"),
        ("hacker-news://frontpage", "https://hnrss.org/frontpage"),
        ("hacker-news://newest", "https://hnrss.org/newest"),
        ("https://news.ycombinator.com/rss", "https://news.ycombinator.com/rss"),
        ("https://hnrss.org/show", "https://hnrss.org/show"),
    ],
)
def test_hacker_news_adapter_matching_and_url_mapping(url: str, expected_resolved: str):
    source = {"id": "hn", "name": "Hacker News", "url": url}
    adapter = resolve_source_adapter(source)
    assert isinstance(adapter, HackerNewsAdapter)
    assert adapter.source_type == "hacker_news"
    assert adapter.build_url(source) == expected_resolved


@pytest.mark.asyncio
async def test_hacker_news_adapter_fetch_dedups_and_maps_articles():
    adapter = HackerNewsAdapter()
    source = {"id": "hn-front", "name": "Hacker News", "url": "hacker-news://frontpage"}
    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=HN_RSS_XML)):
        articles = await adapter.fetch(
            source,
            limit=5,
            extract_content=AsyncMock(return_value="Article body"),
        )

    assert len(articles) == 2
    assert articles[0].title == "Show HN: Fast SQLite Vector Index"
    assert articles[0].url == "https://example.com/sqlite-vector"
    assert articles[0].source == "Hacker News"
    assert articles[0].category == "technology"
    assert articles[0].content == "Article body"
    assert articles[0].published_at is not None
    assert articles[1].url == "https://example.com/rust-async"


@pytest.mark.asyncio
async def test_hacker_news_adapter_via_scrawler_records_telemetry_and_errors():
    service = ScrawlerService()
    source = {"id": "hn-top", "name": "HN Top", "url": "hacker-news://top", "category": "technology"}

    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=HN_RSS_XML)):
        with patch.object(service, "extract_content", AsyncMock(return_value=None)):
            articles = await service.fetch_sources([source], limit=2)

    assert len(articles) == 2
    assert service.fetch_events[0]["source_type"] == "hacker_news"
    assert service.fetch_events[0]["status"] == "success"
    assert service.fetch_events[0]["fetched_count"] == 2

    with patch(
        "src.services.source_adapters.fetch_feed_text",
        AsyncMock(side_effect=ScrawlerError("RSS request rejected", retryable=True)),
    ):
        with pytest.raises(ScrawlerError):
            await service.fetch_sources([source], limit=2)
