#!/usr/bin/env node
// Recipe 2 — monthly FX snapshot for internal invoice estimates.
// Quota cost: 1 request total, however many line items: fetch the
// rate once and convert locally. (The convert endpoint per amount
// would cost 1 request per line for the same rate.)
//
// HONEST RATE-SOURCE CAVEAT: this is the CBC interbank closing rate
// — a reference rate for estimates/reconciliation. It is NOT the
// filing rate (filing conversion uses a prescribed Bank of Taiwan
// period-end rate, not this CBC close). Do not file taxes from
// this snapshot; confirm the current filing rule first.
//
// Run:  RAPIDAPI_KEY=... node fx-invoice-snapshot.mjs [USD amounts...]
// Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
import { createClient, TaiwanOpenDataError } from "../sdk/taiwan-open-data.mjs";

const amountTexts = process.argv.length > 2
  ? process.argv.slice(2) : ["1200", "349.99"];
// Exact decimal math (BigInt), not binary floats: Math.round on a
// float product does not guarantee decimal half-up rounding.
function parseDecimal(text) {
  const m = /^(\d+)(?:\.(\d+))?$/.exec(String(text).trim());
  if (!m) return null;
  const frac = m[2] ?? "";
  return { units: BigInt(m[1] + frac), scale: frac.length };
}
function convertHalfUp(amountText, rate) {
  const a = parseDecimal(amountText);
  const r = parseDecimal(String(rate));
  if (!a || !r || a.units > 10n ** 16n) return null;
  const num = a.units * r.units;          // value = num / 10^scale
  const den = 10n ** BigInt(a.scale + r.scale);
  return (2n * num + den) / (2n * den);   // half-up to whole TWD
}
if (amountTexts.some((a) => convertHalfUp(a, 1) === null)) {
  console.error("amounts must be decimal numbers >= 0 and <= 1e12");
  process.exit(2);
}
let api;
try { api = createClient(); } catch (e) {
  console.error(`no snapshot taken: ${e.message}`); process.exit(2);
}
try {
  const fx = await api.fxUsdTwd();
  if (fx.data_status === "demo_fixture_not_live") {
    console.error("WARNING: demo fixture rate — not live, never " +
      "invoice from this.");
  } else if (fx.data_status === "stale") {
    console.error(`WARNING: stale rate (fetched_at=${fx.fetched_at}); ` +
      "label the snapshot stale.");
  }
  // Snapshot everything needed to audit the estimate later. Rounding
  // is YOUR accounting policy — half-up to whole TWD shown here
  // exact decimal half-up (see convertHalfUp).
  console.log(`snapshot: rate_usd_twd=${fx.rate} rate_date=${fx.date} ` +
    `data_status=${fx.data_status} fetched_at=${fx.fetched_at}`);
  let total = 0n;
  for (const amount of amountTexts) {
    const twd = convertHalfUp(amount, fx.rate);
    if (twd === null) throw new Error(`unusable rate ${fx.rate}`);
    total += twd;
    console.log(`  USD ${amount} -> TWD ${twd}`);
  }
  console.log(`total_twd_estimate: ${total}`);
  console.log("Reference estimate only (CBC close) — not the Bank of " +
    "Taiwan filing rate; do not file taxes from this.");
  console.log(`attribution: ${fx.attribution}`);
  console.log("quota_cost: 1 request for all line items");
} catch (e) {
  if (!(e instanceof TaiwanOpenDataError)) throw e;
  // 502/503 retryable=true means "later", not a tight loop.
  console.error(`no snapshot taken: status=${e.status} code=${e.code} ` +
    `retryable=${e.retryable}`);
  process.exit(2);
}
