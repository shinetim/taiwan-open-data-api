"""Taiwan Open Data API (English) — zero-dependency Python service.

Wraps three Taiwan government open datasets (all OGDL-Taiwan-1.0,
commercial use + redistribution allowed with attribution):
  1. DGPA government work calendar (public holidays / make-up workdays)
  2. CWA 36-hour weather forecast by county/city (F-C0032-001)
  3. CBC daily NTD/USD interbank closing rate (current CBC table;
     legacy BP01D01en dataset discontinued 2012, rejected if stale)

Designed to sit behind the RapidAPI (Rapid/Nokia API Hub) gateway:
requests are verified with the X-RapidAPI-Proxy-Secret header.
Auth is fail-closed: without RAPIDAPI_PROXY_SECRET every protected
endpoint returns 403, and main() refuses to start in production mode
(no DEMO_MODE) when the secret is blank or ALLOW_DIRECT_ACCESS=1.
ALLOW_DIRECT_ACCESS is honoured only together with DEMO_MODE (local
development). /health is always public for uptime checks.

Run:  python3 -m app.main            (PORT env, default 8080)
No third-party packages required.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import http.client
import io
import json
import math
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
API_VERSION = "1.2.1"  # Batch Q: additive shape fields only
# Bump when BUNDLED_HOLIDAYS changes; reported by /v1/coverage so
# subscribers can pin/alert on the exact calendar build they rely on.
BUNDLED_CALENDAR_VERSION = "bundled-2026_2027-v1"


def taipei_now():
    return datetime.now(TAIPEI_TZ)


def taipei_today():
    """Business date in Taiwan, regardless of host timezone (UTC hosts
    would otherwise use yesterday for the first 8 hours of a Taipei day)."""
    return taipei_now().date()

# --------------------------------------------------------------------------
# Config (environment)
# --------------------------------------------------------------------------
PROXY_SECRET = os.environ.get("RAPIDAPI_PROXY_SECRET", "")
ALLOW_DIRECT = os.environ.get("ALLOW_DIRECT_ACCESS", "") == "1"  # local dev only
CWA_API_KEY = os.environ.get("CWA_API_KEY", "")          # free key, owner registers
HOLIDAY_CSV_URL = os.environ.get("HOLIDAY_CSV_URL", "")  # DGPA CSV for current year
DEMO_MODE = os.environ.get("DEMO_MODE", "") == "1"       # serve fixtures, flagged


def _env_number(name, default, cast):
    try:
        value = cast(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


MAX_CONNECTIONS = _env_number("MAX_CONNECTIONS", 64, int)
SOCKET_TIMEOUT_SECONDS = _env_number("SOCKET_TIMEOUT_SECONDS", 15.0, float)


def validate_config(demo_mode=None, allow_direct=None, proxy_secret=None):
    """Refuse to start a production instance that would serve paid
    endpoints unauthenticated. Local dev = DEMO_MODE=1 (+ optionally
    ALLOW_DIRECT_ACCESS=1); anything else needs a real proxy secret."""
    demo_mode = DEMO_MODE if demo_mode is None else demo_mode
    allow_direct = ALLOW_DIRECT if allow_direct is None else allow_direct
    proxy_secret = PROXY_SECRET if proxy_secret is None else proxy_secret
    if demo_mode:
        return
    if allow_direct:
        raise RuntimeError(
            "refusing to start: ALLOW_DIRECT_ACCESS=1 outside DEMO_MODE "
            "would bypass gateway auth")
    if not (proxy_secret or "").strip():
        raise RuntimeError(
            "refusing to start: RAPIDAPI_PROXY_SECRET is blank outside "
            "DEMO_MODE (auth is fail-closed)")

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")


class InvalidRequest(ValueError):
    """400: caller input is wrong. Dedicated type so an internal
    ValueError/KeyError bug is a sanitized 500, never blamed on (or
    echoed to) the caller. Subclasses ValueError for existing callers."""


class UpstreamError(ValueError):
    """502: upstream returned unusable data (bad schema, stale rows,
    error page with HTTP 200). Subclasses ValueError for callers that
    already treat parse failures that way; the HTTP layer maps it to
    502 before the generic ValueError -> 400 branch, so upstream faults
    are never blamed on the caller's input. Raised *inside* cache
    fetchers, i.e. before anything is written to the cache."""


class ServiceUnavailable(Exception):
    """503: endpoint not configured / demo fixture missing.

    Distinct from 400 (bad input) and 502 (live upstream failed): the
    service itself cannot serve this endpoint right now, and must say so
    instead of silently serving stale demo data as if it were live.
    """


def _brief(value, limit=80):
    """Bounded repr for upstream-derived values in error messages:
    an upstream error page must not be reflected back unbounded
    (responses are capped by MAX_UPSTREAM_BYTES, but a 2MB error
    body echoing the payload is still an amplification/leak)."""
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def load_fixture(name):
    try:
        with open(os.path.join(FIXTURES_DIR, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, RecursionError):
        # No str(exc): OSError text embeds the server filesystem path.
        raise ServiceUnavailable(
            f"demo fixture unavailable: {name}; "
            "ship fixtures/ with the service or disable DEMO_MODE") from None


ATTRIBUTION = {
    "holidays": "Source: Directorate-General of Personnel Administration (DGPA), "
                "Executive Yuan, Taiwan — data.gov.tw dataset 14718, "
                "Open Government Data License v1.0 (OGDL-Taiwan-1.0).",
    "weather": "Source: Central Weather Administration (CWA), MOTC, Taiwan — "
               "opendata.cwa.gov.tw dataset F-C0032-001, OGDL-Taiwan-1.0.",
    "fx": "Source: Central Bank of the Republic of China (Taiwan) (CBC) — "
          "NTD/USD interbank spot closing rate, OGDL-Taiwan-1.0.",
}

# --------------------------------------------------------------------------
# Small TTL cache: per-key single-flight, bounded stale-on-error,
# failure backoff. Fetchers must validate upstream data and raise
# before returning, so only validated values ever enter the cache.
# --------------------------------------------------------------------------
class Cache:
    def __init__(self, clock=time.monotonic):
        self._store = {}     # key -> (fetched_monotonic, fetched_at_iso, value)
        self._locks = {}     # key -> Lock (single-flight per key)
        self._failures = {}  # key -> (failed_monotonic, exception)
        self._guard = threading.Lock()  # protects the dicts only, never I/O
        self._clock = clock

    def _key_lock(self, key):
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def clear(self):
        with self._guard:
            self._store.clear()
            self._failures.clear()

    def peek(self, key):
        """(value, fetched_at_iso, age_seconds) or None, without fetching.
        For /v1/coverage: reporting freshness must not trigger upstream
        I/O (or mask an outage by refreshing as a side effect)."""
        with self._guard:
            hit = self._store.get(key)
            if not hit:
                return None
            return hit[2], hit[1], max(0.0, self._clock() - hit[0])

    def get_or_fetch(self, key, ttl_seconds, fetcher,
                     max_stale_age_seconds=None, failure_backoff_seconds=30,
                     lock_wait_seconds=20):
        """Return (value, state, fetched_at_iso); state is hit|miss|stale.

        Only requests for the same key wait on each other; a slow CBC
        fetch no longer blocks weather/CSV. Stale data is served on
        refresh failure only while its total age is within
        max_stale_age_seconds (default: ttl, i.e. effectively no stale).
        After a failed refresh, further refreshes are suppressed for
        failure_backoff_seconds so a queued batch shares one upstream
        attempt instead of each waiting through its own timeout.
        Waiters give up after lock_wait_seconds (the fetcher's own
        upstream deadline is shorter): stale within bound is served,
        otherwise TimeoutError (an OSError -> 502) instead of queueing
        unboundedly behind a stuck refresh. A waiter timeout records
        no failure -- the in-flight fetch may still succeed."""
        if max_stale_age_seconds is None:
            max_stale_age_seconds = ttl_seconds
        lock = self._key_lock(key)
        if not lock.acquire(timeout=lock_wait_seconds):
            with self._guard:
                hit = self._store.get(key)
            if hit and self._clock() - hit[0] <= max_stale_age_seconds:
                return hit[2], "stale", hit[1]
            raise TimeoutError(
                "cache refresh already in progress; retry shortly")
        try:
            return self._get_or_fetch_locked(
                key, ttl_seconds, fetcher, max_stale_age_seconds,
                failure_backoff_seconds)
        finally:
            lock.release()

    def _get_or_fetch_locked(self, key, ttl_seconds, fetcher,
                             max_stale_age_seconds,
                             failure_backoff_seconds):
        now = self._clock()
        hit = self._store.get(key)
        if hit and now - hit[0] < ttl_seconds:
            return hit[2], "hit", hit[1]
        failure = self._failures.get(key)
        if failure and now - failure[0] < failure_backoff_seconds:
            if hit and now - hit[0] <= max_stale_age_seconds:
                return hit[2], "stale", hit[1]
            raise type(failure[1])(*failure[1].args) from None
        try:
            value = fetcher()
        except Exception as exc:
            self._failures[key] = (self._clock(), exc)
            if hit and self._clock() - hit[0] <= max_stale_age_seconds:
                return hit[2], "stale", hit[1]
            raise
        fetched_at = taipei_now().isoformat(timespec="seconds")
        self._store[key] = (self._clock(), fetched_at, value)
        self._failures.pop(key, None)
        return value, "miss", fetched_at


CACHE = Cache()


MAX_UPSTREAM_BYTES = 2_000_000
# Absolute wall-clock budget for one upstream fetch, covering every
# phase: DNS, TCP connect, TLS handshake, request send, status/headers,
# redirects, and body. A per-recv socket timeout alone is not enough:
# a slow-drip peer (each chunk/header line arriving just inside the
# socket timeout) could otherwise hold a worker/cache lock for
# chunks * timeout. Cache lock wait (20s) exceeds this.
UPSTREAM_DEADLINE_SECONDS = 15.0
MAX_UPSTREAM_REDIRECTS = 10
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _deadline_error():
    return UpstreamError(
        "upstream response exceeded absolute deadline "
        "(slow-drip guard)")


def _remaining(deadline):
    return deadline - time.monotonic()


class _DeadlineWatchdog:
    """Force the absolute deadline while blocked in connect/TLS/headers.

    urllib.request.urlopen does not expose the socket until the
    response headers are parsed, so nothing can interrupt a drip of
    header lines. The fetch below therefore pre-connects its own
    socket and registers it here *before* connect; at the deadline
    the watchdog shutdown()s it, which wakes the blocked
    recv/handshake immediately instead of at the next per-recv
    timeout. Registering after the watchdog fired closes at once.

    The watchdog holds a dup() of the registered socket, never the
    caller's object: shutdown() on the dup wakes the underlying
    socket, while the dup fd stays open until the watchdog itself
    closes it exactly once (claimed under the lock by _fire or
    cancel). So a concurrent conn.close() + fd reuse by another
    request can never make the watchdog shutdown() a stranger's fd.
    """

    def __init__(self, deadline):
        self._lock = threading.Lock()
        self._dup = None
        self._cancelled = False
        self.fired = False
        delay = max(0.0, _remaining(deadline))
        self._timer = threading.Timer(delay, self._fire)
        self._timer.daemon = True
        self._timer.start()

    @staticmethod
    def _close(sock):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def register(self, sock):
        try:
            dup = sock.dup()
        except OSError:
            dup = None
        with self._lock:
            # Previous dup (redirect hop / plain->TLS re-register)
            # and, after cancel, the new dup too: no one will claim
            # either again, so close them immediately below. Closing
            # a dup cannot affect the underlying socket.
            stale = [self._dup]
            self._dup = dup
            if self._cancelled:
                stale.append(dup)
                self._dup = None
            fired = self.fired
        for old in stale:
            if old is not None:
                try:
                    old.close()
                except OSError:
                    pass
        if fired:
            self._close(sock)
        return sock

    def _fire(self):
        with self._lock:
            if self._cancelled:
                return
            self.fired = True
            dup, self._dup = self._dup, None
        if dup is not None:
            self._close(dup)

    def cancel(self):
        self._timer.cancel()
        with self._lock:
            self._cancelled = True
            dup, self._dup = self._dup, None
        if dup is not None:
            try:
                dup.close()
            except OSError:
                pass


def _set_resp_socket_timeout(resp, seconds):
    """Best-effort: reach the socket under an HTTPResponse
    (fp -> BufferedReader -> SocketIO -> _sock) and cap its timeout.
    Fakes/plain file objects simply have no socket to cap."""
    node = getattr(resp, "fp", resp)
    for _ in range(4):
        sock = getattr(node, "_sock", None)
        if sock is not None and hasattr(sock, "settimeout"):
            try:
                sock.settimeout(max(0.001, seconds))
            except OSError:
                pass
            return
        node = getattr(node, "raw", None)
        if node is None:
            return


def _read_bounded(resp, limit=MAX_UPSTREAM_BYTES, deadline=None,
                  clock=time.monotonic):
    """Read at most limit bytes, aborting at the absolute deadline.

    read1() returns after a single underlying recv, so the deadline
    is re-checked between drips; plain read(n) would keep recv-ing
    until n bytes/EOF and never surface control to check it."""
    if deadline is None:
        deadline = clock() + UPSTREAM_DEADLINE_SECONDS
    read1 = getattr(resp, "read1", None)
    chunks, total = [], 0
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise _deadline_error()
        # Shrink the socket timeout to the remaining budget so a
        # blocking read (incl. chunk-size/trailer framing inside
        # read1) cannot run a full socket timeout past the deadline.
        _set_resp_socket_timeout(resp, remaining)
        want = min(65536, limit + 1 - total)
        chunk = read1(want) if read1 else resp.read(want)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise UpstreamError("upstream response too large")
    if clock() > deadline:
        raise _deadline_error()
    # EOF before the declared Content-Length is satisfied means a
    # truncated body (incl. watchdog shutdown mid-body): never hand
    # partial bytes to the caller as success. Chunked bodies have
    # length None and raise IncompleteRead on truncation instead.
    remaining_len = getattr(resp, "length", None)
    if remaining_len:
        raise UpstreamError("upstream response truncated")
    return b"".join(chunks)


def _https_guard(url):
    try:
        u = urllib.parse.urlparse(url)
        # .port raises ValueError on a malformed/out-of-range port.
        _ = u.port
    except ValueError:
        raise UpstreamError(
            "upstream URL must be https without credentials") from None
    if (u.scheme != "https" or not u.hostname
            or u.username is not None or u.password is not None):
        raise UpstreamError("upstream URL must be https without credentials")
    return u


# Cap outstanding resolver threads: an abandoned getaddrinfo keeps
# its slot until the resolver actually returns, so repeated hung
# DNS cannot accumulate daemon threads without bound. Saturated
# callers fail within their own deadline instead of spawning more.
_DNS_SLOTS = threading.BoundedSemaphore(4)


def _resolve_upstream(host, port, timeout, deadline):
    """DNS with an absolute bound. getaddrinfo has no socket for the
    watchdog to close and ignores socket timeouts, so it runs in a
    daemon thread joined only for the remaining budget; on expiry
    the fetch aborts at the deadline and the daemon is abandoned
    (bounded by _DNS_SLOTS, released by the worker when it returns)."""
    budget = min(timeout, _remaining(deadline))
    if budget <= 0:
        raise _deadline_error()
    if not _DNS_SLOTS.acquire(timeout=budget):
        if _remaining(deadline) <= 0:
            raise _deadline_error()
        raise TimeoutError("upstream DNS resolution timed out")
    budget = min(timeout, _remaining(deadline))
    if budget <= 0:
        _DNS_SLOTS.release()
        raise _deadline_error()
    result = {}

    def run():
        try:
            result["addrs"] = socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM)
        except BaseException as exc:  # surfaced on the caller thread
            result["error"] = exc
        finally:
            _DNS_SLOTS.release()

    thread = threading.Thread(target=run, daemon=True,
                              name="upstream-dns")
    try:
        thread.start()
    except BaseException:
        _DNS_SLOTS.release()
        raise
    thread.join(budget)
    if thread.is_alive():
        if _remaining(deadline) <= 0:
            raise _deadline_error()
        raise TimeoutError("upstream DNS resolution timed out")
    if "error" in result:
        raise result["error"]
    if not result.get("addrs"):
        raise OSError("upstream DNS resolution returned no addresses")
    return result["addrs"]


def _connect_https(host, port, timeout, deadline, watchdog):
    """TCP+TLS to host:port, every step capped at the remaining
    deadline budget and interruptible by the watchdog (the plain
    socket is registered before connect, the TLS socket right after
    the handshake). Returns the connected TLS socket."""
    addrs = _resolve_upstream(host, port, timeout, deadline)
    last_exc = None
    for family, socktype, proto, _canon, sockaddr in addrs:
        remaining = _remaining(deadline)
        if remaining <= 0:
            raise _deadline_error()
        sock = socket.socket(family, socktype, proto)
        watchdog.register(sock)
        connected = False
        try:
            sock.settimeout(min(timeout, remaining))
            sock.connect(sockaddr)
            connected = True
            remaining = _remaining(deadline)
            if remaining <= 0:
                raise _deadline_error()
            # Cap the handshake at the remaining budget; a drip of
            # handshake bytes is cut by the watchdog at the deadline.
            sock.settimeout(min(timeout, remaining))
            tls = ssl.create_default_context().wrap_socket(
                sock, server_hostname=host)
        except BaseException as exc:
            _DeadlineWatchdog._close(sock)
            if watchdog.fired or _remaining(deadline) <= 0:
                raise _deadline_error() from None
            if connected:
                # TLS failure is a property of the host/cert, not of
                # this address; do not retry it per resolved address.
                raise
            last_exc = exc
            continue
        watchdog.register(tls)
        return tls
    if last_exc is not None:
        raise last_exc
    raise OSError("upstream connection failed")


def _fetch_upstream(url, timeout, deadline):
    """GET url (https only, redirects followed within the same
    absolute deadline) and return the bounded body bytes."""
    if timeout is None:
        timeout = UPSTREAM_DEADLINE_SECONDS
    watchdog = _DeadlineWatchdog(deadline)
    try:
        current = url
        for hop in range(MAX_UPSTREAM_REDIRECTS + 1):
            u = _https_guard(current)
            host, port = u.hostname, u.port or 443
            remaining = _remaining(deadline)
            if remaining <= 0:
                raise _deadline_error()
            conn = None
            try:
                sock = _connect_https(host, port, timeout, deadline,
                                      watchdog)
                conn = http.client.HTTPSConnection(
                    host, port, timeout=min(timeout, remaining))
                conn.sock = sock  # pre-connected; request() won't dial
                path = u.path or "/"
                if u.query:
                    path += "?" + u.query
                remaining = _remaining(deadline)
                if remaining <= 0:
                    raise _deadline_error()
                sock.settimeout(min(timeout, remaining))
                conn.request("GET", path, headers={
                    "User-Agent": "taiwan-open-data-api/1.0",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                })
                # Headers phase: shrink the per-recv timeout to the
                # remaining budget; the watchdog cuts a header drip
                # (each line inside that timeout) at the deadline.
                remaining = _remaining(deadline)
                if remaining <= 0:
                    raise _deadline_error()
                sock.settimeout(min(timeout, remaining))
                resp = conn.getresponse()
                location = resp.getheader("Location")
                if resp.status in _REDIRECT_STATUSES and location:
                    resp.close()
                    if hop >= MAX_UPSTREAM_REDIRECTS:
                        raise UpstreamError(
                            "upstream redirected too many times")
                    current = urllib.parse.urljoin(current, location)
                    continue
                if not 200 <= resp.status < 300:
                    raise UpstreamError(
                        f"upstream returned HTTP {resp.status}")
                return _read_bounded(resp, deadline=deadline)
            except UpstreamError:
                raise
            except (OSError, http.client.HTTPException) as exc:
                if watchdog.fired or _remaining(deadline) <= 0:
                    raise _deadline_error() from None
                if not isinstance(exc, OSError):
                    raise UpstreamError(
                        "upstream returned malformed HTTP response"
                    ) from None
                raise
            except (ValueError, UnicodeError):
                # Malformed redirect Location / IDNA / request target
                # from the upstream is an upstream fault (502), not
                # caller input (400). UpstreamError handled above.
                raise UpstreamError(
                    "upstream returned malformed redirect or URL"
                ) from None
            finally:
                if conn is not None:
                    conn.close()
        raise UpstreamError("upstream redirected too many times")
    finally:
        watchdog.cancel()


def http_get_json(url, timeout=10, deadline_seconds=None):
    _https_guard(url)
    if deadline_seconds is None:
        deadline_seconds = UPSTREAM_DEADLINE_SECONDS
    deadline = time.monotonic() + deadline_seconds
    raw = _fetch_upstream(url, timeout, deadline)
    try:
        return json.loads(raw.decode("utf-8"))
    except RecursionError:
        # Deeply nested JSON within the byte cap: bad upstream data
        # (502), not an internal fault (500).
        raise UpstreamError(
            "upstream returned excessively nested JSON") from None
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpstreamError(f"upstream returned non-JSON: {exc}") from None


def http_get_text(url, timeout=10, deadline_seconds=None):
    _https_guard(url)
    if deadline_seconds is None:
        deadline_seconds = UPSTREAM_DEADLINE_SECONDS
    deadline = time.monotonic() + deadline_seconds
    raw = _fetch_upstream(url, timeout, deadline)
    for enc in ("utf-8-sig", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# 1) Holidays — DGPA work calendar
# Bundled 2026-2027 named holidays per the DGPA government office
# calendars, including named holidays that fall on a weekend (e.g.
# National Day 2026-10-10, a Saturday) alongside their observed /
# substitute weekday, so /check names them and /next finds them.
# 2027 totals 121 days off = 104 weekend days + 17 weekday holidays,
# no make-up workdays (weekend named days add names, not days off).
# Refresh from the official CSV via HOLIDAY_CSV_URL yearly; the CSV is
# applied per year only when it completely covers that year, otherwise
# that year's bundled data is used. Years with no bundled/CSV data are
# weekends-only and explicitly incomplete: weekday workday status is
# reported as unknown (null), never assumed.
# --------------------------------------------------------------------------
HOLIDAY_NAMES_EN = {
    "元旦": "New Year's Day", "春節": "Lunar New Year", "除夕": "Lunar New Year's Eve",
    "和平紀念日": "Peace Memorial Day", "兒童節": "Children's Day",
    "清明節": "Tomb Sweeping Day", "勞動節": "Labor Day",
    "端午節": "Dragon Boat Festival", "中秋節": "Mid-Autumn Festival",
    "教師節": "Teachers' Day", "國慶日": "National Day",
    "光復節": "Retrocession Day", "行憲紀念日": "Constitution Day",
    "補假": "Compensatory holiday", "補行上班": "Make-up workday",
}

# 2026 weekday public holidays (DGPA calendar; verify on refresh).
BUNDLED_HOLIDAYS = {
    2026: [
        ("2026-01-01", "New Year's Day"),
        ("2026-02-16", "Lunar New Year holiday"), ("2026-02-17", "Lunar New Year"),
        ("2026-02-18", "Lunar New Year holiday"), ("2026-02-19", "Lunar New Year holiday"),
        ("2026-02-20", "Lunar New Year holiday"),
        ("2026-02-27", "Peace Memorial Day (observed)"),
        ("2026-02-28", "Peace Memorial Day"),
        ("2026-04-03", "Children's Day (observed)"),
        ("2026-04-04", "Children's Day"),
        ("2026-04-05", "Tomb Sweeping Day"),
        ("2026-04-06", "Tomb Sweeping Day (observed)"),
        ("2026-05-01", "Labor Day"),
        ("2026-06-19", "Dragon Boat Festival"),
        ("2026-09-25", "Mid-Autumn Festival"),
        ("2026-09-28", "Teachers' Day"),
        ("2026-10-09", "National Day (observed)"),
        ("2026-10-10", "National Day"),
        ("2026-10-25", "Retrocession Day"),
        ("2026-10-26", "Retrocession Day (observed)"),
        ("2026-12-25", "Constitution Day"),
    ],
    # 2027 weekday public holidays (DGPA 2027 / ROC 116 calendar,
    # approved 2026-05-21). Lunar New Year break 2027-02-04..02-10:
    # 02-06/02-07 fall on the weekend, so 02-09/02-10 are substitute
    # days. 2027-12-31 is the observed day for 2028-01-01 (Saturday).
    2027: [
        ("2027-01-01", "New Year's Day"),
        ("2027-02-04", "Day before Lunar New Year's Eve"),
        ("2027-02-05", "Lunar New Year's Eve"),
        ("2027-02-06", "Lunar New Year"),
        ("2027-02-07", "Lunar New Year holiday"),
        ("2027-02-08", "Lunar New Year holiday"),
        ("2027-02-09", "Lunar New Year holiday (observed)"),
        ("2027-02-10", "Lunar New Year holiday (observed)"),
        ("2027-02-28", "Peace Memorial Day"),
        ("2027-03-01", "Peace Memorial Day (observed)"),
        ("2027-04-04", "Children's Day"),
        ("2027-04-05", "Tomb Sweeping Day"),
        ("2027-04-06", "Children's Day (observed)"),
        ("2027-04-30", "Labor Day (observed)"),
        ("2027-05-01", "Labor Day"),
        ("2027-06-09", "Dragon Boat Festival"),
        ("2027-09-15", "Mid-Autumn Festival"),
        ("2027-09-28", "Teachers' Day"),
        ("2027-10-10", "National Day"),
        ("2027-10-11", "National Day (observed)"),
        ("2027-10-25", "Retrocession Day"),
        ("2027-12-24", "Constitution Day (observed)"),
        ("2027-12-25", "Constitution Day"),
        ("2027-12-31", "New Year's Day 2028 (observed)"),
    ],
}


def parse_iso_date(value, field="date"):
    """Strict YYYY-MM-DD within a sane year range; shared by every
    date endpoint so 2026-02-30 and 2026-2-3 are both 400s."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise InvalidRequest(f"{field} must be YYYY-MM-DD, got {value!r}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise InvalidRequest(f"{field} is not a real calendar date: {value}") from None
    if not 2000 <= parsed.year <= 2100:
        raise InvalidRequest(f"{field} year must be between 2000 and 2100")
    return parsed


