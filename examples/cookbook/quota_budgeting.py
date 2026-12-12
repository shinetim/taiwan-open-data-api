#!/usr/bin/env python3
"""Recipe 5 — quota budgeting + caching, measured not guessed.

Quota cost: this demo run sends 2 requests (coverage + one holiday
check); the repeats below are SDK cache hits and cost 0. The budget
table itself is local arithmetic and costs 0.
Run:  RAPIDAPI_KEY=... python3 quota_budgeting.py
Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402

PLANS = {"BASIC": 100, "PRO": 5000, "ULTRA": 50000, "MEGA": 500000}


def monthly(polls_per_day):
    """Requests/month for a steady polling habit (30-day month)."""
    return round(polls_per_day * 30)


def main():
    # Budget BEFORE production: pick the habit, read the plan.
    habits = [("coverage 1x/day", 1),
              ("weather check 2x/hour, each actually sent", 48),
              ("weather check 12x/hour, each actually sent", 288),
              ("FX rate 1x/hour", 24), ("holidays export 1x/month", 1 / 30)]
    for name, per_day in habits:
        need = monthly(per_day)
        plan = next((p for p, cap in PLANS.items() if need <= cap),
                    "over MEGA — cache/share a poller")
        print(f"{name}: ~{need} req/month -> fits {plan}")
    print("Habits count requests actually sent: repeats inside one "
          "process hit the SDK cache (0), a fresh process pays again.")
    print("Per-page-view calls are unbounded: cache server-side and "
          "share one poller/cache across instances (per-instance "
          "caches multiply quota by instance count).")

    if "127.0.0.1" in os.environ.get("RAPIDAPI_BASE", "") or \
            "localhost" in os.environ.get("RAPIDAPI_BASE", ""):
        print("WARNING: local demo base — counts are real, data "
              "is demo/bundled.", file=sys.stderr)
    try:
        api = TaiwanOpenData()
    except ValueError as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 2
    try:
        for _ in range(2):  # 2nd call: SDK cache hit, 0 quota
            years = api.coverage()["holidays"]["authoritative_years"]
        for _ in range(2):  # same here (24 h TTL)
            workday = api.holiday_check("2026-10-09")["is_workday"]
    except TaiwanOpenDataError as e:
        # A 429 needs classification, not a retry loop: quota wall vs
        # rate limit need opposite responses. Full recipe:
        # docs/rate-limits-and-quota.md. Headers the SDK captured:
        print(f"stopped: status={e.status} code={e.code} "
              f"retryable={e.retryable} "
              f"retry_after={e.retry_after} rate_limit={e.rate_limit}",
              file=sys.stderr)
        return 2
    print(f"authoritative_years={years} 2026-10-09 is_workday={workday}")
    print(f"last_rate_limit={api.last_rate_limit or '(none sent — local demo?)'}")
    print("logical_calls: 4, requests_sent: 2 nominal (no network "
          "retry), cache_hits: 2")
    print("quota_cost: 2 requests for this run (repeats cost 0 "
          "within TTL in the same process)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
