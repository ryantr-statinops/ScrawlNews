from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Article:
    id: str
    url: str
    title: str
    source: str | None = None
    category: str | None = None
    raw_html: str | None = None
    content: str | None = None
    fetched_at: datetime | None = None
    published_at: datetime | None = None
    summarized: int = 0
    cluster_id: str | None = None
    duplicate_of: str | None = None
    entities: list[str] = field(default_factory=list)
