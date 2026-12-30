from src.models.source import NewsSource

DEFAULT_SOURCES = [
    NewsSource("google-vn-tech", "Google News · Technology", "google-news://technology", "technology"),
    NewsSource("google-vn-business", "Google News · Business", "google-news://business", "business"),
    NewsSource("google-vn-world", "Google News · World", "google-news://world", "world"),
    NewsSource("google-vn-science", "Google News · Science", "google-news://science", "science"),
    NewsSource("hacker-news-frontpage", "Hacker News · Frontpage", "hacker-news://frontpage", "technology", enabled=0),
    NewsSource("reddit-technology", "Reddit · r/technology", "reddit://r/technology", "technology", enabled=0),
]
