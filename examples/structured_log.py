"""One structured log record per API call (Batch AQ).

Pure functions, no network, no quota. The record is built from an
allowlist of fields and values -- never from raw headers, URLs, or
bodies -- so a key passed by mistake in a field this helper checks
is dropped rather than logged (no helper can stop you logging a
secret somewhere else):

    from structured_log import build_log_record, dumps, new_correlation_id
    cid = new_correlation_id()          # YOUR id, for YOUR logs
    record = build_log_record(
        endpoint="/v1/weather/forecast", status=200,
        data_status=body.get("data_status"),
        cache_status=body.get("cache_status"),
        fetched_at=body.get("fetched_at"), latency_ms=812,
        rate_limit=api.last_rate_limit, correlation_id=cid)
    log.info(dumps(record))

Honest scope: this API's origin does not return a request id and
there is no server-side log lookup by your correlation id. The id
joins *your* log lines (request, cache decision, user-visible
result); support reproduces from endpoint + parameters + status +
code + data_status/fetched_at + time, as in
docs/status-and-support.md. Guide: docs/observability-and-debugging.md
"""
import datetime
import json
import math
import re
import secrets

# Endpoint templates only: a fixed, low-cardinality label set. Query
# strings (dates, cities, amounts -- and any credential someone put
# in a URL) never become log fields or metric labels.
ENDPOINTS = frozenset({
    "/health", "/v1/coverage", "/v1/holidays", "/v1/holidays/check",
    "/v1/holidays/next", "/v1/workdays/count", "/v1/workdays/add",
    "/v1/weather/forecast", "/v1/weather/cities", "/v1/fx/usd-twd",
    "/v1/fx/convert",
})
# Value allowlists, not just syntax: an unknown enum-shaped string
# (a private note, a credential) becomes None, never a metric label.
CODES = frozenset({
    "invalid_request", "gateway_auth_required", "not_found",
    "method_not_allowed", "internal_error", "upstream_unavailable",
    "service_unavailable",  # origin contract
    "http_error", "invalid_response", "network_error",  # example SDK
})
DATA_STATUSES = frozenset({
    "live", "stale", "bundled", "official_csv", "weekends_only",
    "demo_fixture_not_live", "mixed", "unavailable", "unknown",
})
CACHE_STATUSES = frozenset({"hit", "miss", "stale", "demo_fixture"})
SERVED_FROM = frozenset({"http", "memory_cache", "unknown"})
# Only ids this module generates: a free-form "correlation id" is a
# classic place for emails and tokens to leak into logs.
_CID_RE = re.compile(r"cid_[0-9a-f]{16}\Z")
# fetched_at is copied only if it looks like a timestamp, never free
# text: a hostile/garbled upstream value must not become log content.
_TS_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
    r"(\.\d{1,6})?(Z|[+-]\d{2}:?\d{2})?\Z")


def new_correlation_id():
    """Random id for joining your own log lines (not a server id)."""
    return "cid_" + secrets.token_hex(8)


def _clean_enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _clean_cid(value):
    return value if isinstance(value, str) and _CID_RE.fullmatch(value) else None


def _clean_number(value):
    # bool is an int subclass; True is not a latency or a quota.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) and value >= 0 else None
    except OverflowError:  # e.g. 10**400: logging must never crash
        return None


def _requests_remaining(rate_limit):
    """Quota headroom as a number, or None if absent/unparseable.

    Gateway headers are strings and any of them may be missing; a
    garbled value becomes None (unknown), never 0 -- treating unknown
    as exhausted pages people for nothing, and treating it as plenty
    hides the quota wall.
    """
    if not isinstance(rate_limit, dict):
        return None
    raw = rate_limit.get("requests_remaining")
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(value) if value == int(value) else value


def build_log_record(*, endpoint, status=None, code=None,
                     data_status=None, cache_status=None,
                     fetched_at=None, latency_ms=None,
                     rate_limit=None, correlation_id=None,
                     attempt=None, served_from=None, now=None):
    """Return one allowlisted, JSON-safe record dict.

    Unknown endpoints collapse to "other" (a typo'd path is a label
    explosion and possibly a credential carrier); unknown/garbled
    enum-shaped values become None rather than being echoed. Level
    is derived, not caller-chosen: error = no answer or 5xx,
    warn = 429 or stale/demo data, info otherwise -- so dashboards
    built on it mean the same thing in every service that copies it.
    """
    status = status if (isinstance(status, int)
                        and not isinstance(status, bool)
                        and 100 <= status <= 599) else None
    data_status = _clean_enum(data_status, DATA_STATUSES)
    if status is None or status >= 500:
        level = "error"
    elif status == 429 or data_status in ("stale",
                                          "demo_fixture_not_live"):
        level = "warn"
    else:
        level = "info"
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    elif now.tzinfo is None:  # a naive clock is read as UTC, labelled so
        now = now.replace(tzinfo=datetime.timezone.utc)
    record = {
        "ts": now.astimezone(datetime.timezone.utc).isoformat(),
        "level": level,
        "event": "taiwan_open_data_api_call",
        "endpoint": endpoint if endpoint in ENDPOINTS else "other",
        "status": status,
        "code": _clean_enum(code, CODES),
        "data_status": data_status,
        "cache_status": _clean_enum(cache_status, CACHE_STATUSES),
        "fetched_at": fetched_at if (isinstance(fetched_at, str)
                                     and _TS_RE.fullmatch(fetched_at))
                      else None,
        "latency_ms": _clean_number(latency_ms),
        "requests_remaining": _requests_remaining(rate_limit),
        "correlation_id": _clean_cid(correlation_id),
        "attempt": attempt if (isinstance(attempt, int)
                               and not isinstance(attempt, bool)
                               and 1 <= attempt <= 10) else None,
        # "unknown" is the honest default: the example SDK does not
        # expose whether a result was a memory-cache hit or which
        # HTTP attempt answered, so do not fabricate either.
        "served_from": _clean_enum(served_from, SERVED_FROM) or "unknown",
    }
    return record


def dumps(record):
    """Serialise one record as a single JSON line (allow_nan=False)."""
    return json.dumps(record, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))
