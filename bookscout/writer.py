"""CSV / JSON export.

The five columns the tool exists to produce come first and always carry the
same names, so downstream sheets and imports keep working when the extra
diagnostic columns change.
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

from .models import Lead

log = logging.getLogger(__name__)

CORE_FIELDS = ["author_name", "book_title", "genre", "sales_rank_proxy", "contact_link"]

EXTRA_FIELDS = [
    "contact_kind",
    "contact_email",
    "author_site",
    "goodreads_url",
    "goodreads_name",
    "match_confidence",
    "match_method",
    "demand_score",
    "amazon_bsr",
    "est_units_per_day",
    "rating",
    "review_count",
    "socials",
    "asin",
    "binding",
    "price",
    "product_url",
    "amazon_author_url",
    "marketplace",
    "genre_node",
    "scraped_at",
    "notes",
]


def lead_to_row(lead: Lead) -> dict[str, object]:
    book, author, contact = lead.book, lead.author, lead.contact
    return {
        "author_name": book.author,
        "book_title": book.title,
        "genre": book.genre,
        "sales_rank_proxy": book.list_rank,
        "contact_link": contact.link,
        "contact_kind": contact.kind,
        "contact_email": contact.email,
        "author_site": contact.author_site,
        "goodreads_url": author.goodreads_url,
        "goodreads_name": author.goodreads_name,
        "match_confidence": author.confidence,
        "match_method": author.match_method,
        "demand_score": lead.demand_score,
        "amazon_bsr": book.amazon_bsr if book.amazon_bsr is not None else "",
        "est_units_per_day": lead.est_units_per_day if lead.est_units_per_day is not None else "",
        "rating": book.rating if book.rating is not None else "",
        "review_count": book.review_count if book.review_count is not None else "",
        "socials": " | ".join(contact.socials),
        "asin": book.asin,
        "binding": book.binding,
        "price": book.price,
        "product_url": book.product_url,
        "amazon_author_url": book.amazon_author_url,
        "marketplace": book.marketplace,
        "genre_node": book.genre_node,
        "scraped_at": book.scraped_at,
        "notes": author.notes,
    }


def build_rows(leads: list[Lead], minimal: bool = False) -> list[dict[str, object]]:
    fields = CORE_FIELDS if minimal else CORE_FIELDS + EXTRA_FIELDS
    return [{k: lead_to_row(lead).get(k, "") for k in fields} for lead in leads]


def write_csv(path: str | Path, leads: list[Lead], minimal: bool = False) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = CORE_FIELDS if minimal else CORE_FIELDS + EXTRA_FIELDS
    # utf-8-sig so Excel opens accented author names correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(build_rows(leads, minimal))
    log.info("wrote %d rows -> %s", len(leads), path)
    return path


def write_json(path: str | Path, leads: list[Lead]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [lead.to_dict() for lead in leads]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("wrote %d records -> %s", len(leads), path)
    return path


def summarize(leads: list[Lead]) -> str:
    if not leads:
        return "no rows"
    kinds: dict[str, int] = {}
    for lead in leads:
        kinds[lead.contact.kind] = kinds.get(lead.contact.kind, 0) + 1
    matched = sum(1 for lead in leads if lead.author.found)
    direct = sum(1 for lead in leads if lead.contact.kind in ("email", "contact_page"))
    breakdown = ", ".join(f"{k}={v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]))
    return (
        f"{len(leads)} books | {matched} authors matched on Goodreads | "
        f"{direct} with a direct contact route | contact kinds: {breakdown}"
    )