def parse_dgpa_csv(text):
    """Parse + validate DGPA CSV: 西元日期,星期,是否放假,備註
    (是否放假 2=holiday, 0=workday). Raises UpstreamError on malformed
    rows so a bad payload is rejected before it can enter the cache."""
    try:
        return _parse_dgpa_csv_rows(text)
    except csv.Error:
        # e.g. a field over csv's 128KB limit in an upstream error
        # page: unusable upstream data (502), not an internal 500.
        raise UpstreamError("DGPA CSV could not be parsed") from None


def _parse_dgpa_csv_rows(text):
    reader = csv.DictReader(io.StringIO(text))
    fields = reader.fieldnames or []
    if "西元日期" not in fields or "是否放假" not in fields:
        raise UpstreamError(
            f"DGPA CSV missing required columns (got {_brief(fields)}); "
            "upstream may have returned an error page")
    days = {}
    for row in reader:
        raw = (row.get("西元日期") or "").strip()
        flag = (row.get("是否放假") or "").strip()
        if not raw and not flag:
            continue  # tolerate blank lines
        if len(raw) != 8 or not raw.isdigit() or flag not in ("0", "2"):
            raise UpstreamError(f"malformed DGPA CSV row: {_brief(row)}")
        try:
            parsed = date(int(raw[:4]), int(raw[4:6]), int(raw[6:]))
        except ValueError:
            raise UpstreamError(f"invalid date in DGPA CSV: {raw}") from None
        iso = parsed.isoformat()
        if iso in days:
            raise UpstreamError(f"duplicate date in DGPA CSV: {iso}")
        is_holiday = flag == "2"
        note = (row.get("備註") or "").strip()
        days[iso] = {
            "date": iso,
            "weekday": parsed.strftime("%A"),
            "is_holiday": is_holiday,
            "is_makeup_workday": (not is_holiday) and "補行上班" in note,
            "name_en": HOLIDAY_NAMES_EN.get(note, note or None),
            "name_zh": note or None,
        }
    if not days:
        raise UpstreamError("DGPA CSV contained no day rows")
    return days


