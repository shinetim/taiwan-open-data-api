# Rate limits & quota — read this before production

Two different walls, one status code. A `429` from the RapidAPI
gateway can mean "you are calling too fast right now" **or** "your
plan's monthly quota is used up". Retrying the first after a wait
can work; retrying the second only burns more quota (on paid plans,
more overage fees). This page tells them apart and keeps you off
both walls. The example clients never retry a 429 for you — that
decision is yours, made with the headers below.

## The two walls

| | Rate limit (speed) | Quota (volume) |
|---|---|---|
| This API | 5 requests/second per subscriber (listing figure) | BASIC 100 · PRO 5,000 · ULTRA 50,000 · MEGA 500,000 requests/month |
| When you cross it | `429` until the window resets (seconds) | BASIC: hard limit, `429` until the month resets. Paid plans: overage per extra request (PRO US$0.002 · ULTRA US$0.001 · MEGA US$0.0005) |
| Fix | Slow down, spread calls, cache | Cache harder, call less often, or upgrade the plan |
| Who controls it | RapidAPI gateway configuration | Your RapidAPI plan — **this API cannot cap your overage** |

Honest scope: the gateway, not this service, enforces both walls
and generates the 429. If a header or your RapidAPI dashboard ever
disagrees with the figures above, the header/dashboard wins.

## Read the headers, not the message

RapidAPI's proxy adds these to responses (values are strings;
parse defensively, any of them may be absent):

| Header | Meaning |
|---|---|
| `x-ratelimit-requests-limit` | Requests your plan allows before overage |
| `x-ratelimit-requests-remaining` | Requests left this period |
| `x-ratelimit-requests-reset` | Seconds until the quota period resets |
| `x-ratelimit-limit` / `x-ratelimit-remaining` | Rate-limit window allowance / left in the current window |
| `x-ratelimit-reset` | Time until the rate window resets — RapidAPI documents this as seconds **or** a timestamp, so do not assume units; sanity-check the magnitude before sleeping on it |
| `Retry-After` | Minimum wait before retrying, as delta-seconds or an HTTP-date — **if** the gateway sends it. Absence is not permission to retry immediately |

The example clients surface all of this so you never parse headers
by hand: on any error, `error.retry_after` / `error.retryAfter`
(seconds, both `Retry-After` forms parsed, `None`/`null` when no
usable hint was sent) and `error.rate_limit` / `error.rateLimit`;
after any answered request, `client.last_rate_limit` /
`api.lastRateLimit` holds the latest `x-ratelimit-*` values.
Watch `requests_remaining` trend down and slow down **before** the
wall — discovering quota via a 429 means the budget is already gone.

## Which 429 is it? Classify before you wait

| Signal | Likely wall | Do this |
|---|---|---|
| BASIC plan and `requests-remaining` is `0` | Monthly quota, hard limit | Stop calling until reset. Serve cache/stale-labelled data, alert yourself, or upgrade. **Never** sleep-retry in a request path |
| Paid plan and `requests-remaining` is `0` | Included quota used up — **not** a hard stop: calls continue into per-request overage, and a 429 now can still be the rate limit | Decide by budget, not by the 429: keep calling only if overage is acceptable, and classify any 429 from the rate-window headers below. A distant monthly reset alone proves nothing |
| `requests-remaining` > 0, rate `remaining` is `0`, reset is seconds | Rate limit | Wait at least `Retry-After` (or the reset), add jitter, retry **once** |
| No headers at all | Unknown | Treat as quota: do not loop. Check the RapidAPI dashboard usage page, then decide |
| 429s start exactly at a deploy / cron tick | Self-inflicted burst (see below) | Fix concurrency/polling first; a retry loop makes it worse |

A status code alone cannot classify a 429 — anyone who tells you
"just back off and retry" for every 429 will happily retry an
exhausted monthly quota until midnight — on a soft-limit plan
every attempt that does get through is billed as overage.

## If you retry a rate-limit 429, do it once, properly

- **One retry layer only.** If your HTTP library, framework or a
  queue worker also retries, the layers multiply (3 tries × 3
  layers = 27 requests). Pick one place; disable the rest.
- **Honour `Retry-After` as a minimum**, then add small random
  jitter (e.g. 0–1 s) so every client limited at the same moment
  does not retry at the same moment — the synchronised herd is how
  a one-second limit becomes a sustained one.
- **No hint, no guess-loop.** With no `Retry-After`, one retry
  after a jittered exponential wait (1 s, then stop) is the most
  this API's data freshness ever justifies; weather/FX/holiday
  answers are cacheable for minutes to a day anyway.
- **Cap the total wait.** If the hint says hours, that is quota,
  not speed: queue the job or surface the error, never block a
  user request sleeping.
- **Budget retries.** Assume every attempt, including retries and
  errors, can count against your plan unless your dashboard proves
  otherwise for your plan.

```python
import random, time
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError

api = TaiwanOpenData()
try:
    forecast = api.weather_forecast("Taipei")
except TaiwanOpenDataError as e:
    remaining = e.rate_limit.get("requests_remaining")
    if e.status == 429 and remaining not in (None, "0") \
            and e.retry_after is not None and e.retry_after <= 60:
        time.sleep(e.retry_after + random.uniform(0, 1))  # jitter
        forecast = api.weather_forecast("Taipei")          # once
    else:
        raise  # quota wall or unknown: stop, alert, serve cache
```

## Stay off both walls: budget arithmetic

Cache lifetimes from the quickstart (coverage/holidays daily,
weather ~30 min, FX a few hours) exist because polling faster
buys the same answer again:

| Polling habit | Requests/month | Fits |
|---|---|---|
| Coverage once a day | ~30 | BASIC (100) with room for ~2 calls/day of anything else |
| One city's weather every 30 min | ~1,440 | PRO (5,000) — already 14× BASIC |
| One city's weather every 5 min | ~8,640 | ULTRA (50,000) — and with a ~30 min cache lifetime most of those calls re-buy a forecast you already hold |
| Holiday check per page view, uncached | unbounded | Cache it: the answer changes at most daily |

Self-inflicted bursts are the other classic: unbounded parallelism
(50 workers × "just one call"), every instance of your app running
its own poller against one shared quota, and cron jobs that all
fire at `:00`. Pace requests, not just
concurrency: even one fast worker can exceed 5/second, so put a
shared rate limiter (e.g. a token bucket at 4/second) in front of
every caller using the same subscription, cap simultaneous
in-flight requests separately, share one cache/poller across
instances (or divide the budget by instance count), and jitter
cron start times.

Before production: check your plan's overage setting and usage
alerts in the RapidAPI dashboard, decide in advance what your app
serves when quota runs out (labelled stale cache beats an error
page), and never put a tight retry loop around any call in this
API — the data simply does not change fast enough to reward one.
