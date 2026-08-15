"""Sales-rank proxies.

Amazon does not publish unit sales, so every "sales" number here is a proxy.
Three distinct things are exported and they are not interchangeable:

1. ``list_rank``  — the book's position in the genre bestseller list (1..N).
   This is the primary, always-available proxy and is what lands in the CSV's
   ``sales_rank_proxy`` column. It is *relative to the genre*, not global.

2. ``amazon_bsr`` — the real overall "Best Sellers Rank" from the product page.
   Only present when the run uses ``--fetch-bsr`` (one extra request per book).

3. ``est_units_per_day`` — a power-law estimate derived from ``amazon_bsr``.
   Deliberately computed *only* from a true BSR, never from the genre list rank,
   because a genre's #1 and the store's #1 are wildly different sales volumes.

The power law is the community-derived rank-to-sales curve:

    units_per_day ~= K * rank ** -ALPHA

Defaults are fitted through two commonly cited reference points (BSR 100 ~
400 units/day, BSR 100,000 ~ 1 unit/day). Treat the output as an
order-of-magnitude hint, not a forecast — the real curve is steeper at the very
top and varies by store, format and season. Override with --proxy-k/--proxy-alpha.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_K = 21_700.0
DEFAULT_ALPHA = 0.867


@dataclass(frozen=True)
class ProxyParams:
    k: float = DEFAULT_K
    alpha: float = DEFAULT_ALPHA


def estimate_units_per_day(bsr: int | None, params: ProxyParams | None = None) -> float | None:
    """Estimate daily unit sales from a true Amazon Best Sellers Rank."""
    if not bsr or bsr < 1:
        return None
    p = params or ProxyParams()
    return round(p.k * (bsr ** -p.alpha), 2)


def demand_score(
    list_rank: int,
    review_count: int | None = None,
    rating: float | None = None,
    list_size: int = 100,
) -> float:
    """A 0-100 composite of how strong a lead the book looks like.

    Blends three observable signals, all available straight off the list page:

    * position in the list (60%) — decays logarithmically, so #1 vs #5 matters
      much more than #80 vs #90;
    * review volume (30%) — log-scaled, saturating at ~50k reviews, a rough
      stand-in for cumulative sales rather than current velocity;
    * star rating (10%) — only meaningful above 3.0.

    The weights are a judgement call, not a fitted model; they are exposed here
    in one place so they are easy to re-tune.
    """
    list_size = max(list_size, 1)
    rank = max(1, min(list_rank, list_size))

    rank_component = 1.0 - (math.log(rank) / math.log(list_size + 1))
    rank_component = max(0.0, min(1.0, rank_component))

    if review_count and review_count > 0:
        review_component = min(1.0, math.log10(review_count + 1) / math.log10(50_000))
    else:
        review_component = 0.0

    if rating and rating > 3.0:
        rating_component = min(1.0, (rating - 3.0) / 2.0)
    else:
        rating_component = 0.0

    score = 60 * rank_component + 30 * review_component + 10 * rating_component
    return round(score, 1)
