"""Thin DuckDuckGo HTML-endpoint wrapper.

Used as a fallback when a site's own search is walled, and to find an author's
official homepage. The HTML endpoint returns plain markup with no JS or API key,
which keeps this dependency-free — but it is also easy to rate-limit yourself
out of, so every caller goes through the shared throttle in Fetcher.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote_plus, urlparse

from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

SEARCH_URL = "https://html.duckduckgo.com/html/?q={query}"


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""

    @property
    def domain(self) -> str:
        return urlparse(self.url).netloc.lower().removeprefix("www.")


def search_url(query: str) -> str:
    return SEARCH_URL.format(query=quote_plus(query))


def _unwrap(href: str) -> str:
    """DuckDuckGo proxies results through /l/?uddg=<encoded>."""
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        return target or ""
    return href


def parse_results(html: str, limit: int = 10) -> list[SearchResult]:
    soup = BeautifulSoup(html, "lxml")
    results: list[SearchResult] = []
    for node in soup.select("div.result, div.web-result, article[data-testid='result']"):
        link = node.select_one("a.result__a, a[data-testid='result-title-a'], h2 a")
        if not link:
            continue
        url = _unwrap(link.get("href") or "")
        if not url.startswith("http"):
            continue
        snippet_node = node.select_one(".result__snippet, [data-result='snippet']")
        results.append(
            SearchResult(
                title=" ".join(link.get_text(" ", strip=True).split()),
                url=url,
                snippet=" ".join(snippet_node.get_text(" ", strip=True).split())
                if snippet_node
                else "",
            )
        )
        if len(results) >= limit:
            break

    if not results:
        # Layout fallback: any outbound anchor that is not DDG chrome.
        for link in soup.select("a[href]"):
            url = _unwrap(link.get("href") or "")
            if url.startswith("http") and "duckduckgo.com" not in url:
                results.append(
                    SearchResult(title=" ".join(link.get_text(" ", strip=True).split()), url=url)
                )
            if len(results) >= limit:
                break
    return results


_BLOCK_RE = re.compile(r"anomaly|unusual traffic|blocked", re.IGNORECASE)


def looks_rate_limited(html: str) -> bool:
    return bool(_BLOCK_RE.search(html[:2000]))