def _csv_covers_year(days, year):
    """True only if every date of the year is present; a single-year
    CSV must not shadow bundled data for other years."""
    d = date(year, 1, 1)
    while d.year == year:
        if d.isoformat() not in days:
            return False
        d += timedelta(days=1)
    return True


def _fetch_holiday_csv():
    days = parse_dgpa_csv(http_get_text(HOLIDAY_CSV_URL))
    years = {int(d[:4]) for d in days}
    if not any(_csv_covers_year(days, y) for y in years):
        raise UpstreamError(
            "DGPA CSV does not completely cover any year; refusing to cache")
    return days


def _computed_calendar(year):
    """Weekends + bundled named holidays (weekends-only if unbundled)."""
    named = dict(BUNDLED_HOLIDAYS.get(year, []))
    days = {}
    d = date(year, 1, 1)
    while d.year == year:
        iso = d.isoformat()
        weekend = d.weekday() >= 5
        days[iso] = {
            "date": iso,
            "weekday": d.strftime("%A"),
            "is_holiday": weekend or iso in named,
            "is_weekend": weekend,
            "is_makeup_workday": False,
            "name_en": named.get(iso),
        }
        d += timedelta(days=1)
    return days


def _calendar_with_status(year):
    """(calendar, data_status, complete) choosing the source per year:
    complete official CSV > bundled > weekends-only (incomplete).
    If the CSV is configured but unreachable and the year is bundled,
    serve bundled (labelled as such); with no fallback, propagate the
    upstream error instead of asserting weekends-only as fact."""
    if HOLIDAY_CSV_URL and not DEMO_MODE:
        try:
            days, _state, _fetched = CACHE.get_or_fetch(
                "holidays-csv", 24 * 3600, _fetch_holiday_csv,
                max_stale_age_seconds=7 * 24 * 3600)
        except Exception:
            if year not in BUNDLED_HOLIDAYS:
                raise
        else:
            if _csv_covers_year(days, year):
                cal = {d: v for d, v in days.items()
                       if d.startswith(f"{year}-")}
                return cal, "official_csv", True
            # CSV covers some other year: fall through to bundled /
            # weekends-only for this year instead of returning empty
            # data labelled official_csv.
    if year in BUNDLED_HOLIDAYS:
        return _computed_calendar(year), "bundled", True
    return _computed_calendar(year), "weekends_only", False


