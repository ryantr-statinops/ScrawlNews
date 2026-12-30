import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.main import app
from src.models.article import Article
from src.models.summary import Summary
from src.repositories.article_repo import ArticleRepository
from src.repositories.migrate import run_migrations
from src.repositories.summary_repo import SummaryRepository

client = TestClient(app)


def test_feedback_lifecycle_audit_and_opt_out(temp_db):
    db_url = f"sqlite:///{temp_db}"
    article_repo = ArticleRepository(db_url)
    article_repo.save(
        Article(
            id="art-fb-1",
            url="https://example.test/fb-1",
            title="AI Regulation Update",
            source="Reuters",
            cluster_id="cluster-art-fb-1",
            entities=["EU", "OpenAI"],
        )
    )
    article_repo.save(
        Article(
            id="art-fb-2",
            url="https://example.test/fb-2",
            title="Chip Supply Chain",
            source="Bloomberg",
        )
    )

    with patch("src.api.routes.feedback.settings.database_url", db_url), patch(
        "src.api.routes.articles.settings.database_url", db_url
    ):
        res_up = client.post("/api/articles/art-fb-1/feedback", json={"rating": 1})
        assert res_up.status_code == 200
        assert res_up.json()["feedback"]["rating"] == 1
        assert res_up.json()["feedback"]["opt_out"] is False

        res_opt = client.post(
            "/api/articles/art-fb-2/feedback",
            json={"rating": -1, "opt_out": True, "reason": "Prefer not to personalize"},
        )
        assert res_opt.status_code == 200
        assert res_opt.json()["feedback"]["opt_out"] is True

        stats = client.get("/api/feedback/stats")
        assert stats.status_code == 200
        assert stats.json() == {"total": 2, "up": 1, "down": 0, "opted_out": 1}

        audit = client.get("/api/feedback/audit")
        assert audit.status_code == 200
        actions = [e["action"] for e in audit.json()["events"]]
        assert "opt_out" in actions
        assert "thumbs_up" in actions

        fb_get = client.get("/api/articles/art-fb-1/feedback")
        assert fb_get.status_code == 200
        assert fb_get.json()["feedback"]["rating"] == 1

        articles_res = client.get("/api/articles")
        assert articles_res.status_code == 200
        by_id = {a["id"]: a for a in articles_res.json()["articles"]}
        assert by_id["art-fb-1"]["cluster_id"] == "cluster-art-fb-1"
        assert by_id["art-fb-1"]["entities"] == ["EU", "OpenAI"]
        assert by_id["art-fb-1"]["feedback"]["rating"] == 1


def test_feedback_missing_article_returns_404(temp_db):
    db_url = f"sqlite:///{temp_db}"
    ArticleRepository(db_url)
    with patch("src.api.routes.feedback.settings.database_url", db_url):
        res = client.post("/api/articles/missing-id/feedback", json={"rating": 1})
        assert res.status_code == 404


def test_summaries_expose_structured_intelligence_fields(temp_db):
    db_url = f"sqlite:///{temp_db}"
    SummaryRepository(db_url).save(
        Summary(
            id="sum-intel-1",
            article_id="art-intel-1",
            summary_text="Headline\n- Point A",
            model_used="gpt-4o",
            headline="Structured Headline",
            key_points=["Point A", "Point B"],
            impact="High market impact.",
            source="TechCrunch",
            entities=["Apple", "TSMC"],
        )
    )
    with patch("src.api.routes.summaries.settings.database_url", db_url):
        list_res = client.get("/api/summaries")
        assert list_res.status_code == 200
        item = list_res.json()["summaries"][0]
        assert item["headline"] == "Structured Headline"
        assert item["key_points"] == ["Point A", "Point B"]
        assert item["impact"] == "High market impact."
        assert item["entities"] == ["Apple", "TSMC"]

        detail_res = client.get("/api/summaries/sum-intel-1")
        assert detail_res.status_code == 200
        assert detail_res.json()["source"] == "TechCrunch"


def test_v10_migration_upgrades_legacy_sqlite_tables(tmp_path):
    legacy_db = tmp_path / "legacy.db"
    with sqlite3.connect(legacy_db) as conn:
        conn.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at DATETIME)"
        )
        conn.execute("INSERT INTO schema_migrations (version) VALUES (9)")
        conn.execute(
            "CREATE TABLE articles (id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE summaries (id TEXT PRIMARY KEY, article_id TEXT NOT NULL, summary_text TEXT NOT NULL, model_used TEXT NOT NULL)"
        )
        conn.commit()

    run_migrations(str(legacy_db))

    with sqlite3.connect(legacy_db) as conn:
        article_cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
        summary_cols = {r[1] for r in conn.execute("PRAGMA table_info(summaries)")}
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"cluster_id", "duplicate_of", "entities_json"} <= article_cols
    assert {"headline", "key_points_json", "impact", "source", "entities_json"} <= summary_cols
    assert {"article_feedback", "feedback_audit_events"} <= tables
