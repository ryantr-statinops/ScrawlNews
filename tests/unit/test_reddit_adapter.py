import json
from unittest.mock import AsyncMock, patch

import pytest

from src.services.scrawler import ScrawlerService, reset_source_breakers
from src.services.source_adapters import RedditAdapter, resolve_source_adapter
from src.utils.errors import ScrawlerError

REDDIT_ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>r/technology</title>
  <entry>
    <title>Open Source Silicon Milestone</title>
    <link href="https://example.com/silicon" />
    <updated>2026-12-29T12:00:00+00:00</updated>
  </entry>
  <entry>
    <title>Duplicate Silicon</title>
    <link href="https://example.com/silicon" />
  </entry>
  <entry>
    <title>Battery Density Breakthrough</title>
    <link href="https://example.com/battery" />
  </entry>
</feed>
"""


@pytest.fixture(autouse=True)
def _clean_breakers():
    reset_source_breakers()
    yield
    reset_source_breakers()


@pytest.mark.parametrize(
    ("url", "expected_url"),
    [
        ("reddit://r/technology", "https://www.reddit.com/r/technology/.rss"),
        ("reddit://programming", "https://www.reddit.com/r/programming/.rss"),
        ("https://www.reddit.com/r/python", "https://www.reddit.com/r/python/.rss"),
        ("https://www.reddit.com/r/rust/.json", "https://www.reddit.com/r/rust/.json"),
    ],
)
def test_reddit_adapter_matching_and_url_normalization(url: str, expected_url: str):
    source = {"id": "rd", "name": "Reddit", "url": url}
    adapter = resolve_source_adapter(source)
    assert isinstance(adapter, RedditAdapter)
    assert adapter.source_type == "reddit"
    assert adapter.build_url(source) == expected_url


@pytest.mark.asyncio
async def test_reddit_adapter_fetches_atom_with_user_agent_and_dedups():
    adapter = RedditAdapter()
    source = {"id": "rd-tech", "name": "Reddit Tech", "url": "reddit://r/technology"}
    mock_fetch = AsyncMock(return_value=REDDIT_ATOM_XML)
    with patch("src.services.source_adapters.fetch_feed_text", mock_fetch):
        articles = await adapter.fetch(source, limit=5)

    assert len(articles) == 2
    assert articles[0].title == "Open Source Silicon Milestone"
    assert articles[0].source == "Reddit Tech"
    assert articles[0].category == "technology"
    assert mock_fetch.await_args.kwargs["headers"]["User-Agent"].startswith("ScrawlNews/")


@pytest.mark.asyncio
async def test_reddit_adapter_fetches_json_feed_and_rejects_malformed_json():
    adapter = RedditAdapter()
    source = {"id": "rd-json", "name": "Reddit Rust", "url": "https://www.reddit.com/r/rust/.json"}
    payload = json.dumps(
        {
            "data": {
                "children": [
                    {
                        "data": {
                            "title": "Async Rust Update",
                            "url": "https://example.com/async-rust",
                            "selftext": "Summary body",
                            "created_utc": 1767000000,
                        }
                    },
                    {
                        "data": {
                            "title": "Async Rust Dup",
                            "url": "https://example.com/async-rust",
                        }
                    },
                ]
            }
        }
    )
    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=payload)):
        articles = await adapter.fetch(source, limit=5)

    assert len(articles) == 1
    assert articles[0].content == "Summary body"
    assert articles[0].published_at is not None

    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value="{bad")):
        with pytest.raises(ScrawlerError, match="Invalid Reddit JSON response"):
            await adapter.fetch(source, limit=5)


@pytest.mark.asyncio
async def test_reddit_adapter_via_scrawler_records_telemetry():
    service = ScrawlerService()
    source = {"id": "rd-prog", "name": "Reddit Programming", "url": "reddit://programming", "category": "technology"}
    with patch("src.services.source_adapters.fetch_feed_text", AsyncMock(return_value=REDDIT_ATOM_XML)):
        with patch.object(service, "extract_content", AsyncMock(return_value=None)):
            articles = await service.fetch_sources([source], limit=2)

    assert len(articles) == 2
    assert service.fetch_events[0]["source_type"] == "reddit"
    assert service.fetch_events[0]["status"] == "success"