def holiday_calendar(year):
    """Return {iso_date: day_dict} for a year (see _calendar_with_status)."""
    return _calendar_with_status(year)[0]


def holiday_data_status(year):
    return _calendar_with_status(year)[1]


def holidays_for_year(year):
    cal, status, complete = _calendar_with_status(year)
    named = [v for v in cal.values() if v.get("name_en") and v["is_holiday"]]
    return {
        "year": year,
        "holidays": sorted(named, key=lambda x: x["date"]),
        # Date-set count: weekend named holidays are not double-counted.
        "holiday_count_including_weekends": sum(
            1 for v in cal.values() if v["is_holiday"]),
        "makeup_workdays": sorted(
            [v for v in cal.values() if v.get("is_makeup_workday")],
            key=lambda x: x["date"]),
        "data_status": status,
        "data_complete": complete,
    }


def holiday_check(iso):
    parsed = parse_iso_date(iso)
    cal, status, complete = _calendar_with_status(parsed.year)
    day = cal.get(iso)
    if day is None:
        raise ServiceUnavailable(f"no calendar data for {iso}")
    if complete:
        is_holiday, is_workday = day["is_holiday"], not day["is_holiday"]
        is_makeup = day.get("is_makeup_workday", False)
    else:
        # Incomplete year: a weekend may be a make-up workday and a
        # weekday may be an unlisted holiday; report unknown (astra P2).
        is_holiday = is_workday = is_makeup = None
    return {"date": iso, "weekday": parsed.strftime("%A"),
            "is_holiday": is_holiday, "is_workday": is_workday,
            "is_makeup_workday": is_makeup,
            "name_en": day.get("name_en"),
            "data_status": status, "data_complete": complete}


def next_holiday(from_iso):
    parsed = parse_iso_date(from_iso, field="from")
    for year in (parsed.year, parsed.year + 1):
        result = holidays_for_year(year)
        for h in result["holidays"]:
            if h["date"] > from_iso:
                return {"from": from_iso, "next_holiday": h,
                        "data_status": result["data_status"],
                        "data_complete": result["data_complete"]}
        if not result["data_complete"]:
            break  # cannot know the next named holiday in unknown years
    # Beyond bundled/CSV coverage: explicit 503, not a 400 blaming input.
    raise ServiceUnavailable(
        f"no upcoming named holiday in calendar data after {from_iso}; "
        f"bundled years: {sorted(BUNDLED_HOLIDAYS)} — refresh calendar "
        "or set HOLIDAY_CSV_URL")


