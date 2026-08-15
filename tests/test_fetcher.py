"""Politeness machinery — no browser involved."""

import asyncio
import time
from urllib.robotparser import RobotFileParser

import pytest

from bookscout.cache import HtmlCache
from bookscout.fetcher import RobotsPolicy, Throttle, looks_blocked


@pytest.mark.parametrize(
    "html",
    [
        "<html><body>Enter the characters you see below</body></html>",
        "<title>Robot Check</title>",
        "<html>Sorry, we just need to make sure you're not a robot</html>",
        "<title>Attention Required! | Cloudflare</title>",
        "<html>Just a moment...</html>",
    ],
)
def test_bot_walls_are_detected(html):
    assert looks_blocked(html)


def test_normal_page_is_not_flagged(bestsellers_html):
    assert not looks_blocked(bestsellers_html)


def test_error_statuses_count_as_blocked():
    assert looks_blocked("<html>ok</html>", status=503)
    assert looks_blocked("<html>ok</html>", status=429)
    assert not looks_blocked("<html>ok</html>", status=200)


def test_throttle_spaces_requests_to_the_same_host():
    throttle = Throttle(delay=0.15, jitter=0.0)

    async def three_hits():
        start = time.monotonic()
        for _ in range(3):
            await throttle.wait("https://www.amazon.com/x")
        return time.monotonic() - start

    assert asyncio.run(three_hits()) >= 0.30


def test_throttle_does_not_penalise_different_hosts():
    throttle = Throttle(delay=0.2, jitter=0.0)

    async def two_hosts():
        start = time.monotonic()
        await throttle.wait("https://www.amazon.com/x")
        await throttle.wait("https://www.goodreads.com/y")
        return time.monotonic() - start

    assert asyncio.run(two_hosts()) < 0.2


def test_throttle_disabled_when_delay_is_zero():
    throttle = Throttle(delay=0, jitter=0)

    async def go():
        start = time.monotonic()
        for _ in range(5):
            await throttle.wait("https://example.com/")
        return time.monotonic() - start

    assert asyncio.run(go()) < 0.05


ROBOTS = """
User-agent: *
Disallow: /private/
Allow: /
"""


def _policy(mode: str) -> RobotsPolicy:
    policy = RobotsPolicy(mode=mode)
    parser = RobotFileParser()
    parser.parse(ROBOTS.splitlines())
    policy._parsers["https://example.com"] = parser
    return policy


def test_robots_respect_blocks_disallowed_paths():
    policy = _policy("respect")
    assert asyncio.run(policy.allows("https://example.com/public/page"))
    assert not asyncio.run(policy.allows("https://example.com/private/page"))


def test_robots_warn_allows_but_is_not_silent(caplog):
    policy = _policy("warn")
    with caplog.at_level("WARNING"):
        assert asyncio.run(policy.allows("https://example.com/private/page"))
    assert "robots.txt" in caplog.text


def test_robots_ignore_never_fetches():
    policy = RobotsPolicy(mode="ignore")
    assert asyncio.run(policy.allows("https://example.com/private/page"))
    assert policy._parsers == {}


def test_robots_fails_open_when_robots_txt_is_unreachable():
    policy = RobotsPolicy(mode="respect")
    policy._parsers["https://example.com"] = None
    assert asyncio.run(policy.allows("https://example.com/private/page"))


def test_invalid_robots_mode_rejected():
    with pytest.raises(ValueError):
        RobotsPolicy(mode="whatever")


def test_cache_roundtrip(tmp_path):
    cache = HtmlCache(root=tmp_path, ttl_seconds=60)
    assert cache.get("https://example.com/a") is None
    cache.put("https://example.com/a", "<html>hi</html>")
    assert cache.get("https://example.com/a") == "<html>hi</html>"
    assert cache.get("https://example.com/b") is None


def test_cache_expires(tmp_path):
    cache = HtmlCache(root=tmp_path, ttl_seconds=0)
    cache.put("https://example.com/a", "<html>hi</html>")
    time.sleep(0.01)
    cache.ttl = 0.001
    assert cache.get("https://example.com/a") is None


def test_cache_disabled_is_a_noop(tmp_path):
    cache = HtmlCache(root=tmp_path, enabled=False)
    cache.put("https://example.com/a", "<html>hi</html>")
    assert cache.get("https://example.com/a") is None


def test_refresh_bypasses_reads_but_still_writes(tmp_path):
    warm = HtmlCache(root=tmp_path, ttl_seconds=60)
    warm.put("https://example.com/a", "<html>old</html>")

    refreshing = HtmlCache(root=tmp_path, ttl_seconds=60, refresh=True)
    assert refreshing.get("https://example.com/a") is None
    refreshing.put("https://example.com/a", "<html>new</html>")

    assert warm.get("https://example.com/a") == "<html>new</html>"
