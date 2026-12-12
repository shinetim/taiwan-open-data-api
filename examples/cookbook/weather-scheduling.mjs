#!/usr/bin/env node
// Recipe 3 — weather-aware scheduling over the 36-hour forecast.
// Quota cost: 1 request per city per check (SDK caches 30 min
// in-process; polling faster re-buys the same forecast).
// Run:  RAPIDAPI_KEY=... node weather-scheduling.mjs [City] [max_pop_pct]
// Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
import { createClient, TaiwanOpenDataError } from "../sdk/taiwan-open-data.mjs";

const city = process.argv[2] ?? "Taipei";
const maxPop = Number(process.argv[3] ?? 30);
if (!Number.isInteger(maxPop) || maxPop < 0 || maxPop > 100) {
  console.error("max_pop_pct must be an integer 0-100");
  process.exit(2);
}
let api;
try { api = createClient(); } catch (e) {
  console.error(`no scheduling decision: ${e.message}`);
  process.exit(2);
}
try {
  const r = await api.weatherForecast(city);
  if (r.data_status === "demo_fixture_not_live") {
    console.error("WARNING: demo fixture forecast — not live.");
  } else if (r.data_status === "stale") {
    console.error(`WARNING: stale forecast (fetched_at=${r.fetched_at}); ` +
      "treat borderline periods as no-go.");
  }
  // Decide on the numeric fields: weather text is Chinese source
  // text. The horizon is 36 hours — "no go window" means re-check
  // later, not "safe next week".
  let go = null;
  // Never schedule into an already-ended period (stale forecasts
  // can contain one). Demo fixture periods show as-is, labelled.
  const nowTaipei = new Date(Date.now() + 8 * 3600_000)
    .toISOString().slice(0, 19).replace("T", " ");
  for (const p of r.forecast_periods) {
    if (r.data_status !== "demo_fixture_not_live" &&
        p.end <= nowTaipei) {
      console.log(`${p.start}..${p.end}  (already ended, skipped)`);
      continue;
    }
    const pop = p.precipitation_probability_percent;
    const ok = pop !== null && pop !== undefined && pop <= maxPop;
    console.log(`${p.start}..${p.end}  PoP=${pop}%  ` +
      `${p.min_temperature_c}..${p.max_temperature_c}C  ` +
      (ok ? "GO" : "no-go"));
    if (ok && go === null) go = p;
  }
  console.log(go
    ? `decision: schedule in ${go.start}..${go.end} ` +
      `(${r.city_en}, PoP <= ${maxPop}%)`
    : "decision: no go window in the next 36 hours — " +
      "re-check in ~30 min instead of guessing further out");
  console.log("quota_cost: 1 request (0 if served from the SDK cache)");
} catch (e) {
  if (!(e instanceof TaiwanOpenDataError)) throw e;
  // 400 = unknown city. 502/503: use your last labelled copy or
  // postpone — never schedule outdoor work on a guessed forecast.
  console.error(`no scheduling decision: status=${e.status} ` +
    `code=${e.code} retryable=${e.retryable}`);
  process.exit(2);
}
