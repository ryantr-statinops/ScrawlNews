from src.models.article import Article
from src.services.intelligence import deduplicate_similar_stories, select_primary_articles


def test_deduplicate_similar_stories_clusters_cross_source_matches():
    articles = [
        Article(
            id="art-1",
            url="https://vnexpress.net/openai-launches-new-model",
            title="OpenAI launches GPT-5 flagship model for developers",
            source="VnExpress",
            content="OpenAI announced GPT-5 with faster reasoning and lower API cost.",
        ),
        Article(
            id="art-2",
            url="https://techcrunch.com/openai-gpt5-developers",
            title="OpenAI launches GPT-5 flagship model for global developers",
            source="TechCrunch",
            content="OpenAI announced GPT-5 today with faster reasoning.",
        ),
        Article(
            id="art-3",
            url="https://bbc.com/climate-summit-2026",
            title="Global climate summit opens in Geneva with new targets",
            source="BBC",
            content="Delegates gathered in Geneva to discuss emissions.",
        ),
    ]

    result = deduplicate_similar_stories(articles)
    assert result[0].cluster_id == "cluster-art-1"
    assert result[0].duplicate_of is None
    assert result[1].cluster_id == "cluster-art-1"
    assert result[1].duplicate_of == "art-1"
    assert result[2].cluster_id is None
    assert result[2].duplicate_of is None

    primary = select_primary_articles(result)
    assert [a.id for a in primary] == ["art-1", "art-3"]


def test_deduplicate_similar_stories_handles_single_and_distinct():
    single = [Article(id="only", url="https://a.test/1", title="Single story")]
    assert deduplicate_similar_stories(single)[0].cluster_id is None

    distinct = [
        Article(id="d1", url="https://a.test/1", title="Apple unveils new MacBook Pro"),
        Article(id="d2", url="https://b.test/2", title="Vietnam exports surge in Q4"),
    ]
    deduplicate_similar_stories(distinct)
    assert all(a.cluster_id is None and a.duplicate_of is None for a in distinct)
