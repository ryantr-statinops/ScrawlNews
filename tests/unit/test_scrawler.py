import base64
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.models.article import Article
from src.services.scrawler import ScrawlerService, resolve_google_news_url
from src.utils.errors import ScrawlerError


@pytest.mark.asyncio
async def test_fetch_rss_success():
    service = ScrawlerService()
    xml = """<rss><channel><item><title>T</title><link>http://a.com</link></item></channel></rss>"""
    with patch("httpx.AsyncClient") as mock:
        client = AsyncMock()
        mock.return_value.__aenter__.return_value = client
        client.get.return_value.text = xml
        client.get.return_value.raise_for_status = lambda: None
        with patch.object(service, "extract_content", return_value="content"):
            articles = await service.fetch_rss(limit=5)
            assert len(articles) == 1
            assert articles[0].url == "http://a.com"


@pytest.mark.asyncio
async def test_fetch_rss_empty():
    service = ScrawlerService()
    xml = """<rss><channel><item><title>T</title><link>http://a.com</link></item></channel></rss>"""
    with patch("httpx.AsyncClient") as mock:
        client = AsyncMock()
        mock.return_value.__aenter__.return_value = client
        client.get.return_value.text = xml
        client.get.return_value.raise_for_status = lambda: None
        articles = await service.fetch_rss(limit=0)
        assert articles == []


@pytest.mark.asyncio
async def test_fetch_rss_network_error():
    service = ScrawlerService()
    with patch("httpx.AsyncClient") as mock:
        client = AsyncMock()
        mock.return_value.__aenter__.return_value = client
        client.get.side_effect = httpx.ConnectError("Network error")
        with pytest.raises(ScrawlerError) as caught:
            await service.fetch_rss(limit=5)
        assert caught.value.retryable is True
        assert caught.value.__cause__ is client.get.side_effect


@pytest.mark.asyncio
async def test_extract_content_success():
    service = ScrawlerService()
    html = "<html><body><article>Content here</article></body></html>"
    with patch("trafilatura.fetch_url", return_value=html):
        with patch("trafilatura.extract", return_value="Extracted content"):
            result = await service.extract_content("https://example.com")
            assert result == "Extracted content"


@pytest.mark.asyncio
async def test_extract_content_failure():
    service = ScrawlerService()
    with patch("trafilatura.fetch_url", return_value=None):
        result = await service.extract_content("https://example.com")
        assert result is None


@pytest.mark.asyncio
async def test_extract_content_trafilatura_returns_none():
    service = ScrawlerService()
    html = "<html><body></body></html>"
    with patch("trafilatura.fetch_url", return_value=html):
        with patch("trafilatura.extract", return_value=None):
            result = await service.extract_content("https://example.com")
            assert result is None


@pytest.mark.asyncio
async def test_fetch_playwright_fallback_stub():
    service = ScrawlerService()
    articles = await service.fetch_playwright_fallback(limit=5)
    assert articles == []


@pytest.mark.asyncio
async def test_execute_calls_fetch_rss():
    service = ScrawlerService()
    with patch.object(service, "fetch_rss", return_value=[]) as mock_fetch:
        result = await service.execute(limit=10, categories=["tech"])
        mock_fetch.assert_called_once_with(
            10, query="tech", category="tech", source_url=None, source_name=None
        )
        assert service.fetch_events[0]["status"] == "success"
        assert result == []


@pytest.mark.asyncio
async def test_execute_merges_categories():
    service = ScrawlerService()
    with patch.object(service, "fetch_rss", return_value=[]) as mock_fetch:
        result = await service.execute(limit=10, categories=["tech", "business"])
        assert mock_fetch.call_count == 2
        assert result == []


@pytest.mark.asyncio
async def test_execute_enforces_total_limit_across_categories():
    service = ScrawlerService()
    articles = [
        Article(id=f"a{index}", url=f"https://example.com/{index}", title=f"Article {index}")
        for index in range(4)
    ]
    with patch.object(
        service,
        "_fetch_with_event",
        new_callable=AsyncMock,
        side_effect=[[article] for article in articles],
    ):
        result = await service.execute(limit=2, categories=["one", "two", "three", "four"])

    assert result == articles[:2]


