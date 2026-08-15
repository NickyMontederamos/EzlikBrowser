"""Run orchestration: crawl the list, optionally fetch BSR, enrich, score."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path

from . import amazon
from .cache import HtmlCache
from .enrich import Enricher
from .fetcher import Fetcher, RobotsPolicy, Throttle
from .models import Book, Lead
from .ranking import ProxyParams, demand_score, estimate_units_per_day

log = logging.getLogger(__name__)


@dataclass
class RunConfig:
    genre: str
    node: str
    marketplace: str = "com"
    limit: int = 50
    url: str = ""

    enrich: bool = True
    use_goodreads: bool = True
    find_site: bool = True
    fetch_bsr: bool = False
    min_confidence: float = 0.0

    delay: float = 2.0
    jitter: float = 0.75
    concurrency: int = 2
    timeout_ms: int = 30_000
    retries: int = 2
    headless: bool = True
    robots: str = "warn"
    locale: str = "en-US"
    browser_path: str | None = None

    cache_dir: str | None = ".cache"
    cache_ttl: int = 6 * 60 * 60
    use_cache: bool = True
    refresh: bool = False
    storage_state: str | None = None

    proxy_params: ProxyParams = field(default_factory=ProxyParams)


def make_fetcher(config: RunConfig) -> Fetcher:
    return Fetcher(
        cache=HtmlCache(
            root=config.cache_dir,
            ttl_seconds=config.cache_ttl,
            enabled=config.use_cache,
            refresh=config.refresh,
        ),
        throttle=Throttle(delay=config.delay, jitter=config.jitter),
        robots=RobotsPolicy(mode=config.robots),
        headless=config.headless,
        timeout_ms=config.timeout_ms,
        locale=config.locale,
        storage_state=config.storage_state,
        retries=config.retries,
        browser_path=config.browser_path,
    )


async def crawl_bestsellers(fetcher: Fetcher, config: RunConfig) -> list[Book]:
    """Walk the genre's bestseller pages until `limit` books are collected."""
    books: list[Book] = []
    seen: set[str] = set()

    for page_no in range(1, amazon.pages_needed(config.limit) + 1):
        if config.url:
            url = config.url if page_no == 1 else f"{config.url}{'&' if '?' in config.url else '?'}pg={page_no}"
        else:
            url = amazon.bestseller_url(config.node, config.marketplace, page_no)

        log.info("fetching bestsellers page %d: %s", page_no, url)
        page = await fetcher.try_get(url, wait_selector="#gridItemRoot, .zg-grid-general-faceout")
        if not (page and page.ok):
            log.warning("bestseller page %d unavailable; stopping crawl", page_no)
            break

        parsed = amazon.parse_bestsellers(
            page.html, config.genre, config.node, config.marketplace, page_no
        )
        if not parsed:
            log.warning("no items parsed from page %d — Amazon's layout may have changed", page_no)
            break

        for book in parsed:
            if book.key in seen:
                continue
            seen.add(book.key)
            books.append(book)

        log.info("page %d -> %d books (running total %d)", page_no, len(parsed), len(books))
        if len(books) >= config.limit:
            break

    return books[: config.limit]


async def attach_bsr(fetcher: Fetcher, books: list[Book], concurrency: int = 2) -> None:
    """Visit each product page for the real Best Sellers Rank (one request each)."""
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(book: Book) -> None:
        if not book.product_url:
            return
        async with semaphore:
            page = await fetcher.try_get(book.product_url, wait_selector="#productTitle")
        if not (page and page.ok):
            return
        rank, category = amazon.parse_product_bsr(page.html)
        book.amazon_bsr, book.bsr_category = rank, category
        if not book.author:
            author, author_url = amazon.parse_product_author(page.html)
            book.author = author or book.author
            book.amazon_author_url = book.amazon_author_url or author_url

    await asyncio.gather(*(one(b) for b in books))


async def build_leads(fetcher: Fetcher, books: list[Book], config: RunConfig) -> list[Lead]:
    leads: list[Lead] = []
    list_size = max(len(books), 1)

    if config.enrich:
        enricher = Enricher(
            fetcher,
            use_goodreads=config.use_goodreads,
            find_site=config.find_site,
            min_confidence=config.min_confidence,
        )
        semaphore = asyncio.Semaphore(max(1, config.concurrency))

        async def one(book: Book) -> Lead:
            async with semaphore:
                profile, contact = await enricher.enrich(book)
            return _assemble(book, profile, contact, list_size, config)

        # Enrichment is per-author and cached, so ordering is only cosmetic;
        # gather keeps the input order for the CSV.
        leads = list(await asyncio.gather(*(one(b) for b in books)))
    else:
        from .models import AuthorProfile, Contact

        leads = [
            _assemble(b, AuthorProfile(query_name=b.author), Contact(), list_size, config)
            for b in books
        ]

    return leads


def _assemble(book: Book, profile, contact, list_size: int, config: RunConfig) -> Lead:
    return Lead(
        book=book,
        author=profile,
        contact=contact,
        demand_score=demand_score(
            book.list_rank, book.review_count, book.rating, list_size=list_size
        ),
        est_units_per_day=estimate_units_per_day(book.amazon_bsr, config.proxy_params),
    )


async def run(config: RunConfig) -> list[Lead]:
    async with make_fetcher(config) as fetcher:
        books = await crawl_bestsellers(fetcher, config)
        if not books:
            return []
        log.info("collected %d books", len(books))

        if config.fetch_bsr:
            log.info("fetching product pages for real Best Sellers Rank...")
            await attach_bsr(fetcher, books, config.concurrency)

        leads = await build_leads(fetcher, books, config)
        log.info("fetch stats: %s", fetcher.stats)
        return leads


async def discover_genres(marketplace: str = "com", root: str = "283155") -> dict[str, str]:
    config = RunConfig(genre="_discover", node=root, marketplace=marketplace, limit=1)
    async with make_fetcher(config) as fetcher:
        page = await fetcher.try_get(amazon.bestseller_url(root, marketplace, 1))
        if not (page and page.ok):
            return {}
        return amazon.discover_genres(page.html)


def parse_local_file(path: str | Path, genre: str, node: str, marketplace: str = "com") -> list[Book]:
    """Parse a saved bestseller page — useful offline and for selector debugging."""
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    return amazon.parse_bestsellers(html, genre, node, marketplace, page=1)
