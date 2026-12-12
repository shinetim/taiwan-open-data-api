# Cookbook — five jobs, runnable end to end

Reference docs tell you what each endpoint returns. This page shows
complete jobs: run a file from this repo (or copy it together with
the `examples/sdk/` folder, preserving the layout — recipes import
the SDK by relative path), set one environment variable, run it.
Every recipe exists in Python and JavaScript, uses the zero-dependency
SDKs in `examples/sdk/`, handles errors by status + `code` (never
message text), and states its quota cost up front. The files in
`examples/cookbook/` are the source of truth — they are executed
against a local demo server by the test suite, so they cannot rot
silently the way pasted snippets do.

## Run any recipe in under a minute

Local demo first, zero quota (demo data is labelled
`demo_fixture_not_live` or LOCAL DEMO — never serve it as
production data):

```bash
DEMO_MODE=1 ALLOW_DIRECT_ACCESS=1 python3 -m app.main   # terminal 1
RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo \
  python3 examples/cookbook/delivery_promise.py         # terminal 2
```

Production, once this release is deployed (key from your RapidAPI
subscription, server-side only). Until the release gate clears, the
live service may not serve every field these recipes read — the
demo above is the contract to develop against:

```bash
RAPIDAPI_KEY=YOUR_KEY python3 examples/cookbook/delivery_promise.py
RAPIDAPI_KEY=YOUR_KEY node examples/cookbook/delivery-promise.mjs
```

`RAPIDAPI_KEY=demo` is a placeholder the SDK requires; the local demo
server ignores it. Never put a real key in code, a URL, or a browser
bundle (`docs/security-and-key-handling.md`). First production call
may take ~50 s (cold start); the SDKs already use a 90 s timeout and
retry a network timeout exactly once — HTTP answers, including `429`,
are never retried for you.

| # | Job | Quota cost | Python | JavaScript |
|---|---|---|---|---|
| 1 | Delivery-date promise, explained | 1 / promise | `delivery_promise.py` | `delivery-promise.mjs` |
| 2 | Monthly FX invoice snapshot | 1 total, any # lines | `fx_invoice_snapshot.py` | `fx-invoice-snapshot.mjs` |
| 3 | Weather-aware scheduling | 1 / city / check | `weather_scheduling.py` | `weather-scheduling.mjs` |
| 4 | Holiday calendar .ics export | 1 / year / export | `holiday_calendar_sync.py` | `holiday-calendar-sync.mjs` |
| 5 | Quota budgeting + caching | 2 for the demo run | `quota_budgeting.py` | `quota-budgeting.mjs` |

## 1. Delivery-date promise with skipped holidays

“Ships in 3 working days” is only believable if you can say *why* the
date moved. One call to `/v1/workdays/add` returns the result plus
`days_off_skipped` and the named `holidays_skipped` — no extra
explanation calls. Demo output:

```text
Ships in 3 working day(s) from 2026-12-24: promised 2026-12-30 (Wednesday)
Why: 3 day(s) off skipped, including Constitution Day 2026-12-25
```

`holidays_skipped` is the named subset of `days_off_skipped`, not an
extra delay: a weekend named holiday is one skipped day. If the span
leaves the authoritative years you get `503 service_unavailable` and
the recipe makes **no promise** rather than guessing — fall back to a
manual confirmation flow. Your cut-off time and carrier transit rules
stay yours; this is the calendar explanation.

## 2. Monthly FX invoice snapshot — with the honest caveat

Fetch `/v1/fx/usd-twd` once, convert every line locally: 1 request
however many invoices, instead of 1 per amount. The snapshot records
rate, `rate_date`, `data_status` and `fetched_at` so the estimate can
be audited later; `stale` and demo rates are flagged, never hidden.

**Rate-source caveat, read before invoicing:** this rate is the CBC
interbank closing rate — a reference rate for estimates and
reconciliation. It is **not** the rate Taiwan tax filing prescribes:
filing conversion uses a prescribed Bank of Taiwan period-end rate,
not this CBC close. Do not file taxes from this snapshot; confirm
the current filing rule and rate with your accountant. Rounding
is your accounting policy (the recipe shows half-up to whole TWD).

## 3. Weather-aware scheduling

`/v1/weather/forecast` gives 36 hours of periods per city. The recipe
decides on the numeric fields (precipitation probability, temperature
range) — weather text is Chinese source text — and picks the first
period at or under your rain threshold, or says plainly that no go
window exists in the next 36 hours. It never extrapolates beyond the
horizon, and already-ended periods in a stale forecast are skipped,
never scheduled into. A `stale` forecast is labelled with its
`fetched_at`; treat borderline periods as no-go. The SDK caches
30 min per process: repeats inside one process cost 0, but each
fresh process pays again — keep a long-lived poller/cache.

## 4. Holiday calendar .ics export

One `/v1/holidays` call per year becomes an RFC 5545 `.ics` file
(all-day events, one per date, CRLF, escaped and folded text;
weekend named holidays included and labelled). The recipe only
writes or replaces a local `.ics` file; it does not push updates
to a calendar service or run automatically. Pass an output path —
`holiday_calendar_sync.py 2026 tw.ics` — and the write is atomic
(temp file + rename). Never use shell redirection (`> tw.ics`):
the shell truncates your existing `.ics` file before the recipe
runs. Regenerate monthly, not daily (~12 requests a year), then
re-import the file into your calendar app for corrections to
apply. Events retain a date-stable UID when names change. Dates
removed upstream are not deleted automatically from your calendar
app; delete them manually. If the year is not authoritative yet
(`data_complete: false`) or the call fails, the recipe aborts and
leaves your existing `.ics` file untouched.

## 5. Quota budgeting and caching

Budget arithmetic first (which polling habit fits which plan —
habits count requests actually sent; in-process cache repeats cost
0, a fresh process pays again), then a measured demo: 4 logical
calls, 2 requests sent nominal (a network-timeout retry can add an
attempt), 2 SDK cache hits.
Coverage/holidays cache daily, weather 30 min, FX 1 h — and the cache
is per-process, so share one poller/cache across instances or quota
multiplies by instance count. On `429`, classify quota-wall vs
rate-limit from the headers before any retry
(`docs/rate-limits-and-quota.md`); the recipe prints the captured
`retry_after` / rate-limit headers instead of looping.

## What every recipe guarantees

- Exit `0` with a decision, or exit `2` with the reason (API errors
  include `status`/`code`/`retryable`) and **no** half-made promise,
  snapshot, schedule or sync.
- `data_status` is checked, not stripped: demo and stale data are
  labelled in the output, never presented as live.
- Quota cost is printed by the recipe itself, cache hits included;
  counts are nominal — a network-timeout retry can add an attempt.
- No key in code: `RAPIDAPI_KEY` from the environment,
  `RAPIDAPI_BASE` only to point at your local demo.
