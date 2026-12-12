// Taiwan Open Data English API — single-file JavaScript client.
// Node 18.16+ (global fetch + AbortSignal.timeout); zero dependencies.
// Copy this file into your project; it is an example client, not a
// published package: pin the copy you ship and check
// docs/CHANGELOG.md before upgrading it.
//
// Quota-safe by design (every attempt, including a retry, can count
// against your RapidAPI plan):
//   * the key comes from the RAPIDAPI_KEY environment variable;
//   * required parameters are checked locally before any request;
//   * HTTP answers (400/403/404/405/429/5xx) are NEVER retried — auth,
//     quota and bad-input failures do not fix themselves, and
//     retrying a 429 only burns more quota;
//   * a timeout / network error (e.g. the ~50 s cold start) is
//     retried exactly once, never in a loop;
//   * responses are cached in memory per endpoint (coverage/holidays
//     daily, weather ~30 min, FX 1 h). Pass {cache: false} to opt out.
//
// API/network failures throw TaiwanOpenDataError with .status, .code,
// .retryable — branch on those, never on the message text. On a 429
// the error also carries .retryAfter (seconds parsed from the
// Retry-After header, delta-seconds or HTTP-date, else null) and
// .rateLimit (raw x-ratelimit-* values, {} if none). After any
// answered request, api.lastRateLimit holds the same dict from the
// most recent response, so you can slow down BEFORE the quota wall.
// See docs/rate-limits-and-quota.md — a 429 is never retried for you.
// Local
// misuse (missing key/parameter) throws TypeError before any request. `retryable` means "may
// succeed later unchanged", not "retry immediately in a loop".
//
//   import { createClient } from "./taiwan-open-data.mjs";
//   const api = createClient();            // reads RAPIDAPI_KEY
//   console.log((await api.coverage()).holidays.authoritative_years);
//   console.log((await api.holidayCheck("2026-10-09")).is_workday); // false

export const DEFAULT_BASE =
  "https://taiwan-open-data-english-api.p.rapidapi.com";

// Cache lifetimes in ms, matching docs/quickstart.md guidance.
const TTL_MS = {
  "/v1/coverage": 86400_000,
  "/v1/holidays": 86400_000,
  "/v1/holidays/check": 86400_000,
  "/v1/holidays/next": 86400_000,
  "/v1/workdays/count": 86400_000,
  "/v1/workdays/add": 86400_000,
  "/v1/weather/cities": 86400_000,
  "/v1/weather/forecast": 1800_000,
  "/v1/fx/usd-twd": 3600_000,
  "/v1/fx/convert": 3600_000,
};

export class TaiwanOpenDataError extends Error {
  constructor(status, code, retryable, message, retryAfter = null,
              rateLimit = {}) {
    super(message);
    this.name = "TaiwanOpenDataError";
    this.status = status; // HTTP status, or null if no answer
    this.code = code; // e.g. "invalid_request"
    this.retryable = Boolean(retryable);
    // Seconds before ONE manual retry, from Retry-After; null = the
    // gateway sent no usable hint (do not guess a retry loop).
    this.retryAfter = retryAfter;
    this.rateLimit = { ...rateLimit }; // raw x-ratelimit-* strings
  }
}

const RATE_HEADERS = {
  "x-ratelimit-requests-limit": "requestsLimit",
  "x-ratelimit-requests-remaining": "requestsRemaining",
  "x-ratelimit-requests-reset": "requestsReset",
  "x-ratelimit-limit": "limit",
  "x-ratelimit-remaining": "remaining",
  "x-ratelimit-reset": "reset",
};

function headerValue(headers, name) {
  if (!headers) return null;
  if (typeof headers.get === "function") return headers.get(name);
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === name) return value;
  }
  return null;
}

function rateLimitOf(headers) {
  const out = {};
  for (const [wire, key] of Object.entries(RATE_HEADERS)) {
    const value = headerValue(headers, wire);
    if (value !== null && value !== undefined) out[key] = String(value);
  }
  return out;
}

// Retry-After as seconds: delta-seconds OR HTTP-date, else null.
// Garbage/negative/non-finite is null, never 0 — treating a broken
// hint as "retry now" is how retry storms start. Past date = 0.
function retryAfterOf(headers) {
  const raw = headerValue(headers, "retry-after");
  if (raw === null || raw === undefined) return null;
  const text = String(raw).trim();
  if (/^\d+(\.\d+)?$/.test(text)) {
    const seconds = Number(text); // 400 digits -> Infinity: no hint
    return Number.isFinite(seconds) ? seconds : null;
  }
  // Only an HTTP-date may fall through: Date.parse("-5") happily
  // invents a year, which would turn a broken hint into a wait.
  if (!/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun),/.test(text)) return null;
  const when = Date.parse(text);
  if (Number.isNaN(when)) return null;
  return Math.max(0, (when - Date.now()) / 1000);
}

function requireParam(name, value) {
  if (value === undefined || value === null ||
      (typeof value === "string" && !value.trim())) {
    throw new TypeError(
      `${name} is required (checked locally; no request was sent, ` +
      "no quota used)");
  }
  return value;
}

// Absolute stale bounds from fetched_at (docs/caching.md).
const STALE_BOUND_MS = { "/v1/weather/forecast": 6 * 3600_000,
  "/v1/fx/usd-twd": 3 * 86400_000, "/v1/fx/convert": 3 * 86400_000 };
