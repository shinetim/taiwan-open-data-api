#!/usr/bin/env node
// Recipe 4 — export Taiwan holidays to a calendar file (.ics).
// Quota cost: 1 request per year per sync. Sync monthly (or on a
// coverage change), not daily: ~12 requests/year, not ~365.
// Run:  RAPIDAPI_KEY=... node holiday-calendar-sync.mjs [year] [outfile]
// With outfile, the write is atomic (temp file + rename): a failed
// sync never truncates your existing calendar. Do NOT use shell
// redirection (`> tw.ics`) — the shell truncates before this runs.
// Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
import { writeFileSync, renameSync, unlinkSync } from "node:fs";
import { dirname, join } from "node:path";
import { createClient, TaiwanOpenDataError } from "../sdk/taiwan-open-data.mjs";

const year = Number(process.argv[2] ?? 2026);
const outfile = process.argv[3];
if (!Number.isInteger(year)) {
  console.error("year must be a 4-digit year");
  process.exit(2);
}
const demo = /127\.0\.0\.1|localhost/.test(process.env.RAPIDAPI_BASE ?? "");
if (demo) console.error("WARNING: local demo base — calendar is " +
  "labelled LOCAL DEMO, do not publish it as live.");
const esc = (t) => t.replace(/\r\n/g, "\n").replace(/\r/g, "\n")
  .replace(/\\/g, "\\\\").replace(/;/g, "\\;")
  .replace(/,/g, "\\,").replace(/\n/g, "\\n"); // RFC 5545 text
function fold(line) { // RFC 5545: fold at 75 UTF-8 octets
  const out = []; let cur = "";
  for (const ch of line) {
    if (Buffer.byteLength(cur + ch) > 75) { out.push(cur); cur = " " + ch; }
    else cur += ch;
  }
  out.push(cur); return out;
}
let api;
try { api = createClient(); } catch (e) {
  console.error(`sync aborted, calendar unchanged: ${e.message}`);
  process.exit(2);
}
try {
  const r = await api.holidays(year);
  if (!r.data_complete) {
    // Unknown year: syncing a weekends-only list would silently
    // drop real holidays. Keep the existing calendar untouched.
    console.error("sync aborted: year not authoritative yet " +
      "(data_complete=false); calendar unchanged");
    process.exit(2);
  }
  const stamp = new Date().toISOString()
    .replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
    "PRODID:-//taiwan-open-data cookbook//holiday-sync//EN",
    `X-WR-CALNAME:Taiwan holidays ${year}${demo ? " (LOCAL DEMO)" : ""}`];
  // One event per DATE (names joined), UID = date alone: a name
  // correction updates the same event instead of duplicating it.
  const byDate = new Map();
  for (const h of r.holidays) {
    const label = h.name_en + (h.is_weekend ? " (weekend)" : "");
    if (!byDate.has(h.date)) byDate.set(h.date, []);
    if (!byDate.get(h.date).includes(label)) byDate.get(h.date).push(label);
  }
  for (const iso of [...byDate.keys()].sort()) {
    const day = new Date(`${iso}T00:00:00Z`);
    const nxt = new Date(day.getTime() + 86400_000);
    const fmt = (d) => d.toISOString().slice(0, 10).replace(/-/g, "");
    lines.push("BEGIN:VEVENT",
      `UID:taiwan-holiday-${iso}@taiwan-open-data`,
      `DTSTAMP:${stamp}`, `DTSTART;VALUE=DATE:${fmt(day)}`,
      `DTEND;VALUE=DATE:${fmt(nxt)}`,
      `SUMMARY:${esc(byDate.get(iso).join(" / "))}`, "END:VEVENT");
  }
  lines.push("END:VCALENDAR");
  const ics = lines.flatMap(fold).join("\r\n") + "\r\n";
  if (outfile) { // atomic: temp in same dir, rename over destination
    const tmp = join(dirname(outfile) || ".",
      `.tw-holidays-${process.pid}.ics.tmp`);
    try { writeFileSync(tmp, ics); renameSync(tmp, outfile); }
    catch (e) { try { unlinkSync(tmp); } catch {} throw e; }
  } else process.stdout.write(ics);
  console.error(`# synced ${byDate.size} holiday dates for ${year}; ` +
    "quota_cost: 1 request");
} catch (e) {
  if (!(e instanceof TaiwanOpenDataError)) throw e;
  console.error(`sync aborted, calendar unchanged: status=${e.status} ` +
    `code=${e.code} retryable=${e.retryable}`);
  process.exit(2);
}
