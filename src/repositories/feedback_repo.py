import sqlite3
from datetime import datetime
from pathlib import Path

from src.models.feedback import ArticleFeedback
from src.repositories.migrate import run_migrations


class FeedbackRepository:
    """SQLite persistence for article feedback and its audit trail."""

    def __init__(self, db_url: str = "sqlite:///data/scrawlnews.db"):
        self.db_path = db_url.replace("sqlite:///", "")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        run_migrations(self.db_path)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS article_feedback (
                    id TEXT PRIMARY KEY,
                    article_id TEXT UNIQUE NOT NULL,
                    rating INTEGER NOT NULL,
                    reason TEXT,
                    opt_out INTEGER NOT NULL DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_article_feedback_article ON article_feedback(article_id)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback_audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    feedback_id TEXT NOT NULL,
                    article_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    rating INTEGER NOT NULL,
                    opt_out INTEGER NOT NULL DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_feedback_audit_article ON feedback_audit_events(article_id, created_at DESC)"
            )

    def save(self, feedback: ArticleFeedback, *, action: str = "submitted") -> dict:
        now = datetime.utcnow().isoformat()
        created = (
            feedback.created_at.isoformat()
            if hasattr(feedback.created_at, "isoformat") and feedback.created_at is not None
            else (feedback.created_at or now)
        )
        updated = (
            feedback.updated_at.isoformat()
            if hasattr(feedback.updated_at, "isoformat") and feedback.updated_at is not None
            else now
        )
        opt_out_int = 1 if feedback.opt_out else 0
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO article_feedback (id, article_id, rating, reason, opt_out, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET
                    rating = excluded.rating,
                    reason = excluded.reason,
                    opt_out = excluded.opt_out,
                    updated_at = excluded.updated_at
                """,
                (
                    feedback.id,
                    feedback.article_id,
                    feedback.rating,
                    feedback.reason,
                    opt_out_int,
                    created,
                    updated,
                ),
            )
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM article_feedback WHERE article_id = ?", (feedback.article_id,)
            ).fetchone()
            feedback_id = row["id"] if row else feedback.id
            conn.execute(
                """
                INSERT INTO feedback_audit_events (feedback_id, article_id, action, rating, opt_out, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (feedback_id, feedback.article_id, action, feedback.rating, opt_out_int, now),
            )
            conn.commit()
            return self._row_to_dict(row)

    def get_by_article(self, article_id: str) -> dict | None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM article_feedback WHERE article_id = ?", (article_id,)
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def get_by_articles(self, article_ids: list[str]) -> dict[str, dict]:
        if not article_ids:
            return {}
        placeholders = ",".join("?" for _ in article_ids)
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"SELECT * FROM article_feedback WHERE article_id IN ({placeholders})",
                article_ids,
            ).fetchall()
            return {row["article_id"]: self._row_to_dict(row) for row in rows}

    def get_stats(self) -> dict[str, int]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN opt_out = 0 AND rating > 0 THEN 1 ELSE 0 END), 0) AS up,
                    COALESCE(SUM(CASE WHEN opt_out = 0 AND rating < 0 THEN 1 ELSE 0 END), 0) AS down,
                    COALESCE(SUM(CASE WHEN opt_out = 1 THEN 1 ELSE 0 END), 0) AS opted_out
                FROM article_feedback
                """
            ).fetchone()
            return {
                "total": int(row[0] or 0),
                "up": int(row[1] or 0),
                "down": int(row[2] or 0),
                "opted_out": int(row[3] or 0),
            }

    def list_audit_events(self, article_id: str | None = None, limit: int = 50) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if article_id:
                rows = conn.execute(
                    "SELECT * FROM feedback_audit_events WHERE article_id = ? ORDER BY id DESC LIMIT ?",
                    (article_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM feedback_audit_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [
                {
                    **dict(row),
                    "opt_out": bool(row["opt_out"]),
                }
                for row in rows
            ]

    def get_learning_signals(self, limit: int = 20) -> dict[str, list[str]]:
        """Return recent positive/negative article titles excluding opted-out feedback."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "articles" not in tables:
                return {"liked": [], "disliked": []}
            rows = conn.execute(
                """
                SELECT f.rating, a.title
                FROM article_feedback f
                JOIN articles a ON a.id = f.article_id
                WHERE f.opt_out = 0 AND f.rating != 0
                ORDER BY f.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            liked = [r["title"] for r in rows if r["rating"] > 0]
            disliked = [r["title"] for r in rows if r["rating"] < 0]
            return {"liked": liked, "disliked": disliked}

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["opt_out"] = bool(data.get("opt_out", 0))
        return data