# --------------------------------------------------------------------------
# 1b) Workday calculator — count / add working days over the same
# calendar index (per-year {iso: day} dicts, O(1) lookup per day).
# Unknown years are never guessed: count returns workdays:null with the
# known/unknown split, add refuses (503) rather than landing on a
# weekday whose holiday status is unknown.
# --------------------------------------------------------------------------
MAX_COUNT_DAYS = 1827   # ~5 years incl. leap days; bounds per-request work
MAX_ADD_WORKDAYS = 365


def _day_status(day, complete):
    """(is_workday, certain). In an incomplete year nothing is certain:
    a weekday may be an unlisted holiday and a weekend day may be a
    make-up workday, so weekends are reported as probably-off but
    uncertain, weekdays as unknown (None)."""
    if complete:
        return not day["is_holiday"], True
    if day["is_holiday"]:  # weekend in weekends-only data
        return False, False
    return None, False


def _calendar_index(years):
    """{year: (calendar, status, complete)} fetched once per year."""
    return {y: _calendar_with_status(y) for y in years}


def count_workdays(from_iso, to_iso):
    """Inclusive workday count between two dates (from <= to)."""
    start = parse_iso_date(from_iso, field="from")
    end = parse_iso_date(to_iso, field="to")
    if end < start:
        raise InvalidRequest("to must be on or after from")
    span = (end - start).days + 1
    if span > MAX_COUNT_DAYS:
        raise InvalidRequest(
            f"range too large: {span} days (max {MAX_COUNT_DAYS}); "
            "split the query")
    index = _calendar_index(range(start.year, end.year + 1))
    workdays = holidays = unknown = 0
    statuses = set()
    d = start
    while d <= end:
        cal, status, complete = index[d.year]
        statuses.add(status)
        st, certain = _day_status(cal[d.isoformat()], complete)
        if not certain:
            unknown += 1  # uncertain day: total must be null
            if st:
                workdays += 1
            elif st is False:
                holidays += 1
        elif st:
            workdays += 1
        else:
            holidays += 1
        d += timedelta(days=1)
    return {
        "from": from_iso, "to": to_iso, "calendar_days": span,
        # null (not a partial sum dressed as a total) when any weekday
        # in range has unknown holiday status.
        "workdays": workdays if unknown == 0 else None,
        "known_workdays": workdays, "days_off": holidays,
        "unknown_days": unknown,
        "data_status": statuses.pop() if len(statuses) == 1 else "mixed",
        "data_complete": unknown == 0,
    }


def add_workdays(from_iso, n):
    """Date n workdays after from_iso (negative = before; 0 = same date,
    even if it is a day off — documented, no silent roll-forward).

    Batch BY (additive): also explain the result, so a delivery/SLA
    promise can say *why* the date moved without extra quota calls.
    `days_off_skipped` counts every non-workday strictly between the
    start and result dates (weekends + named holidays; the start and
    result dates themselves are never counted, and n=0 skips nothing).
    `holidays_skipped` lists the named holidays among them, in
    chronological order even when n is negative. Invariant:
    |result - start| in calendar days == |n| + days_off_skipped."""
    start = parse_iso_date(from_iso, field="date")
    if isinstance(n, bool) or not isinstance(n, int):
        raise InvalidRequest("days must be an integer")
    if abs(n) > MAX_ADD_WORKDAYS:
        raise InvalidRequest(f"days must be between -{MAX_ADD_WORKDAYS} and "
                         f"{MAX_ADD_WORKDAYS}")
    if n == 0:
        cal, status, complete = _calendar_with_status(start.year)
        return {"date": from_iso, "days": 0, "result": from_iso,
                "result_weekday": start.strftime("%A"),
                "result_is_workday": _day_status(cal[from_iso], complete)[0],
                "days_off_skipped": 0, "holidays_skipped": [],
                "data_status": status, "data_complete": complete}
    step = 1 if n > 0 else -1
    remaining = abs(n)
    d, index, statuses = start, {}, set()
    skipped = []  # named holidays passed over, traversal order
    # Hard iteration bound: 365 workdays span < 800 calendar days even
    # across Lunar New Year breaks; never loop unbounded.
    for _ in range(1200):
        d += timedelta(days=step)
        if not 2000 <= d.year <= 2100:
            raise ServiceUnavailable(
                "workday result outside supported year range 2000-2100")
        if d.year not in index:
            index[d.year] = _calendar_with_status(d.year)
        cal, status, complete = index[d.year]
        statuses.add(status)
        st, certain = _day_status(cal[d.isoformat()], complete)
        if not certain:
            raise ServiceUnavailable(
                f"cannot add {n} workdays from {from_iso}: holiday data "
                f"for {d.year} is incomplete (holiday/make-up status "
                "unknown); refresh calendar or set HOLIDAY_CSV_URL")
        if st:
            remaining -= 1
            if remaining == 0:
                # Chronological even for negative n (traversal was
                # backwards); buyers render this list as-is.
                skipped.sort(key=lambda h: h["date"])
                return {"date": from_iso, "days": n,
                        "result": d.isoformat(),
                        "result_weekday": d.strftime("%A"),
                        "result_is_workday": True,
                        # Every stepped day was either a counted workday
                        # or a skipped day off; no third possibility.
                        "days_off_skipped": abs((d - start).days) - abs(n),
                        "holidays_skipped": skipped,
                        "data_status": (statuses.pop()
                                        if len(statuses) == 1 else "mixed"),
                        "data_complete": True}
        else:
            day = cal[d.isoformat()]
            if day.get("name_en"):
                skipped.append({"date": d.isoformat(),
                                "weekday": d.strftime("%A"),
                                "name_en": day["name_en"]})
    raise ServiceUnavailable("workday search exceeded safety bound")


# --------------------------------------------------------------------------
# 2) Weather — CWA F-C0032-001 (36-hour forecast, 22 counties/cities)
# --------------------------------------------------------------------------
CITY_EN_TO_ZH = {
    "Taipei": "臺北市", "New Taipei": "新北市", "Taoyuan": "桃園市",
    "Taichung": "臺中市", "Tainan": "臺南市", "Kaohsiung": "高雄市",
    "Keelung": "基隆市", "Hsinchu City": "新竹市", "Hsinchu County": "新竹縣",
    "Miaoli": "苗栗縣", "Changhua": "彰化縣", "Nantou": "南投縣",
    "Yunlin": "雲林縣", "Chiayi City": "嘉義市", "Chiayi County": "嘉義縣",
    "Pingtung": "屏東縣", "Yilan": "宜蘭縣", "Hualien": "花蓮縣",
    "Taitung": "臺東縣", "Penghu": "澎湖縣", "Kinmen": "金門縣",
    "Lienchiang": "連江縣",
}
ELEMENT_EN = {"Wx": "weather", "PoP": "precipitation_probability_percent",
              "MinT": "min_temperature_c", "MaxT": "max_temperature_c",
              "CI": "comfort_index_zh"}


def _parse_cwa_time(value):
    """CWA timestamps are naive Asia/Taipei local time."""
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=TAIPEI_TZ)
    except ValueError:
        raise UpstreamError(
            f"unparseable CWA timestamp: {_brief(value)}") from None


