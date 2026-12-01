"""News of a week from Tavily, for the reports. A result is a headline, its address, its day and where it was printed.

Tavily answers market pages instead of news unless the search says `topic=news`, and a query with the word for
"share price" brings quote pages. Both were learned in MyFin.
"""
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from .. import external
from ..brokers.base import KST

URL = "https://api.tavily.com/search"
# Results Tavily itself scores below this are about something else.
MIN_SCORE = 0.2
SNIPPET = 400


class NewsError(Exception):
    """code is key_refused, service_busy (the plan's searches are used up) or service_unavailable."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


def day_of(text: object) -> date | None:
    """Tavily writes the day as RFC 2822. A day that can not be read stays unknown: it is never taken to be today."""
    try:
        return parsedate_to_datetime(str(text)).astimezone(KST).date()
    except (TypeError, ValueError):
        return None


def search(key: str, query: str, start: date, end: date, limit: int = 5) -> list[dict]:
    """News printed from `start` to `end` for the query, best first."""
    body = {"query": query, "topic": "news", "search_depth": "basic", "max_results": limit, "start_date": start.isoformat(), "end_date": (end + timedelta(days=1)).isoformat()}
    try:
        with httpx.Client(transport=external.transport, timeout=30) as client:
            response = client.post(URL, headers={"Authorization": "Bearer " + key}, json=body)
        data = response.json() if response.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as error:
        raise NewsError("service_unavailable", type(error).__name__) from None
    if response.status_code in (401, 403):
        raise NewsError("key_refused", f"HTTP {response.status_code}")
    if response.status_code in (429, 432, 433):
        raise NewsError("service_busy", f"HTTP {response.status_code}")
    if response.status_code != 200:
        raise NewsError("service_unavailable", f"HTTP {response.status_code}")
    found = []
    for row in data.get("results") or []:
        url, title, day = str(row.get("url", "")).strip(), " ".join(str(row.get("title", "")).split()), day_of(row.get("published_date"))
        if not url.startswith("http") or not title or float(row.get("score") or 0) < MIN_SCORE or (day and not start - timedelta(days=1) <= day <= end + timedelta(days=1)):
            continue
        found.append({"title": title[:200], "url": url, "date": day, "source": (urlsplit(url).hostname or "").removeprefix("www."), "snippet": " ".join(str(row.get("content", "")).split())[:SNIPPET]})
    return found[:limit]
