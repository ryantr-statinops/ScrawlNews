import json
import logging
import re
import uuid
from datetime import datetime
from time import perf_counter

from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError

from src.config import settings
from src.models.article import Article
from src.models.summary import Summary
from src.repositories.feedback_repo import FeedbackRepository
from src.repositories.telemetry_repo import TelemetryRepository
from src.services.base import BaseService
from src.utils.circuit_breaker import CircuitBreaker
from src.utils.errors import ConfigError, SynthesizerError

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a news summarizer. Given a list of news articles,
output a strict JSON object with a "summaries" array. Each item must contain:
- article_id: string matching the input article id
- headline: concise Vietnamese headline
- key_points: array of 2-3 concise bullet points in Vietnamese
- impact: 1 sentence explaining why this matters
- source: source name or domain
- entities: array of key companies, people, or products mentioned
"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class StructuredSummaryItem(BaseModel):
    article_id: str | None = None
    headline: str = Field(min_length=1)
    key_points: list[str] = Field(min_length=1)
    impact: str = Field(min_length=1)
    source: str = Field(min_length=1)
    entities: list[str] = Field(default_factory=list)

_llm_breaker = CircuitBreaker("llm", failure_threshold=5, cooldown_seconds=60)


class SynthesizerService(BaseService):
    def __init__(self):
        api_key = settings.openrouter_api_key or settings.llm_api_key
        base_url = "https://openrouter.ai/api/v1" if settings.llm_provider == "openrouter" else None
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url) if api_key else None

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    async def execute(self, articles: list[Article], run_id: str | None = None) -> list[Summary]:
        if not articles:
            return []
        if not self.client:
            # fallback raw titles
            return self._fallback(articles)
        prompt = self.build_prompt(articles)
        try:
            text = await self.call_llm(prompt, operation="article_summary", run_id=run_id)
        except SynthesizerError:
            logger.warning("Summarization unavailable; retaining titles", exc_info=True)
            return self._fallback(articles)
        return self.parse_response(text, articles)

    def build_prompt(self, articles: list[Article]) -> str:
        articles_text = "\n".join(
            [
                f"- [id={a.id}] {a.title} (source={a.source or 'Unknown'}, url={a.url}): "
                f"{a.content[:500] if a.content else ''}"
                for a in articles
            ]
        )
        feedback_hint = self._feedback_hint()
        return (
            f"{SYSTEM_PROMPT}\n\n"
            f"Summarize these articles:\n{articles_text}\n\n"
            f"{feedback_hint}"
            "Requirements: Return ONLY valid JSON with fields "
            "(article_id, headline, key_points, impact, source, entities) in Vietnamese."
        )

    def _feedback_hint(self) -> str:
        try:
            signals = FeedbackRepository(settings.database_url).get_learning_signals(limit=5)
        except Exception:
            return ""
        parts: list[str] = []
        if signals.get("liked"):
            parts.append(f"Preferred topics/style: {', '.join(signals['liked'][:3])}.")
        if signals.get("disliked"):
            parts.append(f"Avoid style of: {', '.join(signals['disliked'][:3])}.")
        return ("\n".join(parts) + "\n") if parts else ""

    async def call_llm(
        self, prompt: str, operation: str = "article_summary", run_id: str | None = None
    ) -> str:
        if self.client is None:
            raise ConfigError("LLM credentials are missing")
        if not _llm_breaker.allow_request():
            raise SynthesizerError("LLM circuit breaker is open", retryable=False)
        started = perf_counter()
        try:
            resp = await self.client.chat.completions.create(
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=800,
            )
        except APIConnectionError as exc:
            _llm_breaker.record_failure()
            self._record_usage(operation, run_id, started, "failed", error="APIConnectionError")
            raise SynthesizerError("LLM transport failed", retryable=True) from exc
        except APIStatusError as exc:
            _llm_breaker.record_failure()
            self._record_usage(operation, run_id, started, "failed", error="APIStatusError")
            raise SynthesizerError(
                "LLM request rejected",
                retryable=exc.status_code in (408, 409, 429) or exc.status_code >= 500,
            ) from exc
        if not resp.choices or not resp.choices[0].message.content:
            _llm_breaker.record_failure()
            self._record_usage(operation, run_id, started, "failed", error="EmptyResponse")
            raise SynthesizerError("LLM returned no summary")
        _llm_breaker.record_success()
        usage = resp.usage
        self._record_usage(
            operation,
            run_id,
            started,
            "success",
            input_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
            output_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
            total_tokens=getattr(usage, "total_tokens", 0) if usage else 0,
        )
        return resp.choices[0].message.content

    def _record_usage(
        self,
        operation: str,
        run_id: str | None,
        started: float,
        status: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int = 0,
        error: str | None = None,
    ) -> None:
        try:
            TelemetryRepository(settings.database_url).record_llm_usage(
                run_id=run_id,
                operation=operation,
                provider=settings.llm_provider,
                model=settings.llm_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                latency_ms=round((perf_counter() - started) * 1000),
                status=status,
                error=error,
            )
        except Exception:
            logger.warning("Unable to record LLM telemetry", exc_info=True)

    def parse_response(self, response: str, articles: list[Article]) -> list[Summary]:
        if not response or not response.strip():
            return self._fallback(articles)
        raw = response.strip()
        cleaned = _FENCE_RE.sub("", raw).strip()
        looks_like_json = raw.startswith(("{", "[", "```"))
        if looks_like_json:
            try:
                payload = json.loads(cleaned)
                items = self._validate_structured_payload(payload)
            except (ValueError, ValidationError):
                logger.warning("Invalid structured JSON summary response; using fallback")
                return self._fallback(articles)
            return self._map_items_to_summaries(items, articles)

        # Plain-text response fallback when provider ignores JSON format instructions
        return [
            Summary(
                id=str(uuid.uuid4()),
                article_id=a.id,
                summary_text=raw[:500],
                model_used=settings.llm_model,
                created_at=datetime.utcnow(),
                headline=a.title,
                key_points=[raw[:500]],
                impact=None,
                source=a.source or "Unknown",
                entities=list(getattr(a, "entities", []) or []),
            )
            for a in articles
        ]

    @staticmethod
    def _validate_structured_payload(payload: object) -> list[StructuredSummaryItem]:
        if isinstance(payload, dict):
            raw_items = payload.get("summaries") if "summaries" in payload else [payload]
        elif isinstance(payload, list):
            raw_items = payload
        else:
            raise ValueError("Unsupported JSON root type")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("No summary items in JSON payload")
        items: list[StructuredSummaryItem] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                raise ValueError("Summary item must be a JSON object")
            normalized = dict(entry)
            if isinstance(normalized.get("key_points"), list):
                normalized["key_points"] = [
                    str(p).strip() for p in normalized["key_points"] if str(p).strip()
                ]
            if isinstance(normalized.get("entities"), list):
                normalized["entities"] = [
                    str(e).strip() for e in normalized["entities"] if str(e).strip()
                ]
            items.append(StructuredSummaryItem.model_validate(normalized))
        return items

    def _map_items_to_summaries(
        self, items: list[StructuredSummaryItem], articles: list[Article]
    ) -> list[Summary]:
        by_id = {item.article_id: item for item in items if item.article_id}
        summaries: list[Summary] = []
        for idx, article in enumerate(articles):
            item = by_id.get(article.id)
            if item is None:
                item = items[idx] if idx < len(items) else items[0]
            bullets = "\n".join(f"- {point}" for point in item.key_points)
            summary_text = f"{item.headline}\n{bullets}\nImpact: {item.impact}\nSource: {item.source}"
            summaries.append(
                Summary(
                    id=str(uuid.uuid4()),
                    article_id=article.id,
                    summary_text=summary_text,
                    model_used=settings.llm_model,
                    created_at=datetime.utcnow(),
                    headline=item.headline,
                    key_points=item.key_points,
                    impact=item.impact,
                    source=item.source,
                    entities=item.entities,
                )
            )
        return summaries

    def _fallback(self, articles: list[Article]) -> list[Summary]:
        return [
            Summary(
                id=str(uuid.uuid4()),
                article_id=a.id,
                summary_text=a.title,
                model_used="fallback",
                created_at=datetime.utcnow(),
                headline=a.title,
                key_points=[a.title],
                impact="Unavailable (fallback summary)",
                source=a.source or "Unknown",
                entities=list(getattr(a, "entities", []) or []),
            )
            for a in articles
        ]
