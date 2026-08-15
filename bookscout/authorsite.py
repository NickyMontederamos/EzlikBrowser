"""Find an author's own site and the best way to contact them.

Priority order for the ``contact_link`` column, best first:

1. a ``mailto:`` address published on their site,
2. a contact/booking page (usually a form),
3. an about/press page that carries contact details,
4. the site root,
5. a social profile,
6. their Goodreads page (always available once the author matched).

Everything here reads only pages the author published publicly; nothing
guesses addresses or probes for them.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .matching import normalize_name

log = logging.getLogger(__name__)

# Retail, catalogue and reference sites — never an "official author site".
AGGREGATOR_DOMAINS = {
    "amazon.com", "amazon.co.uk", "amazon.ca", "amazon.de", "amazon.com.au",
    "goodreads.com", "wikipedia.org", "wikidata.org", "imdb.com", "google.com",
    "barnesandnoble.com", "bookshop.org", "kobo.com", "audible.com", "apple.com",
    "books.google.com", "fantasticfiction.com", "bookseriesinorder.com",
    "reddit.com", "quora.com", "pinterest.com", "medium.com", "substack.com",
    "librarything.com", "abebooks.com", "thriftbooks.com", "waterstones.com",
    "target.com", "walmart.com", "ebay.com", "scribd.com", "everand.com",
}

SOCIAL_DOMAINS = {
    "twitter.com", "x.com", "facebook.com", "instagram.com", "threads.net",
    "tiktok.com", "linkedin.com", "youtube.com", "bsky.app", "mastodon.social",
    "patreon.com", "tumblr.com",
}

CONTACT_KEYWORDS = (
    "contact", "get-in-touch", "getintouch", "connect", "reach-me", "email",
    "booking", "speaking", "appearances", "press", "media", "publicity",
    "kontakt", "contacto", "contatto",
)
SECONDARY_KEYWORDS = ("about", "bio", "newsletter", "subscribe", "work-with-me")

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]{2,}\b")
# 'jane (at) example (dot) com' and friends.
OBFUSCATED_RE = re.compile(
    r"\b([\w.+-]+)\s*(?:\(|\[|\{)?\s*(?:at|@)\s*(?:\)|\]|\})?\s*"
    r"([\w-]+)\s*(?:\(|\[|\{)?\s*(?:dot|\.)\s*(?:\)|\]|\})?\s*([a-z]{2,10})\b",
    re.IGNORECASE,
)
JUNK_EMAIL_HINTS = ("example.com", "yourdomain", "sentry.io", "wixpress", "@2x", ".png", ".jpg")


def domain_of(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def is_aggregator(url: str) -> bool:
    domain = domain_of(url)
    return any(domain == d or domain.endswith("." + d) for d in AGGREGATOR_DOMAINS)


def is_social(url: str) -> bool:
    domain = domain_of(url)
    return any(domain == d or domain.endswith("." + d) for d in SOCIAL_DOMAINS)


def normalize_site(url: str, force_root: bool = False) -> str:
    """One canonical spelling for a site URL, so the two sources agree.

    Goodreads hands back 'https://site.com/?ref=goodreads' while search results
    hand back deep links; both must reduce to the same string or the same author
    looks like two. Deep paths are kept unless force_root — some authors only
    have a page on a shared/publisher site.
    """
    if not url:
        return ""
    parts = urlparse(url)
    if not parts.scheme.startswith("http") or not parts.netloc:
        return ""
    root = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    return root if force_root or not path else root + path


def site_search_query(name: str) -> str:
    return f'"{name}" author official website'


def score_site_candidate(url: str, title: str, name: str) -> float:
    """How likely a search result is the author's own site."""
    if not url.startswith("http") or is_aggregator(url) or is_social(url):
        return 0.0
    domain = domain_of(url)
    tokens = [t for t in normalize_name(name).split() if len(t) > 2]
    if not tokens:
        return 0.0
    bare = re.sub(r"[^a-z0-9]", "", domain.split(".")[0])

    score = 0.0
    matched = sum(1 for t in tokens if t in bare)
    if matched == len(tokens):
        score += 0.7  # janedoe.com
    elif matched:
        score += 0.35  # janedoebooks.com / doe.com
    if any(word in domain for word in ("book", "author", "writer", "novel")):
        score += 0.1
    lowered = (title or "").lower()
    if all(t in lowered for t in tokens):
        score += 0.15
    if any(word in lowered for word in ("official", "author", "home", "books")):
        score += 0.05
    # Deep links are less likely to be the homepage of an author site.
    if urlparse(url).path.strip("/").count("/") >= 2:
        score -= 0.1
    return round(min(score, 1.0), 3)


