#!/usr/bin/env python3
"""Refresh content/<corridor>/events.json and meetings.json from the database, unattended.

    EXPORT_DATABASE_URL=postgresql://... python3 tools/export_content.py all lehi
    python3 tools/export_content.py events lehi --events-jsonl dry-run.jsonl     # no database

events   raw.events rows (collectors ut-events-*) -> the shared calendar shape via
         tools/import_events.normalize, so output matches what the hand importer produced.
meetings overlays posted notices (raw.notices, ut-pmn) on the schedule already in meetings.json:
         a posted agenda sets `agenda`, `confirmed` and the real start time; a posted council,
         commission or planning meeting that is not on the schedule is added; past dates are
         dropped. Editorial fields (`highlights`, `projects`) are never touched. Extending the
         schedule itself into new months is still an editorial step (the freshness check says when).

Exits 0 and writes nothing when the database has no usable rows, so an empty or broken source can
never wipe the calendar.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_events  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
MT = ZoneInfo("America/Denver")
MIN_EVENTS = 10          # fewer than this from the database = something is wrong; keep the old file


# ---------- events ----------

def event_from_row(data: dict) -> dict:
    """raw.events data -> the dict import_events.normalize expects (the old scraper's shape)."""
    return {"id": hashlib.sha1(f"{data['source']}|{data['uid']}".encode()).hexdigest()[:16],
            **{k: data.get(k) for k in ("source", "city", "title", "start", "end", "all_day", "location",
                                       "description", "url", "categories")}}


def build_events(rows: list[dict], today: dt.date, note: str) -> dict | None:
    out = [e for e in (import_events.normalize(event_from_row(r)) for r in rows) if e and e["start"][:10] >= today.isoformat()]
    seen, uniq = set(), []
    for e in out:
        k = (e["city"], e["title"], e["start"], e.get("location"))
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    if len(uniq) < MIN_EVENTS:
        return None
    uniq.sort(key=lambda e: (e["start"], e["title"]))
    return {"updated": today.isoformat(), "note": note, "sources": sorted({e["source"] for e in uniq}), "events": uniq}


# ---------- meetings ----------

BODY_PATTERNS = [(re.compile(r"planning commission", re.I), "Planning Commission"),
                 (re.compile(r"city council", re.I), "City Council"),
                 (re.compile(r"county commission|board of (county )?commissioners|^commission$", re.I), "County Commission")]
SKIP_BODY = re.compile(r"work session|joint|committee|board of adjustment|appeal|redevelopment|cdra|rda", re.I)


def body_name(public_body: str) -> str | None:
    if not public_body or SKIP_BODY.search(public_body):
        return None
    return next((name for pat, name in BODY_PATTERNS if pat.search(public_body)), None)


def clock(t: dt.datetime) -> str:
    return t.strftime("%-I %p") if t.minute == 0 else t.strftime("%-I:%M %p")


def merge_meetings(existing: dict, notices: list[dict], today: dt.date) -> dict:
    meetings = [dict(m) for m in existing["meetings"] if m["date"] >= today.isoformat()]
    index = {(m["city"], m["body"], m["date"]): m for m in meetings}
    for n in notices:
        body, start = body_name(n.get("public_body")), n.get("event_start")
        if not body or not start or not n.get("entity"):
            continue
        t = dt.datetime.fromisoformat(start).astimezone(MT)
        if t.date() < today:
            continue
        key = (n["entity"], body, t.date().isoformat())
        m = index.get(key)
        if m is None:
            m = index[key] = {"date": key[2], "time": clock(t), "city": key[0], "body": body}
            meetings.append(m)
        elif not m.get("confirmed"):
            m["time"] = clock(t)
        m["confirmed"] = True
        m["agenda"] = n["url"]
    meetings.sort(key=lambda m: (m["date"], m["city"], m["body"]))
    return {**existing, "updated": today.isoformat(), "meetings": meetings}


# ---------- database ----------

def fetch(sql):
    import psycopg
    with psycopg.connect(os.environ["EXPORT_DATABASE_URL"], connect_timeout=20) as conn:
        return [r[0] for r in conn.execute(sql).fetchall()]


def main(argv):
    if len(argv) < 3 or argv[1] not in ("events", "meetings", "all"):
        raise SystemExit(__doc__)
    what, corridor = argv[1], argv[2]
    today = dt.datetime.now(MT).date()
    wrote = []
    if what in ("events", "all"):
        if "--events-jsonl" in argv:
            rows = [json.loads(l)["data"] for l in Path(argv[argv.index("--events-jsonl") + 1]).read_text().splitlines()]
        else:
            rows = fetch("select data from raw.events where occurred_at >= now() - interval '1 day'")
        note = ("Generated by tools/export_content.py from the database (collectors ut-events-*). Do not edit by "
                "hand. Lehi's own city calendar is not included (it blocks automated access).")
        data = build_events(rows, today, note)
        if data:
            (CONTENT / corridor / "events.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            wrote.append(f"events: {len(data['events'])}")
        else:
            print(f"events: only {len(rows)} usable rows from the database; kept the existing file", file=sys.stderr)
    if what in ("meetings", "all"):
        f = CONTENT / corridor / "meetings.json"
        notices = fetch("select data from raw.notices where occurred_at >= now() - interval '1 day'")
        data = merge_meetings(json.loads(f.read_text()), notices, today)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        wrote.append(f"meetings: {len(data['meetings'])}")
    print("; ".join(wrote) or "nothing written")


if __name__ == "__main__":
    main(sys.argv)
