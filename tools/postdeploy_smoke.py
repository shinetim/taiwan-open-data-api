#!/usr/bin/env python3
"""Batch BM: post-deploy smoke test -- run AFTER Render deploy, from
outside, before telling buyers anything changed. Contains NO secrets;
everything sensitive comes from the environment:

    ORIGIN_BASE_URL=https://<render-service>.onrender.com \
    RAPIDAPI_BASE_URL=https://<api-host>.p.rapidapi.com \
    RAPIDAPI_KEY=<your subscriber key> \
    RAPIDAPI_HOST=<api-host>.p.rapidapi.com \
    python3 tools/postdeploy_smoke.py

Optional: EXPECTED_VERSION (default 1.2.1).
--dry-run prints the checklist and makes no network calls.
If RAPIDAPI_* is unset, gateway checks are SKIPPED and the summary
says so loudly -- origin-only is not a buyer-ready verdict.
SMOKE_ALLOW_DEMO=1 + SMOKE_PROXY_SECRET are for LOCAL dry-runs only (injects the gateway
header against a local server); never set it in production, where
RapidAPI injects X-RapidAPI-Proxy-Secret itself.
Exit 0 = every check executed and passed; skipped checks FAIL the
run unless SMOKE_ALLOW_SKIPS=1 (local dry-run only).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date

RESULTS: list[tuple[str, bool | None, str]] = []
EXPECTED_ENDPOINTS = sorted([
    "/v1/coverage", "/v1/holidays", "/v1/holidays/check",
    "/v1/holidays/next", "/v1/workdays/count", "/v1/workdays/add",
    "/v1/weather/forecast", "/v1/weather/cities", "/v1/fx/usd-twd",
    "/v1/fx/convert"])


def record(name: str, ok: bool | None, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" -- {detail}" if detail else ""))


def get(url: str, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:  # cold start
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except (ValueError, OSError):
            return exc.code, {}
    except OSError as exc:
        return 0, {"error": type(exc).__name__}


def error_shape(body: dict, code: str) -> bool:
    return (isinstance(body.get("error"), str)
            and body.get("code") == code
            and isinstance(body.get("retryable"), bool))


def main() -> int:
    origin = os.environ.get("ORIGIN_BASE_URL", "").rstrip("/")
    gateway = os.environ.get("RAPIDAPI_BASE_URL", "").rstrip("/")
    key = os.environ.get("RAPIDAPI_KEY", "")
    host = os.environ.get("RAPIDAPI_HOST", "")
    expected = os.environ.get("EXPECTED_VERSION", "1.2.1")
    if "--dry-run" in sys.argv:
        print("SMOKE PLAN (no network): origin /health version+demo_mode; "
              "origin direct /v1/coverage -> 403 error shape; gateway "
              "coverage; gateway fx/usd-twd date<=14d+rate>0; gateway "
              "weather Taipei; gateway bad-date -> 400 invalid_request; "
              "gateway no-key -> 401/403. Env: ORIGIN_BASE_URL, "
              "RAPIDAPI_BASE_URL, RAPIDAPI_KEY, RAPIDAPI_HOST, "
              "EXPECTED_VERSION.")
        return 0
    if not origin:
        print("Set ORIGIN_BASE_URL (Render origin) -- see docstring.")
        return 1

    status, body = get(f"{origin}/health")
    record("origin /health version", status == 200
           and body.get("version") == expected
           and (body.get("demo_mode") is False
                or os.environ.get("SMOKE_ALLOW_DEMO") == "1")
           and body.get("gateway_auth_configured") is True,
           f"status={status} version={body.get('version')} "
           f"demo_mode={body.get('demo_mode')}")
    status, body = get(f"{origin}/v1/coverage")
    record("origin direct access blocked", status == 403
           and error_shape(body, "gateway_auth_required"),
           f"status={status} code={body.get('code')}")

    if not (gateway and key):
        for name in ("gateway coverage", "gateway fx current date",
                     "gateway weather Taipei", "gateway error shape",
                     "gateway no-key rejected"):
            record(name, None, "RAPIDAPI_BASE_URL/RAPIDAPI_KEY unset")
    else:
        headers = {"X-RapidAPI-Key": key}
        if host:
            headers["X-RapidAPI-Host"] = host
        proxy = os.environ.get("SMOKE_PROXY_SECRET", "")
        if proxy:  # local dry-run only; see docstring
            headers["X-RapidAPI-Proxy-Secret"] = proxy
        status, body = get(f"{gateway}/v1/coverage", headers)
        record("gateway coverage", status == 200
               and body.get("version") == expected
               and sorted(e for e in body.get("endpoints", [])
                          if e.startswith("/v1/")) == EXPECTED_ENDPOINTS
               and bool(body.get("holidays", {}).get("authoritative_years")),
               f"status={status} version={body.get('version')} "
               f"endpoints={len(body.get('endpoints', []))}")
        status, body = get(f"{gateway}/v1/fx/usd-twd", headers)
        fresh = False
        try:
            age = (date.today() - date.fromisoformat(body["date"])).days
            fresh = (body.get("data_status") == "demo_fixture_not_live"
                     and os.environ.get("SMOKE_ALLOW_DEMO") == "1") \
                or (body.get("data_status") in ("live", "stale")
                    and 0 <= age <= 14)
        except (KeyError, ValueError):
            age = None
        record("gateway fx current date", status == 200 and fresh
               and isinstance(body.get("rate"), (int, float))
               and body["rate"] > 0,
               f"status={status} date={body.get('date')} age_days={age} "
               f"data_status={body.get('data_status')}")
        status, body = get(f"{gateway}/v1/weather/forecast?city=Taipei",
                           headers)
        record("gateway weather Taipei", status == 200
               and body.get("city_en") == "Taipei"
               and bool(body.get("forecast_periods"))
               and bool(body.get("attribution"))
               and (body.get("data_status") in ("live", "stale")
                    or os.environ.get("SMOKE_ALLOW_DEMO") == "1"),
               f"status={status} city={body.get('city_en')} "
               f"data_status={body.get('data_status')}")
        status, body = get(f"{gateway}/v1/holidays/check?date=not-a-date",
                           headers)
        record("gateway error shape", status == 400
               and error_shape(body, "invalid_request"),
               f"status={status} code={body.get('code')}")
        if proxy:
            record("gateway no-key rejected", None,
                   "local mode: gateway auth not simulated")
        else:
            status, _ = get(f"{gateway}/v1/coverage",
                            {"X-RapidAPI-Host": host} if host else {})
            record("gateway no-key rejected", status in (401, 403),
                   f"status={status} (RapidAPI-generated body may differ)")

    failed = [n for n, ok, _ in RESULTS if ok is False]
    skipped = [n for n, ok, _ in RESULTS if ok is None]
    print(f"\nSMOKE {'FAIL: ' + ', '.join(failed) if failed else 'PASS'}"
          + (f" (skipped: {', '.join(skipped)} -- NOT buyer-verified)"
             if skipped else " (all checks executed)"))
    if skipped and os.environ.get("SMOKE_ALLOW_SKIPS") != "1":
        print("SMOKE INCOMPLETE: skipped checks fail the run by default "
              "(SMOKE_ALLOW_SKIPS=1 is local-only).")
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
