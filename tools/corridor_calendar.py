"""Corridor calendar: one dated feed per corridor, merged from the data we already keep.

Sources (all in content/<corridor>/):
  meetings.json   council / planning commission meetings        -> category "meetings"
  projects.json   each project's optional "milestones" list       -> category "projects"
  events.json     community events + closures (tools/import_events.py) -> "events" / "closures"

A milestone on the same day, city and body as a listed meeting is folded into that meeting
(the meeting then also counts as a project milestone and links the project). A meeting can also
name projects directly: "projects": ["P-XXXXXXXX"].

Published (same data the page uses, so the future app and Zoned sync read one thing):
  /data/<corridor>/calendar.json   schema "intheworks.calendar/1" (see SCHEMA_DOC)
  /data/<corridor>/calendar.ics    every public item, for calendar apps
  /api/calendar/<corridor>.ics?cat=meetings,projects&town=lehi   filtered feed (src/worker.js)
  /<corridor>/calendar/i/<item id>.ics   one-item "add to calendar" files

Times are America/Denver for Utah corridors (set per corridor in TZ below).
"""
import datetime as dt
import html
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = "intheworks.calendar/1"
WINDOW_PAST_DAYS = 31     # keep a month of history so the month view and feeds aren't empty behind today
WINDOW_FUTURE_DAYS = 120
TZ = {"lehi": "America/Denver", "jeffersonville": "America/Kentucky/Louisville"}

CATEGORIES = {
    "meetings": {"label": "Public meetings", "help": "City council and planning commission meetings, open to the public"},
    "projects": {"label": "Project milestones", "help": "Hearings, votes and other dates for projects on our map"},
    "events": {"label": "Community events", "help": "City, library and community events"},
    "closures": {"label": "Closures", "help": "City offices and library closures"},
}
CATEGORY_ORDER = list(CATEGORIES)

SCHEMA_DOC = (
    "items[]: id (stable; also the iCal UID prefix), date (YYYY-MM-DD, local), start/end (local ISO "
    "date-time, or date for all-day), all_day, start_utc/end_utc (iCal-ready, null for all-day), time_text, "
    "city, town (slug), categories[] (first = primary), title, summary, location, url (official source), "
    "links[] {label,url}, projects[] {id,title,url}, confirmed, series (repeating events share it), "
    "access (tier that can see it: 'public' now; 'brief' / 'pro' reserved for Zoned items. A feed includes items at or below the subscriber's tier), ics (one-item file)."
)


from paths import site_path  # noqa: E402  page path; data paths keep the slug


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "-", (t or "").lower()).strip("-")


def _times(text):
    """'4 PM work session · 7 PM meeting' -> [(16, 0), (19, 0)]"""
    return [(int(h) % 12 + (12 if ap.upper() == "PM" else 0), int(mm or 0))
            for h, mm, ap in re.findall(r"(\d{1,2})(?::(\d\d))?\s*(AM|PM)", text or "", re.I)]


def _fmt_time(t):
    h, m = t.hour, t.minute
    return f"{h % 12 or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


def _local(s, tz):
    return dt.datetime.fromisoformat(s).replace(tzinfo=tz)


def _utc(d):
    return d.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") if d else None