def validate_cwa_payload(payload, now=None):
    """Schema + freshness validation, run inside the cache fetcher so
    an HTTP-200 error page / truncated payload never enters the cache.
    Requires every known city, the core elements, parseable periods,
    and at least one period that has not already ended."""
    now = now or taipei_now()
    if not isinstance(payload, dict):
        raise UpstreamError("CWA payload is not a JSON object")
    if str(payload.get("success", "")).lower() not in ("true", "1"):
        raise UpstreamError(
            f"CWA payload success={_brief(payload.get('success'))}, not true")
    records = payload.get("records")
    if not isinstance(records, dict):
        raise UpstreamError("CWA payload records is not a JSON object")
    locations = records.get("location")
    if not isinstance(locations, list) or not locations:
        raise UpstreamError("CWA payload has no records.location list")
    names = [loc.get("locationName") for loc in locations
             if isinstance(loc, dict)]
    if len(names) != len(set(names)):
        raise UpstreamError("CWA payload has duplicate locationName entries")
    by_name = {loc.get("locationName"): loc for loc in locations
               if isinstance(loc, dict)}
    missing = [zh for zh in CITY_EN_TO_ZH.values() if zh not in by_name]
    if missing:
        raise UpstreamError(f"CWA payload missing cities: {missing}")
    latest_end = None
    for zh, loc in by_name.items():
        elements = loc.get("weatherElement")
        if not isinstance(elements, list) or not elements:
            raise UpstreamError(f"CWA location {str(zh)[:40]} has no weatherElement")
        seen = set()
        for el in elements:
            if not isinstance(el, dict):
                raise UpstreamError(f"CWA location {str(zh)[:40]} has malformed element")
            name = el.get("elementName")
            if name not in ELEMENT_EN:
                continue
            seen.add(name)
            times = el.get("time")
            if not isinstance(times, list) or not times:
                raise UpstreamError(f"CWA {str(zh)[:40]}/{name} has no time periods")
            for t in times:
                if not isinstance(t, dict) or "startTime" not in t \
                        or "endTime" not in t:
                    raise UpstreamError(f"CWA {str(zh)[:40]}/{name} period malformed")
                start = _parse_cwa_time(t["startTime"])
                end = _parse_cwa_time(t["endTime"])
                if end <= start:
                    raise UpstreamError(f"CWA {str(zh)[:40]}/{name} period end <= start")
                if not isinstance(t.get("parameter"), dict) \
                        or t["parameter"].get("parameterName") is None:
                    raise UpstreamError(f"CWA {str(zh)[:40]}/{name} missing parameterName")
                latest_end = end if latest_end is None else max(latest_end, end)
        if not {"Wx", "PoP", "MinT", "MaxT"} <= seen:
            raise UpstreamError(f"CWA location {str(zh)[:40]} missing core elements")
    if latest_end is None or latest_end <= now:
        raise UpstreamError(
            f"CWA forecast periods all ended by {latest_end}; refusing "
            "to cache/serve expired forecast as live")
    return payload


def parse_cwa_forecast(payload, city_en):
    records = (payload or {}).get("records") if isinstance(payload, dict) else None
    if not isinstance(records, dict):
        raise UpstreamError("CWA payload records is not a JSON object")
    locations = records.get("location") or []
    zh = CITY_EN_TO_ZH[city_en]
    loc = next((l for l in locations
                if isinstance(l, dict) and l.get("locationName") == zh), None)
    if loc is None:
        raise UpstreamError(f"city not in CWA response: {city_en}")
    periods = {}
    for el in loc.get("weatherElement") or []:
        if not isinstance(el, dict):
            continue
        key = ELEMENT_EN.get(el.get("elementName"))
        if not key:
            continue
        for t in el.get("time") or []:
            if not isinstance(t, dict) or "startTime" not in t:
                raise UpstreamError("malformed CWA time period")
            slot = periods.setdefault(t["startTime"], {"start": t["startTime"],
                                                        "end": t.get("endTime")})
            raw = (t.get("parameter") or {}).get("parameterName")
            if raw is not None and key != "weather" \
                    and re.fullmatch(r"-?\d+", str(raw)):
                try:
                    slot[key] = int(raw)
                except ValueError:
                    # Absurd digit count (>4300) in an upstream numeric
                    # field: unusable upstream data (502), not a 500.
                    raise UpstreamError(
                        "CWA numeric parameterName out of range") from None
            else:
                slot[key] = raw
    if not periods:
        raise UpstreamError(f"no forecast periods for {city_en} in CWA response")
    return {"city_en": city_en, "city_zh": zh,
            "forecast_periods": [periods[k] for k in sorted(periods)]}


def weather_forecast(city_en):
    city_en = next((c for c in CITY_EN_TO_ZH if c.lower() == city_en.strip().lower()), city_en)
    if city_en not in CITY_EN_TO_ZH:
        raise InvalidRequest(f"unknown city; valid: {sorted(CITY_EN_TO_ZH)}")
    if DEMO_MODE:
        payload = load_fixture("cwa_forecast.json")  # 503 if not shipped
        out = parse_cwa_forecast(payload, city_en)
        out["data_status"] = "demo_fixture_not_live"
        out["cache_status"] = "demo_fixture"
        out["fetched_at"] = None
        return out
    if not CWA_API_KEY:
        # Never silently serve the stale demo fixture in production
        # (and it may not even be shipped): say 503, explicitly.
        raise ServiceUnavailable(
            "weather unavailable: CWA_API_KEY not configured on server")
    url = ("https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-C0032-001"
           f"?Authorization={urllib.parse.quote(CWA_API_KEY)}&format=JSON")
    # Validate inside the fetcher: only good payloads are cached.
    payload, state, fetched_at = CACHE.get_or_fetch(
        "cwa-f0032", 30 * 60,
        lambda: validate_cwa_payload(http_get_json(url)),
        max_stale_age_seconds=6 * 3600)
    out = parse_cwa_forecast(payload, city_en)
    now = taipei_now()
    current = [p for p in out["forecast_periods"]
               if _parse_cwa_time(p["end"]) > now]
    if not current:
        raise ServiceUnavailable(
            "weather forecast periods have all ended; upstream refresh "
            "is failing and cached data is no longer usable")
    out["forecast_periods"] = current
    out["data_status"] = "stale" if state == "stale" else "live"
    out["cache_status"] = state
    out["fetched_at"] = fetched_at
    return out


# --------------------------------------------------------------------------
# 3) FX — CBC daily NTD/USD closing rate (statistical DB item BP01D01en)
# --------------------------------------------------------------------------
def parse_cbc_rate(payload):
    """Latest (date, rate) from CBC payloads.

    Accepts the current CBC closing-rate HTML table (rows
    YYYY/MM/DD + rate) and the legacy API-JSON dataset shape.
    AUDIT 2026-12-11: the old BP01D01en API-JSON file is discontinued
    (meta.last_updated 2012-06-29, last row 2012-05-31 / 29.86) yet was
    served as "live" — now rejected by the staleness guard below.
    """
    pairs = []
    if isinstance(payload, str):
        for y, m, dd, v in re.findall(
                r"(\d{4})/(\d{2})/(\d{2})</span></td>\s*"
                r"<td[^>]*><span>([0-9.]+)</span>", payload):
            try:
                pairs.append((f"{y}-{m}-{dd}", float(v)))
            except ValueError:
                continue  # e.g. "31..5" in a malformed upstream table
    else:
        # Iterative walk: a deeply nested payload must not turn into
        # a RecursionError (500) instead of "no valid rows" (502).
        stack = [payload]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                if (len(node) >= 2 and isinstance(node[0], str)
                        and re.fullmatch(r"\d{8}", node[0])):
                    try:
                        pairs.append((f"{node[0][:4]}-{node[0][4:6]}-{node[0][6:]}",
                                      float(node[1])))
                    except (TypeError, ValueError, OverflowError):
                        pass
                stack.extend(node)
            elif isinstance(node, dict):
                stack.extend(node.values())
    valid = []
    for d, v in pairs:
        if not (math.isfinite(v) and 10 < v < 100):
            continue
        try:
            parsed = date.fromisoformat(d)
        except ValueError:
            continue  # e.g. 2026-02-30 in a malformed upstream table
        valid.append((parsed, v))
    if not valid:
        raise UpstreamError("no valid rate rows in CBC payload")
    valid.sort()
    latest, rate = valid[-1]
    age = (taipei_today() - latest).days
    if age > 14:  # discontinued/stale upstream must not pose as live
        raise UpstreamError(
            f"CBC rate stale: latest {latest.isoformat()} ({age}d old)")
    if age < 0:
        raise UpstreamError(
            f"CBC rate date in the future: {latest.isoformat()}")
    return {"date": latest.isoformat(), "pair": "USD/TWD", "rate": rate,
            "meaning": "TWD per 1 USD, interbank spot closing rate"}


CBC_RATE_URL = "https://www.cbc.gov.tw/en/lp-700-2-1-20.html"


def fx_usd_twd():
    if DEMO_MODE:
        payload = load_fixture("cbc_rate.json")  # 503 if not shipped
        # Fixture dates are illustrative; bypass staleness via direct parse
        # of its rows without the live guard by temporarily trusting shape.
        rows = payload.get("dataset", [])
        if not rows:
            raise ServiceUnavailable("empty fx fixture")
        d, v = sorted(rows)[-1]
        out = {"date": f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:]}",
               "pair": "USD/TWD", "rate": float(v),
               "meaning": "TWD per 1 USD, interbank spot closing rate"}
        out["data_status"] = "demo_fixture_not_live"
        out["cache_status"] = "demo_fixture"
        out["fetched_at"] = None
        return out
    # Parse/validate inside the fetcher: an error page or stale table
    # raises before caching and never displaces the last good rate.
    cached, state, fetched_at = CACHE.get_or_fetch(
        "cbc-closing-rate", 3600,
        lambda: parse_cbc_rate(http_get_text(CBC_RATE_URL)),
        max_stale_age_seconds=3 * 24 * 3600)
    out = dict(cached)
    if (taipei_today() - date.fromisoformat(out["date"])).days > 14:
        raise ServiceUnavailable(
            f"CBC rate too old to serve: latest {out['date']}")
    out["data_status"] = "stale" if state == "stale" else "live"
    out["cache_status"] = state
    out["fetched_at"] = fetched_at
    return out


