"""Polite, honest fetcher for reading public shop pages. Stdlib only.

Rule zero lives here: honest User-Agent, robots.txt obeyed, Crawl-delay obeyed,
and a 403 / CAPTCHA / bot-challenge answer is a "no" that raises Blocked. There
is deliberately no header spoofing, proxy, retry-around-a-wall or headless
browser anywhere in this skill.

    python polite_fetch.py https://www.example.hr/some/listing      # prints status + first 500 chars

The contact address (optional) comes from env SHOP_SEARCH_CONTACT so no personal
address is ever written into a file; unset, the UA is still honest, just without
a mailto.
"""

from __future__ import annotations

import gzip
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

CONTACT = os.environ.get("SHOP_SEARCH_CONTACT", "")
# Never claim to be ClaudeBot/GPTBot: some robots.txt files Disallow those by name.
UA = "shop-search/1.0 (personal price comparison" + (f"; +mailto:{CONTACT})" if CONTACT else ")")

FLOOR_DELAY = 3.0  # seconds between requests to one host, even when robots.txt is silent
TIMEOUT = 25
MAX_BYTES = 6_000_000
RETRY_STATUSES = (429, 503)  # "you are asking too fast": back off, never hammer
MAX_RETRIES = 2
MAX_RETRY_AFTER = 60  # seconds: a longer Retry-After means come back another day, not sleep through it

# Substrings that mean a challenge page is being served instead of the shop.
BOT_MARKERS = (
    "just a moment", "cf-chl", "datadome", "px-captcha", "incapsula",
    "attention required", "are you a robot", "captcha-delivery",
)


def wildcard_disallowed(robots_text: str, ua: str, target: str) -> bool:
    """True when a Disallow rule containing "*" or "$" in the applicable group matches `target`
    (path plus query) and no longer Allow rule overrides it. Plain-prefix rules are left to urllib."""
    token = ua.split("/")[0].lower()
    groups: list[tuple[set[str], list[tuple[str, str]]]] = []
    agents: set[str] = set()
    rules: list[tuple[str, str]] = []
    in_rules = False
    for line in robots_text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                groups.append((agents, rules))
                agents, rules, in_rules = set(), [], False
            agents.add(value.lower())
        elif key in ("allow", "disallow"):
            in_rules = True
            if value:
                rules.append((key, value))
    groups.append((agents, rules))
    own = [r for a, r in groups if token in a]
    applicable = own or [r for a, r in groups if "*" in a]

    def matches(pattern: str) -> bool:
        rx = re.escape(pattern).replace(r"\*", ".*")
        rx = rx[:-2] + "$" if rx.endswith(r"\$") else rx
        return re.match(rx, target) is not None

    best, blocked = (-1, False), False
    for group in applicable:
        for kind, pattern in group:
            rank = (len(pattern), kind == "allow")  # longest rule wins, Allow wins a tie (RFC 9309)
            if matches(pattern) and rank > best:
                best, blocked = rank, kind == "disallow" and ("*" in pattern or "$" in pattern)
    return blocked


class Blocked(Exception):
    """The shop said no (robots disallow, 403, challenge page). Drop it, never work around."""


@dataclass
class Response:
    status: int
    url: str
    text: str
    headers: dict = field(default_factory=dict)
    bot_wall: bool = False


class _StopRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_NO_REDIRECT = urllib.request.build_opener(_StopRedirects)
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
MAX_HOPS = 3


def site_key(url: str) -> str:
    """Host with any "www." dropped: one site for redirect checks and for the per-site delay clock."""
    return urlsplit(url).netloc.lower().removeprefix("www.")