def build_items(content: Path, slug, base_url, projects=None, today=None):
    """Merge a corridor's sources into calendar items. projects = published (reviewed) projects."""
    today = today or dt.date.today()
    tz = ZoneInfo(TZ.get(slug, "America/Denver"))
    lo, hi = today - dt.timedelta(days=WINDOW_PAST_DAYS), today + dt.timedelta(days=WINDOW_FUTURE_DAYS)
    projects = projects or []
    pinfo = {p["id"]: {"id": p["id"], "title": p["title"], "url": f"{base_url}/{site_path(slug)}/projects/{p['slug']}/"}
             for p in projects}
    items = []

    def add(it):
        day = dt.date.fromisoformat(it["date"])
        if lo <= day <= hi:
            it.setdefault("access", "public")
            it["ics"] = f"{base_url}/{site_path(slug)}/calendar/i/{it['id']}.ics"
            items.append(it)

    # meetings
    mf = content / slug / "meetings.json"
    meetings = json.loads(mf.read_text())["meetings"] if mf.exists() else []
    by_key = {}
    for m in meetings:
        day = dt.date.fromisoformat(m["date"])
        ts = _times(m.get("time"))
        start = dt.datetime.combine(day, dt.time(*ts[0]), tz) if ts else None
        end = (dt.datetime.combine(day, dt.time(*ts[-1]), tz) + dt.timedelta(hours=2)) if ts else None
        links = [{"label": "Agenda", "url": m["agenda"]}] if m.get("agenda") else []
        links.append({"label": "How to comment", "url": f"{base_url}/{site_path(slug)}/meetings/"})
        it = {"id": f"m-{m['date']}-{_slug(m['city'])}-{_slug(m['body'])}", "date": m["date"],
              "start": start.replace(tzinfo=None).isoformat(timespec="minutes") if start else m["date"],
              "end": end.replace(tzinfo=None).isoformat(timespec="minutes") if end else None,
              "all_day": not start, "start_utc": _utc(start), "end_utc": _utc(end),
              "time_text": m.get("time"), "city": m["city"], "town": _slug(m["city"]),
              "categories": ["meetings"], "title": f"{m['city']} {m['body']}",
              "summary": (f"On the agenda: {m['highlights']}" if m.get("highlights") else None),
              "location": m.get("where") or CITY_HALLS.get(m["city"]),
              "url": m.get("agenda"), "links": links,
              "projects": [pinfo[x] for x in m.get("projects", []) if x in pinfo],
              "confirmed": bool(m.get("confirmed") or m.get("agenda")), "series": None}
        if it["projects"]:
            it["categories"].append("projects")
        by_key[(m["date"], m["city"], m["body"])] = it
        add(it)

    # project milestones
    for p in projects:
        for ms in p.get("milestones") or []:
            meet = by_key.get((ms["date"], p["city"], ms.get("body")))
            if meet:
                if p["id"] not in {x["id"] for x in meet["projects"]}:
                    meet["projects"].append(pinfo[p["id"]])
                if "projects" not in meet["categories"]:
                    meet["categories"].append("projects")
                continue
            ts = _times(ms.get("time"))
            day = dt.date.fromisoformat(ms["date"])
            start = dt.datetime.combine(day, dt.time(*ts[0]), tz) if ts else None
            body = f"{p['city']} {ms['body']}" if ms.get("body") else None
            add({"id": f"pm-{p['id']}-{ms['date']}-{_slug(ms.get('kind') or 'date')}", "date": ms["date"],
                 "start": start.replace(tzinfo=None).isoformat(timespec="minutes") if start else ms["date"],
                 "end": None, "all_day": not start, "start_utc": _utc(start), "end_utc": None,
                 "time_text": ms.get("time"), "city": p["city"], "town": _slug(p["city"]),
                 "categories": ["projects"], "title": f"{p['title']}: {ms['label'][0].lower() + ms['label'][1:]}",
                 "summary": p.get("stage"), "location": body,
                 "url": ms.get("source"), "links": [],
                 "projects": [pinfo[p["id"]]], "confirmed": ms.get("confirmed", True), "series": None})

    # community events and closures
    ef = content / slug / "events.json"
    for e in (json.loads(ef.read_text())["events"] if ef.exists() else []):
        s = e["start"]
        start = None if e["all_day"] else _local(s, tz)
        end = None if e["all_day"] or not e.get("end") else _local(e["end"], tz)
        add({"id": e["id"], "date": s[:10], "start": s, "end": e.get("end"), "all_day": e["all_day"],
             "start_utc": _utc(start), "end_utc": _utc(end),
             "time_text": None if e["all_day"] else (_fmt_time(start) + (f" to {_fmt_time(end)}" if end and end.date() == start.date() else "")),
             "city": e["city"], "town": _slug(e["city"]), "categories": [e["category"]], "title": e["title"],
             "summary": e.get("summary"), "location": e.get("location"), "url": e.get("url"),
             "links": [{"label": "Details", "url": e["url"]}] if e.get("url") else [],
             "projects": [], "confirmed": True, "series": e.get("series"), "source": e.get("source")})

    items.sort(key=lambda i: (i["date"], i["all_day"] is False, i["start"], CATEGORY_ORDER.index(i["categories"][0]), i["title"]))
    return items


