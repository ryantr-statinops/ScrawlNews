from unittest.mock import AsyncMock, patch

import pytest

from src.models.article import Article
from src.services.scrawler import (
    ScrawlerService,
    get_source_breaker,
    get_source_breaker_states,
    reset_source_breakers,
)
from src.utils.errors import ScrawlerError


@pytest.fixture(autouse=True)
def _clean_source_breakers():
    reset_source_breakers()
    yield
    reset_source_breakers()


@pytest.mark.asyncio
async def test_per_source_breaker_opens_independently_and_records_telemetry():
    service = ScrawlerService()
    failing_source = {"id": "src-bad", "name": "Bad Feed", "url": "https://bad.example/rss", "category": "tech"}
    healthy_source = {"id": "src-ok", "name": "OK Feed", "url": "https://ok.example/rss", "category": "tech"}

    async def mocked_fetch(limit, query=None, category=None, source_url=None, source_name=None):
        if source_url == failing_source["url"]:
            raise ScrawlerError("RSS request rejected", retryable=True)
        return [Article(id="a1", url="https://ok.example/1", title="OK Story")]

    with patch.object(service, "fetch_rss", new_callable=AsyncMock, side_effect=mocked_fetch):
        for _ in range(3):
            result = await service.fetch_sources([failing_source, healthy_source], limit=10)
            assert len(result) == 1

        assert get_source_breaker("src-bad").state.value == "open"
        assert get_source_breaker("src-ok").state.value == "closed"

        service.fetch_events = []
        result = await service.fetch_sources([failing_source, healthy_source], limit=10)
        assert len(result) == 1

    events_by_id = {event["source_id"]: event for event in service.fetch_events}
    assert events_by_id["src-bad"]["status"] == "circuit_open"
    assert events_by_id["src-bad"]["error"] == "CircuitOpen"
    assert events_by_id["src-bad"]["circuit_state"] == "open"
    assert events_by_id["src-ok"]["status"] == "success"
    assert events_by_id["src-ok"]["source_type"] == "custom_rss"
    assert events_by_id["src-ok"]["circuit_state"] == "closed"

    states = get_source_breaker_states()
    assert states["src-bad"]["state"] == "open"
    assert states["src-ok"]["state"] == "closed"
