from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import APIConnectionError

from src.models.summary import Summary
from src.services.synthesizer import SynthesizerService


@pytest.mark.asyncio
async def test_summarize_empty_list():
    service = SynthesizerService()
    result = await service.execute([])
    assert result == []


@pytest.mark.asyncio
async def test_summarize_batch(mock_openai, sample_articles):
    mock_openai.chat.completions.create = AsyncMock(
        return_value=MagicMock(choices=[MagicMock(message=MagicMock(content="Summary text"))])
    )
    service = SynthesizerService()
    service.client = mock_openai
    result = await service.execute(sample_articles)
    assert len(result) == len(sample_articles)
    assert all(isinstance(s, Summary) for s in result)
    assert all(s.summary_text == "Summary text" and s.model_used != "fallback" for s in result)


@pytest.mark.asyncio
async def test_llm_error_fallback(mock_openai, sample_articles):
    mock_openai.chat.completions.create = AsyncMock(
        side_effect=APIConnectionError(request=httpx.Request("POST", "https://example.test"))
    )
    service = SynthesizerService()
    service.client = mock_openai
    result = await service.execute(sample_articles)
    assert len(result) == len(sample_articles)
    assert all(s.model_used == "fallback" for s in result)


@pytest.mark.asyncio
async def test_build_prompt(sample_articles):
    service = SynthesizerService()
    prompt = service.build_prompt(sample_articles)
    assert "news summarizer" in prompt
    assert sample_articles[0].title in prompt


@pytest.mark.asyncio
async def test_call_llm(mock_openai):
    from unittest.mock import MagicMock

    mock_openai.chat.completions.create = AsyncMock(
        return_value=MagicMock(choices=[MagicMock(message=MagicMock(content="Test response"))])
    )
    service = SynthesizerService()
    service.client = mock_openai
    result = await service.call_llm("test prompt")
    assert result == "Test response"


@pytest.mark.asyncio
async def test_no_client_fallback(sample_articles):
    service = SynthesizerService()
    service.client = None
    result = await service.execute(sample_articles)
    assert len(result) == len(sample_articles)
    assert all(s.summary_text == a.title for s, a in zip(result, sample_articles))


@pytest.mark.asyncio
async def test_close_releases_llm_client(mock_openai):
    mock_openai.close = AsyncMock()
    service = SynthesizerService()
    service.client = mock_openai

    await service.close()

    mock_openai.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_structured_json_summary_fenced(mock_openai, sample_articles):
    import json

    payload = {
        "summaries": [
            {
                "article_id": a.id,
                "headline": f"Tin chính: {a.title}",
                "key_points": ["Điểm 1", "Điểm 2"],
                "impact": "Tác động đáng kể đến thị trường.",
                "source": a.source or "VnExpress",
                "entities": ["OpenAI", "Python"],
            }
            for a in sample_articles
        ]
    }
    mock_openai.chat.completions.create = AsyncMock(
        return_value=MagicMock(
            choices=[MagicMock(message=MagicMock(content=f"```json\n{json.dumps(payload)}\n```"))],
            usage=None,
        )
    )
    service = SynthesizerService()
    service.client = mock_openai
    result = await service.execute(sample_articles)

    assert len(result) == len(sample_articles)
    first = result[0]
    assert first.headline == f"Tin chính: {sample_articles[0].title}"
    assert first.key_points == ["Điểm 1", "Điểm 2"]
    assert first.impact == "Tác động đáng kể đến thị trường."
    assert first.entities == ["OpenAI", "Python"]
    assert "Điểm 1" in first.summary_text
    assert first.model_used != "fallback"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_content",
    [
        "{not-valid-json",
        '{"summaries": [{"headline": "Only headline"}]}',
        '{"summaries": [{"headline": "H", "key_points": [], "impact": "I", "source": "S"}]}',
        "   ",
    ],
)
async def test_invalid_structured_json_falls_back(mock_openai, sample_articles, bad_content):
    mock_openai.chat.completions.create = AsyncMock(
        return_value=MagicMock(
            choices=[MagicMock(message=MagicMock(content=bad_content))],
            usage=None,
        )
    )
    service = SynthesizerService()
    service.client = mock_openai
    result = await service.execute(sample_articles)

    assert len(result) == len(sample_articles)
    assert all(s.model_used == "fallback" for s in result)
    assert all(s.headline == a.title for s, a in zip(result, sample_articles))


def test_build_prompt_includes_non_opted_out_feedback_only(temp_db, sample_articles, monkeypatch):
    from src.models.feedback import ArticleFeedback
    from src.repositories.article_repo import ArticleRepository
    from src.repositories.feedback_repo import FeedbackRepository

    db_url = f"sqlite:///{temp_db}"
    monkeypatch.setattr("src.services.synthesizer.settings.database_url", db_url)
    article_repo = ArticleRepository(db_url)
    for article in sample_articles:
        article_repo.save(article)

    feedback_repo = FeedbackRepository(db_url)
    feedback_repo.save(
        ArticleFeedback(id="f1", article_id=sample_articles[0].id, rating=1, opt_out=False)
    )
    feedback_repo.save(
        ArticleFeedback(id="f2", article_id=sample_articles[1].id, rating=-1, opt_out=True)
    )

    prompt = SynthesizerService().build_prompt(sample_articles)
    assert f"Preferred topics/style: {sample_articles[0].title}" in prompt
    assert f"Avoid style of: {sample_articles[1].title}" not in prompt
