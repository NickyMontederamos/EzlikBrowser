"""Amazon bestseller list parsing.

Amazon's class names are generated and churn every few months, so nothing here
depends on a single selector. Each field is extracted by walking a list of
candidate selectors from most specific to most generic, with a structural or
regex fallback underneath. When the grid markup changes shape entirely there is
a last-resort parser that reads the embedded ``data-client-recs-list`` JSON,
which has outlived several redesigns.
"""

from __future__ import annotations

import json
import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .models import Book

log = logging.getLogger(__name__)

MARKETPLACES = {
    "com": "www.amazon.com",
    "co.uk": "www.amazon.co.uk",
    "ca": "www.amazon.ca",
    "com.au": "www.amazon.com.au",
    "de": "www.amazon.de",
    "fr": "www.amazon.fr",
    "es": "www.amazon.es",
    "it": "www.amazon.it",
    "nl": "www.amazon.nl",
    "in": "www.amazon.in",
    "co.jp": "www.amazon.co.jp",
    "com.br": "www.amazon.com.br",
    "com.mx": "www.amazon.com.mx",
}

PAGE_SIZE = 50  # Amazon serves 50 bestsellers per page, 100 total

BINDINGS = {
    "kindle edition", "hardcover", "paperback", "audible audiobook",
    "board book", "mass market paperback", "audio cd", "spiral-bound",
    "library binding", "audiobook", "ebook", "broché", "gebundene ausgabe",
}

ITEM_SELECTORS = (
    "div#gridItemRoot",
    "div.zg-grid-general-faceout",
    "div[data-testid='grid-item']",
    "li.zg-item-immersion",
    "div.zg-item-immersion",
)

TITLE_SELECTORS = (
    "div[class*='line-clamp']",
    "span.zg-text-center-align + div",
    "div.p13n-sc-truncate",
    "a.a-link-normal > span > div",
    "div.zg-text-center-align img[alt]",
)

_ASIN_RE = re.compile(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})")
_RATING_RE = re.compile(r"([\d.,]+)\s*(?:out of|von|sur|su|de)\s*5")
_COUNT_RE = re.compile(r"([\d.,]+)")
_BSR_RE = re.compile(
    r"#\s*([\d.,]+)\s+in\s+([A-Za-z][^(#\n\r]*?)(?:\s*\(|\s*#|\s*$)",
    re.IGNORECASE,
)


def marketplace_host(marketplace: str) -> str:
    key = marketplace.lower().lstrip(".")
    if key.startswith("amazon."):
        key = key[len("amazon."):]
    if key in MARKETPLACES:
        return MARKETPLACES[key]
    if "." in key or key.startswith("www."):  # allow a raw host
        return key if key.startswith("www.") else f"www.amazon.{key}"
    raise ValueError(
        f"unknown marketplace {marketplace!r}; known: {', '.join(sorted(MARKETPLACES))}"
    )


def bestseller_url(node: str, marketplace: str = "com", page: int = 1) -> str:
    """Build a bestseller list URL for a browse node."""
    host = marketplace_host(marketplace)
    page = max(1, page)
    return f"https://{host}/gp/bestsellers/books/{node}/?ie=UTF8&pg={page}"


