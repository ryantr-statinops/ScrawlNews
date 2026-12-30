from src.models.article import Article
from src.services.intelligence import extract_entities, populate_article_entities


def test_extract_entities_finds_companies_people_and_acronyms():
    entities = extract_entities(
        "OpenAI and Microsoft partner on NASA AI research",
        "Sam Altman spoke in San Francisco about GPT-5 and EU regulations.",
    )
    assert "OpenAI" in entities
    assert "Microsoft" in entities
    assert "NASA" in entities
    assert "Sam Altman" in entities
    assert "GPT-5" in entities or "GPT" in entities


def test_extract_entities_deduplicates_and_filters_generic_words():
    entities = extract_entities(
        "The Report: Apple announces Apple Silicon update today",
        "Monday briefing on Apple and Google Cloud.",
    )
    lowered = [e.lower() for e in entities]
    assert lowered.count("apple") == 1
    assert "the" not in lowered
    assert "monday" not in lowered
    assert "report" not in lowered


def test_populate_article_entities_preserves_existing():
    articles = [
        Article(id="1", url="https://a.test/1", title="Nvidia releases Blackwell GPU"),
        Article(
            id="2",
            url="https://a.test/2",
            title="Nvidia releases Blackwell GPU",
            entities=["CustomEntity"],
        ),
    ]
    populate_article_entities(articles)
    assert "Nvidia" in articles[0].entities
    assert articles[1].entities == ["CustomEntity"]
