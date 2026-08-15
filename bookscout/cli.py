"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date
from pathlib import Path

from . import genres as genre_catalog
from . import scraper, writer
from .ranking import DEFAULT_ALPHA, DEFAULT_K, ProxyParams
from .scraper import RunConfig

LOG_FORMAT = "%(asctime)s  %(levelname)-7s %(name)s: %(message)s"

EPILOG = """\
examples:
  bookscout --genre romance --limit 50 --out romance.csv
  bookscout --genre science-fiction-fantasy --limit 100 --fetch-bsr -v
  bookscout --genre 18 --marketplace co.uk --delay 3
  bookscout --list-genres
  bookscout --discover-genres --marketplace de
  bookscout --genre romance --no-enrich          # list only, no cross-referencing
  bookscout --parse-file saved.html --genre romance   # offline selector check

Be considerate: the defaults (2s delay, 2 workers, 6h cache) are already gentle,
and scraping Amazon/Goodreads may conflict with their terms of service. Check
what applies to you before pointing this at a live site, and use the contact
data for individual, relevant outreach — not bulk mail.
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bookscout",
        description=(
            "Crawl an Amazon bestseller genre list, cross-reference each author "
            "against Goodreads and their own site, and export a contact CSV."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    target = parser.add_argument_group("target")
    target.add_argument("--genre", help="catalog slug (e.g. romance) or raw browse-node id")
    target.add_argument("--url", default="", help="full bestseller URL, overrides --genre lookup")
    target.add_argument("--marketplace", default="com", help="com, co.uk, de, ... (default: com)")
    target.add_argument("--limit", type=int, default=50, help="books to collect (default: 50)")
    target.add_argument("--list-genres", action="store_true", help="print the local catalog and exit")
    target.add_argument(
        "--discover-genres",
        action="store_true",
        help="read live browse nodes off Amazon's bestseller sidebar and exit",
    )
    target.add_argument(
        "--parse-file",
        default="",
        help="parse a saved bestseller HTML file instead of fetching (offline)",
    )

    enrich = parser.add_argument_group("cross-referencing")
    enrich.add_argument("--no-enrich", action="store_true", help="skip Goodreads and site lookups")
    enrich.add_argument("--no-goodreads", action="store_true", help="skip Goodreads only")
    enrich.add_argument("--no-site", action="store_true", help="skip author-site/contact discovery")
    enrich.add_argument(
        "--fetch-bsr",
        action="store_true",
        help="open each product page for the true Best Sellers Rank (1 extra request/book)",
    )
    enrich.add_argument(
        "--min-confidence",
        type=float,
        default=0.0,
        help="drop rows whose Goodreads match scores below this (0-1, default: 0 = keep all)",
    )

    output = parser.add_argument_group("output")
    output.add_argument("--out", default="", help="CSV path (default: leads_<genre>_<date>.csv)")
    output.add_argument("--json", dest="json_out", default="", help="also write full JSON here")
    output.add_argument(
        "--minimal",
        action="store_true",
        help="emit only name, book, genre, sales rank proxy, contact link",
    )

    politeness = parser.add_argument_group("politeness & network")
    politeness.add_argument("--delay", type=float, default=2.0, help="per-host delay (default: 2.0s)")
    politeness.add_argument("--jitter", type=float, default=0.75, help="random extra delay (default: 0.75s)")
    politeness.add_argument("--concurrency", type=int, default=2, help="parallel authors (default: 2)")
    politeness.add_argument("--timeout", type=float, default=30.0, help="page timeout seconds (default: 30)")
    politeness.add_argument("--retries", type=int, default=2, help="retries per URL (default: 2)")
    politeness.add_argument(
        "--robots",
        choices=("respect", "warn", "ignore"),
        default="warn",
        help="robots.txt handling (default: warn = log and continue)",
    )
    politeness.add_argument("--headful", action="store_true", help="show the browser window")
    politeness.add_argument(
        "--browser-path",
        default="",
        help="use an existing Chrome/Chromium binary (or set BOOKSCOUT_CHROMIUM)",
    )
    politeness.add_argument("--locale", default="en-US", help="browser locale (default: en-US)")
    politeness.add_argument(
        "--storage-state",
        default="",
        help="cookie jar file; solve a captcha once with --headful and reuse it",
    )

    cache = parser.add_argument_group("cache")
    cache.add_argument("--cache-dir", default=".cache", help="HTML cache directory (default: .cache)")
    cache.add_argument("--no-cache", action="store_true", help="disable the HTML cache")
    cache.add_argument("--refresh", action="store_true", help="ignore cached pages but rewrite them")
    cache.add_argument("--cache-ttl", type=int, default=6 * 60 * 60, help="cache TTL seconds (default: 21600)")

    proxy = parser.add_argument_group("sales proxy")
    proxy.add_argument("--proxy-k", type=float, default=DEFAULT_K, help=f"power-law K (default: {DEFAULT_K})")
    proxy.add_argument(
        "--proxy-alpha", type=float, default=DEFAULT_ALPHA, help=f"power-law alpha (default: {DEFAULT_ALPHA})"
    )

    parser.add_argument("-v", "--verbose", action="count", default=0, help="-v info, -vv debug")
    parser.add_argument("-q", "--quiet", action="store_true", help="errors only")
    return parser


def configure_logging(verbose: int, quiet: bool) -> None:
    level = logging.WARNING
    if quiet:
        level = logging.ERROR
    elif verbose == 1:
        level = logging.INFO
    elif verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt="%H:%M:%S", stream=sys.stderr)


def default_output(genre: str) -> str:
    return f"leads_{genre}_{date.today().isoformat()}.csv"


def config_from_args(args: argparse.Namespace, genre_label: str, node: str) -> RunConfig:
    return RunConfig(
        genre=genre_label,
        node=node,
        marketplace=args.marketplace,
        limit=max(1, args.limit),
        url=args.url,
        enrich=not args.no_enrich,
        use_goodreads=not args.no_goodreads,
        find_site=not args.no_site,
        fetch_bsr=args.fetch_bsr,
        min_confidence=args.min_confidence,
        delay=args.delay,
        jitter=args.jitter,
        concurrency=args.concurrency,
        timeout_ms=int(args.timeout * 1000),
        retries=args.retries,
        headless=not args.headful,
        robots=args.robots,
        locale=args.locale,
        browser_path=args.browser_path or None,
        cache_dir=None if args.no_cache else args.cache_dir,
        cache_ttl=args.cache_ttl,
        use_cache=not args.no_cache,
        refresh=args.refresh,
        storage_state=args.storage_state or None,
        proxy_params=ProxyParams(k=args.proxy_k, alpha=args.proxy_alpha),
    )


def _resolve_target(args: argparse.Namespace) -> tuple[str, str]:
    if args.url and not args.genre:
        return "custom", ""
    if not args.genre:
        raise SystemExit("error: --genre is required (or use --url / --list-genres)")
    return genre_catalog.resolve(args.genre)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.verbose, args.quiet)

    if args.list_genres:
        print(genre_catalog.format_catalog())
        return 0

    if args.discover_genres:
        found = asyncio.run(
            scraper.discover_genres(args.marketplace, genre_catalog.catalog_root())
        )
        if not found:
            print("could not read the category sidebar (blocked, or layout changed)", file=sys.stderr)
            return 2
        width = max(len(s) for s in found)
        for slug, node in sorted(found.items()):
            print(f"{slug.ljust(width)}  {node}")
        return 0

    try:
        genre_label, node = _resolve_target(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    config = config_from_args(args, genre_label, node)

    if args.parse_file:
        books = scraper.parse_local_file(args.parse_file, genre_label, node, args.marketplace)
        leads = asyncio.run(_leads_offline(books, config))
    else:
        leads = asyncio.run(scraper.run(config))

    if config.min_confidence > 0:
        before = len(leads)
        leads = [lead for lead in leads if lead.author.confidence >= config.min_confidence]
        logging.getLogger(__name__).info(
            "confidence filter kept %d/%d rows", len(leads), before
        )

    if not leads:
        print(
            "No rows produced. Common causes: a bot wall (retry with --headful "
            "--storage-state cookies.json), a wrong browse node (--discover-genres), "
            "or an Amazon layout change (--parse-file a saved page with -vv to debug).",
            file=sys.stderr,
        )
        return 1

    out_path = Path(args.out or default_output(genre_label))
    writer.write_csv(out_path, leads, minimal=args.minimal)
    if args.json_out:
        writer.write_json(args.json_out, leads)

    print(writer.summarize(leads))
    print(f"csv: {out_path}")
    return 0


async def _leads_offline(books, config: RunConfig):
    """--parse-file path: parse locally, then enrich only if enabled."""
    if not config.enrich:
        return await scraper.build_leads(None, books, config)  # type: ignore[arg-type]
    async with scraper.make_fetcher(config) as fetcher:
        return await scraper.build_leads(fetcher, books, config)


def run() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(run())
