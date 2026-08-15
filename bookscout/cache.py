"""On-disk HTML cache.

Every fetch goes through here first. Re-running a scrape while tuning selectors
is the single biggest source of needless traffic, so caching is on by default —
it keeps repeat runs polite and makes them fast.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 6 * 60 * 60  # bestseller lists move hourly-ish


class HtmlCache:
    def __init__(
        self,
        root: Path | str | None = ".cache",
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        enabled: bool = True,
        refresh: bool = False,
    ) -> None:
        self.root = Path(root) if root else None
        self.ttl = ttl_seconds
        self.enabled = enabled and self.root is not None
        self.refresh = refresh
        if self.enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _paths(self, url: str) -> tuple[Path, Path]:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        assert self.root is not None
        bucket = self.root / digest[:2]
        return bucket / f"{digest}.html", bucket / f"{digest}.json"

    def get(self, url: str) -> str | None:
        if not self.enabled or self.refresh:
            return None
        html_path, meta_path = self._paths(url)
        if not html_path.exists() or not meta_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        age = time.time() - meta.get("stored_at", 0)
        if self.ttl and age > self.ttl:
            log.debug("cache expired (%.0fs old): %s", age, url)
            return None
        try:
            log.debug("cache hit: %s", url)
            return html_path.read_text("utf-8")
        except OSError:
            return None

    def put(self, url: str, html: str, status: int = 200) -> None:
        if not self.enabled:
            return
        html_path, meta_path = self._paths(url)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            html_path.write_text(html, "utf-8")
            meta_path.write_text(
                json.dumps({"url": url, "status": status, "stored_at": time.time()}),
                "utf-8",
            )
        except OSError as exc:  # a broken cache must never kill a run
            log.warning("could not write cache for %s: %s", url, exc)
