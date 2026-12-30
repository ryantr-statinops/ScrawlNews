from dataclasses import dataclass
from datetime import datetime


@dataclass
class ArticleFeedback:
    id: str
    article_id: str
    rating: int
    reason: str | None = None
    opt_out: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None
