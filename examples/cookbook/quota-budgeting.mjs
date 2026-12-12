#!/usr/bin/env node
// Recipe 5 — quota budgeting + caching, measured not guessed.
// Quota cost: this demo run sends 2 requests (coverage + one
// holiday check); the repeats below are SDK cache hits and cost 0.
// The budget table itself is local arithmetic and costs 0.
// Run:  RAPIDAPI_KEY=... node quota-budgeting.mjs
// Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
import { createClient, TaiwanOpenDataError } from "../sdk/taiwan-open-data.mjs";

const PLANS = { BASIC: 100, PRO: 5000, ULTRA: 50000, MEGA: 500000 };
const monthly = (pollsPerDay) => Math.round(pollsPerDay * 30);

// Budget BEFORE production: pick the habit, read the plan.
for (const [name, perDay] of [["coverage 1x/day", 1],
    ["weather check 2x/hour, each actually sent", 48],
    ["weather check 12x/hour, each actually sent", 288],
    ["FX rate 1x/hour", 24], ["holidays export 1x/month", 1 / 30]]) {
  const need = monthly(perDay);
  const plan = Object.keys(PLANS).find((p) => need <= PLANS[p])
    ?? "over MEGA — cache/share a poller";
  console.log(`${name}: ~${need} req/month -> fits ${plan}`);
}
console.log("Habits count requests actually sent: repeats inside " +
  "one process hit the SDK cache (0), a fresh process pays again.");
console.log("Per-page-view calls are unbounded: cache server-side " +
  "and share one poller/cache across instances (per-instance " +
  "caches multiply quota by instance count).");

if (/127\.0\.0\.1|localhost/.test(process.env.RAPIDAPI_BASE ?? ""))
  console.error("WARNING: local demo base — counts are real, " +
    "data is demo/bundled.");
let api;
try { api = createClient(); } catch (e) {
  console.error(`stopped: ${e.message}`); process.exit(2);
}
try {
  let years, workday;
  for (let i = 0; i < 2; i++) // 2nd call: SDK cache hit, 0 quota
    years = (await api.coverage()).holidays.authoritative_years;
  for (let i = 0; i < 2; i++) // same here (24 h TTL)
    workday = (await api.holidayCheck("2026-10-09")).is_workday;
  console.log(`authoritative_years=${JSON.stringify(years)} ` +
    `2026-10-09 is_workday=${workday}`);
  const rl = api.lastRateLimit;
  console.log(`last_rate_limit=${Object.keys(rl).length
    ? JSON.stringify(rl) : "(none sent — local demo?)"}`);
  console.log("logical_calls: 4, requests_sent: 2 nominal " +
    "(no network retry), cache_hits: 2");
  console.log("quota_cost: 2 requests for this run (repeats cost 0 " +
    "within TTL in the same process)");
} catch (e) {
  if (!(e instanceof TaiwanOpenDataError)) throw e;
  // A 429 needs classification, not a retry loop: quota wall vs
  // rate limit need opposite responses. Full recipe:
  // docs/rate-limits-and-quota.md.
  console.error(`stopped: status=${e.status} code=${e.code} ` +
    `retryable=${e.retryable} ` +
    `retry_after=${e.retryAfter} rate_limit=${JSON.stringify(e.rateLimit)}`);
  process.exit(2);
}
