#!/usr/bin/env node
// Recipe 1 — delivery-date promise that explains skipped holidays.
// Quota cost: 1 request per promise (SDK caches identical calls 24 h
// in-process; a repeat in the same process costs 0).
// Run:  RAPIDAPI_KEY=... node delivery-promise.mjs [YYYY-MM-DD] [workdays]
// Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
import { createClient, TaiwanOpenDataError } from "../sdk/taiwan-open-data.mjs";

const start = process.argv[2] ?? "2026-12-24";
const days = Number(process.argv[3] ?? 3);
if (!Number.isInteger(days)) {
  console.error("workdays must be an integer");
  process.exit(2);
}
if (/127\.0\.0\.1|localhost/.test(process.env.RAPIDAPI_BASE ?? ""))
  console.error("WARNING: local demo base — calendar is bundled " +
    "data, not a live promise.");
let api;
try { api = createClient(); } catch (e) {
  console.error(`no promise made: ${e.message}`); process.exit(2);
}
try {
  const r = await api.workdaysAdd(start, days);
  if (!r.data_complete) {
    console.error("no promise made: calendar data incomplete for this span");
    process.exit(2);
  }
  console.log(`Ships in ${days} working day(s) from ${start}: ` +
    `promised ${r.result} (${r.result_weekday})`);
  // holidays_skipped is the NAMED subset of days_off_skipped, not an
  // extra delay on top: a weekend named holiday is one skipped day.
  const names = (r.holidays_skipped ?? [])
    .map((h) => `${h.name_en} ${h.date}`).join(", ");
  console.log(`Why: ${r.days_off_skipped} day(s) off skipped` +
    (names ? `, including ${names}` : " (weekends only)"));
  console.log("Calendar explanation only — your cut-off time and " +
    "carrier transit rules still apply.");
  console.log("quota_cost: 1 request nominal (0 on SDK cache hit; " +
    "a network-timeout retry can add an attempt)");
} catch (e) {
  if (!(e instanceof TaiwanOpenDataError)) throw e;
  // Branch on status/code, never message text. 503 usually means the
  // span leaves authoritative_years: do NOT promise a guessed date.
  // 429: classify before any retry (docs/rate-limits-and-quota.md);
  // the SDK never retries an HTTP answer for you.
  console.error(`no promise made: status=${e.status} code=${e.code} ` +
    `retryable=${e.retryable}`);
  process.exit(2);
}
