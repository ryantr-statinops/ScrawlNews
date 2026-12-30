import json
import sqlite3
from pathlib import Path

from src.repositories.migrate import decode_json_list, run_migrations


class ArticleRepository:
    def __init__(self, db_url: str = "sqlite:///data/scrawlnews.db"):
        self.db_path = db_url.replace("sqlite:///", "")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        run_migrations(self.db_path)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY,
                    url TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    source TEXT,
                    category TEXT,
                    raw_html TEXT,
                    content TEXT,
                    fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    published_at DATETIME,
                    summarized INTEGER DEFAULT 0,
                    cluster_id TEXT,
                    duplicate_of TEXT,
                    entities_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_fetched_at ON articles(fetched_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_summarized ON articles(summarized)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_category ON articles(category)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_cluster_id ON articles(cluster_id)"
            )

    def cleanup_old(self, days: int = 7):
        with sqlite3.connect(self.db_path) as conn:
            if days == 0:
                conn.execute("DELETE FROM articles")
                for tbl in ["summaries", "pipeline_runs"]:
                    try:
                        conn.execute(f"DELETE FROM {tbl}")
                    except sqlite3.OperationalError:
                        pass
                conn.commit()
                return
            conn.execute(
                "DELETE FROM articles WHERE fetched_at < datetime('now', ?)", (f"-{days} days",)
            )
            for tbl, col in [("summaries", "created_at"), ("pipeline_runs", "started_at")]:
                try:
                    conn.execute(
                        f"DELETE FROM {tbl} WHERE {col} < datetime('now', ?)", (f"-{days} days",)
                    )
                except sqlite3.OperationalError:
                    pass

    def save(self, article) -> bool:
        from datetime import datetime

        fetched = getattr(article, "fetched_at", None)
        if fetched is None:
            fetched = datetime.utcnow().isoformat()
        elif hasattr(fetched, "isoformat"):
            fetched = fetched.isoformat()
        entities = getattr(article, "entities", None) or []
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO articles (
                    id, url, title, source, category, raw_html, content,
                    fetched_at, published_at, summarized, cluster_id, duplicate_of, entities_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
                """,
                (
                    article.id,
                    article.url,
                    article.title,
                    getattr(article, "source", None),
                    getattr(article, "category", None),
                    getattr(article, "raw_html", None),
                    getattr(article, "content", None),
                    fetched,
                    getattr(article, "published_at", None),
                    getattr(article, "summarized", 0),
                    getattr(article, "cluster_id", None),
                    getattr(article, "duplicate_of", None),
                    json.dumps(list(entities), ensure_ascii=False),
                ),
            )
            conn.commit()
            return cur.rowcount > 0

    def update_intelligence(
        self,
        article_id: str,
        *,
        cluster_id: str | None = None,
        duplicate_of: str | None = None,
        entities: list[str] | None = None,
    ) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                UPDATE articles
                SET cluster_id = COALESCE(?, cluster_id),
                    duplicate_of = COALESCE(?, duplicate_of),
                    entities_json = COALESCE(?, entities_json)
                WHERE id = ?
                """,
                (
                    cluster_id,
                    duplicate_of,
                    json.dumps(list(entities), ensure_ascii=False) if entities is not None else None,
                    article_id,
                ),
            )
            conn.commit()

    def exists(self, url: str) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT id FROM articles WHERE url = ?", (url,)).fetchone()
            return row is not None

    def get_by_id(self, article_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def get_unsummarized(self, limit: int = 20):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM articles WHERE summarized = 0 ORDER BY fetched_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def mark_summarized(self, article_id: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE articles SET summarized = 1 WHERE id = ?", (article_id,))
            conn.commit()

    def count(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM articles").fetchone()
            return row[0] if row else 0

    def get_recent(self, days: int = 7, limit: int = 100):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM articles WHERE fetched_at >= datetime('now', ?) ORDER BY fetched_at DESC LIMIT ?",
                (f"-{days} days", limit),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def get_recent_by_category(self, category: str, days: int = 7, limit: int = 20):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM articles WHERE category = ? AND fetched_at >= datetime('now', ?) ORDER BY fetched_at DESC LIMIT ?",
                (category, f"-{days} days", limit),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["entities"] = decode_json_list(data.pop("entities_json", None))
        return data
