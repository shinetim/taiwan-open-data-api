#!/usr/bin/env python3
"""Taiwan Open Data English API — single-file Python client (stdlib only).

Copy this file into your project; there is nothing to pip install.
It is an example client, not a published package: pin the copy you ship
and check docs/CHANGELOG.md before upgrading it.

Quota-safe by design (every attempt, including a retry, can count
against your RapidAPI plan):
  * the key comes from the RAPIDAPI_KEY environment variable, never code;
  * required parameters are checked locally before any request is sent;
  * HTTP answers (400/403/404/405/429/5xx) are NEVER retried — auth,
    quota and bad-input failures do not fix themselves, and retrying a
    429 only burns more quota;
  * a timeout / network error (e.g. the ~50 s cold start) is retried
    exactly once, never in a loop;
  * responses are cached in memory per endpoint (coverage/holidays
    daily, weather ~30 min, FX 1 h) so a batch job does not re-buy the
    same answer. Pass cache=False if you manage caching yourself.

API and network failures raise TaiwanOpenDataError with .status,
.code and .retryable — branch on those, never on the message text.
On a 429 the error also carries .retry_after (seconds, parsed from
the Retry-After header in either delta-seconds or HTTP-date form,
or None if the gateway sent none) and .rate_limit (the raw
x-ratelimit-* header values the gateway sent, {} if none). After
any answered request, client.last_rate_limit holds the same header
dict from the most recent response, so you can slow down BEFORE
the quota wall instead of discovering it via a 429. See
docs/rate-limits-and-quota.md — a 429 is never retried for you.
Local misuse (missing key/parameter) raises ValueError before any
request is sent. `retryable` means "may
succeed later unchanged", not "retry immediately in a loop".

    import os
    from taiwan_open_data import TaiwanOpenData
    api = TaiwanOpenData()                 # reads RAPIDAPI_KEY
    print(api.coverage()["holidays"]["authoritative_years"])
    print(api.holiday_check("2026-10-09")["is_workday"])   # False
"""
import copy
import datetime
import email.utils
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = "https://taiwan-open-data-english-api.p.rapidapi.com"

# Cache lifetimes in seconds, matching docs/quickstart.md guidance.
_TTL = {
    "/v1/coverage": 86400,
    "/v1/holidays": 86400,
    "/v1/holidays/check": 86400,
    "/v1/holidays/next": 86400,
    "/v1/workdays/count": 86400,
    "/v1/workdays/add": 86400,
    "/v1/weather/cities": 86400,
    "/v1/weather/forecast": 1800,
    "/v1/fx/usd-twd": 3600,
    "/v1/fx/convert": 3600,
}


# Absolute stale bounds from fetched_at (docs/caching.md): a stale
# answer must never be held past these, however short the backoff.
_STALE_BOUND = {"/v1/weather/forecast": 6 * 3600,
                "/v1/fx/usd-twd": 3 * 86400,
                "/v1/fx/convert": 3 * 86400}