CITY_HALLS = {"Lehi": "Lehi City Hall, 131 N. 100 E., Lehi, UT",
              "Saratoga Springs": "Saratoga Springs City Hall, 319 S. Saratoga Road, Saratoga Springs, UT",
              "Eagle Mountain": "Eagle Mountain City Hall, 1650 E. Stagecoach Run, Eagle Mountain, UT",
              "American Fork": "American Fork City Hall, 31 N. Church St., American Fork, UT",
              "Vineyard": "Vineyard City Hall, 125 S. Main St., Vineyard, UT",
              "Utah County": "Utah County Administration Building, Room 1400, 100 E. Center St., Provo, UT"}


def calendar_doc(slug, name, items, base_url, updated):
    towns = sorted({i["city"] for i in items})
    return {
        "schema": SCHEMA, "corridor": slug, "name": f"In the Works {name}",
        "timezone": TZ.get(slug, "America/Denver"), "updated": updated,
        "window": {"past_days": WINDOW_PAST_DAYS, "future_days": WINDOW_FUTURE_DAYS},
        "categories": CATEGORIES,
        "towns": [{"slug": _slug(t), "name": t} for t in towns],
        "feeds": {"all": f"{base_url}/data/{slug}/calendar.ics",
                  "filtered": f"{base_url}/api/calendar/{slug}.ics?cat={{categories}}&town={{towns}}",
                  "note": "cat and town take comma-separated slugs; leave either out for all. "
                          "Reserved for Zoned: &token= (per-subscriber; adds the items their tier can see)."},
        "schema_doc": SCHEMA_DOC,
        "items": items,
    }


