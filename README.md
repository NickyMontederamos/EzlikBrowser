# bookscout

Crawl a genre's Amazon bestseller list, cross-reference each author against
Goodreads and their own website, and export a CSV of leads.

```
author_name , book_title , genre , sales_rank_proxy , contact_link
```

Built with **Playwright** (a real browser, because both sites gate plain HTTP
clients and render part of their markup client-side) and **BeautifulSoup** for
parsing.

---

## Install

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

Already have Chrome or Chromium on the machine? Skip the download and point at it:

```bash
export BOOKSCOUT_CHROMIUM=/path/to/chrome     # or pass --browser-path
```

## Quickstart

```bash
# 50 romance bestsellers, enriched, to romance.csv
python -m bookscout --genre romance --limit 50 --out romance.csv

# the full top 100, with the real Best Sellers Rank from each product page
python -m bookscout --genre science-fiction-fantasy --limit 100 --fetch-bsr -v

# just the five core columns
python -m bookscout --genre mystery-thriller-suspense --minimal

# what genres are available?
python -m bookscout --list-genres
python -m bookscout --discover-genres --marketplace co.uk
```

Output looks like:

```
author_name,book_title,genre,sales_rank_proxy,contact_link,contact_kind,...
Jane Doe,The Silent Orchard: A Novel,romance,1,mailto:jane@janedoebooks.com,email,...
```

## How it works

```
bestseller list page ──► amazon.py      rank, title, byline, ASIN, rating, reviews
        │
        ▼
   byline ───────────► goodreads.py    search → author page → confidence score
        │                              (name match + does the book appear in
        │                               their works?)
        ▼
 author website ─────► authorsite.py   homepage → /contact → mailto / form
        │
        ▼
     leads ──────────► writer.py       CSV / JSON
```

| module | job |
| --- | --- |
| `fetcher.py` | shared browser, per-host throttle, robots policy, retries, bot-wall detection |
| `cache.py` | on-disk HTML cache (6h TTL) so repeat runs cost no traffic |
| `amazon.py` | bestseller + product page parsing, browse-node discovery |
| `goodreads.py` | author resolution and match confidence |
| `authorsite.py` | official-site detection and contact extraction |
| `matching.py` | name/title fuzzy matching |
| `ranking.py` | sales proxies and the demand score |
| `enrich.py` | per-author orchestration, with caching across their books |
| `scraper.py` / `cli.py` | run orchestration and flags |

## The "sales rank proxy", precisely

Amazon publishes no unit sales, so everything here is an estimate. Three
separate columns, not interchangeable:

| column | what it is |
| --- | --- |
| `sales_rank_proxy` | the book's **position in the genre list** (1..N). Always present. Relative to the genre, not the whole store. |
| `amazon_bsr` | the **real overall Best Sellers Rank** from the product page. Only with `--fetch-bsr` (one extra request per book). |
| `est_units_per_day` | power-law estimate `K · rank^-α`, computed **only** from `amazon_bsr` — never from the list rank, since a genre's #1 and the store's #1 are different worlds. |
| `demand_score` | 0-100 blend of list position (60%), review volume (30%), rating (10%). Useful for sorting; the weights are a judgement call, not a fitted model. |

The default curve (`K=21700, α=0.867`) is fitted through two commonly cited
reference points — BSR 100 ≈ 400 units/day, BSR 100,000 ≈ 1 unit/day. Treat it
as an order-of-magnitude hint. It is too generous at the very top of the store,
where the real curve is steeper. Override with `--proxy-k` / `--proxy-alpha`.

## Match confidence

`match_confidence` (0-1) and `match_method` say how much to trust the
cross-reference:

| method | meaning | typical |
| --- | --- | --- |
| `name+title` | name matches **and** the Amazon book appears among their Goodreads works | 0.9+ |
| `name` | name matches, no title corroboration | ≤ 0.8 |
| `websearch` | author page found via web search only | 0.6 |
| `name-only-title-mismatch` | name matches but none of their books do | ≤ 0.7 |

