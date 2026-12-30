from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_list_sources_includes_default_catalog():
    response = client.get("/api/sources?q=technology")
    assert response.status_code == 200
    sources = response.json()["sources"]
    assert sources[0]["id"] == "google-vn-tech"
    by_id = {source["id"]: source for source in sources}
    assert by_id["hacker-news-frontpage"]["source_type"] == "hacker_news"
    assert by_id["reddit-technology"]["source_type"] == "reddit"


def test_create_source_accepts_hacker_news_reddit_and_custom_rss(tmp_path):
    db_url = f"sqlite:///{tmp_path}/sources.db"
    with patch("src.api.routes.sources.settings.database_url", db_url):
        hn_resp = client.post(
            "/api/sources",
            json={"name": "HN Newest", "url": "hacker-news://newest", "category": "technology"},
        )
        rd_resp = client.post(
            "/api/sources",
            json={"name": "Reddit Python", "url": "reddit://r/python", "category": "technology"},
        )
        custom_resp = client.post(
            "/api/sources",
            json={"name": "Eng Blog", "url": "https://blog.example.com/rss.xml"},
        )
    assert hn_resp.status_code == 200
    assert hn_resp.json()["source_type"] == "hacker_news"
    assert rd_resp.status_code == 200
    assert rd_resp.json()["source_type"] == "reddit"
    assert custom_resp.status_code == 200
    assert custom_resp.json()["source_type"] == "custom_rss"


def test_test_source_validates_hacker_news_and_reddit_feeds(tmp_path):
    db_url = f"sqlite:///{tmp_path}/sources-test.db"
    rss_resp = type("Resp", (), {"text": "<rss><channel/></rss>", "raise_for_status": lambda self: None})()
    with (
        patch("src.api.routes.sources.settings.database_url", db_url),
        patch("src.api.routes.sources.httpx.get", return_value=rss_resp) as mock_get,
    ):
        hn_test = client.post("/api/sources/hacker-news-frontpage/test")
        rd_test = client.post("/api/sources/reddit-technology/test")

    assert hn_test.status_code == 200
    assert hn_test.json()["status"] == "ok"
    assert hn_test.json()["source_type"] == "hacker_news"
    assert rd_test.status_code == 200
    assert rd_test.json()["status"] == "ok"
    assert rd_test.json()["source_type"] == "reddit"
    assert mock_get.call_args_list[0].args[0] == "https://hnrss.org/frontpage"
    assert mock_get.call_args_list[1].args[0] == "https://www.reddit.com/r/technology/.rss"


def test_create_source_rejects_non_http_url():
    response = client.post("/api/sources", json={"name": "Bad", "url": "file:///tmp/feed"})
    assert response.status_code == 400
    assert response.json() == {"error": "Invalid configuration"}


def test_create_source_rejects_whitespace_name_and_malformed_http_urls():
    for name, url in [
        ("  ", "https://example.com/feed"),
        ("Bad", "https://"),
        ("Bad", "http://bad host/feed"),
    ]:
        response = client.post("/api/sources", json={"name": name, "url": url})
        assert response.status_code == 400


def test_test_builtin_source():
    with patch("src.api.routes.sources.settings.database_url", "sqlite:///data/test-sources.db"):
        response = client.post("/api/sources/google-vn-tech/test")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