def fx_convert(amount, from_cur, to_cur):
    # Validate everything caller-controlled before any upstream I/O.
    if (from_cur, to_cur) not in (("USD", "TWD"), ("TWD", "USD")):
        raise InvalidRequest("only USD<->TWD supported")
    try:
        finite = math.isfinite(amount)
    except (TypeError, OverflowError):
        finite = False  # e.g. int too large to convert to float
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) \
            or not finite or amount < 0:
        raise InvalidRequest("amount must be a finite number >= 0")
    fx = fx_usd_twd()
    rate = fx["rate"]
    try:
        result = amount * rate if from_cur == "USD" else amount / rate
    except OverflowError:
        raise InvalidRequest(
            "converted amount is too large (overflow)") from None
    if not math.isfinite(result):
        raise InvalidRequest("converted amount is too large (overflow)")
    return {"amount": amount, "from": from_cur, "to": to_cur,
            "rate_usd_twd": rate, "result": round(result, 4),
            "rate_date": fx["date"], "data_status": fx["data_status"],
            "cache_status": fx.get("cache_status"),
            "fetched_at": fx.get("fetched_at")}


# --------------------------------------------------------------------------
# 4) Coverage — what data this deployment can authoritatively answer,
# from which source/version, and when it last refreshed. Lets
# subscribers check holiday-year coverage before scheduling/payroll
# runs instead of discovering null/503 mid-batch. Never exposes
# secrets, API keys or configured URLs (only configured booleans).
# --------------------------------------------------------------------------
def _freshness_of(peeked):
    """Freshness fields from ONE cache snapshot, so a concurrent
    refresh cannot pair an old value with a new timestamp."""
    if peeked is None:
        return {"last_refresh": None, "cache_age_seconds": None}
    _value, fetched_at, age = peeked
    return {"last_refresh": fetched_at, "cache_age_seconds": round(age)}


