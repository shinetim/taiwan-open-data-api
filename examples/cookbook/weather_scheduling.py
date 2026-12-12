#!/usr/bin/env python3
"""Recipe 3 — weather-aware scheduling over the 36-hour forecast.

Quota cost: 1 request per city per check (SDK caches 30 min
in-process; polling faster re-buys the same forecast).
Run:  RAPIDAPI_KEY=... python3 weather_scheduling.py [City] [max_pop_pct]
Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402


def main(argv):
    city = argv[1] if len(argv) > 1 else "Taipei"
    try:
        max_pop = int(argv[2]) if len(argv) > 2 else 30
    except ValueError:
        print("max_pop_pct must be an integer 0-100", file=sys.stderr)
        return 2
    if not 0 <= max_pop <= 100:
        print("max_pop_pct must be an integer 0-100", file=sys.stderr)
        return 2
    try:
        api = TaiwanOpenData()
    except ValueError as e:
        print(f"no scheduling decision: {e}", file=sys.stderr)
        return 2
    try:
        r = api.weather_forecast(city)
    except TaiwanOpenDataError as e:
        # 400 = unknown city (list them via the cities endpoint once,
        # cache daily). 502/503: decide on your last labelled copy or
        # postpone — never schedule outdoor work on a guessed forecast.
        print(f"no scheduling decision: status={e.status} "
              f"code={e.code} retryable={e.retryable}", file=sys.stderr)
        return 2
    if r["data_status"] == "demo_fixture_not_live":
        print("WARNING: demo fixture forecast — not live.",
              file=sys.stderr)
    elif r["data_status"] == "stale":
        print(f"WARNING: stale forecast (fetched_at={r['fetched_at']}); "
              "treat borderline periods as no-go.", file=sys.stderr)
    # Decide on the numeric fields: weather text is Chinese source
    # text. The horizon is 36 hours — periods beyond it do not exist,
    # so "no go window" means re-check later, not "safe next week".
    go = None
    # Never schedule into an already-ended period (a stale forecast
    # can contain one). Demo fixture periods are shown as-is,
    # labelled above, so the demo runs on any date.
    now = datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8)))
    for p in r["forecast_periods"]:
        if r["data_status"] != "demo_fixture_not_live":
            end = datetime.datetime.strptime(
                p["end"], "%Y-%m-%d %H:%M:%S").replace(
                    tzinfo=now.tzinfo)
            if end <= now:
                print(f"{p['start']}..{p['end']}  (already ended, "
                      "skipped)")
                continue
        pop = p.get("precipitation_probability_percent")
        ok = pop is not None and pop <= max_pop
        print(f"{p['start']}..{p['end']}  PoP={pop}%  "
              f"{p.get('min_temperature_c')}.."
              f"{p.get('max_temperature_c')}C  "
              f"{'GO' if ok else 'no-go'}")
        if ok and go is None:
            go = p
    if go:
        print(f"decision: schedule in {go['start']}..{go['end']} "
              f"({r['city_en']}, PoP <= {max_pop}%)")
    else:
        print("decision: no go window in the next 36 hours — "
              "re-check in ~30 min instead of guessing further out")
    print("quota_cost: 1 request (0 if served from the SDK cache)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