def pages_needed(limit: int) -> int:
    return max(1, -(-limit // PAGE_SIZE))


# --------------------------------------------------------------------------- #
# small DOM helpers
# --------------------------------------------------------------------------- #

def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _first_text(root: Tag, selectors: tuple[str, ...]) -> str:
    for selector in selectors:
        found = root.select_one(selector)
        if found is None:
            continue
        value = _text(found)
        if not value and found.name == "img":
            value = (found.get("alt") or "").strip()
        if value:
            return value
    return ""


def _to_int(text: str) -> int | None:
    match = _COUNT_RE.search(text or "")
    if not match:
        return None
    digits = re.sub(r"[^\d]", "", match.group(1))
    return int(digits) if digits else None


def _to_float(text: str) -> float | None:
    match = _RATING_RE.search(text or "")
    if not match:
        return None
    raw = match.group(1).replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def _absolute(host: str, href: str) -> str:
    """Absolute, de-tracked URL. Amazon appends a '/ref=...' path segment to
    every internal link; dropping it keeps the CSV readable and stable."""
    if not href:
        return ""
    url = href if href.startswith("http") else urljoin(f"https://{host}", href)
    url = url.split("?")[0].split("#")[0]
    return re.sub(r"/ref=[^/]*/?.*$", "", url)


# --------------------------------------------------------------------------- #
# field extraction
# --------------------------------------------------------------------------- #

def _extract_rank(item: Tag, fallback: int) -> int:
    for selector in ("span.zg-bdg-text", "span.zg-badge-text", "span[class*='badge']"):
        badge = item.select_one(selector)
        if badge:
            value = _to_int(_text(badge))
            if value:
                return value
    return fallback


def _extract_title(item: Tag) -> str:
    title = _first_text(item, TITLE_SELECTORS)
    if title:
        return title
    # Structural fallback: the product link's own accessible name.
    link = item.select_one("a.a-link-normal[href*='/dp/'], a[href*='/dp/']")
    if link:
        for attr in ("title", "aria-label"):
            value = (link.get(attr) or "").strip()
            if value:
                return value
        img = link.select_one("img[alt]")
        if img and img.get("alt"):
            return img["alt"].strip()
        value = _text(link)
        if value:
            return value
    return ""


def _row_is_metadata(row: Tag) -> bool:
    """True for rows holding stars, review counts or prices rather than a byline."""
    if row.select_one("i[class*='a-icon-star'], .a-icon-alt, [class*='p13n-sc-price']"):
        return True
    text = _text(row)
    if not text:
        return True
    if _RATING_RE.search(text):
        return True
    # A row that is only a currency amount or a bare number.
    return bool(re.fullmatch(r"[\s\d.,]+", text)) or bool(
        re.fullmatch(r"[^\w]*[\d.,]+[^\w]*", text)
    )


def _extract_author(item: Tag) -> tuple[str, str, str]:
    """Return (author byline, amazon author URL, binding)."""
    binding = ""
    author = ""
    author_url = ""

    linked = item.select_one(
        "a.a-size-small.a-link-child, a[href*='/e/B'], a[href*='/stores/author/'], "
        "a[href*='field-author']"
    )
    if linked:
        candidate = _text(linked)
        if candidate and candidate.lower() not in BINDINGS:
            author = candidate
            author_url = linked.get("href") or ""

    for row in item.select("div.a-row, span.a-size-small, div[class*='a-row']"):
        text = _text(row)
        low = text.lower()
        if low in BINDINGS:
            binding = text
            continue
        if author or _row_is_metadata(row):
            continue
        if len(text) > 120:  # a truncated title, not a byline
            continue
        author = text

    if author.lower().startswith("by "):
        author = author[3:].strip()
    return author, author_url, binding


def _extract_reviews(item: Tag) -> tuple[float | None, int | None]:
    rating = _to_float(_first_text(item, ("span.a-icon-alt", "i[class*='a-icon-star'] span")))
    count = None
    for selector in (
        "div.a-icon-row span.a-size-small",
        "a[href*='#customerReviews'] span",
        "span[class*='a-size-small'][aria-label]",
        "div.a-icon-row a",
    ):
        node = item.select_one(selector)
        if node is None:
            continue
        text = _text(node) or (node.get("aria-label") or "")
        if _RATING_RE.search(text):
            continue
        value = _to_int(text)
        if value:
            count = value
            break
    return rating, count


def _extract_price(item: Tag) -> str:
    return _first_text(
        item,
        ("span[class*='p13n-sc-price']", "span.a-price span.a-offscreen", "span.a-color-price"),
    )


# --------------------------------------------------------------------------- #
# list parsing
# --------------------------------------------------------------------------- #

def _find_items(soup: BeautifulSoup) -> list[Tag]:
    for selector in ITEM_SELECTORS:
        items = soup.select(selector)
        if items:
            log.debug("matched %d faceouts with %r", len(items), selector)
            return items
    return []


def parse_bestsellers(
    html: str,
    genre: str,
    node: str,
    marketplace: str = "com",
    page: int = 1,
) -> list[Book]:
    """Parse one bestseller list page into Book rows."""
    host = marketplace_host(marketplace)
    soup = BeautifulSoup(html, "lxml")
    items = _find_items(soup)
    rank_base = (max(1, page) - 1) * PAGE_SIZE

    books: list[Book] = []
    seen: set[str] = set()

    for index, item in enumerate(items, start=1):
        title = _extract_title(item)
        link = item.select_one("a.a-link-normal[href*='/dp/'], a[href*='/dp/'], a[href*='/gp/product/']")
        href = link.get("href") if link else ""
        asin_match = _ASIN_RE.search(href or "")
        asin = asin_match.group(1) if asin_match else ""
        if not title and not asin:
            continue
        if asin and asin in seen:
            continue
        seen.add(asin or f"idx{index}")

        author, author_href, binding = _extract_author(item)
        rating, review_count = _extract_reviews(item)

        books.append(
            Book(
                list_rank=_extract_rank(item, rank_base + index),
                title=title,
                author=author,
                genre=genre,
                genre_node=str(node),
                marketplace=marketplace,
                asin=asin,
                product_url=_absolute(host, href or ""),
                amazon_author_url=_absolute(host, author_href),
                rating=rating,
                review_count=review_count,
                price=_extract_price(item),
                binding=binding,
            )
        )

    if not books:
        books = _parse_from_recs_json(soup, genre, node, marketplace, rank_base, host)

    books.sort(key=lambda b: b.list_rank)
    return books


def _parse_from_recs_json(
    soup: BeautifulSoup,
    genre: str,
    node: str,
    marketplace: str,
    rank_base: int,
    host: str,
) -> list[Book]:
    """Last-resort parser reading the ASIN list Amazon embeds for its own JS.

    Yields rank + ASIN + product URL only; titles and authors stay empty, which
    is still enough for the caller to fall back to product-page lookups.
    """
    holder = soup.select_one("[data-client-recs-list]")
    if not holder:
        return []
    try:
        payload = json.loads(holder["data-client-recs-list"])
    except (KeyError, ValueError, TypeError):
        return []

    books: list[Book] = []
    for index, entry in enumerate(payload, start=1):
        asin = (entry or {}).get("id") or ""
        if not asin:
            continue
        books.append(
            Book(
                list_rank=rank_base + index,
                title="",
                author="",
                genre=genre,
                genre_node=str(node),
                marketplace=marketplace,
                asin=asin,
                product_url=f"https://{host}/dp/{asin}",
            )
        )
    if books:
        log.warning(
            "bestseller grid markup not recognised; recovered %d ASINs from the "
            "embedded recs JSON (titles/authors unavailable)",
            len(books),
        )
    return books


# --------------------------------------------------------------------------- #
# product page (optional --fetch-bsr)
# --------------------------------------------------------------------------- #

def parse_product_bsr(html: str) -> tuple[int | None, str]:
    """Pull the overall Best Sellers Rank off a product detail page.

    Returns (rank, category). Amazon lists several ranks; the first is the
    broad-store rank, which is the one worth keeping.
    """
    soup = BeautifulSoup(html, "lxml")
    containers = [
        soup.select_one("#detailBulletsWrapper_feature_div"),
        soup.select_one("#productDetails_detailBullets_sections1"),
        soup.select_one("#SalesRank"),
        soup.select_one("#detailBullets_feature_div"),
    ]
    blobs = [_text(c) for c in containers if c is not None]
    blobs.append(_text(soup.body) if soup.body else "")

    for blob in blobs:
        if not blob or "best sellers rank" not in blob.lower():
            continue
        tail = blob[blob.lower().index("best sellers rank"):]
        match = _BSR_RE.search(tail)
        if match:
            digits = re.sub(r"[^\d]", "", match.group(1))
            if digits:
                return int(digits), match.group(2).strip(" ,.")
    return None, ""


def parse_product_author(html: str) -> tuple[str, str]:
    """Author name + Amazon author page from a product detail page."""
    soup = BeautifulSoup(html, "lxml")
    link = soup.select_one("#bylineInfo a.contributorNameID, #bylineInfo a[href*='/e/B']")
    if link:
        return _text(link), (link.get("href") or "")
    byline = soup.select_one("#bylineInfo")
    if byline:
        text = _text(byline)
        text = re.sub(r"\(Author\)|\(Auteur\)", "", text).strip()
        return text, ""
    return "", ""


# --------------------------------------------------------------------------- #
# genre discovery
# --------------------------------------------------------------------------- #

def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug


def discover_genres(html: str) -> dict[str, str]:
    """Read the category sidebar of a bestseller page into {slug: node_id}.

    This is the source of truth for browse-node IDs — genres.json is only a
    convenience copy and can drift or be plain wrong on non-US marketplaces.
    """
    soup = BeautifulSoup(html, "lxml")
    found: dict[str, str] = {}
    for link in soup.select("a[href*='/zgbs/'], a[href*='/gp/bestsellers/'], a[href*='/Best-Sellers']"):
        href = link.get("href") or ""
        match = re.search(r"/(?:zgbs|bestsellers)/[^/]+/(\d+)", href)
        if not match:
            continue
        name = _text(link)
        if not name or len(name) > 60:
            continue
        slug = _slugify(name)
        if slug:
            found.setdefault(slug, match.group(1))
    return found
