"""Data structures passed between the scrape, enrich and export stages."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Book:
    """One row of an Amazon bestseller list."""

    list_rank: int
    title: str
    author: str
    genre: str
    genre_node: str
    marketplace: str
    asin: str = ""
    product_url: str = ""
    amazon_author_url: str = ""
    rating: float | None = None
    review_count: int | None = None
    price: str = ""
    binding: str = ""
    # Populated only when --fetch-bsr walks the product page.
    amazon_bsr: int | None = None
    bsr_category: str = ""
    scraped_at: str = field(default_factory=_utc_now)

    @property
    def key(self) -> str:
        return self.asin or f"{self.title}|{self.author}"


@dataclass
class AuthorProfile:
    """What we learned about the author from Goodreads."""

    query_name: str
    goodreads_url: str = ""
    goodreads_name: str = ""
    goodreads_id: str = ""
    website: str = ""
    average_rating: float | None = None
    ratings_count: int | None = None
    followers: int | None = None
    known_titles: list[str] = field(default_factory=list)
    confidence: float = 0.0
    match_method: str = "none"
    notes: str = ""

    @property
    def found(self) -> bool:
        return bool(self.goodreads_url)


@dataclass
class Contact:
    """A single best contact route for the author, plus what else we saw."""

    link: str = ""
    kind: str = "none"  # email | contact_page | site | social | goodreads | none
    source: str = ""  # which page the link was found on
    email: str = ""
    author_site: str = ""
    socials: list[str] = field(default_factory=list)


@dataclass
class Lead:
    """Fully enriched row — one per bestselling book."""

    book: Book
    author: AuthorProfile
    contact: Contact
    demand_score: float = 0.0
    est_units_per_day: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        out.update({f"book_{k}": v for k, v in asdict(self.book).items()})
        out.update({f"author_{k}": v for k, v in asdict(self.author).items()})
        out.update({f"contact_{k}": v for k, v in asdict(self.contact).items()})
        out["demand_score"] = self.demand_score
        out["est_units_per_day"] = self.est_units_per_day
        return out