def _until_taipei_midnight(now=None):
    """Seconds to next Asia/Taipei midnight (UTC+8, no DST). Omitted
    year/from mean Taipei today/this year, so their cache must stop
    at the boundary, not 1h after a 23:59 call (Batch AT sol P2)."""
    tz = datetime.timezone(datetime.timedelta(hours=8))
    now = now or datetime.datetime.now(tz)
    nxt = (now + datetime.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return max(0.0, (nxt - now).total_seconds())

def _cache_life(path, ttl, body, now=None):
    life = _TTL.get(path, 0) if ttl is None else ttl
    status = body.get("data_status") if isinstance(body, dict) else None
    if status == "demo_fixture_not_live":
        return 0
    if status == "stale":
        life = min(life, 60)
        bound = _STALE_BOUND.get(path)
        fetched = body.get("fetched_at")
        if bound and isinstance(fetched, str):
            try:
                at = datetime.datetime.fromisoformat(
                    fetched.replace("Z", "+00:00"))
                if at.tzinfo is None:
                    at = at.replace(tzinfo=datetime.timezone.utc)
                age = ((now or datetime.datetime.now(
                    datetime.timezone.utc)) - at).total_seconds()
                life = min(life, max(0.0, bound - age))
            except ValueError:
                pass
    return life

class TaiwanOpenDataError(Exception):
    """One error type for every failure. Branch on status/code."""

    def __init__(self, status, code, retryable, message,
                 retry_after=None, rate_limit=None):
        super().__init__(message)
        self.status = status          # HTTP status, or None if no answer
        self.code = code              # e.g. "invalid_request"
        self.retryable = bool(retryable)
        # Seconds to wait before ONE manual retry, from Retry-After;
        # None = gateway sent no usable hint (do not guess a loop).
        self.retry_after = retry_after
        # Raw x-ratelimit-* values as sent (strings), {} if absent.
        self.rate_limit = dict(rate_limit or {})


_RATE_HEADERS = {
    "x-ratelimit-requests-limit": "requests_limit",
    "x-ratelimit-requests-remaining": "requests_remaining",
    "x-ratelimit-requests-reset": "requests_reset",
    "x-ratelimit-limit": "limit",
    "x-ratelimit-remaining": "remaining",
    "x-ratelimit-reset": "reset",
}


def _header(headers, name):
    """Case-insensitive header read for HTTPMessage or plain dict."""
    if not headers:
        return None
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is None and isinstance(headers, dict):
        for key, val in headers.items():
            if str(key).lower() == name:
                return val
    return value


def _rate_limit(headers):
    out = {}
    for wire, key in _RATE_HEADERS.items():
        value = _header(headers, wire)
        if value is not None:
            out[key] = str(value)
    return out


def _retry_after(headers):
    """Retry-After as seconds: delta-seconds OR HTTP-date, else None.

    A date in the past means 0 (window already reset). Garbage,
    negatives and non-finite values are None, never 0: treating a
    broken hint as "retry now" is how retry storms start.
    """
    raw = _header(headers, "retry-after")
    if raw is None:
        return None
    raw = str(raw).strip()
    if re.fullmatch(r"\d+(\.\d+)?", raw):
        seconds = float(raw)  # 400 digits -> inf: not a usable hint
        return seconds if math.isfinite(seconds) else None
    if not re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun),", raw):
        return None  # not delta-seconds, not an HTTP-date: no hint
    try:
        when = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    delta = (when - datetime.datetime.now(datetime.timezone.utc)
             ).total_seconds()
    return max(0.0, delta)


def _require(name, value):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"{name} is required (checked locally; "
                         "no request was sent, no quota used)")
    return value