def _csv_revision(days, complete_years):
    """Content hash identifying the exact official-CSV calendar in
    cache (refresh time alone is not a dataset version: the source
    file can change without the fetch time explaining what changed)."""
    rows = sorted(
        (iso, bool(v.get("is_holiday")), bool(v.get("is_makeup_workday")),
         v.get("name_zh") or v.get("name_en") or "")
        for iso, v in days.items() if int(iso[:4]) in complete_years)
    digest = hashlib.sha256(
        json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def coverage():
    bundled_years = sorted(BUNDLED_HOLIDAYS)
    csv_years, csv_status, csv_revision = [], "not_configured", None
    holiday_freshness = _freshness_of(CACHE.peek("holidays-csv"))
    if DEMO_MODE:
        csv_status = "demo_mode"
    elif HOLIDAY_CSV_URL:
        # Same cached fetch the holiday endpoints use (24h TTL, bounded
        # stale): coverage reports the years that fetch actually covers.
        # A failed fetch degrades this section, never the whole response,
        # and the error detail is withheld (it can embed the source URL).
        try:
            days, state, fetched_at = CACHE.get_or_fetch(
                "holidays-csv", 24 * 3600, _fetch_holiday_csv,
                max_stale_age_seconds=7 * 24 * 3600)
            # Parsing/completeness/hash inside the degradation boundary:
            # malformed cached output degrades, never 500s coverage.
            csv_years = sorted(y for y in {int(d[:4]) for d in days}
                               if _csv_covers_year(days, y))
            csv_revision = _csv_revision(days, set(csv_years))
        except Exception:
            csv_years, csv_revision = [], None
            csv_status = "unavailable_bundled_fallback"
        else:
            csv_status = "stale" if state == "stale" else "ok"
            holiday_freshness = {
                "last_refresh": fetched_at,
                "cache_age_seconds": _freshness_of(
                    CACHE.peek("holidays-csv"))["cache_age_seconds"]}
    authoritative = sorted(set(bundled_years) | set(csv_years))
    weather_status = ("demo_fixture_not_live" if DEMO_MODE
                      else "live_upstream_configured" if CWA_API_KEY
                      else "not_configured")
    fx_peek = CACHE.peek("cbc-closing-rate")
    return {
        "service": "taiwan-open-data-api",
        "version": API_VERSION,
        "generated_at": taipei_now().isoformat(timespec="seconds"),
        "timezone": "Asia/Taipei",
        "demo_mode": DEMO_MODE,
        "endpoints": sorted(ROUTES),
        "holidays": {
            "source": "DGPA government work calendar",
            "dataset": "data.gov.tw dataset 14718",
            "license": "OGDL-Taiwan-1.0",
            "bundled_years": bundled_years,
            "bundled_calendar_version": BUNDLED_CALENDAR_VERSION,
            "official_csv_configured": bool(HOLIDAY_CSV_URL) and not DEMO_MODE,
            "official_csv_status": csv_status,
            "official_csv_complete_years": csv_years,
            "official_csv_revision": csv_revision,
            # Years whose every day is known (named holidays + make-up
            # workdays). Outside these, weekday status is null/503,
            # never guessed — see data_complete on holiday responses.
            "authoritative_years": authoritative,
            "data_status_by_year": {
                str(y): ("official_csv" if y in csv_years else "bundled")
                for y in authoritative},
            **holiday_freshness,
        },
        "weather": {
            "source": "Central Weather Administration (CWA)",
            "dataset": "opendata.cwa.gov.tw F-C0032-001",
            "license": "OGDL-Taiwan-1.0",
            "forecast": "36-hour, 22 counties/cities",
            "cities": len(CITY_EN_TO_ZH),
            "data_status": weather_status,
            "cache_ttl_seconds": 30 * 60,
            **_freshness_of(CACHE.peek("cwa-f0032")),
        },
        "fx": {
            "source": "Central Bank of the Republic of China (Taiwan) (CBC)",
            "dataset": "NTD/USD interbank spot closing rate",
            "license": "OGDL-Taiwan-1.0",
            "pair": "USD/TWD",
            "data_status": ("demo_fixture_not_live" if DEMO_MODE
                            else "live_upstream_configured"),
            # Rate date of the cached value, if any (null until first
            # fetch after a restart); coverage itself never fetches FX.
            "cached_rate_date": (fx_peek[0].get("date")
                                 if fx_peek and isinstance(fx_peek[0], dict)
                                 else None),
            "cache_ttl_seconds": 3600,
            "stale_rejected_after_days": 14,
            **_freshness_of(fx_peek),
        },
        "limits": {
            "workdays_count_max_calendar_days": MAX_COUNT_DAYS,
            "workdays_add_max_abs_days": MAX_ADD_WORKDAYS,
            "supported_year_range": [2000, 2100],
        },
        "attribution": ATTRIBUTION,
    }


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------
def authorized(headers):
    """Fail closed: only an exact proxy-secret match passes, except
    explicit local development (DEMO_MODE + ALLOW_DIRECT_ACCESS).
    A missing/blank secret never authorizes. Comparison is on bytes so
    a non-ASCII header yields 403 instead of raising TypeError."""
    if ALLOW_DIRECT and DEMO_MODE:
        return True
    if not (PROXY_SECRET or "").strip():
        return False
    sent = headers.get("X-RapidAPI-Proxy-Secret", "") if headers else ""
    if not isinstance(sent, str):
        return False
    return hmac.compare_digest(sent.encode("utf-8", "surrogatepass"),
                               PROXY_SECRET.encode("utf-8"))


ROUTES = {}


def route(path):
    def deco(fn):
        ROUTES[path] = fn
        return fn
    return deco


@route("/health")
def health(q):
    return 200, {"status": "ok", "service": "taiwan-open-data-api",
                 "version": API_VERSION, "demo_mode": DEMO_MODE,
                 "gateway_auth_configured": bool((PROXY_SECRET or "").strip())}


@route("/v1/coverage")
def coverage_route(q):
    # Protected like every /v1 endpoint (only /health is public):
    # coverage reveals deployment configuration shape, so it stays
    # behind the gateway even though it contains no secrets.
    return 200, coverage()


@route("/v1/holidays")
def holidays(q):
    raw = q.get("year", [str(taipei_today().year)])[0]
    if not re.fullmatch(r"\d{4}", str(raw)):
        raise InvalidRequest("year must be a 4-digit year")
    year = int(raw)
    if not 2000 <= year <= 2100:
        raise InvalidRequest("year must be between 2000 and 2100")
    return 200, {**holidays_for_year(year), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/check")
def holidays_check(q):
    if "date" not in q:
        raise InvalidRequest("missing required query parameter: date (YYYY-MM-DD)")
    iso = q["date"][0]
    parse_iso_date(iso)
    return 200, {**holiday_check(iso), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/next")
def holidays_next(q):
    from_iso = q.get("from", [taipei_today().isoformat()])[0]
    parse_iso_date(from_iso, field="from")
    return 200, {**next_holiday(from_iso), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/workdays/count")
def workdays_count(q):
    for name in ("from", "to"):
        if name not in q:
            raise InvalidRequest(
                f"missing required query parameter: {name} (YYYY-MM-DD)")
    return 200, {**count_workdays(q["from"][0], q["to"][0]),
                 "attribution": ATTRIBUTION["holidays"]}


@route("/v1/workdays/add")
def workdays_add(q):
    if "date" not in q:
        raise InvalidRequest("missing required query parameter: date (YYYY-MM-DD)")
    raw = q.get("days", ["1"])[0]
    if not re.fullmatch(r"-?\d+", str(raw)):
        raise InvalidRequest("days must be an integer")
    try:
        days = int(raw)
    except ValueError:
        # >4300 digits: Python's int-conversion limit; caller input
        # error (400), not an internal 500.
        raise InvalidRequest("days must be an integer") from None
    return 200, {**add_workdays(q["date"][0], days),
                 "attribution": ATTRIBUTION["holidays"]}


@route("/v1/weather/forecast")
def weather(q):
    city = q.get("city", ["Taipei"])[0]
    return 200, {**weather_forecast(city), "attribution": ATTRIBUTION["weather"]}


@route("/v1/weather/cities")
def cities(q):
    return 200, {"cities": sorted(CITY_EN_TO_ZH),
                 "attribution": ATTRIBUTION["weather"]}


@route("/v1/fx/usd-twd")
def fx(q):
    return 200, {**fx_usd_twd(), "attribution": ATTRIBUTION["fx"]}


@route("/v1/fx/convert")
def convert(q):
    if "amount" not in q:
        raise InvalidRequest("missing required query parameter: amount")
    try:
        amount = float(q["amount"][0])
    except ValueError:
        raise InvalidRequest("amount must be a number") from None
    return 200, {**fx_convert(amount, q.get("from", ["USD"])[0].upper(),
                              q.get("to", ["TWD"])[0].upper()),
                 "attribution": ATTRIBUTION["fx"]}


# Canonical failure contract (Batch K): every error body carries a
# stable machine-readable `code` + `retryable` alongside the human
# `error` message (kept for backward compatibility). Clients branch
# on status/code, never on message text. api-manifest.json and the
# OpenAPI error responses are generated from these two dicts by
# tools/build_manifest.py; tests fail if they drift.
ERROR_CONTRACT = {
    400: {"code": "invalid_request", "retryable": False,
          "meaning": "Bad/missing input; fix the request, do not retry as-is."},
    403: {"code": "gateway_auth_required", "retryable": False,
          "meaning": "Call through the RapidAPI gateway with a valid key."},
    404: {"code": "not_found", "retryable": False,
          "meaning": "Unknown path (only revealed after gateway auth)."},
    405: {"code": "method_not_allowed", "retryable": False,
          "meaning": "Only GET is supported (HEAD only on /health)."},
    500: {"code": "internal_error", "retryable": False,
          "meaning": "Unexpected server fault; details are not exposed."},
    502: {"code": "upstream_unavailable", "retryable": True,
          "meaning": "Live upstream failed or returned unusable data; retry later."},
    503: {"code": "service_unavailable", "retryable": True,
          "meaning": "Not configured / no usable data / outside authoritative coverage; check /v1/coverage. retryable=true means it may succeed later unchanged (e.g. after a calendar refresh), not retry immediately."},
}
# Error statuses each endpoint can actually return (404/405 are global).
ENDPOINT_ERRORS = {
    "/v1/coverage": [403, 500],
    "/v1/holidays": [400, 403, 500, 502],
    "/v1/holidays/check": [400, 403, 500, 502, 503],
    "/v1/holidays/next": [400, 403, 500, 502, 503],
    "/v1/workdays/count": [400, 403, 500, 502],
    "/v1/workdays/add": [400, 403, 500, 502, 503],
    "/v1/weather/forecast": [400, 403, 500, 502, 503],
    "/v1/weather/cities": [403, 500],
    "/v1/fx/usd-twd": [403, 500, 502, 503],
    "/v1/fx/convert": [400, 403, 500, 502, 503],
}


def error_body(status, message, **extra):
    spec = ERROR_CONTRACT[status]
    return {"error": message, "code": spec["code"],
            "retryable": spec["retryable"], **extra}



class Handler(BaseHTTPRequestHandler):
    # Socket read timeout (headers + request line): slow-loris
    # connections are dropped instead of holding a worker forever.
    timeout = SOCKET_TIMEOUT_SECONDS

    def do_HEAD(self):  # uptime pingers / Render health checks
        if urllib.parse.urlparse(self.path).path.rstrip("/") in ("", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=60")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:  # HEAD is health-only; headers-only 405 (no body on HEAD)
            self.send_response(405)
            self.send_header("Allow", "GET")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()

    def _method_not_allowed(self):
        self._send(405, error_body(
            405, "method not allowed; use GET"), extra_headers={"Allow": "GET"})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = _method_not_allowed

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        # keep_blank_values: an explicitly blank parameter (?city=)
        # is bad input (400), not an omitted one silently defaulted
        # (Taipei / current year / days=1 / USD->TWD).
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        public = path == "/health"
        if not public and not authorized(self.headers):
            return self._send(403, error_body(
                403, "direct access forbidden; use the RapidAPI gateway"))
        fn = ROUTES.get(path)
        if fn is None:
            return self._send(404, error_body(
                404, "not found", endpoints=sorted(ROUTES)))
        try:
            status, body = fn(query)
        except ServiceUnavailable as exc:
            return self._send(503, error_body(
                503, str(exc), data_status="unavailable"))
        except UpstreamError as exc:  # upstream fault, not caller's input
            return self._send(502, error_body(
                502, f"upstream unavailable: {exc}",
                data_status="unavailable"))
        except InvalidRequest as exc:
            return self._send(400, error_body(400, str(exc)))
        except OSError as exc:
            # Network/timeout talking to an upstream. Never echo str(exc):
            # it can embed the upstream URL (and its API key).
            return self._send(502, error_body(
                502, f"upstream unavailable: network error "
                     f"({type(exc).__name__})",
                data_status="unavailable"))
        except Exception:
            # Programming fault, not the caller's or upstream's: honest
            # 500, no internals leaked. (Was: mislabelled 502 + str(exc).)
            return self._send(500, error_body(500, "internal error"))
        self._send(status, body, public=public)

    def _send(self, status, body, public=False, extra_headers=None):
        # allow_nan=False: never emit non-standard JSON Infinity/NaN.
        data = json.dumps(body, ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if status != 200:
            cache_control = "no-store"
        elif public:
            cache_control = "public, max-age=60"
        else:
            # Authenticated/paid responses must never enter a shared
            # cache that could replay them without gateway auth.
            cache_control = "private, max-age=300"
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep logs clean; host platform logs requests
        pass


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard concurrency bound: at most
    max_connections handler threads exist; excess connections are
    closed immediately instead of spawning unbounded threads, and
    every accepted socket gets a read timeout before its thread runs."""
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, server_address, handler_class,
                 max_connections=None, socket_timeout=None):
        self.max_connections = max_connections or MAX_CONNECTIONS
        self.socket_timeout = socket_timeout or SOCKET_TIMEOUT_SECONDS
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(server_address, handler_class)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.close()
            except OSError:
                pass
            return
        try:
            request.settimeout(self.socket_timeout)
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def main():
    validate_config()  # fail closed: refuse unauthenticated production
    port = int(os.environ.get("PORT", "8080"))
    BoundedThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
