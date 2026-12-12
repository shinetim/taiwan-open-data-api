#!/usr/bin/env python3
"""Recipe 1 — delivery-date promise that explains skipped holidays.

Quota cost: 1 request per promise (the SDK caches identical calls
for 24 h in-process, so a repeat in the same process costs 0).
Run:  RAPIDAPI_KEY=... python3 delivery_promise.py [YYYY-MM-DD] [workdays]
Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402


def main(argv):
    start = argv[1] if len(argv) > 1 else "2026-12-24"
    try:
        days = int(argv[2]) if len(argv) > 2 else 3
    except ValueError:
        print("workdays must be an integer", file=sys.stderr)
        return 2
    if "127.0.0.1" in os.environ.get("RAPIDAPI_BASE", "") or \
            "localhost" in os.environ.get("RAPIDAPI_BASE", ""):
        print("WARNING: local demo base — calendar is bundled data, "
              "not a live promise.", file=sys.stderr)
    try:
        api = TaiwanOpenData()  # key from RAPIDAPI_KEY, never code
    except ValueError as e:
        print(f"no promise made: {e}", file=sys.stderr)
        return 2
    try:
        r = api.workdays_add(start, days)
    except TaiwanOpenDataError as e:
        # Branch on status/code, never message text. 503 here usually
        # means the span leaves authoritative_years: do NOT promise a
        # guessed date — fall back to a manual/“confirm by email” flow.
        # 429: classify before any retry (docs/rate-limits-and-quota.md);
        # the SDK never retries an HTTP answer for you.
        print(f"no promise made: status={e.status} code={e.code} "
              f"retryable={e.retryable}", file=sys.stderr)
        return 2
    if not r.get("data_complete"):
        print("no promise made: calendar data incomplete for this span",
              file=sys.stderr)
        return 2
    print(f"Ships in {days} working day(s) from {start}: "
          f"promised {r['result']} ({r['result_weekday']})")
    # holidays_skipped is the NAMED subset of days_off_skipped, not an
    # extra delay on top: a weekend named holiday is one skipped day.
    names = ", ".join(f"{h['name_en']} {h['date']}"
                      for h in r.get("holidays_skipped", []))
    print(f"Why: {r['days_off_skipped']} day(s) off skipped"
          + (f", including {names}" if names else " (weekends only)"))
    print("Calendar explanation only — your cut-off time and carrier "
          "transit rules still apply.")
    print("quota_cost: 1 request nominal (0 on SDK cache hit; a "
          "network-timeout retry can add an attempt)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
