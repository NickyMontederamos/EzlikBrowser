"""End-to-end run against fixture pages, with the network stubbed out.

The fake fetcher stands in for Playwright and serves the same fixtures the unit
tests use, so the whole chain — parse -> Goodreads match -> author site ->
contact -> CSV — is exercised without touching a live site.
"""

import asyncio
import csv

from bookscout import scraper, writer
from bookscout.enrich import Enricher
from bookscout.fetcher import Page
from bookscout.models import Book
from bookscout.scraper import RunConfig

from conftest import load


class FakeFetcher:
    """Routes URLs to fixtures and records every request."""

    def __init__(self, routes: dict[str, str] | None = None) -> None:
        self.requests: list[str] = []
        self.stats: dict[str, int] = {}
        self.routes = routes or {}

    def _resolve(self, url: str) -> str | None:
        for fragment, fixture in self.routes.items():
            if fragment in url:
                return fixture
        if "duckduckgo.com" in url:
            return "ddg_results.html"
        if "goodreads.com/search" in url:
            return "goodreads_search.html"
        if "goodreads.com/author/show" in url:
            return "goodreads_author.html"
        if "janedoebooks.com/contact" in url:
            return "author_contact.html"
        if "janedoebooks.com" in url:
            return "author_home.html"
        if "/gp/bestsellers/" in url:
            return "amazon_bestsellers.html"
        if "/dp/" in url:
            return "amazon_product.html"
        return None

    async def try_get(self, url: str, **_kwargs) -> Page | None:
        self.requests.append(url)
        fixture = self._resolve(url)
        if fixture is None:
            return None
        return Page(url=url, html=load(fixture), status=200)

    async def get(self, url: str, **kwargs) -> Page:
        page = await self.try_get(url, **kwargs)
        if page is None:
            raise RuntimeError(f"no fixture for {url}")
        return page

    def count(self, fragment: str) -> int:
        return sum(1 for url in self.requests if fragment in url)


def _book(title="The Silent Orchard: A Novel", author="Jane Doe", rank=1) -> Book:
    return Book(
        list_rank=rank,
        title=title,
        author=author,
        genre="romance",
        genre_node="23",
        marketplace="com",
        asin=f"ASIN{rank:06d}",
        product_url=f"https://www.amazon.com/dp/ASIN{rank:06d}",
    )


def test_enricher_resolves_goodreads_then_site_then_email():
    fetcher = FakeFetcher()
    enricher = Enricher(fetcher)
    profile, contact = asyncio.run(enricher.enrich(_book()))

    assert profile.goodreads_url.endswith("987654.Jane_Doe")
    assert profile.match_method == "name+title"
    assert profile.confidence > 0.9
    assert contact.author_site == "https://www.janedoebooks.com"
    assert contact.kind == "email"
    # The author's own domain wins over the agent address on the same page.
    assert contact.link == "mailto:jane@janedoebooks.com"
    assert "https://x.com/janedoewrites" in contact.socials


def test_author_lookup_is_cached_across_their_books():
    fetcher = FakeFetcher()
    enricher = Enricher(fetcher)

    async def two_books():
        await enricher.enrich(_book(rank=1))
        await enricher.enrich(_book(title="Winter Harbor", rank=7))

    asyncio.run(two_books())
    assert fetcher.count("goodreads.com/search") == 1
    assert fetcher.count("janedoebooks.com") <= 2


def test_concurrent_books_by_one_author_only_look_them_up_once():
    fetcher = FakeFetcher()
    enricher = Enricher(fetcher)

    async def together():
        await asyncio.gather(
            enricher.enrich(_book(rank=1)),
            enricher.enrich(_book(title="Winter Harbor", rank=7)),
            enricher.enrich(_book(title="The Glass Hour", rank=9)),
        )

    asyncio.run(together())
    assert fetcher.count("goodreads.com/search") == 1


def test_placeholder_byline_is_not_looked_up():
    fetcher = FakeFetcher()
    enricher = Enricher(fetcher)
    profile, contact = asyncio.run(enricher.enrich(_book(author="Various")))

    assert fetcher.requests == []
    assert not profile.found
    assert "not a resolvable person" in profile.notes
    assert contact.link == ""


