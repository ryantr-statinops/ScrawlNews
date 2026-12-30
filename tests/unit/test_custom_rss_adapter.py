from unittest.mock import AsyncMock, patch

import pytest

from src.config_validation import validate_custom_rss_url, validate_source_url
from src.services.scrawler import ScrawlerService, reset_source_breakers
from src.services.source_adapters import CustomRssAdapter, resolve_source_adapter
from src.utils.errors import ScrawlerError

CUSTOM_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Engineering Blog</title>
    <item>
      <title>Zero-Downtime SQLite Migrations</title>
      <link>https://blog.example.com/sqlite-migrations</link>
      <pubDate>Tue, 30 Dec 2026 08:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Zero-Downtime SQLite Migrations (Dup)</title>
      <link>https://blog.example.com/sqlite-migrations</link>
    </item>
    <item>
      <title>Designing Idempotent Workers</title>
      <link>https://blog.example.com/idempotent-workers</link>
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
    "url",
    [
        "https://blog.example.com/feed.xml",
        "http://feeds.example.org/rss",
        "google-news://technology",
        "hacker-news://frontpage",
        "reddit://r/technology",
    ],
)
def test_validate_source_url_accepts_supported_schemes(url: str):
    assert validate_source_url(url) == url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/feed",
        "https://user:pass@example.com/feed",
        "https://",
        "http://bad host/feed",
        "google-news://",
        "hacker-news://invalid-feed",
        "reddit://",
        "reddit://r/a/b",
    ],
)
def test_validate_source_url_rejects_invalid_inputs(bad_url: str):
    with pytest.raises(ValueError):
        validate_source_url(bad_url)


def test_validate_custom_rss_url_rejects_credentials():
    with pytest.raises(ValueError, match="credentials"):
        validate_custom_rss_url("https://alice:secret@example.com/rss")


def test_custom_rss_adapter_selected_for_generic_http_url():
    source = {"id": "custom-1", "name": "Eng Blog", "url": "https://blog.example.com/feed.xml"}
    adapter = resolve_source_adapter(source)
    assert isinstance(adapter, CustomRssAdapter)
    assert adapter.source_type == "custom_rss"


@pytest.mark.asyncio
async def test_custom_rss_adapter_fetches_and_rejects_invalid_url():
    adapter = CustomRssAdapter()
    source = {"id": "custom-1", "name": "", "url": "https://blog.example.com/feed.xml", "category": "engineering"}
    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=CUSTOM_RSS_XML)):
        articles = await adapter.fetch(source, limit=5)

    assert len(articles) == 2
    assert articles[0].source == "blog.example.com"
    assert articles[0].category == "engineering"
    assert articles[1].url == "https://blog.example.com/idempotent-workers"

    with pytest.raises(ScrawlerError, match="Invalid custom RSS URL"):
        await adapter.fetch({"id": "bad", "name": "Bad", "url": "file:///tmp/rss"}, limit=5)


@pytest.mark.asyncio
async def test_custom_rss_adapter_via_scrawler_records_telemetry():
    service = ScrawlerService()
    source = {"id": "custom-blog", "name": "Eng Blog", "url": "https://blog.example.com/feed.xml", "category": "tech"}
    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=CUSTOM_RSS_XML)):
        with patch.object(service, "extract_content", AsyncMock(return_value=None)):
            articles = await service.fetch_sources([source], limit=2)

    assert len(articles) == 2
    assert service.fetch_events[0]["source_type"] == "custom_rss"
    assert service.fetch_events[0]["status"] == "success"
