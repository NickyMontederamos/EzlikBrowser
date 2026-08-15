"""Playwright-backed page fetching: throttling, robots, caching, retries.

Amazon and Goodreads both render enough of their markup client-side (and both
gate plain HTTP clients) that a real browser is the pragmatic choice. One
browser and one context are shared for the whole run; pages are opened and
closed per request.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from .cache import HtmlCache

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

# Phrases that mean "we served you a wall, not the page you asked for".
BLOCK_MARKERS = (
    "enter the characters you see below",
    "type the characters you see in this image",
    "sorry, we just need to make sure you're not a robot",
    "robot check",
    "to discuss automated access to amazon data",
    "attention required! | cloudflare",
    "checking your browser before accessing",
    "just a moment...",
    "verify you are a human",
)

BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet"}


class BlockedError(RuntimeError):
    """The site served a bot wall instead of content."""


class FetchError(RuntimeError):
    """The page could not be retrieved after retries."""


@dataclass
class Page:
    url: str
    html: str
    status: int = 200
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.html) and self.status < 400


class RobotsPolicy:
    """robots.txt gate with three modes.

    ``respect`` skips disallowed URLs, ``warn`` (default) logs and continues,
    ``ignore`` says nothing. The default is deliberately loud-but-permissive:
    silently ignoring robots is wrong, and silently refusing to run makes the
    tool useless against sites whose robots.txt blanket-disallows crawlers.
    Choosing between them is the operator's call, so it is a flag.
    """

    MODES = ("respect", "warn", "ignore")

    def __init__(self, mode: str = "warn", user_agent: str = USER_AGENT) -> None:
        if mode not in self.MODES:
            raise ValueError(f"robots mode must be one of {self.MODES}")
        self.mode = mode
        self.user_agent = user_agent
        self._parsers: dict[str, RobotFileParser | None] = {}
        self._lock = asyncio.Lock()
        self._warned: set[str] = set()

    def _load(self, origin: str) -> RobotFileParser | None:
        parser = RobotFileParser()
        parser.set_url(f"{origin}/robots.txt")
        try:
            parser.read()
            return parser
        except Exception as exc:  # unreachable robots.txt -> fail open, but say so
            log.debug("could not read robots.txt for %s: %s", origin, exc)
            return None

    async def allows(self, url: str) -> bool:
        if self.mode == "ignore":
            return True
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        async with self._lock:
            if origin not in self._parsers:
                self._parsers[origin] = await asyncio.to_thread(self._load, origin)
        parser = self._parsers[origin]
        if parser is None:
            return True
        if parser.can_fetch(self.user_agent, url):
            return True
        if self.mode == "respect":
            log.warning("robots.txt disallows %s — skipping (use --robots warn to override)", url)
            return False
        if origin not in self._warned:
            self._warned.add(origin)
            log.warning(
                "robots.txt for %s disallows paths this run will visit; continuing "
                "because --robots=warn. Use --robots respect to skip them.",
                origin,
            )
        return True


class Throttle:
    """Per-host politeness delay with jitter."""

    def __init__(self, delay: float = 2.0, jitter: float = 0.75) -> None:
        self.delay = delay
        self.jitter = jitter
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, host: str) -> asyncio.Lock:
        if host not in self._locks:
            self._locks[host] = asyncio.Lock()
        return self._locks[host]

    async def wait(self, url: str) -> None:
        if self.delay <= 0:
            return
        host = urlparse(url).netloc
        async with self._lock_for(host):
            gap = self.delay + random.uniform(0, self.jitter)
            elapsed = time.monotonic() - self._last.get(host, 0.0)
            if elapsed < gap:
                await asyncio.sleep(gap - elapsed)
            self._last[host] = time.monotonic()


def looks_blocked(html: str, status: int = 200) -> bool:
    if status in (403, 429, 503):
        return True
    head = html[:6000].lower()
    return any(marker in head for marker in BLOCK_MARKERS)


class Fetcher:
    """Shared browser + the politeness machinery around it."""

    def __init__(
        self,
        cache: HtmlCache | None = None,
        throttle: Throttle | None = None,
        robots: RobotsPolicy | None = None,
        headless: bool = True,
        timeout_ms: int = 30_000,
        locale: str = "en-US",
        block_assets: bool = True,
        storage_state: str | Path | None = None,
        retries: int = 2,
        browser_path: str | None = None,
    ) -> None:
        self.cache = cache or HtmlCache(enabled=False)
        self.throttle = throttle or Throttle()
        self.robots = robots or RobotsPolicy()
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.locale = locale
        self.block_assets = block_assets
        self.storage_state = Path(storage_state) if storage_state else None
        self.retries = retries
        # Lets the run reuse a Chrome/Chromium that is already on the machine
        # instead of Playwright's own download — handy in CI images and when
        # the installed playwright package expects a different browser build.
        self.browser_path = browser_path or os.environ.get("BOOKSCOUT_CHROMIUM") or None
        self._pw = None
        self._browser = None
        self._context = None
        self.stats = {"fetched": 0, "cached": 0, "blocked": 0, "failed": 0, "skipped": 0}

    async def __aenter__(self) -> "Fetcher":
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover - environment problem
            raise RuntimeError(
                "playwright is not installed. Run: pip install -r requirements.txt "
                "&& python -m playwright install chromium"
            ) from exc

        self._pw = await async_playwright().start()
        launch_kwargs = {
            "headless": self.headless,
            "args": ["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        }
        if self.browser_path:
            launch_kwargs["executable_path"] = self.browser_path
        try:
            self._browser = await self._pw.chromium.launch(**launch_kwargs)
        except Exception as exc:
            await self._pw.stop()
            raise RuntimeError(
                f"could not launch Chromium: {exc}\n"
                "Install it with 'python -m playwright install chromium', or point "
                "bookscout at an existing browser with --browser-path / "
                "BOOKSCOUT_CHROMIUM=/path/to/chrome"
            ) from exc
        context_kwargs = {
            "user_agent": USER_AGENT,
            "locale": self.locale,
            "viewport": {"width": 1440, "height": 900},
            "extra_http_headers": {"Accept-Language": f"{self.locale},en;q=0.8"},
        }
        if self.storage_state and self.storage_state.exists():
            context_kwargs["storage_state"] = str(self.storage_state)
        self._context = await self._browser.new_context(**context_kwargs)
        self._context.set_default_timeout(self.timeout_ms)
        # Hide the most obvious automation tell.
        await self._context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        if self.block_assets:
            await self._context.route("**/*", self._maybe_block)
        return self

    async def __aexit__(self, *exc_info) -> None:
        try:
            if self._context and self.storage_state:
                await self._context.storage_state(path=str(self.storage_state))
        except Exception as exc:  # pragma: no cover
            log.debug("could not persist storage state: %s", exc)
        for closer in (self._context, self._browser):
            if closer:
                try:
                    await closer.close()
                except Exception:  # pragma: no cover
                    pass
        if self._pw:
            await self._pw.stop()

    async def _maybe_block(self, route, request) -> None:
        if request.resource_type in BLOCKED_RESOURCE_TYPES:
            await route.abort()
        else:
            await route.continue_()

    async def get(
        self,
        url: str,
        *,
        wait_selector: str | None = None,
        wait_until: str = "domcontentloaded",
        use_cache: bool = True,
        settle_ms: int = 400,
    ) -> Page:
        """Fetch a URL, or raise FetchError/BlockedError after exhausting retries."""
        if use_cache:
            cached = self.cache.get(url)
            if cached is not None:
                self.stats["cached"] += 1
                return Page(url=url, html=cached, from_cache=True)

        if not await self.robots.allows(url):
            self.stats["skipped"] += 1
            raise FetchError(f"blocked by robots.txt policy: {url}")

        if self._context is None:
            raise RuntimeError("Fetcher must be used as an async context manager")

        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            await self.throttle.wait(url)
            page = await self._context.new_page()
            try:
                response = await page.goto(url, wait_until=wait_until, timeout=self.timeout_ms)
                status = response.status if response else 0
                if wait_selector:
                    try:
                        await page.wait_for_selector(wait_selector, timeout=8_000)
                    except Exception:
                        # Selector is a hint, not a contract — layouts change.
                        log.debug("selector %r never appeared on %s", wait_selector, url)
                if settle_ms:
                    await page.wait_for_timeout(settle_ms)
                html = await page.content()
                final_url = page.url or url  # keep the redirect target, if any
            except Exception as exc:
                last_error = exc
                log.debug("attempt %d failed for %s: %s", attempt + 1, url, exc)
                await asyncio.sleep(2 ** attempt)
                continue
            finally:
                if not page.is_closed():
                    await page.close()

            if looks_blocked(html, status):
                self.stats["blocked"] += 1
                last_error = BlockedError(f"bot wall on {url} (status {status})")
                log.warning(
                    "bot wall on %s (attempt %d/%d)", url, attempt + 1, self.retries + 1
                )
                await asyncio.sleep(3 * (attempt + 1))
                continue

            self.stats["fetched"] += 1
            self.cache.put(url, html, status)
            return Page(url=final_url, html=html, status=status)

        self.stats["failed"] += 1
        if isinstance(last_error, BlockedError):
            raise last_error
        raise FetchError(f"could not fetch {url}: {last_error}")

    async def try_get(self, url: str, **kwargs) -> Page | None:
        """get() that returns None instead of raising — for optional enrichment."""
        try:
            return await self.get(url, **kwargs)
        except (FetchError, BlockedError) as exc:
            log.info("skipping %s: %s", url, exc)
            return None
