#!/usr/bin/env python3
"""Coverage-first client example (stdlib only, no key in code).

Complaint this solves: marketplace examples that call data endpoints
blind, then fail mid-batch when a year is not covered or data is stale.
Call /v1/coverage ONCE (cache it for the day), decide, then run.

Usage:
  RAPIDAPI_KEY=... python3 coverage_first_client.py 2026 2027
Optional: RAPIDAPI_BASE=https://taiwan-open-data-english-api.p.rapidapi.com
Exit 0 = safe to run for the requested years; 2 = blocked/warning gate.
"""
import json, os, sys, urllib.error, urllib.request

BASE = os.environ.get(
    "RAPIDAPI_BASE",
    "https://taiwan-open-data-english-api.p.rapidapi.com").rstrip("/")

def assess_coverage(coverage, years):
    """Pure decision logic (unit-tested). Returns (ok, messages).

    Unknown freshness is reported as unknown, never as fresh: coverage
    is peek-only for weather/FX, so last_refresh is null until the
    first data call after a restart.
    """
    msgs, ok = [], True
    if not isinstance(coverage, dict):
        return False, ["coverage response is not a JSON object"]
    if coverage.get("demo_mode"):
        ok = False; msgs.append("BLOCK: demo_mode - fixture data, not live")
    hol = coverage.get("holidays") or {}
    authoritative = set(hol.get("authoritative_years") or [])
    missing = [y for y in years if y not in authoritative]
    if missing:
        ok = False
        msgs.append(f"BLOCK: years {missing} not authoritative "
                    f"(covered: {sorted(authoritative)}); weekday status "
                    "there is null/503 by design, do not guess")
    status = hol.get("official_csv_status")
    if status == "stale":
        msgs.append("WARN: official holiday CSV is stale-on-error "
                    "(bounded 7 days, labelled); years above still apply")
    elif status == "unavailable_bundled_fallback":
        msgs.append("WARN: official CSV unavailable; bundled years only")
    for section in ("weather", "fx"):
        sec = coverage.get(section) or {}
        if sec.get("data_status") == "not_configured":
            ok = False; msgs.append(f"BLOCK: {section} not configured")
        elif sec.get("last_refresh") is None:
            msgs.append(f"NOTE: {section} last_refresh unknown (no fetch "
                        "since restart); check data_status/fetched_at on "
                        "the data response itself, do not assume fresh")
    if ok and not msgs:
        msgs.append(f"OK: years {years} authoritative, no stale warnings")
    elif ok:
        msgs.append(f"OK with notes: years {years} authoritative")
    return ok, msgs

def fetch_coverage(key, timeout=90):
    """One call; retry once on timeout/network error only (cold start),
    never a loop. HTTP errors (401/403/429/5xx) are NOT retried: auth
    and quota failures do not fix themselves, and every attempt --
    including a retry -- counts against your marketplace quota."""
    req = urllib.request.Request(
        f"{BASE}/v1/coverage", headers={"X-RapidAPI-Key": key})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError:
            raise  # auth/quota/server answer: retrying only burns quota
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
    raise RuntimeError("unreachable")

def main(argv):
    key = os.environ.get("RAPIDAPI_KEY", "").strip()
    if not key:
        print("Set RAPIDAPI_KEY in the environment (never hard-code it).")
        return 2
    try:
        years = [int(a) for a in argv] or [2026]
    except ValueError:
        print("Years must be integers, e.g. 2026 2027"); return 2
    coverage = fetch_coverage(key)
    ok, msgs = assess_coverage(coverage, years)
    print("\n".join(msgs))
    return 0 if ok else 2

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