@pytest.mark.asyncio
async def test_resolve_google_news_url_passthrough():
    url = "https://vnexpress.net/tin-tuc-123.html"
    assert await resolve_google_news_url(url) == url


@pytest.mark.asyncio
async def test_resolve_google_news_url_legacy_base64():
    target = "https://tuoitre.vn/bai-viet-moi-123.htm"
    payload = b"\x08\x13\x22" + bytes([len(target)]) + target.encode()
    token = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    gnews_url = f"https://news.google.com/rss/articles/{token}?oc=5"
    assert await resolve_google_news_url(gnews_url) == target


@pytest.mark.asyncio
async def test_resolve_google_news_url_batchexecute():
    gnews_url = "https://news.google.com/rss/articles/CBMiAU_yqLtesttoken?oc=5"
    get_resp = MagicMock()
    get_resp.url = gnews_url
    get_resp.text = '<c-wiz data-n-a-id="art123" data-n-a-ts="1700000000" data-n-a-sg="sig123"></c-wiz>'
    get_resp.raise_for_status = MagicMock()

    inner = json.dumps(["garturlres", "https://vietnamnet.vn/article-1.html"])
    batch_resp = MagicMock()
    batch_resp.text = ")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", inner]])
    batch_resp.raise_for_status = MagicMock()

    with patch("httpx.AsyncClient") as mock:
        client = AsyncMock()
        mock.return_value.__aenter__.return_value = client
        client.get.return_value = get_resp
        client.post.return_value = batch_resp
        resolved = await resolve_google_news_url(gnews_url)
        assert resolved == "https://vietnamnet.vn/article-1.html"


@pytest.mark.asyncio
async def test_resolve_google_news_url_error_returns_original():
    gnews_url = "https://news.google.com/rss/articles/CBMiAU_yqLtesttoken?oc=5"
    with patch("httpx.AsyncClient") as mock:
        client = AsyncMock()
        mock.return_value.__aenter__.return_value = client
        client.get.side_effect = httpx.ConnectError("timeout")
        assert await resolve_google_news_url(gnews_url) == gnews_url


@pytest.mark.asyncio
async def test_extract_content_resolves_google_news_url_and_uses_readability_fallback():
    service = ScrawlerService()
    gnews_url = "https://news.google.com/rss/articles/CBMiTestToken?oc=5"
    resolved_url = "https://vnexpress.net/tin-cong-nghe-viet-nam-4800000.html"
    html = (
        "<html><head><title>Tin công nghệ</title></head><body>"
        "<article><h1>Công nghệ Việt Nam</h1>"
        "<p>Đây là nội dung bài viết tiếng Việt đủ dài để readability trích xuất thành công.</p>"
        "</article></body></html>"
    )
    with patch("src.services.scrawler.resolve_google_news_url", AsyncMock(return_value=resolved_url)) as mock_resolve:
        with patch("trafilatura.fetch_url", return_value=html) as mock_fetch:
            with patch("trafilatura.extract", return_value=None):
                result = await service.extract_content(gnews_url)

    mock_resolve.assert_awaited_once_with(gnews_url)
    mock_fetch.assert_called_once_with(resolved_url)
    assert result is not None
    assert "nội dung bài viết tiếng Việt" in result


@pytest.mark.asyncio
async def test_extract_content_readability_handles_invalid_html():
    service = ScrawlerService()
    with patch("src.services.scrawler.resolve_google_news_url", AsyncMock(return_value="https://example.com")):
        with patch("trafilatura.fetch_url", return_value="<html><body></body></html>"):
            with patch("trafilatura.extract", return_value=None):
                with patch("src.services.scrawler.Document", side_effect=ValueError("bad html")):
                    result = await service.extract_content("https://example.com")
    assert result is None
