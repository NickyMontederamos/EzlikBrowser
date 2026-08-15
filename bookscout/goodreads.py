"""Goodreads cross-referencing.

Given an Amazon byline (and the book it came from) this resolves the author's
Goodreads page and reports a confidence score. Two signals decide a match:

* how close the Goodreads author name is to the Amazon byline, and
* whether the Amazon book title actually appears among that author's works.

The second signal is what separates the right "James Patterson" from a
same-named author with three self-published titles, so a name-only match is
capped below a name+title match and the caller can filter on it.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup, Tag

from .matching import best_title_match, name_similarity, normalize_name
from .models import AuthorProfile

log = logging.getLogger(__name__)

BASE = "https://www.goodreads.com"

NAME_THRESHOLD = 0.82
TITLE_THRESHOLD = 0.75

_AUTHOR_URL_RE = re.compile(r"/author/show/(\d+)")
_RATINGS_RE = re.compile(r"([\d.,]+)\s+ratings?", re.IGNORECASE)
_AVG_RE = re.compile(r"average rating\s*([\d.]+)", re.IGNORECASE)
_FOLLOWERS_RE = re.compile(r"([\d.,]+)\s+followers?", re.IGNORECASE)


def search_url(name: str) -> str:
    return f"{BASE}/search?q={quote_plus(name)}&search%5Bfield%5D=author"


def author_url(author_id: str, slug: str = "") -> str:
    tail = f".{slug}" if slug else ""
    return f"{BASE}/author/show/{author_id}{tail}"


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _to_int(text: str) -> int | None:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


# --------------------------------------------------------------------------- #
# search results
# --------------------------------------------------------------------------- #

def parse_search_results(html: str) -> list[tuple[str, str]]:
    """Return [(author name, author url)] from a Goodreads search page."""
    soup = BeautifulSoup(html, "lxml")
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for link in soup.select("a.authorName, a[href*='/author/show/']"):
        href = link.get("href") or ""
        if not _AUTHOR_URL_RE.search(href):
            continue
        url = urljoin(BASE, href.split("?")[0])
        name = _text(link)
        if not name or url in seen:
            continue
        seen.add(url)
        out.append((name, url))
    return out


def parse_search_books_by_author(html: str) -> dict[str, list[str]]:
    """Map author-page URL -> titles listed beside it in the search results.

    Lets a single search page confirm a match without opening the author page.
    """
    soup = BeautifulSoup(html, "lxml")
    mapping: dict[str, list[str]] = {}
    for row in soup.select("tr[itemtype], tr"):
        title_node = row.select_one("a.bookTitle, a[href*='/book/show/']")
        author_link = row.select_one("a.authorName, a[href*='/author/show/']")
        if not title_node or not author_link:
            continue
        href = author_link.get("href") or ""
        if not _AUTHOR_URL_RE.search(href):
            continue
        url = urljoin(BASE, href.split("?")[0])
        mapping.setdefault(url, []).append(_text(title_node))
    return mapping


def pick_author_candidate(
    html: str, byline: str, book_title: str = ""
) -> tuple[str, str, float, str]:
    """Choose the best (name, url, confidence, method) from a search page."""
    candidates = parse_search_results(html)
    if not candidates:
        return "", "", 0.0, "no-results"

    titles_by_author = parse_search_books_by_author(html)
    best: tuple[str, str, float, str] = ("", "", 0.0, "no-match")

    for name, url in candidates:
        score = name_similarity(byline, name)
        if score < NAME_THRESHOLD:
            continue
        method = "name"
        confidence = min(score, 0.8)  # a name alone is never a strong match
        if book_title:
            _, title_score = best_title_match(book_title, titles_by_author.get(url, []))
            if title_score >= TITLE_THRESHOLD:
                confidence = round(min(1.0, 0.6 * score + 0.4 * title_score + 0.15), 3)
                method = "name+title"
        if confidence > best[2]:
            best = (name, url, confidence, method)

    return best


# --------------------------------------------------------------------------- #
# author page
# --------------------------------------------------------------------------- #

def _find_labelled_link(soup: BeautifulSoup, label: str) -> str:
    """Goodreads renders author details as <div>Label</div><a href=...>.

    Walk forward from the label node to the next outbound link.
    """
    for node in soup.find_all(string=re.compile(rf"^\s*{label}\s*$", re.IGNORECASE)):
        parent = node.parent
        for hop in (parent, parent.parent if parent else None):
            if hop is None:
                continue
            link = hop.find_next("a", href=True)
            if link and link["href"].startswith("http") and "goodreads.com" not in link["href"]:
                return link["href"]
    return ""


def parse_author_page(html: str, url: str = "") -> AuthorProfile:
    soup = BeautifulSoup(html, "lxml")

    name = _text(soup.select_one("h1.authorName span[itemprop='name']")) or _text(
        soup.select_one("h1.authorName, h1[class*='authorName'], h1")
    )

    website = _find_labelled_link(soup, "Website")
    if not website:
        node = soup.select_one("a[itemprop='url'], div.dataItem a[href^='http']")
        if node and "goodreads.com" not in (node.get("href") or ""):
            website = node.get("href") or ""

    page_text = _text(soup.select_one("div.rightContainer")) or _text(soup.body)
    avg_match = _AVG_RE.search(page_text)
    ratings_match = _RATINGS_RE.search(page_text)
    followers_match = _FOLLOWERS_RE.search(page_text)

    titles = []
    for node in soup.select("a.bookTitle, a[href*='/book/show/']"):
        title = _text(node)
        if title and title not in titles:
            titles.append(title)

    author_id = ""
    id_match = _AUTHOR_URL_RE.search(url or "")
    if id_match:
        author_id = id_match.group(1)

    return AuthorProfile(
        query_name=name,
        goodreads_url=url,
        goodreads_name=name,
        goodreads_id=author_id,
        website=website.split("?")[0] if website else "",
        average_rating=float(avg_match.group(1)) if avg_match else None,
        ratings_count=_to_int(ratings_match.group(1)) if ratings_match else None,
        followers=_to_int(followers_match.group(1)) if followers_match else None,
        known_titles=titles[:40],
    )


def score_author_page(profile: AuthorProfile, byline: str, book_title: str) -> tuple[float, str]:
    """Re-score a fetched author page against the Amazon byline and title."""
    name_score = name_similarity(byline, profile.goodreads_name or profile.query_name)
    if name_score < NAME_THRESHOLD:
        return round(name_score, 3), "weak-name"
    if book_title and profile.known_titles:
        _, title_score = best_title_match(book_title, profile.known_titles)
        if title_score >= TITLE_THRESHOLD:
            return round(min(1.0, 0.6 * name_score + 0.4 * title_score + 0.15), 3), "name+title"
        return round(min(name_score, 0.7), 3), "name-only-title-mismatch"
    return round(min(name_score, 0.8), 3), "name"


def goodreads_fallback_query(name: str) -> str:
    return f'site:goodreads.com/author/show "{name}"'


def author_url_from_search_results(results, byline: str) -> str:
    """Pick a goodreads author URL out of generic web-search results."""
    normalized = normalize_name(byline)
    for result in results:
        if "goodreads.com" not in result.url or not _AUTHOR_URL_RE.search(result.url):
            continue
        # DDG titles look like "Jane Doe (Author of Book)".
        candidate = result.title.split("(")[0]
        if not normalized or name_similarity(byline, candidate) >= NAME_THRESHOLD:
            return result.url.split("?")[0]
    return ""
