"""Community events for the North Utah County towns: city calendars and one venue.

One module, one class per catalog source (ut-events-*). Feed types:
  - CivicEngage iCal (Saratoga Springs, American Fork): /common/modules/iCalendar/iCalendar.aspx?catID=N&feed=calendar
  - Modern Events Calendar iCal (Eagle Mountain)
  - Revize calendar JSON (Vineyard)
  - Thanksgiving Point: no feed, the calendar page's HTML is read

Events land in raw.events keyed on "<feed uid>@<start>", so a recurring event is one row per date.
Window: today through `days_ahead` (default 60). Council and planning meetings are skipped because the
notice collector (ut-pmn) already has them. Port of agenda-scraper/events_scraper.py (v0.1).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..base import Item, Record, Source

MT = ZoneInfo("America/Denver")


def clean(s):
    if not s:
        return None
    s = html.unescape(str(s))
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip() or None


def local_iso(value):
    """iCal date or datetime -> (ISO string in Mountain time, all_day)."""
    if isinstance(value, dt.datetime):
        if value.tzinfo:
            value = value.astimezone(MT)
        return value.replace(tzinfo=None).isoformat(timespec="minutes"), False
    return value.isoformat(), True


def occurred(start: str) -> str:
    """'2026-12-20T10:00' or '2026-12-20' -> ISO timestamp with the Mountain-time offset."""
    t = dt.datetime.fromisoformat(start if "T" in start else start + "T00:00")
    return t.replace(tzinfo=MT).isoformat()


def window(days_ahead):
    start = dt.datetime.now(MT).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    return start, start + dt.timedelta(days=days_ahead)


def parse_ical(content: bytes, start, end, category=None):
    import icalendar
    import recurring_ical_events
    cal = icalendar.Calendar.from_ical(content)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        s, all_day = local_iso(ev.decoded("DTSTART"))
        e = local_iso(ev.decoded("DTEND"))[0] if ev.get("DTEND") else None
        cats = ev.get("CATEGORIES")
        if cats is not None:
            cats = [str(c) for part in (cats if isinstance(cats, list) else [cats]) for c in part.cats]
        out.append({
            "uid": f"{ev.get('UID')}@{s}", "title": clean(ev.get("SUMMARY")), "start": s, "end": e, "all_day": all_day,
            "location": clean(ev.get("LOCATION")), "description": clean(ev.get("DESCRIPTION")),
            "url": str(ev.get("URL")) if ev.get("URL") else None,
            "categories": [c for c in (cats or []) if c] or ([category] if category else []),
        })
    return out


def parse_revize(raw: list, start, end, calendars):
    """Revize calendar JSON. Repeating events carry an `options` rule; none exist today, so
    they are kept as single dates and the raw `options` is stored for a later expansion."""
    out = []
    for r in raw:
        if not set(r.get("calendar_displays") or []) & set(calendars):
            continue
        s = (r.get("start") or "")[:16]
        if not s or not (start.date().isoformat() <= s[:10] <= end.date().isoformat()):
            continue
        all_day = s.endswith("T00:00") and (r.get("end") or "").endswith("T00:00")
        out.append({
            "uid": f"revize-{r['id']}@{s}", "title": clean(r.get("title")),
            "start": s[:10] if all_day else s, "end": (r.get("end") or "")[:16] or None, "all_day": all_day,
            "location": clean(r.get("location")),
            "description": clean(urllib.parse.unquote(r.get("desc") or "")),
            "url": r.get("url") or None, "categories": [r["primary_calendar_name"]] if r.get("primary_calendar_name") else [],
            **({"repeat_rule": r["options"]} if r.get("options") else {}),
        })
    return out


def parse_tp(html_text: str, start, end):
    soup = BeautifulSoup(html_text, "lxml")
    out = []
    for block in soup.select(".js-filterable-event"):
        btn = block.select_one(".event-name button[data-target]")
        if not btn:
            continue
        m = re.match(r"#modal-(\d+)-(\d{4}-\d{2}-\d{2})T(\d{2})(\d{2})", btn["data-target"])
        if not m:
            continue
        post_id, day, hh, mm = m.groups()
        all_day = block.select_one(".event-time") is None
        s = day if all_day else f"{day}T{hh}:{mm}"
        if not (start.date() <= dt.date.fromisoformat(day) <= end.date()):
            continue
        venue = [c for c in btn.get("class", []) if c not in
                 ("event-item-action", "js-launch-modal-button", "launch-modal-button")]
        link = block.select_one(".the-ctas a[href]")
        desc = block.select_one(".event-description p")
        out.append({
            "uid": f"tp-{post_id}@{s}", "title": clean(btn.get_text()), "start": s, "end": None, "all_day": all_day,
            "location": "Thanksgiving Point" + (f" ({venue[0].replace('-', ' ').title()})" if venue else ""),
            "description": clean(desc.get_text("\n") if desc else None),
            "url": link["href"] if link else None, "categories": [venue[0]] if venue else [],
        })
    return out


class _Events(Source):
    city = ""
    jurisdiction = ""
    # events change by the minute in a calendar, so only these fields define a real change
    volatile_fields = ()

    def feeds(self):
        """[(label, url, category)]"""
        raise NotImplementedError

    def discover(self, ctx):
        for label, url, category in self.feeds():
            yield Item(url, {"label": label, "category": category})

    def fetch(self, ctx, item):
        return ctx.http.get(item.key).content

    def events(self, content, item, start, end):
        return parse_ical(content, start, end, item.data.get("category"))

    def parse(self, ctx, item, raw):
        start, end = window(int(self.config.get("days_ahead", 60)))
        for ev in self.events(raw, item, start, end):
            yield Record("events", ev["uid"], {**ev, "city": self.city, "source": item.data["label"]},
                         jurisdiction_id=self.jurisdiction, occurred_at=occurred(ev["start"]), url=ev.get("url"))


class _CivicEngage(_Events):
    base = ""

    def feeds(self):
        names = self.config.get("category_names", {})
        for cat in self.config["categories"]:
            yield (f"{self.city}: {names.get(str(cat)) or 'category ' + str(cat)}", f"{self.base}/common/modules/iCalendar/iCalendar.aspx?catID={cat}&feed=calendar",
                   names.get(str(cat)))


class SaratogaEvents(_CivicEngage):
    source_id = "ut-events-saratoga-springs"
    city, jurisdiction, base = "Saratoga Springs", "ut-saratoga-springs", "https://www.saratogasprings-ut.gov"


class AmericanForkEvents(_CivicEngage):
    source_id = "ut-events-american-fork"
    city, jurisdiction, base = "American Fork", "ut-american-fork", "https://www.americanfork.gov"


class EagleMountainEvents(_Events):
    source_id = "ut-events-eagle-mountain"
    city, jurisdiction = "Eagle Mountain", "ut-eagle-mountain"

    def feeds(self):
        yield ("Eagle Mountain city calendar", self.config["url"], None)


class VineyardEvents(_Events):
    source_id = "ut-events-vineyard"
    city, jurisdiction = "Vineyard", "ut-vineyard"

    def feeds(self):
        yield ("Vineyard city calendar", self.config["url"], None)

    def fetch(self, ctx, item):
        return ctx.http.get(item.key).json()

    def events(self, content, item, start, end):
        return parse_revize(content, start, end, self.config.get("calendars", ["2", "3"]))


class ThanksgivingPointEvents(_Events):
    source_id = "ut-events-thanksgiving-point"
    city, jurisdiction = "Lehi", "ut-lehi"

    def feeds(self):
        yield ("Thanksgiving Point", self.config.get("url", "https://thanksgivingpoint.org/calendar/"), None)

    def fetch(self, ctx, item):
        return ctx.http.get(item.key).text

    def events(self, content, item, start, end):
        return parse_tp(content, start, end)
