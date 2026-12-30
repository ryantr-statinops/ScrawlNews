import uuid
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from src.config import settings
from src.models.feedback import ArticleFeedback
from src.repositories.article_repo import ArticleRepository
from src.repositories.feedback_repo import FeedbackRepository
from src.utils.errors import NotFoundError

router = APIRouter()


class FeedbackPayload(BaseModel):
    rating: Literal[-1, 0, 1]
    reason: str | None = Field(default=None, max_length=500)
    opt_out: bool = False


@router.post("/api/articles/{article_id}/feedback")
def submit_article_feedback(article_id: str, payload: FeedbackPayload):
    article_repo = ArticleRepository(settings.database_url)
    if article_repo.get_by_id(article_id) is None:
        raise NotFoundError("Article not found")

    repo = FeedbackRepository(settings.database_url)
    if payload.opt_out:
        action = "opt_out"
    elif payload.rating > 0:
        action = "thumbs_up"
    elif payload.rating < 0:
        action = "thumbs_down"
    else:
        action = "cleared"

    saved = repo.save(
        ArticleFeedback(
            id=str(uuid.uuid4()),
            article_id=article_id,
            rating=payload.rating,
            reason=payload.reason,
            opt_out=payload.opt_out,
        ),
        action=action,
    )
    return {"feedback": saved}


@router.get("/api/articles/{article_id}/feedback")
def get_article_feedback(article_id: str):
    article_repo = ArticleRepository(settings.database_url)
    if article_repo.get_by_id(article_id) is None:
        raise NotFoundError("Article not found")
    repo = FeedbackRepository(settings.database_url)
    return {"feedback": repo.get_by_article(article_id)}


@router.get("/api/feedback/stats")
def get_feedback_stats():
    repo = FeedbackRepository(settings.database_url)
    return repo.get_stats()


@router.get("/api/feedback/audit")
def list_feedback_audit(article_id: str | None = None, limit: int = Query(50, ge=1, le=200)):
    repo = FeedbackRepository(settings.database_url)
    return {"events": repo.list_audit_events(article_id=article_id, limit=limit)}
