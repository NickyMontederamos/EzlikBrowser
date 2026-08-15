"""Cross-reference stage: byline -> Goodreads author -> own site -> contact link."""

from __future__ import annotations

import asyncio
import logging

from . import authorsite, goodreads, websearch
from .fetcher import Fetcher
from .matching import is_person_name, normalize_name, split_byline
from .models import AuthorProfile, Book, Contact

log = logging.getLogger(__name__)


class Enricher:
    """Resolves an author once and reuses the result for their other books."""

    def __init__(
        self,
        fetcher: Fetcher,
        *,
        use_goodreads: bool = True,
        find_site: bool = True,
        min_confidence: float = 0.0,
        max_site_pages: int = 2,
    ) -> None:
        self.fetcher = fetcher
        self.use_goodreads = use_goodreads
        self.find_site = find_site
        self.min_confidence = min_confidence
        self.max_site_pages = max_site_pages
        self._cache: dict[str, tuple[AuthorProfile, Contact]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------------ #

    async def enrich(self, book: Book) -> tuple[AuthorProfile, Contact]:
        byline = split_byline(book.author)
        primary = byline[0] if byline else book.author
        if not is_person_name(primary):
            return (
                AuthorProfile(query_name=book.author, notes="byline is not a resolvable person"),
                Contact(),
            )

        key = normalize_name(primary)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._cache:
                profile, contact = self._cache[key]
                return profile, contact
            profile = await self._resolve_goodreads(primary, book.title)
            contact = await self._resolve_contact(primary, profile)
            self._cache[key] = (profile, contact)
            return profile, contact

    # ------------------------------------------------------------------ #

    async def _resolve_goodreads(self, name: str, book_title: str) -> AuthorProfile:
        profile = AuthorProfile(query_name=name)
        if not self.use_goodreads:
            profile.notes = "goodreads lookup disabled"
            return profile

        url, confidence, method = "", 0.0, "none"

        page = await self.fetcher.try_get(
            goodreads.search_url(name), wait_selector="table.tableList, a.authorName"
        )
        if page and page.ok:
            _, url, confidence, method = goodreads.pick_author_candidate(
                page.html, name, book_title
            )

        if not url:
            # Goodreads search is the most aggressively walled page on the site;
            # a general web search usually still exposes the author URL.
            search = await self.fetcher.try_get(
                websearch.search_url(goodreads.goodreads_fallback_query(name))
            )
            if search and search.ok:
                results = websearch.parse_results(search.html)
                url = goodreads.author_url_from_search_results(results, name)
                if url:
                    method, confidence = "websearch", 0.6

        if not url:
            profile.notes = "no goodreads author page found"
            return profile

        author_page = await self.fetcher.try_get(url, wait_selector="h1")
        if author_page and author_page.ok:
            profile = goodreads.parse_author_page(author_page.html, url)
            profile.query_name = name
            confidence, method = goodreads.score_author_page(profile, name, book_title)
        else:
            profile.goodreads_url = url
            profile.notes = "author page unreachable; match from search only"

        profile.confidence = confidence
        profile.match_method = method
        if confidence < self.min_confidence:
            profile.notes = (
                f"{profile.notes + '; ' if profile.notes else ''}"
                f"confidence {confidence} below --min-confidence {self.min_confidence}"
            ).strip()
        return profile

    # ------------------------------------------------------------------ #

    async def _resolve_contact(self, name: str, profile: AuthorProfile) -> Contact:
        contact = Contact()
        if profile.goodreads_url:
            contact.link = profile.goodreads_url
            contact.kind = "goodreads"
            contact.source = "goodreads"

        if not self.find_site:
            return contact

        site = authorsite.normalize_site(profile.website)
        if site and (authorsite.is_aggregator(site) or authorsite.is_social(site)):
            if authorsite.is_social(site):
                contact.socials.append(site)
            site = ""

        if not site:
            search = await self.fetcher.try_get(
                websearch.search_url(authorsite.site_search_query(name))
            )
            if search and search.ok:
                results = websearch.parse_results(search.html)
                site, score = authorsite.pick_author_site(results, name)
                if site:
                    log.debug("author site for %s: %s (score %.2f)", name, site, score)
                else:
                    for result in results:
                        if authorsite.is_social(result.url):
                            contact.socials.append(result.url)
                    contact.socials = contact.socials[:4]

        if not site:
            if contact.socials and contact.kind in ("none", "goodreads"):
                # A public social profile beats nothing, but rank it below Goodreads.
                if contact.kind == "none":
                    contact.link, contact.kind, contact.source = (
                        contact.socials[0],
                        "social",
                        "websearch",
                    )
            return contact

        contact.author_site = site
        if contact.kind in ("none", "goodreads"):
            contact.link, contact.kind, contact.source = site, "site", site

        home = await self.fetcher.try_get(site)
        if not (home and home.ok):
            return contact

        contact.socials = (contact.socials + authorsite.extract_socials(home.html, site))[:6]

        email = authorsite.best_email(authorsite.extract_emails(home.html), site)
        if email:
            contact.email = email
            contact.link, contact.kind, contact.source = f"mailto:{email}", "email", site
            return contact

        candidates = authorsite.find_contact_links(home.html, site)
        for url, kind in candidates[: self.max_site_pages]:
            if kind == "email":
                email = url[7:]
                contact.email = email
                contact.link, contact.kind, contact.source = url, "email", site
                return contact
            page = await self.fetcher.try_get(url)
            if not (page and page.ok):
                continue
            email = authorsite.best_email(authorsite.extract_emails(page.html), site)
            if email:
                contact.email = email
                contact.link, contact.kind, contact.source = f"mailto:{email}", "email", url
                return contact
            if authorsite.has_contact_form(page.html):
                contact.link, contact.kind, contact.source = url, "contact_page", url
                return contact
            if contact.kind in ("site", "goodreads", "none"):
                contact.link, contact.kind, contact.source = url, kind, url

        return contact
