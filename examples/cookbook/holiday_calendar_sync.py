#!/usr/bin/env python3
"""Recipe 4 — export Taiwan holidays to a calendar file (.ics).

Quota cost: 1 request per year per sync. Sync monthly (or on a
coverage change), not daily: ~12 requests/year, not ~365.
Run:  RAPIDAPI_KEY=... python3 holiday_calendar_sync.py [year] [outfile]
With outfile, the write is atomic (temp file + rename in the same
directory): a failed sync never truncates your existing calendar.
Do NOT use shell redirection (`> tw.ics`) — the shell truncates the
file before this script even runs.
Local demo: RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo
"""
import datetime
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402


def esc(text):  # RFC 5545 text escaping (newlines normalised first)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return (text.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def fold(line):  # RFC 5545: fold content lines at 75 octets
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode()) > 75:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return out


def build_ics(r, year, demo):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//taiwan-open-data cookbook//holiday-sync//EN",
             f"X-WR-CALNAME:Taiwan holidays {year}"
             + (" (LOCAL DEMO)" if demo else "")]
    # One event per DATE (names joined): the UID is the date alone,
    # so a name/translation correction updates the same event in
    # your calendar instead of duplicating it. Re-importing a fresh
    # file replaces same-UID events; dates removed upstream must be
    # deleted in your calendar app (ICS has no tombstone here).
    by_date = {}
    for h in r["holidays"]:
        label = h["name_en"] + (" (weekend)" if h["is_weekend"] else "")
        by_date.setdefault(h["date"], [])
        if label not in by_date[h["date"]]:
            by_date[h["date"]].append(label)
    for iso in sorted(by_date):
        day = datetime.date.fromisoformat(iso)
        nxt = day + datetime.timedelta(days=1)
        lines += ["BEGIN:VEVENT",
                  f"UID:taiwan-holiday-{iso}@taiwan-open-data",
                  f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{nxt:%Y%m%d}",
                  "SUMMARY:" + esc(" / ".join(by_date[iso])),
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    folded = [part for line in lines for part in fold(line)]
    return "\r\n".join(folded) + "\r\n", len(by_date)


def main(argv):
    try:
        year = int(argv[1]) if len(argv) > 1 else 2026
    except ValueError:
        print("year must be a 4-digit year", file=sys.stderr)
        return 2
    outfile = argv[2] if len(argv) > 2 else None
    demo = ("127.0.0.1" in os.environ.get("RAPIDAPI_BASE", "")
            or "localhost" in os.environ.get("RAPIDAPI_BASE", ""))
    if demo:
        print("WARNING: local demo base — calendar is labelled "
              "LOCAL DEMO, do not publish it as live.", file=sys.stderr)
    try:
        api = TaiwanOpenData()
    except ValueError as e:
        print(f"sync aborted, calendar unchanged: {e}",
              file=sys.stderr)
        return 2
    try:
        r = api.holidays(year)
    except TaiwanOpenDataError as e:
        print(f"sync aborted, calendar unchanged: status={e.status} "
              f"code={e.code} retryable={e.retryable}", file=sys.stderr)
        return 2
    if not r.get("data_complete"):
        # Unknown year: named holidays are not published yet. Syncing
        # a weekends-only list would silently drop real holidays.
        print("sync aborted: year not authoritative yet "
              "(data_complete=false); calendar unchanged",
              file=sys.stderr)
        return 2
    ics, count = build_ics(r, year, demo)
    if outfile:  # atomic: temp in same dir, rename over destination
        directory = os.path.dirname(os.path.abspath(outfile))
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".ics.tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8",
                           newline="") as fh:
                fh.write(ics)
            os.replace(tmp, outfile)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    else:
        sys.stdout.write(ics)
    print(f"# synced {count} holiday dates for {year}; "
          "quota_cost: 1 request", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
