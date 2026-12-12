// Offline tests for taiwan-open-data.mjs — fake fetch, no quota.
// Run: node --test examples/sdk/test_sdk.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createClient, TaiwanOpenDataError } from "./taiwan-open-data.mjs";

const ok = (body) => ({ ok: true, status: 200, json: async () => body });
const err = (status, body) => ({ ok: false, status, json: async () => body });

test("local validation uses no quota", () => {
  let calls = 0;
  const api = createClient({ apiKey: "k", fetchImpl: async () => { calls++; } });
  assert.throws(() => api.holidayCheck(""), TypeError);
  assert.throws(() => api.fxConvert("abc"), TypeError);
  assert.equal(calls, 0);
});

test("HTTP 429 is never retried", async () => {
  let calls = 0;
  const api = createClient({ apiKey: "k", fetchImpl: async () => {
    calls++; return err(429, { error: "quota", code: "quota", retryable: false });
  }});
  await assert.rejects(api.coverage(), (e) =>
    e instanceof TaiwanOpenDataError && e.status === 429 && e.code === "quota");
  assert.equal(calls, 1);
});

test("network error retried exactly once, then succeeds", async () => {
  let calls = 0;
  const api = createClient({ apiKey: "k", fetchImpl: async () => {
    calls++;
    if (calls === 1) throw new Error("cold start");
    return ok({ is_workday: false });
  }});
  assert.equal((await api.holidayCheck("2026-10-09")).is_workday, false);
  assert.equal(calls, 2);
});

test("cache hit is free; URL encoding; key header", async () => {
  let calls = 0, seen;
  const api = createClient({ apiKey: "k", fetchImpl: async (url, opts) => {
    calls++; seen = { url, key: opts.headers["X-RapidAPI-Key"] };
    return ok({ n: calls });
  }});
  assert.equal((await api.weatherForecast("Taipei City")).n, 1);
  assert.equal((await api.weatherForecast("Taipei City")).n, 1);
  assert.equal(calls, 1);
  assert.match(seen.url, /city=Taipei\+City/);
  assert.equal(seen.key, "k");
});

test("malformed success body is a typed error, never cached", async () => {
  let calls = 0;
  const api = createClient({ apiKey: "k", fetchImpl: async () => {
    calls++;
    return calls === 1
      ? { ok: true, status: 200, json: async () => { throw new Error("bad"); } }
      : ok({ fine: true });
  }});
  await assert.rejects(api.coverage(), (e) => e.code === "invalid_response");
  assert.equal((await api.coverage()).fine, true);
  assert.equal(calls, 2);
});

test("caller mutation does not poison the cache", async () => {
  const api = createClient({ apiKey: "k",
    fetchImpl: async () => ok({ years: [2026] }) });
  (await api.coverage()).years.push(1999);
  assert.deepEqual((await api.coverage()).years, [2026]);
});

test("429 carries retryAfter + rateLimit; success records remaining", async () => {
  const headers = (obj) => ({ get: (n) => obj[n.toLowerCase()] ?? null });
  let calls = 0;
  const api = createClient({ apiKey: "k", fetchImpl: async () => {
    calls++;
    return { ok: false, status: 429,
      headers: headers({ "retry-after": "120",
        "x-ratelimit-requests-remaining": "0",
        "x-ratelimit-requests-limit": "5000" }),
      json: async () => ({ error: "slow down" }) };
  }});
  await assert.rejects(api.coverage(), (e) =>
    e.retryAfter === 120 && e.rateLimit.requestsRemaining === "0");
  assert.equal(calls, 1); // still never auto-retried
  assert.equal(api.lastRateLimit.requestsLimit, "5000");
  for (const raw of ["garbage", "-5", "9".repeat(400)]) {
    const bad = createClient({ apiKey: "k", fetchImpl: async () => ({
      ok: false, status: 429, headers: headers({ "retry-after": raw }),
      json: async () => ({}) }) });
    await assert.rejects(bad.coverage(), (e) => e.retryAfter === null);
  }
  const future = new Date(Date.now() + 90_000).toUTCString();
  const dated = createClient({ apiKey: "k", fetchImpl: async () => ({
    ok: false, status: 429, headers: headers({ "retry-after": future }),
    json: async () => ({}) }) });
  await assert.rejects(dated.coverage(),
    (e) => e.retryAfter > 80 && e.retryAfter <= 95);
  const okApi = createClient({ apiKey: "k", fetchImpl: async () => ({
    ok: true, status: 200,
    headers: headers({ "x-ratelimit-requests-remaining": "4999" }),
    json: async () => ({ ok: 1 }) }) });
  await okApi.coverage();
  assert.equal(okApi.lastRateLimit.requestsRemaining, "4999");
});

test("stale cached 60s max, demo never cached (Batch AT)", async () => {
  let calls = 0, nowMs = 1_000_000;
  const bodies = [{ data_status: "stale" }, { data_status: "stale" },
    { data_status: "demo_fixture_not_live" },
    { data_status: "demo_fixture_not_live" }];
  const api = createClient({ apiKey: "k", now: () => nowMs,
    fetchImpl: async () => ok(bodies[calls++]) });
  await api.weatherForecast("Taipei"); await api.weatherForecast("Taipei");
  assert.equal(calls, 1);
  nowMs += 61_000;
  await api.weatherForecast("Taipei");
  assert.equal(calls, 2); // stale not held the 30-min TTL
  await api.fxUsdTwd(); await api.fxUsdTwd();
  assert.equal(calls, 4); // demo never cached
});