class TaiwanOpenData:
    def __init__(self, api_key=None, base_url=None, timeout=90,
                 cache=True, opener=None, clock=time.monotonic):
        self._key = (api_key or os.environ.get("RAPIDAPI_KEY", "")).strip()
        if not self._key:
            raise ValueError("Set RAPIDAPI_KEY in the environment "
                             "(never hard-code it).")
        self._base = (base_url or os.environ.get(
            "RAPIDAPI_BASE", DEFAULT_BASE)).rstrip("/")
        self._timeout = timeout
        self._cache_enabled = cache
        self._cache = {}
        self._opener = opener or urllib.request.urlopen
        self._clock = clock
        self.last_rate_limit = {}  # x-ratelimit-* of last answer

    # -- transport -----------------------------------------------------
    def _get(self, path, params=None, ttl=None):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        url = self._base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        if self._cache_enabled:
            hit = self._cache.get(url)
            if hit and self._clock() < hit[0]:
                return copy.deepcopy(hit[1])
        req = urllib.request.Request(
            url, headers={"X-RapidAPI-Key": self._key,
                          "Accept": "application/json"})
        body = None
        for attempt in (1, 2):
            try:
                with self._opener(req, timeout=self._timeout) as resp:
                    self.last_rate_limit = _rate_limit(
                        getattr(resp, "headers", None))
                    raw = resp.read().decode("utf-8")
                try:
                    body = json.loads(raw)
                except ValueError:
                    raise TaiwanOpenDataError(
                        None, "invalid_response", True,
                        "Response was not valid JSON; not cached. "
                        "Wait and try again rather than looping.") from None
                if not isinstance(body, dict):
                    raise TaiwanOpenDataError(
                        None, "invalid_response", True,
                        "Response JSON was not an object; not cached.")
                break
            except urllib.error.HTTPError as e:
                # The server/gateway answered: never retry, whatever the
                # status. Parse the documented {error, code, retryable}
                # shape; gateway errors may differ, so fall back safely.
                payload = {}
                try:
                    parsed = json.loads(e.read().decode("utf-8"))
                    if isinstance(parsed, dict):
                        payload = parsed
                except Exception:
                    pass
                headers = getattr(e, "headers", None) or getattr(
                    e, "hdrs", None)
                self.last_rate_limit = _rate_limit(headers)
                raise TaiwanOpenDataError(
                    e.code,
                    payload.get("code", "http_error"),
                    payload.get("retryable", False),
                    payload.get("error", f"HTTP {e.code}"),
                    retry_after=_retry_after(headers),
                    rate_limit=self.last_rate_limit) from None
            except (TimeoutError, urllib.error.URLError) as e:
                if attempt == 2:
                    raise TaiwanOpenDataError(
                        None, "network_error", True,
                        f"No answer after one retry ({e}); the host may "
                        "be cold-starting — wait, then try once more "
                        "yourself rather than looping.") from None
                # else: fall through to the single allowed retry
        if self._cache_enabled:
            # Batch AT: stale = 60s backoff within its absolute
            # bound; demo never cached (see _cache_life).
            life = _cache_life(path, ttl, body)
            if life > 0:
                self._cache[url] = (self._clock() + life,
                                    copy.deepcopy(body))
        return body

    def clear_cache(self):
        self._cache.clear()

    # -- endpoints (all ten; see api-manifest.json) --------------------
    def coverage(self):
        """Call once a day first: authoritative years + freshness."""
        return self._get("/v1/coverage")

    def holidays(self, year=None):
        # Omitted year = "this year": cache 1 h, not across New Year.
        return self._get("/v1/holidays", {"year": year},
                         ttl=None if year is not None else min(3600, _until_taipei_midnight()))

    def holiday_check(self, date):
        return self._get("/v1/holidays/check",
                         {"date": _require("date", date)})

    def next_holiday(self, from_date=None):
        # Omitted from = today: cache 1 h, not across midnight.
        return self._get("/v1/holidays/next", {"from": from_date},
                         ttl=None if from_date is not None else min(3600, _until_taipei_midnight()))

    def workdays_count(self, from_date, to_date):
        return self._get("/v1/workdays/count", {
            "from": _require("from_date", from_date),
            "to": _require("to_date", to_date)})

    def workdays_add(self, date, days=None):
        return self._get("/v1/workdays/add", {
            "date": _require("date", date), "days": days})

    def weather_cities(self):
        return self._get("/v1/weather/cities")

    def weather_forecast(self, city=None):
        return self._get("/v1/weather/forecast", {"city": city})

    def fx_usd_twd(self):
        return self._get("/v1/fx/usd-twd")

    def fx_convert(self, amount, from_currency=None, to_currency=None):
        _require("amount", amount)
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            raise ValueError("amount must be a number (checked locally; "
                             "no request was sent, no quota used)") from None
        return self._get("/v1/fx/convert", {
            "amount": amount, "from": from_currency, "to": to_currency})


if __name__ == "__main__":
    api = TaiwanOpenData()
    print("authoritative years:",
          api.coverage()["holidays"]["authoritative_years"])
    print("2026-10-09 is_workday:",
          api.holiday_check("2026-10-09")["is_workday"])
