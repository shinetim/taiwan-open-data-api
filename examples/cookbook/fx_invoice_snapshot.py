#!/usr/bin/env python3
"""Recipe 2 — monthly FX snapshot for internal invoice estimates.

Quota cost: 1 request total, however many line items: fetch the rate
once and convert locally. (Calling the convert endpoint per amount
would cost 1 request per line for the same rate.)

HONEST RATE-SOURCE CAVEAT: this is the CBC interbank closing rate —
a reference rate for estimates/reconciliation. It is NOT the
filing rate (filing conversion uses a prescribed Bank of Taiwan
period-end rate, not this CBC close). Do not file taxes from this
snapshot; confirm the current filing rule with your accountant.

Run:  RAPIDAPI_KEY=... python3 fx_invoice_snapshot.py [USD amounts...]
Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
"""
import os
import sys
from decimal import Decimal, ROUND_HALF_UP

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402


def main(argv):
    try:
        amounts = [Decimal(a) for a in argv[1:]] or \
            [Decimal("1200"), Decimal("349.99")]
    except Exception:
        print("amounts must be numbers", file=sys.stderr)
        return 2
    if any(not a.is_finite() or a < 0 or a > Decimal("1000000000000")
               for a in amounts):
        print("amounts must be finite, >= 0 and <= 1e12",
              file=sys.stderr)
        return 2
    try:
        api = TaiwanOpenData()
    except ValueError as e:
        print(f"no snapshot taken: {e}", file=sys.stderr)
        return 2
    try:
        fx = api.fx_usd_twd()
    except TaiwanOpenDataError as e:
        # 502/503 retryable=true means "later", not a tight loop: keep
        # last month's snapshot labelled with its rate date, or wait.
        print(f"no snapshot taken: status={e.status} code={e.code} "
              f"retryable={e.retryable}", file=sys.stderr)
        return 2
    if fx["data_status"] == "demo_fixture_not_live":
        print("WARNING: demo fixture rate — not live, never invoice "
              "from this.", file=sys.stderr)
    elif fx["data_status"] == "stale":
        print(f"WARNING: stale rate (fetched_at={fx['fetched_at']}); "
              "label the snapshot stale.", file=sys.stderr)
    rate = Decimal(str(fx["rate"]))
    # Snapshot everything needed to audit the estimate later. Rounding
    # is YOUR accounting policy — half-up to whole TWD shown here.
    print(f"snapshot: rate_usd_twd={rate} rate_date={fx['date']} "
          f"data_status={fx['data_status']} fetched_at={fx['fetched_at']}")
    total = Decimal("0")
    for amount in amounts:
        twd = (amount * rate).quantize(Decimal("1"),
                                       rounding=ROUND_HALF_UP)
        total += twd
        print(f"  USD {amount} -> TWD {twd}")
    print(f"total_twd_estimate: {total}")
    print("Reference estimate only (CBC close) — not the Bank of "
          "Taiwan filing rate; do not file taxes from this.")
    print(f"attribution: {fx['attribution']}")
    print("quota_cost: 1 request for all line items")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