# ---------- iCalendar ----------
def _esc(t):
    return (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(lines):
    out = []
    for ln in lines:  # RFC 5545: fold lines longer than 75 octets
        b = ln.encode()
        while len(b) > 74:
            cut = 74
            while (b[cut] & 0xC0) == 0x80:
                cut -= 1
            out.append(b[:cut].decode())
            b = b" " + b[cut:]
        out.append(b.decode())
    return "\r\n".join(out) + "\r\n"


def _description(i):
    parts = []
    if i.get("time_text"):
        parts.append(i["time_text"] + ".")
    if i.get("summary"):
        parts.append(i["summary"])
    for p in i.get("projects") or []:
        parts.append(f"Project: {p['title']} {p['url']}")
    for l in i.get("links") or []:
        parts.append(f"{l['label']}: {l['url']}")
    if "meetings" in i["categories"] and not i.get("confirmed"):
        parts.append("Date follows the regular schedule; confirm when the agenda posts.")
    return " ".join(parts)


def vevent(i, stamp):
    lines = ["BEGIN:VEVENT", f"UID:{i['id']}@intheworksnews.com", f"DTSTAMP:{stamp}"]
    if i["all_day"]:
        d0 = dt.date.fromisoformat(i["start"][:10])
        d1 = dt.date.fromisoformat(i["end"][:10]) if i.get("end") else d0
        lines += [f"DTSTART;VALUE=DATE:{d0.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(d1 + dt.timedelta(days=1)).strftime('%Y%m%d')}"]
    else:
        lines.append(f"DTSTART:{i['start_utc']}")
        if i.get("end_utc"):
            lines.append(f"DTEND:{i['end_utc']}")
    lines.append(f"SUMMARY:{_esc(i['title'])}")
    if i.get("location"):
        lines.append(f"LOCATION:{_esc(i['location'])}")
    lines.append(f"DESCRIPTION:{_esc(_description(i))}")
    lines.append("CATEGORIES:" + ",".join(_esc(CATEGORIES[c]["label"]) for c in i["categories"]))
    url = i.get("url") or (i["projects"][0]["url"] if i.get("projects") else None)
    if url:
        lines.append(f"URL:{url}")
    lines.append("END:VEVENT")
    return lines


def ics(name, items, updated):
    stamp = updated.replace("-", "") + "T000000Z"  # stable, so rebuilds don't churn files
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//In the Works//Calendar//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}", "X-PUBLISHED-TTL:PT12H",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H"]
    for i in items:
        lines += vevent(i, stamp)
    lines.append("END:VCALENDAR")
    return _fold(lines)


# ---------- page ----------
def _day_label(d):
    return d.strftime("%a, %b %-d")


def page_html(doc, slug, today=None, towns_html=None):
    """Filters + server-rendered list (works without JavaScript; calendar.js adds month view and folding)."""
    today = today or dt.date.today()
    items = doc["items"]
    counts = {c: sum(1 for i in items if c in i["categories"] and i["date"] >= today.isoformat()) for c in CATEGORIES}
    chips = "".join(
        f'<label class="fchip cc-{c}" title="{html.escape(v["help"])}"><input type="checkbox" value="{c}" checked> '
        f'{html.escape(v["label"])} <b>{counts[c]}</b></label>' for c, v in CATEGORIES.items())  # always all four, matching the subscribe panel
    views = ('<div class="cview" role="group" aria-label="View"><button type="button" data-view="list" aria-pressed="true">List</button>'
             '<button type="button" data-view="month" aria-pressed="false">Month</button></div>')
    rows, cur = [], None
    for i in items:
        if i["date"] < today.isoformat():
            continue
        if i["date"] != cur:
            if cur:
                rows.append('</ul></li>')
            cur = i["date"]
            rows.append(f'<li class="cday" data-date="{cur}"><h3>{_day_label(dt.date.fromisoformat(cur))}</h3><ul>')
        rows.append(item_html(i))
    if cur:
        rows.append('</ul></li>')
    upd = dt.date.fromisoformat(doc["updated"]).strftime("%b %-d, %Y")
    return (f'{towns_html or ""}<div class="cbar"><div class="pfilters" role="group" aria-label="Filter the calendar">{chips}</div>{views}</div>'
            f'<div id="cmonth" class="cmonth" hidden></div>'
            f'<ul class="clist" id="clist" data-src="/data/{slug}/calendar.json">{"".join(rows)}</ul>'
            f'<p class="cempty" id="cempty" hidden>Nothing matches these filters. Try turning a category back on or choosing all towns.</p>'
            f'<p class="updated">Updated {upd}, with each Thursday issue. Times are local. Dates marked “regular schedule” '
            f'follow the body\'s usual calendar; confirm when the agenda posts.</p>')


def item_html(i):
    cat = i["categories"][0]
    when = "All day" if i["all_day"] else html.escape(i.get("time_text") or "")
    tags = "".join(f'<span class="ctag cc-{c}">{html.escape(CATEGORIES[c]["label"])}</span>' for c in i["categories"])
    if "meetings" in i["categories"] and not i.get("confirmed"):
        tags += '<span class="ctag tbc">Regular schedule</span>'
    meta = " · ".join(html.escape(x) for x in [i["city"], i.get("location")] if x)
    projs = "".join(f'<a class="cproj" href="{html.escape(p["url"].split("intheworksnews.com", 1)[-1])}">{html.escape(p["title"])} →</a>'
                    for p in i.get("projects") or [])
    links = [f'<a href="{html.escape(l["url"].split("intheworksnews.com", 1)[-1])}">{html.escape(l["label"])}</a>'
             for l in i.get("links") or [] if not l["label"] == "Project details"]
    links.append(addcal_html(i))
    summ = f'<p>{html.escape(i["summary"])}</p>' if i.get("summary") else ""
    return (f'<li class="citem cc-{cat}" data-id="{i["id"]}" data-cats="{" ".join(i["categories"])}" data-town="{i["town"]}"'
            f'{" data-series=" + chr(34) + i["series"] + chr(34) if i.get("series") else ""}>'
            f'<span class="ct">{when}</span><div><div class="ctags">{tags}</div>'
            f'<h4>{html.escape(i["title"])}</h4><p class="m">{meta}</p>{summ}'
            f'{("<p class=" + chr(34) + "cprojs" + chr(34) + ">" + projs + "</p>") if projs else ""}'
            f'<div class="clinks">{" · ".join(links)}</div></div></li>')


# ---------- one-item "Add to calendar" chooser ----------
def _rel(u):
    return (u or "").split("intheworksnews.com", 1)[-1] if (u or "").startswith("https://intheworksnews.com") else u


def add_links(i):
    """Google, Outlook (personal + work) and .ics links for one item. Mirrors addLinks() in public/calendar.js."""
    from urllib.parse import urlencode, quote
    details = _description(i)
    if i["all_day"]:
        d0 = dt.date.fromisoformat(i["start"][:10])
        d1 = (dt.date.fromisoformat(i["end"][:10]) if i.get("end") else d0) + dt.timedelta(days=1)
        g_dates = f"{d0.strftime('%Y%m%d')}/{d1.strftime('%Y%m%d')}"
        o_start, o_end = d0.isoformat(), d1.isoformat()
    else:
        s = dt.datetime.strptime(i["start_utc"], "%Y%m%dT%H%M%SZ")
        e = dt.datetime.strptime(i["end_utc"], "%Y%m%dT%H%M%SZ") if i.get("end_utc") else s + dt.timedelta(hours=1)
        g_dates = f"{i['start_utc']}/{e.strftime('%Y%m%dT%H%M%SZ')}"
        o_start, o_end = s.strftime("%Y-%m-%dT%H:%M:%SZ"), e.strftime("%Y-%m-%dT%H:%M:%SZ")
    g = "https://calendar.google.com/calendar/render?" + urlencode(
        {"action": "TEMPLATE", "text": i["title"], "dates": g_dates, "details": details, "location": i.get("location") or ""},
        quote_via=quote)
    o_q = urlencode({"path": "/calendar/action/compose", "rru": "addevent", "subject": i["title"],
                     "startdt": o_start, "enddt": o_end, "allday": "true" if i["all_day"] else "false",
                     "location": i.get("location") or "", "body": details}, quote_via=quote)
    return {"google": g,
            "outlook": "https://outlook.live.com/calendar/0/deeplink/compose?" + o_q,
            "office": "https://outlook.office.com/calendar/0/deeplink/compose?" + o_q,
            "ics": _rel(i["ics"])}


def addcal_html(i, label="Add to calendar", cls=""):
    """A small menu: pick Google, Apple (or other) or Outlook. Plain HTML, works without JavaScript."""
    L = add_links(i)
    e = html.escape
    return (f'<details class="addcal {cls}"><summary>{e(label)}</summary><div class="addcal-menu">'
            f'<a href="{e(L["google"])}" target="_blank" rel="noopener">Google Calendar</a>'
            f'<a href="{e(L["ics"])}">Apple Calendar<small>or other apps (.ics file)</small></a>'
            f'<a href="{e(L["outlook"])}" target="_blank" rel="noopener">Outlook.com</a>'
            f'<a href="{e(L["office"])}" target="_blank" rel="noopener">Outlook (work or school)</a>'
            f'</div></details>')
