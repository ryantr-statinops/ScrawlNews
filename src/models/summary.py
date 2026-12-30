from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Summary:
    id: str
    article_id: str
    summary_text: str
    model_used: str
    created_at: datetime | None = None
    headline: str | None = None
    key_points: list[str] = field(default_factory=list)
    impact: str | None = None
    source: str | None = None
    entities: list[str] = field(default_factory=list)
