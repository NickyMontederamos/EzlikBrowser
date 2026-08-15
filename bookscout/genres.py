"""Genre slug -> Amazon browse-node resolution."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name("genres.json")


@lru_cache(maxsize=1)
def load_catalog() -> dict[str, str]:
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return dict(data.get("genres", {}))


def catalog_root() -> str:
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return str(data.get("root", "283155"))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def resolve(value: str) -> tuple[str, str]:
    """Map a user-supplied genre to (label, node_id).

    Accepts a catalog slug ('romance'), a loose name ('Science Fiction &
    Fantasy'), or a raw browse-node id ('23'). Raising here beats silently
    scraping the wrong category.
    """
    value = (value or "").strip()
    if not value:
        raise ValueError("no genre given")

    if value.isdigit():
        catalog = load_catalog()
        for slug, node in catalog.items():
            if node == value:
                return slug, node
        return f"node-{value}", value

    catalog = load_catalog()
    slug = slugify(value)
    if slug in catalog:
        return slug, catalog[slug]

    # Tolerate partial names: 'sci-fi' -> 'science-fiction-fantasy'.
    matches = [s for s in catalog if slug in s or s in slug]
    if len(matches) == 1:
        return matches[0], catalog[matches[0]]
    if len(matches) > 1:
        raise ValueError(f"{value!r} is ambiguous — matches {', '.join(sorted(matches))}")

    raise ValueError(
        f"unknown genre {value!r}. Run --list-genres to see the catalog, "
        f"--discover-genres to read live browse nodes off Amazon, or pass a "
        f"raw node id / --url instead."
    )


def format_catalog() -> str:
    catalog = load_catalog()
    width = max(len(s) for s in catalog) if catalog else 10
    lines = [f"{'slug'.ljust(width)}  node", f"{'-' * width}  ----"]
    lines += [f"{slug.ljust(width)}  {node}" for slug, node in sorted(catalog.items())]
    lines.append("")
    lines.append(
        "Node ids are for amazon.com Books and can drift; other marketplaces "
        "use different ids.\nVerify with --discover-genres --marketplace <mkt>."
    )
    return "\n".join(lines)
