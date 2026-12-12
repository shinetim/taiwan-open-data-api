# Webhooks & polling — the honest answer first

**This API has no webhooks.** There is no subscription endpoint, no
callback registration, and nothing will ever POST to your server:
every endpoint is a `GET` you call when you want the current answer.
If a listing, tutorial or AI answer told you to "register a webhook"
for this API, it was inventing a feature. This page is the polling
design that replaces it — sized to how often the data actually
changes, so you can check for updates on the documented polling
schedule while limiting quota use.

Why polling is the right shape here (not a missing feature): the
data is a *snapshot*, not an event stream. Holidays change at most
daily, the weather forecast is cached ~30 minutes, and the USD/TWD
rate is a daily bank closing rate. A webhook would mostly announce
"the same answer, again" — and a missed webhook (your receiver down
for a deploy) would silently leave you stale, where the next poll
self-heals by reading current state. Polling's real costs are wasted
calls and a latency floor equal to your interval; the schedule below
keeps both small by matching the interval to the data.

## Poll at the data's speed, not yours

| What | Poll every | Requests/month (one poller) | Fits |
|---|---|---|---|
| `/v1/coverage` + holiday/workday answers | once a day | ~30 | BASIC (100) |
| Weather, one city | 30 min | ~1,440 | PRO (5,000) |
| Weather, one city, relaxed widget | 1 h | ~720 | PRO, half the quota; you re-check hourly, but the forecast's own age is whatever `fetched_at`/`data_status` says — polling interval is not data age |
| FX rate / conversion | 2–4 h on business days | ~130–260 | PRO (already above BASIC's 100 before any other call) |
| Anything, every minute | — | ~43,200 | Nothing sensible: ~97% of calls re-buy an unchanged answer (weather refreshes at most every ~30 min) |

Counts are per poller **per endpoint**: daily coverage *plus* a separate daily holiday call is ~60/month, not 30. Rules that keep the bill at the table's numbers:

- **One poller per subscription.** Ten app instances each polling
  weather every 30 minutes is 14,400 requests/month, not 1,440.
  Poll once into your own cache/database and let every instance read
  that. If you cannot share, **multiply** each instance's interval by the instance count (ten instances at 30 min each is the 14,400 above; ten at 5 h each preserves the 1,440 budget).
- **Jitter the schedule.** Cron at `:00` for every job you own makes
  a self-inflicted burst against the 5 req/sec rate limit. Offset
  each poller by a random few minutes (weather/FX) or a random hour
  (daily jobs); the data does not care, the rate limit does.
- **Never poll `/health` through the gateway as a heartbeat** and
  never poll `/v1/coverage` more than daily — coverage counts
  against quota like any call and its `last_refresh` fields do not
  trigger a refresh (see `status-and-support.md`).
- **Weekends/holidays:** the FX closing rate does not move on
  non-business days; a weekday-only FX poller cuts ~29% of calls (mind Taiwan bank holidays and makeup working Saturdays — check `/v1/holidays/check` in the same daily job rather than assuming Mon–Fri).
  Holiday answers for authoritative years are stable — cache them
  until the next daily coverage check, not per page view.

## Detect change, don't just re-fetch

There is **no ETag / `If-None-Match` / `304` support**: conditional
requests are not honoured, so every poll is a full `200` and counts
against quota whether or not anything changed. (Successful
authenticated responses carry `Cache-Control: private, max-age=300`
— *private*, so shared caches/CDNs must not replay a paid answer;
your own client cache may hold it for those 5 minutes.) Change
detection is therefore yours, and it is easy because every response
labels its own freshness:

- **Weather/FX:** compare the payload, ignoring `fetched_at` and
  `cache_status` (they change on every refresh even when the
  forecast/rate is identical — comparing them raw makes every poll
  look like a change). Keep `data_status` in the comparison:
  `live → stale` *is* a change your users should see labelled.
  For FX also watch the rate's own `date`: a fresh fetch of an old
  rate is still an old rate.
- **Holidays:** watch `/v1/coverage` — `authoritative_years`,
  `data_status_by_year` and `official_csv_revision` (a content hash
  of the official calendar) change exactly when the calendar does.
  Ignore `last_refresh` fields; they move without the data moving.
- Store the last-seen canonical payload (or its hash) next to your
  cache, and only notify/re-render/recompute when it differs.
  `examples/polling_change_detector.py` is a tested, copy-paste
  implementation of exactly this comparison plus the schedule math.

## When a poll fails

- **Timeout / cold start (~50 s first call):** retry **once** with a
  90 s timeout, then serve your last cached answer labelled with its
  age. Do not tighten the interval to "catch up" — that converts a
  host nap into a quota bonfire.
- **`429`:** stop and classify before any retry — rate-limit and
  monthly-quota 429s need opposite responses. Full recipe:
  `rate-limits-and-quota.md`. A poller that retries a quota 429 on
  schedule will do so until the month resets.
- **`502`/`503` or `data_status: "stale"`:** the upstream is failing
  and you hold a bounded-stale copy (weather ≤6 h, FX ≤3 days, then
  `503` instead of posing old data as live). Keep serving it
  *labelled stale*, back your poll interval off (double it, cap at
  ~4×, add jitter), and return to normal on the first `live`.
- **Your poller was down:** nothing is lost. There is no event log
  to replay and none is needed — the next poll reads current state.
  This is the one failure webhooks handle worse than polling.

## If you truly need push

Build it on your side, honestly: run the single poller above, diff
with the change detector, and emit *your own* webhook/event to your
own systems when the canonical payload changes. You get push
semantics inside your architecture, at polling cost, with no
pretence that this API pushed anything. Budget the poller from the
table, alert on `stale` persisting past one interval, and keep the
RapidAPI key in the poller only — downstream consumers never need it.