def retry_after_seconds(headers: dict) -> float | None:
    """Seconds a Retry-After header asks for (delta-seconds, or an HTTP-date); None when absent or unparseable."""
    value = {k.lower(): v for k, v in headers.items()}.get("retry-after")
    if value is None:
        return None
    value = str(value).strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _urllib_opener(url: str, headers: dict, timeout: float):
    """(status, headers, body bytes). HTTP errors are returned, not raised."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with _NO_REDIRECT.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read(MAX_BYTES), r.geturl()
    except urllib.error.HTTPError as e:  # includes 3xx: PoliteFetcher follows redirects itself, re-checking robots per hop
        return e.code, dict(e.headers or {}), e.read(MAX_BYTES), url


def _decode(body: bytes, headers: dict) -> str:
    enc = {k.lower(): v for k, v in headers.items()}.get("content-encoding", "").lower()
    try:
        if enc == "gzip":
            body = gzip.decompress(body)
        elif enc == "deflate":
            body = zlib.decompress(body)
    except (OSError, zlib.error):
        pass
    ctype = {k.lower(): v for k, v in headers.items()}.get("content-type", "")
    charset = "utf-8"
    if "charset=" in ctype:
        charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    return body.decode(charset, errors="replace")


def looks_like_bot_wall(text: str, headers: dict | None = None) -> bool:
    blob = (text[:6000] + " " + str(headers or {})).lower()
    return any(m in blob for m in BOT_MARKERS)


class PoliteFetcher:
    def __init__(self, ua: str = UA, floor: float = FLOOR_DELAY, opener=None,
                 sleep=time.sleep, clock=time.monotonic):
        self.ua = ua
        self.floor = floor
        self._open = opener or _urllib_opener
        self._sleep = sleep
        self._clock = clock
        self._robots: dict[str, RobotFileParser | str] = {}  # host -> parser | "deny_all"
        self._robots_text: dict[str, str] = {}
        self._last: dict[str, float] = {}

    def _headers(self) -> dict:
        return {"User-Agent": self.ua, "Accept": "text/html,application/json,application/xml;q=0.9,*/*;q=0.5",
                "Accept-Encoding": "gzip"}

    def _wait(self, site: str, delay: float) -> None:
        last = self._last.get(site)
        if last is not None:
            remaining = delay - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)

    def robots(self, base: str) -> RobotFileParser | str:
        """Parsed robots.txt for the host of `base`; the string "deny_all" when it cannot be trusted."""
        host = urlsplit(base).netloc
        if host in self._robots:
            return self._robots[host]
        url = f"{urlsplit(base).scheme}://{host}/robots.txt"
        try:
            status, headers, body, _ = self._request(url, self.floor, check_robots=False)
        except (OSError, urllib.error.URLError, Blocked):
            self._robots[host] = "deny_all"  # unreachable robots.txt: do not guess, do not crawl
            return "deny_all"
        rp = RobotFileParser()
        self._robots_text[host] = ""
        if status == 200:
            self._robots_text[host] = _decode(body, headers)
            rp.parse(self._robots_text[host].splitlines())
        elif status in (401, 403, 408, 429) or status >= 500:  # 408/429 are "not now", not "no robots.txt"
            self._robots[host] = "deny_all"
            return "deny_all"
        else:  # 404 and friends: no robots.txt means everything is allowed
            rp.parse([])
        self._robots[host] = rp
        return rp

    def delay_for(self, base: str) -> float:
        rp = self.robots(base)
        if isinstance(rp, str):
            return self.floor
        declared = rp.crawl_delay(self.ua) or rp.crawl_delay("*") or 0
        return max(float(declared), self.floor)

    def allowed(self, url: str) -> bool:
        rp = self.robots(url)
        if isinstance(rp, str):
            return False
        parts = urlsplit(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        # urllib's parser treats "*" literally, so "Disallow: /*?*page=" (elipso.hr) would pass: check wildcards ourselves too.
        return rp.can_fetch(self.ua, url) and not wildcard_disallowed(self._robots_text[parts.netloc], self.ua, target)

    def _request(self, url: str, delay: float, check_robots: bool = True):
        """One paced request. A redirect is followed only within the same site (www or not) and only
        when robots.txt allows the target (robots.txt itself is exempt); anything else raises Blocked."""
        for _ in range(MAX_HOPS + 1):
            site = site_key(url)
            self._wait(site, delay)
            try:
                status, headers, body, final = self._open(url, self._headers(), TIMEOUT)
            finally:
                # Stamped after the response: a slow answer must not eat into the politeness gap.
                self._last[site] = self._clock()
            where = {k.lower(): v for k, v in headers.items()}.get("location")
            if status not in REDIRECT_STATUSES or not where:
                return status, headers, body, final
            nxt = urljoin(url, where)
            if site_key(nxt) != site_key(url):
                raise Blocked(f"{url} redirects to another site ({nxt}): not followed")
            if urlsplit(url).scheme == "https" and urlsplit(nxt).scheme != "https":
                raise Blocked(f"{url} redirects to a plain-http URL ({nxt}): downgrade not followed")
            if check_robots and not self.allowed(nxt):
                raise Blocked(f"robots.txt disallows the redirect target {nxt}")
            url = nxt
        raise Blocked(f"too many redirects from {url}")

    def get(self, url: str, strict: bool = True) -> Response:
        """GET one page politely. strict=True raises Blocked on a 403 or a challenge page;
        strict=False returns the Response with bot_wall set (probe tools record the wall)."""
        if not self.allowed(url):
            raise Blocked(f"robots.txt disallows (or could not be read for) {url}")
        delay = self.delay_for(url)
        attempt = 0
        wait = delay
        while True:
            status, headers, body, final = self._request(url, wait)
            text = _decode(body, headers)
            # A challenge served as 503 is a wall, not "too fast": never ask it again.
            if status in RETRY_STATUSES and attempt < MAX_RETRIES and not looks_like_bot_wall(text):
                asked = retry_after_seconds(headers)
                if asked is not None and asked > MAX_RETRY_AFTER:
                    break  # the shop wants a long pause: hand the 429/503 back instead of waiting or hammering
                attempt += 1
                wait = max(delay * (2 ** attempt), asked or 0.0)
                continue
            break
        # Headers only count on an error status: a healthy page behind a CDN can carry a vendor header.
        wall = status == 403 or looks_like_bot_wall(text, headers if status >= 400 else None)
        if strict and wall:
            raise Blocked(f"{url} answered {status} with a block or challenge page: drop the shop, never bypass")
        return Response(status, final, text, headers, wall)


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0 if len(sys.argv) == 2 else 2)
    try:
        r = PoliteFetcher().get(sys.argv[1])
    except Blocked as e:
        print(f"BLOCKED: {e}")
        sys.exit(1)
    print(f"{r.status} {r.url} ({len(r.text)} chars)\n{r.text[:500]}")


if __name__ == "__main__":
    main()
