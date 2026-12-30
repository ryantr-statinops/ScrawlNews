import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.config import Settings, settings
from src.models.article import Article
from src.repositories.article_repo import ArticleRepository
from src.repositories.run_repo import PipelineRunRepository
from src.repositories.summary_repo import SummaryRepository
from src.services.messenger import MessengerService
from src.services.scrawler import ScrawlerService
from src.services.synthesizer import SynthesizerService

# API config initializes its repository during collection. Never touch the local DB.
_collection_db = TemporaryDirectory(prefix="scrawlnews-tests-")
settings.database_url = f"sqlite:///{_collection_db.name}/collection.db"

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def api_client():
    with TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def isolated_backend(monkeypatch, tmp_path):
    from src.api.routes import config
    from src.repositories.config_repo import ConfigRepository

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    defaults = Settings()
    for name in Settings.model_fields:
        monkeypatch.setattr(settings, name, getattr(defaults, name))
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path}/backend.db")
    monkeypatch.setattr(config, "_config_repo", ConfigRepository(settings.database_url))

    from src.services.messenger import _telegram_breaker
    from src.services.scrawler import reset_source_breakers
    from src.services.synthesizer import _llm_breaker

    _llm_breaker.reset()
    _telegram_breaker.reset()
    reset_source_breakers()
    with patch("redis.from_url"):
        yield
    _llm_breaker.reset()
    _telegram_breaker.reset()
    reset_source_breakers()


def load_fixture(name: str):
    path = FIXTURES_DIR / name
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def sample_articles():
    data = load_fixture("sample_articles.json")
    return [Article(**a) for a in data]


@pytest.fixture
def sample_rss_xml():
    return (FIXTURES_DIR / "sample_rss.xml").read_text(encoding="utf-8")


@pytest.fixture
def sample_html():
    return (FIXTURES_DIR / "sample_html.html").read_text(encoding="utf-8")


@pytest.fixture
def mock_llm_response():
    data = load_fixture("llm_responses.json")
    return data[0]


@pytest.fixture
def mock_http_client():
    client = AsyncMock()
    with patch("httpx.AsyncClient") as mock:
        mock.return_value.__aenter__.return_value = client
        yield client


@pytest.fixture
def mock_openai():
    with patch("openai.AsyncOpenAI") as mock:
        yield mock.return_value


@pytest.fixture
def mock_telegram_bot():
    bot = AsyncMock()
    with patch("src.services.messenger.Bot") as mock:
        mock.return_value = bot
        yield bot


@pytest.fixture
def temp_db(tmp_path):
    db_path = tmp_path / "test.db"
    yield str(db_path)


@pytest.fixture
def article_repo(temp_db):
    return ArticleRepository(f"sqlite:///{temp_db}")


@pytest.fixture
def summary_repo(temp_db):
    return SummaryRepository(f"sqlite:///{temp_db}")


@pytest.fixture
def run_repo(temp_db):
    return PipelineRunRepository(f"sqlite:///{temp_db}")


@pytest.fixture
def scrawler_service():
    return ScrawlerService()


@pytest.fixture
def synthesizer_service():
    return SynthesizerService()


@pytest.fixture
def messenger_service():
    return MessengerService()