def test_goodreads_disabled_still_finds_a_site_and_contact():
    fetcher = FakeFetcher()
    enricher = Enricher(fetcher, use_goodreads=False)
    profile, contact = asyncio.run(enricher.enrich(_book()))

    assert not profile.found
    assert profile.notes == "goodreads lookup disabled"
    assert contact.kind == "email"
    assert fetcher.count("goodreads.com/search") == 0


def test_falls_back_to_goodreads_link_when_no_site_is_found():
    class NoWebsiteAnywhere(FakeFetcher):
        """Goodreads lists no website, and the web search surfaces none either."""

        async def try_get(self, url, **kwargs):
            page = await super().try_get(url, **kwargs)
            if page and "goodreads.com/author/show" in url:
                page.html = page.html.replace(
                    "https://www.janedoebooks.com/?ref=goodreads",
                    "https://www.goodreads.com/author/show/987654.Jane_Doe",
                )
            if page and "duckduckgo.com" in url:
                page.html = "<html><body>no results</body></html>"
            return page

    fetcher = NoWebsiteAnywhere()
    profile, contact = asyncio.run(Enricher(fetcher).enrich(_book()))

    assert profile.found
    assert profile.website == ""
    # Row is kept: the Goodreads profile is a real, usable contact route.
    assert contact.kind == "goodreads"
    assert contact.link.endswith("987654.Jane_Doe")


def test_unreachable_author_site_degrades_gracefully():
    class NoSite(FakeFetcher):
        def _resolve(self, url):
            if "janedoebooks.com" in url:
                return None
            return super()._resolve(url)

    fetcher = NoSite()
    _, contact = asyncio.run(Enricher(fetcher).enrich(_book()))
    assert contact.author_site == "https://www.janedoebooks.com"
    assert contact.link  # still points somewhere usable
    assert contact.kind in ("site", "goodreads")


def test_full_run_produces_a_csv(tmp_path):
    fetcher = FakeFetcher()
    config = RunConfig(genre="romance", node="23", limit=10, delay=0)

    async def go():
        books = await scraper.crawl_bestsellers(fetcher, config)
        return books, await scraper.build_leads(fetcher, books, config)

    books, leads = asyncio.run(go())
    assert len(books) == 4
    assert len(leads) == 4

    out = writer.write_csv(tmp_path / "leads.csv", leads)
    with out.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))

    assert rows[0]["author_name"] == "Jane Doe"
    assert rows[0]["book_title"] == "The Silent Orchard: A Novel"
    assert rows[0]["genre"] == "romance"
    assert rows[0]["sales_rank_proxy"] == "1"
    assert rows[0]["contact_link"] == "mailto:jane@janedoebooks.com"
    assert float(rows[0]["demand_score"]) > 0
    # 'Various' still yields a row — the book data is real even with no author.
    assert rows[3]["author_name"] == "Various"
    assert rows[3]["contact_link"] == ""


def test_crawl_stops_at_the_limit():
    fetcher = FakeFetcher()
    config = RunConfig(genre="romance", node="23", limit=2, delay=0)
    books = asyncio.run(scraper.crawl_bestsellers(fetcher, config))
    assert len(books) == 2


def test_no_enrich_run_skips_all_lookups():
    fetcher = FakeFetcher()
    config = RunConfig(genre="romance", node="23", limit=10, delay=0, enrich=False)

    async def go():
        books = await scraper.crawl_bestsellers(fetcher, config)
        return await scraper.build_leads(fetcher, books, config)

    leads = asyncio.run(go())
    assert len(leads) == 4
    assert all(lead.contact.link == "" for lead in leads)
    assert fetcher.count("goodreads.com") == 0


def test_attach_bsr_fills_rank_and_units():
    fetcher = FakeFetcher()
    books = [_book()]
    asyncio.run(scraper.attach_bsr(fetcher, books))
    assert books[0].amazon_bsr == 142

    config = RunConfig(genre="romance", node="23", enrich=False)
    leads = asyncio.run(scraper.build_leads(fetcher, books, config))
    assert leads[0].est_units_per_day is not None
    assert leads[0].est_units_per_day > 0


def test_unreachable_first_page_yields_nothing():
    class Dead(FakeFetcher):
        def _resolve(self, url):
            return None

    config = RunConfig(genre="romance", node="23", delay=0)
    assert asyncio.run(scraper.crawl_bestsellers(Dead(), config)) == []
