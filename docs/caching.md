# Caching — reuse each answer for its lifetime, never serve it as fresher than it is

Caching is where this API is cheapest and where it is easiest to
lie to your own users. Done right, a widget with a thousand viewers
costs the same quota as one viewer. Done wrong, you replay a paid
answer from a shared cache, freeze a `stale` forecast for half an
hour after the upstream recovered, or cache "next holiday" across
midnight. This page is the whole recipe, using only signals the
API actually emits.

## Honest scope first

- **No ETag / `If-None-Match` / `304`, no webhooks.** You cannot
  revalidate for free; a re-check is a real request that counts
  against quota. Freshness is time-based (TTLs below) plus the
  `data_status` / `fetched_at` fields on the response itself.
- **Authenticated `200`s carry `Cache-Control: private,
  max-age=300`; errors carry `no-store`; only `/health` is
  `public, max-age=60`.** *Private* means a shared cache or CDN
  must not store and replay a paid answer to someone else. Your
  own server-side / in-process cache is the intended layer. The
  5-minute `max-age` is the freshness lifetime for a *private* HTTP
  cache, a separate policy from the application TTLs in the table
  below; `private` prohibits storage by a shared HTTP cache, and
  putting your own authentication in front of a CDN does not
  override that directive.
- **Three caches exist; do not confuse them.** (1) The origin's
  upstream cache (weather ~30 min, FX 1 h, holidays 24 h) decides
  `cache_status: hit/miss/stale`. (2) The HTTP header above.
  (3) Your cache. Only caches on your side of the gateway (your
  application cache, or a private HTTP cache honouring the header)
  save quota; the origin's cache does not — a
  `cache_status: "hit"` still cost you one gateway request. And
  reuse is per lifetime, not per distinct answer: when a TTL
  expires, the re-check is a paid request even if the answer (say,
  Friday's FX close on Sunday) is unchanged.

## Recommended TTLs (what the example SDKs use)

| Endpoint | Your TTL | Why |
|---|---|---|
| `/v1/coverage`, `/v1/weather/cities` | 24 h | Changes on release / never in practice |
| `/v1/holidays?year=YYYY`, `/v1/holidays/check`, `/v1/workdays/count`, `/v1/workdays/add` | 24 h | Calendar revises rarely; daily re-check catches revisions |
| `/v1/holidays` (year omitted), `/v1/holidays/next` (from omitted) | **1 h, capped at next Asia/Taipei midnight** | "This year" / "today" are Taipei dates; a bare 1 h TTL set at 23:59 would serve yesterday's answer until 00:59 — expiry must stop at the boundary (the SDKs cap it; or pass year/from explicitly) |
| `/v1/weather/forecast?city=` | 30 min | Matches the origin's upstream cache; polling faster re-buys the same forecast |
| `/v1/fx/usd-twd`, `/v1/fx/convert` | 1 h | CBC close publishes once per business day |

Quota arithmetic: one city polled every 30 min is ~1,440
requests/month (a paid-plan pattern — on the free 100/month plan,
cache on demand instead of polling continuously) no matter how
many users read your cache; the same
widget calling per page view is unbounded. Cache first, then pick
a plan (`docs/rate-limits-and-quota.md`).

## The five caching traps, and the rule for each

1. **Caching an error.** A cached `429`/`502`/`503` makes a
   recovered API look down and can freeze a quota wall into your
   UI. Rule: cache `200`s only. Errors are `no-store` at the
   origin; mirror that. On error, serve your last good copy
   *labelled with its age* if you hold one, else surface the error.
2. **Caching `stale` or demo data for the full TTL.** A `stale`
   weather/FX answer means the upstream is failing *now*; holding
   it 30 min / 1 h delays recovery long after the upstream heals,
   and a `demo_fixture_not_live` answer must never enter a
   production cache at all. Rule: `data_status: "stale"` → cache
   at most 60 s (a backoff, not a TTL) and never past the
   absolute stale bound counted from `fetched_at` (weather 6 h,
   FX 3 days — a stale answer received at 5 h 59 m must not gain
   another minute), keep the stale label visible to users;
   demo → do not cache, alert instead. The example SDKs
   (`examples/sdk/`) implement both caps.
3. **A cache key that ignores a parameter.** `/v1/weather/forecast`
   without the city, or `/v1/fx/convert` without amount/from/to,
   serves Taipei's forecast (or someone else's conversion) to
   everyone. Rule: key = endpoint + every parameter that changes
   the answer, normalised (city case/whitespace: the API matches
   city names case-insensitively, so `taipei` and `Taipei` are
   one entry — normalise before keying or you pay twice). Never
   put your API key in a cache key, a shared cache, or a URL.
4. **Per-amount FX caching.** Caching `/v1/fx/convert` per amount
   means 100, 101, 102… each burn quota for the same rate. Rule:
   cache `/v1/fx/usd-twd` once an hour and multiply locally for
   display math; call `convert` when you want the API's own
   rounding/attribution in the response. Either way, show the
   rate's own `date` — a fresh fetch of Friday's close on Sunday
   is still Friday's rate (cache age ≠ source age).
5. **A shared cache in front of a paid answer.** Putting a CDN or
   public proxy cache on gateway responses replays answers
   without gateway auth and breaks the `private` contract. Rule:
   cache behind your own auth, on your server, keyed as above;
   one poller/cache shared by all your instances, not one per
   instance (per-instance caches multiply quota by instance count
   and stampede on cold start — coalesce concurrent misses for
   the same key into one upstream call).

## Freshness you must keep, not strip

When you cache, store `data_status` and `fetched_at` (weather/FX)
with the body and surface them: "forecast fetched 25 min ago,
labelled stale by the source" is honest; silently re-dating a
cached copy to *now* is how stale data poses as live. Origin
stale bounds still apply to what you hold: weather served stale
≤6 h, FX ≤3 days (rate older than 14 days rejected) — past that
the API returns `503` rather than old data, and your cache should
expire on the same schedule instead of outliving it. Change
detection for polling (ignore `fetched_at`-only refreshes, treat
`live → stale` as a change) is in `docs/webhooks-and-polling.md`;
logging cache hits as their own event is in
`docs/observability-and-debugging.md`.

## Checklist before production

- [ ] Only `200`s cached; `stale` capped at 60 s and labelled;
      demo never cached.
- [ ] Key includes every answer-changing parameter, normalised;
      no API key in key/URL/shared cache.
- [ ] Omitted-year / omitted-from calls capped at 1 h.
- [ ] FX: rate cached hourly, amounts multiplied locally.
- [ ] One shared cache/poller for all instances; concurrent
      misses for a key coalesced.
- [ ] `data_status`/`fetched_at` stored and shown; your expiry
      never outlives the origin stale bounds above.
- [ ] Cache hit/miss logged (served-from), so a stale-cache bug
      is visible instead of looking like an API outage.
