"""Fetch and parse TechCrunch RSS using only the Python standard library."""
from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import urllib.request
import xml.etree.ElementTree as ET


FEED_URL = "https://techcrunch.com/feed/"


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        cleaned = data.strip()
        if cleaned:
            self.parts.append(cleaned)


def strip_html(value: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(value or "")
        parser.close()
        return " ".join(parser.parts).strip()
    except Exception:
        return (value or "").strip()


@dataclass(frozen=True)
class Article:
    title: str
    link: str
    summary: str
    published: str


def fetch_techcrunch(limit: int = 5, timeout: float = 20.0) -> list[Article]:
    request = urllib.request.Request(
        FEED_URL,
        headers={"User-Agent": "TechCrunchDesktopWidget/1.0 (+personal use)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()

    root = ET.fromstring(raw)
    articles: list[Article] = []
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "Untitled article").strip()
        link = (item.findtext("link") or "").strip()
        summary = strip_html(item.findtext("description") or "")
        published = (item.findtext("pubDate") or "").strip()
        articles.append(Article(title=title, link=link, summary=summary, published=published))
    return articles
