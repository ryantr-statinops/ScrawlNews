import json
import sqlite3
from pathlib import Path

from src.repositories.migrate import decode_json_list, run_migrations


class SummaryRepository:
    def __init__(self, db_url: str = "sqlite:///data/scrawlnews.db"):
        self.db_path = db_url.replace("sqlite:///", "")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        run_migrations(self.db_path)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS summaries (
                    id TEXT PRIMARY KEY,
                    article_id TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    model_used TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    headline TEXT,
                    key_points_json TEXT,
                    impact TEXT,
                    source TEXT,
                    entities_json TEXT,
                    FOREIGN KEY(article_id) REFERENCES articles(id)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_summaries_article_id ON summaries(article_id)"
            )

    def save(self, summary):
        from datetime import datetime

        created = getattr(summary, "created_at", None)
        if created is None:
            created = datetime.utcnow().isoformat()
        elif hasattr(created, "isoformat"):
            created = created.isoformat()
        key_points = getattr(summary, "key_points", None) or []
        entities = getattr(summary, "entities", None) or []
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO summaries (
                    id, article_id, summary_text, model_used, created_at,
                    headline, key_points_json, impact, source, entities_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.id,
                    summary.article_id,
                    summary.summary_text,
                    summary.model_used,
                    created,
                    getattr(summary, "headline", None),
                    json.dumps(list(key_points), ensure_ascii=False),
                    getattr(summary, "impact", None),
                    getattr(summary, "source", None),
                    json.dumps(list(entities), ensure_ascii=False),
                ),
            )
            conn.commit()

    def get_by_id(self, summary_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM summaries WHERE id = ?", (summary_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def get_by_article(self, article_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM summaries WHERE article_id = ? ORDER BY created_at DESC",
                (article_id,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def get_recent(self, days: int = 7, limit: int = 100):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM summaries WHERE created_at >= datetime('now', ?) ORDER BY created_at DESC LIMIT ?",
                (f"-{days} days", limit),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["key_points"] = decode_json_list(data.pop("key_points_json", None))
        data["entities"] = decode_json_list(data.pop("entities_json", None))
        return data

    def count(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM summaries").fetchone()
            return row[0] if row else 0
