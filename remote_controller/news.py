"""Headline scraping (CNA real-time news) and optional LINE push notifications."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

NEWS_URL = "https://www.cna.com.tw/list/aall.aspx"
LINE_MESSAGE_LIMIT = 4500
CACHE_SECONDS = 300


@dataclass
class Headline:
    title: str
    url: str


def parse_headlines(html: str, limit: int = 20) -> list[Headline]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    seen, items = set(), []
    for a in soup.select("a[data-menutext]"):
        title = (a.get("data-menutext") or "").strip()
        href = a.get("href") or ""
        if not title or title in seen:
            continue
        seen.add(title)
        url = href if href.startswith("http") else f"https://www.cna.com.tw{href}"
        items.append(Headline(title, url))
        if len(items) >= limit:
            break
    return items


class NewsService:
    def __init__(self, fetch=None):
        self._fetch = fetch or self._http_get
        self._cache: tuple[float, list[Headline]] | None = None

    @staticmethod
    def _http_get(url: str) -> str:
        import requests

        resp = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 (remote-controller)"})
        resp.raise_for_status()
        return resp.text

    def headlines(self, limit: int = 20) -> list[Headline]:
        now = time.time()
        if self._cache and now - self._cache[0] < CACHE_SECONDS:
            return self._cache[1][:limit]
        items = parse_headlines(self._fetch(NEWS_URL), limit=50)
        self._cache = (now, items)
        return items[:limit]


def format_for_line(headlines: list[Headline]) -> str:
    text = ""
    for i, h in enumerate(headlines, 1):
        entry = f"{i}. {h.title}\n{h.url}\n\n"
        if len(text) + len(entry) > LINE_MESSAGE_LIMIT:
            break
        text += entry
    return text.strip()


class LineNotifier:
    """Optional: only active when LINE_CHANNEL_ACCESS_TOKEN and LINE_USER_ID are set."""

    def __init__(self, token: str | None = None, user_id: str | None = None):
        self.token = token or os.environ.get("LINE_CHANNEL_ACCESS_TOKEN")
        self.user_id = user_id or os.environ.get("LINE_USER_ID")
        self._api = None

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.user_id)

    def push(self, text: str) -> None:
        if not self.enabled:
            raise RuntimeError("LINE is not configured")
        if self._api is None:
            from linebot import LineBotApi

            self._api = LineBotApi(self.token)
        from linebot.models import TextSendMessage

        self._api.push_message(self.user_id, TextSendMessage(text=text[:LINE_MESSAGE_LIMIT]))
