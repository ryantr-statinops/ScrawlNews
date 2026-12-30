import re

from src.models.article import Article

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "were",
        "with",
        "các",
        "cho",
        "của",
        "có",
        "khi",
        "là",
        "một",
        "này",
        "những",
        "sau",
        "tại",
        "trên",
        "trong",
        "và",
        "về",
        "với",
    }
)
_TOKEN_RE = re.compile(r"[^\W_]{2,}", re.UNICODE)
_ENTITY_PHRASE_RE = re.compile(
    r"\b(?:[A-Z]{2,}[A-Z0-9-]*|[A-Z][a-z][a-zA-Z0-9&.-]*(?:\s+(?:[A-Z][a-z][a-zA-Z0-9&.-]*|of)){0,3})\b"
)
_GENERIC_ENTITIES = frozenset(
    {
        "the",
        "this",
        "that",
        "these",
        "those",
        "new",
        "breaking",
        "update",
        "report",
        "today",
        "yesterday",
        "tomorrow",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "how",
        "why",
        "what",
        "when",
        "where",
        "who",
        "after",
        "before",
        "theo",
        "sau",
        "trong",
        "với",
        "ngày",
        "tin",
    }
)


def _tokenize(text: str | None) -> set[str]:
    if not text:
        return set()
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    denom = min(len(a), len(b))
    return len(a & b) / denom if denom else 0.0


def deduplicate_similar_stories(
    articles: list[Article],
    *,
    threshold: float = 0.5,
) -> list[Article]:
    """Group cross-source articles covering the same story into deterministic clusters.

    Sets ``cluster_id`` on all articles in multi-article clusters and ``duplicate_of``
    on non-canonical members, keeping the first/canonical article unsuppressed.
    """
    if len(articles) < 2:
        return articles

    title_tokens = [_tokenize(a.title) for a in articles]
    content_tokens = [_tokenize((a.content or "")[:300]) for a in articles]

    for idx, article in enumerate(articles):
        if article.duplicate_of is not None:
            continue
        cluster_members = [idx]
        for other_idx in range(idx + 1, len(articles)):
            other = articles[other_idx]
            if other.duplicate_of is not None:
                continue
            # Same-URL exact duplicates are already handled at URL level;
            # here we group similar stories across sources or headlines.
            title_sim = _jaccard(title_tokens[idx], title_tokens[other_idx])
            title_ov = _overlap(title_tokens[idx], title_tokens[other_idx])
            content_sim = _jaccard(content_tokens[idx], content_tokens[other_idx])
            is_similar = title_sim >= threshold or (
                title_ov >= 0.6 and content_sim >= 0.25
            )
            if is_similar:
                cluster_members.append(other_idx)

        if len(cluster_members) > 1:
            cluster_id = f"cluster-{article.id[:12]}"
            article.cluster_id = cluster_id
            article.duplicate_of = None
            for member_idx in cluster_members[1:]:
                member = articles[member_idx]
                member.cluster_id = cluster_id
                member.duplicate_of = article.id

    return articles


def select_primary_articles(articles: list[Article]) -> list[Article]:
    """Return canonical (non-duplicate) articles for summarization."""
    return [a for a in articles if not a.duplicate_of]


def extract_entities(
    title: str,
    content: str | None = None,
    *,
    max_entities: int = 8,
) -> list[str]:
    """Deterministically extract key organizations, people, products, and acronyms."""
    text = f"{title or ''}. {(content or '')[:1200]}"
    seen: set[str] = set()
    entities: list[str] = []
    for match in _ENTITY_PHRASE_RE.finditer(text):
        candidate = match.group(0).strip(" .,-")
        if len(candidate) < 2:
            continue
        lowered = candidate.lower()
        if lowered in _GENERIC_ENTITIES:
            continue
        # Strip leading generic word like "The OpenAI" -> "OpenAI"
        parts = candidate.split()
        if len(parts) > 1 and parts[0].lower() in _GENERIC_ENTITIES:
            candidate = " ".join(parts[1:])
            lowered = candidate.lower()
            if len(candidate) < 2 or lowered in _GENERIC_ENTITIES:
                continue
        if lowered not in seen:
            seen.add(lowered)
            entities.append(candidate)
            if len(entities) >= max_entities:
                break
    return entities


def populate_article_entities(articles: list[Article]) -> list[Article]:
    """Populate ``entities`` on articles that do not already have extracted entities."""
    for article in articles:
        if not article.entities:
            article.entities = extract_entities(article.title, article.content)
    return articles