Surnames are compared **exactly** (after de-accenting and de-punctuating), not
fuzzily. Character similarity rates *Patterson*/*Peterson* at 0.94 and
*Connelly*/*Donnelly* at 0.85 — different authors that a fuzzy surname would
happily merge. Given names stay fuzzy, so `J. K. Rowling`, `JK Rowling` and
`Joanne Kathleen Rowling` all match. Filter with `--min-confidence 0.85` when
you would rather have fewer rows than wrong ones.

## Politeness and legality

Defaults are already gentle: 2s per-host delay plus jitter, 2 workers, images
and fonts blocked, 6-hour cache, and one author lookup reused across all their
books.

`--robots` has three modes: `respect` (skip disallowed URLs), `warn` (default —
log loudly and continue), `ignore` (say nothing). The default is deliberately
loud-but-permissive: silently ignoring robots.txt is wrong, and silently
refusing to run is useless against sites whose robots.txt blanket-disallows
crawlers. Which one is appropriate is your call, so it is a flag.

Two things worth deciding before you point this at a live site:

- **Terms of service.** Scraping Amazon and Goodreads may conflict with theirs.
  Check what applies to you. Amazon's Product Advertising API is the sanctioned
  route for product data if you qualify for it.
- **What the contact column is for.** These are addresses authors published for
  people to use — individual, relevant outreach. Bulk mailing a scraped list is
  a different activity, and in many jurisdictions (GDPR, CAN-SPAM, PECR) a
  regulated one. Honour opt-outs.

## Troubleshooting

| symptom | fix |
| --- | --- |
| "No rows produced" / bot wall | `--headful --storage-state cookies.json`, solve the challenge once, rerun headless — the cookie jar is reused |
| Rows with empty titles/authors | Amazon changed the grid markup; the ASIN-only fallback kicked in. Save the page and debug with `--parse-file page.html -vv` |
| Wrong or empty genre | `--discover-genres --marketplace <mkt>` prints live browse nodes; `genres.json` is only a convenience copy and other marketplaces use different IDs |
| Goodreads matches missing | Its search is the most walled page on the site; the tool already falls back to web search. Raise `--delay`. |
| Slow | drop `--fetch-bsr`, raise `--concurrency` a little, keep the cache on |

## Development

```bash
python -m pytest -q          # 130 tests, no network
```

Every parser is tested against fixture HTML in `tests/fixtures/`, and
`tests/test_pipeline.py` runs the whole chain — parse → Goodreads match →
author site → contact → CSV — through a fake fetcher, so the logic is
verifiable offline. When Amazon changes its layout, save a real page into
`tests/fixtures/` and the failing test will point at the selector to fix.

### Status of verification

The parsers, matching, ranking, enrichment flow and CSV output are covered by
the test suite. The browser transport (launch, navigation, asset blocking,
caching, retries) was smoke-tested against a local HTTP server. The selectors
themselves are written from Amazon's and Goodreads' published markup with
layered fallbacks, but they have **not** been run against the live sites from
this environment — outbound access to those hosts was blocked. Expect to
tune selectors on first real run; `--parse-file` exists for exactly that.

## Options

Run `python -m bookscout --help` for the full list. The ones that matter most:

```
--genre SLUG|NODE     catalog slug (romance) or raw browse-node id
--url URL             full bestseller URL, bypasses genre lookup
--marketplace com     com, co.uk, de, ca, com.au, ...
--limit 50            books to collect (100 = the whole list)
--fetch-bsr           also fetch the true Best Sellers Rank per book
--min-confidence 0.85 drop weak Goodreads matches
--minimal             only the five core columns
--no-enrich           list only, no cross-referencing
--delay 3             per-host politeness delay
--robots respect      skip robots.txt-disallowed URLs
--headful             show the browser (for solving a challenge)
--parse-file FILE     parse a saved page offline
```

## License

MIT — see `LICENSE`.