// Omitted year/from mean Taipei today/this year (UTC+8, no DST):
// cache must stop at Taipei midnight, not 1h after a 23:59 call.
export function untilTaipeiMidnightMs(nowMs = Date.now()) {
  const taipei = new Date(nowMs + 8 * 3600_000);
  const next = Date.UTC(taipei.getUTCFullYear(), taipei.getUTCMonth(),
                        taipei.getUTCDate() + 1) - 8 * 3600_000;
  return Math.max(0, next - nowMs);
}
export function createClient(options = {}) {
  const env = typeof process !== "undefined" ? process.env : {};
  const apiKey = (options.apiKey ?? env.RAPIDAPI_KEY ?? "").trim();
  if (!apiKey) {
    throw new TypeError(
      "Set RAPIDAPI_KEY in the environment (never hard-code it).");
  }
  const base = (options.baseUrl ?? env.RAPIDAPI_BASE ?? DEFAULT_BASE)
    .replace(/\/+$/, "");
  const timeoutMs = options.timeoutMs ?? 90_000;
  const cacheEnabled = options.cache !== false;
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  const now = options.now ?? Date.now;
  const cache = new Map();
  let lastRateLimit = {}; // x-ratelimit-* of the last answer

  async function get(path, params = {}, ttlMs) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null) qs.set(k, String(v));
    }
    const query = qs.toString();
    const url = base + path + (query ? `?${query}` : "");
    if (cacheEnabled) {
      const hit = cache.get(url);
      if (hit && now() < hit.expiresAt) return structuredClone(hit.body);
    }
    let lastNetworkError;
    for (let attempt = 1; attempt <= 2; attempt++) {
      let response;
      try {
        response = await fetchImpl(url, {
          headers: { "X-RapidAPI-Key": apiKey, Accept: "application/json" },
          signal: AbortSignal.timeout(timeoutMs),
        });
      } catch (err) {
        // No answer (timeout/network, e.g. cold start): one retry only.
        lastNetworkError = err;
        continue;
      }
      lastRateLimit = rateLimitOf(response.headers);
      let body;
      try {
        body = await response.json();
      } catch {
        if (response.ok) {
          // Malformed success body: typed error, never cached.
          throw new TaiwanOpenDataError(
            response.status, "invalid_response", true,
            "Response was not valid JSON; not cached. Wait and try " +
            "again rather than looping.");
        }
        body = {}; // gateway error body need not be JSON
      }
      if (!body || typeof body !== "object") body = {};
      if (!response.ok) {
        // The server/gateway answered: never retry, whatever the
        // status. Gateway errors may not use the documented shape,
        // so fall back safely.
        throw new TaiwanOpenDataError(
          response.status,
          body.code ?? "http_error",
          body.retryable ?? false,
          body.error ?? `HTTP ${response.status}`,
          retryAfterOf(response.headers),
          lastRateLimit);
      }
      if (cacheEnabled) {
        // Batch AT: stale = 60s backoff within its absolute bound
        // from fetched_at; demo uncached.
        let life = ttlMs ?? TTL_MS[path] ?? 0;
        if (body.data_status === "demo_fixture_not_live") life = 0;
        else if (body.data_status === "stale") {
          life = Math.min(life, 60_000);
          const bound = STALE_BOUND_MS[path];
          const at = Date.parse(body.fetched_at ?? "");
          if (bound && Number.isFinite(at))
            life = Math.min(life, Math.max(0, bound - (Date.now() - at)));
        }
        if (life > 0) cache.set(url, { expiresAt: now() + life,
                                       body: structuredClone(body) });
      }
      return body;
    }
    throw new TaiwanOpenDataError(
      null, "network_error", true,
      `No answer after one retry (${lastNetworkError?.message ?? "network"}); ` +
      "the host may be cold-starting — wait, then try once more " +
      "yourself rather than looping.");
  }

  return {
    get lastRateLimit() { return { ...lastRateLimit }; },
    clearCache: () => cache.clear(),
    // All ten endpoints; see api-manifest.json.
    coverage: () => get("/v1/coverage"),
    // Omitted year/from means "now": cache 1 h, not across rollover.
    holidays: (year) => get("/v1/holidays", { year },
      year === undefined ? Math.min(3600_000, untilTaipeiMidnightMs()) : undefined),
    holidayCheck: (date) =>
      get("/v1/holidays/check", { date: requireParam("date", date) }),
    nextHoliday: (from) => get("/v1/holidays/next", { from },
      from === undefined ? Math.min(3600_000, untilTaipeiMidnightMs()) : undefined),
    workdaysCount: (from, to) => get("/v1/workdays/count", {
      from: requireParam("from", from), to: requireParam("to", to) }),
    workdaysAdd: (date, days) => get("/v1/workdays/add", {
      date: requireParam("date", date), days }),
    weatherCities: () => get("/v1/weather/cities"),
    weatherForecast: (city) => get("/v1/weather/forecast", { city }),
    fxUsdTwd: () => get("/v1/fx/usd-twd"),
    fxConvert: (amount, from, to) => {
      requireParam("amount", amount);
      const n = Number(amount);
      if (!Number.isFinite(n)) {
        throw new TypeError(
          "amount must be a number (checked locally; no request was " +
          "sent, no quota used)");
      }
      return get("/v1/fx/convert", { amount: n, from, to });
    },
  };
}