def pick_author_site(results, name: str, threshold: float = 0.45) -> tuple[str, float]:
    """Best (url, score) official-site guess from web-search results."""
    best, best_score = "", 0.0
    for result in results:
        score = score_site_candidate(result.url, result.title, name)
        if score > best_score:
            best, best_score = result.url, score
    if best_score < threshold:
        return "", best_score
    # A search hit may be any page on the site; the root is what we crawl.
    return normalize_site(best, force_root=True), best_score


def _clean_email(email: str) -> str:
    return email.strip(" .,;:<>()[]").lower()


def extract_emails(html_or_text: str) -> list[str]:
    """Published addresses, including lightly obfuscated ones."""
    found: list[str] = []
    for raw in EMAIL_RE.findall(html_or_text or ""):
        email = _clean_email(raw)
        if any(hint in email for hint in JUNK_EMAIL_HINTS):
            continue
        if email not in found:
            found.append(email)
    for user, domain, tld in OBFUSCATED_RE.findall(html_or_text or ""):
        email = _clean_email(f"{user}@{domain}.{tld}")
        if any(hint in email for hint in JUNK_EMAIL_HINTS):
            continue
        if email not in found:
            found.append(email)
    return found


GENERIC_MAILBOXES = ("info", "hello", "contact", "admin", "office", "enquiries", "mail")


def best_email(emails: list[str], site: str = "") -> str:
    """Pick the most useful published address.

    An address on the author's own domain beats one belonging to their agent or
    publisher, and a named mailbox beats a generic 'info@'.
    """
    if not emails:
        return ""
    site_domain = domain_of(site)
    if site_domain:
        on_domain = [e for e in emails if e.split("@")[-1].endswith(site_domain)]
        if on_domain:
            named = [e for e in on_domain if e.split("@")[0] not in GENERIC_MAILBOXES]
            return (named or on_domain)[0]
    named = [e for e in emails if e.split("@")[0] not in GENERIC_MAILBOXES]
    return (named or emails)[0]


def extract_socials(html: str, base_url: str = "") -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    out: list[str] = []
    for link in soup.select("a[href]"):
        url = urljoin(base_url, link["href"])
        if is_social(url) and url not in out:
            out.append(url.split("?")[0])
    return out[:6]


def find_contact_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """Ranked [(url, kind)] contact candidates found on a page."""
    soup = BeautifulSoup(html, "lxml")
    primary: list[tuple[str, str]] = []
    secondary: list[tuple[str, str]] = []
    seen: set[str] = set()

    for link in soup.select("a[href]"):
        href = (link.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "tel:")):
            continue
        if href.lower().startswith("mailto:"):
            email = _clean_email(href[7:].split("?")[0])
            if email and "@" in email and not any(h in email for h in JUNK_EMAIL_HINTS):
                candidate = (f"mailto:{email}", "email")
                if candidate[0] not in seen:
                    seen.add(candidate[0])
                    primary.insert(0, candidate)
            continue

        url = urljoin(base_url, href).split("#")[0]
        if url in seen or domain_of(url) != domain_of(base_url):
            continue
        haystack = f"{url.lower()} {link.get_text(' ', strip=True).lower()}"
        if any(word in haystack for word in CONTACT_KEYWORDS):
            seen.add(url)
            primary.append((url, "contact_page"))
        elif any(word in haystack for word in SECONDARY_KEYWORDS):
            seen.add(url)
            secondary.append((url, "about_page"))

    return primary + secondary


def has_contact_form(html: str) -> bool:
    soup = BeautifulSoup(html, "lxml")
    for form in soup.select("form"):
        if form.select_one("input[type='email'], textarea"):
            return True
    return False
