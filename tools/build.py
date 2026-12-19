#!/usr/bin/env python3
"""Build the static site into public/.

Each file in site/pages/ starts with a JSON header inside an HTML comment:

    <!--{"out": "lehi/index.html", "title": "...", "description": "...",
          "tag": "NORTH UTAH COUNTY", "cta": "/north-utah-county/#subscribe"}-->

followed by the page's <main> content. This script wraps it in the shared
header, nav and footer and writes public/<out>.

Issue archive pages are built from content/<location>/issues.json plus the
HTML fragments that tools/publish_issue.py writes next to it.

Run from the repo root:  python3 tools/build.py
Output is committed; Cloudflare serves public/ as-is (no build step there).
"""
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry  # noqa: E402  project IDs, sites, sources, aliases (see tools/registry.py)
from paths import site_path as P  # noqa: E402  page path per location (data keeps the slug)
import corridor_calendar as ccal  # noqa: E402  merged calendar: meetings + project milestones + events
import zoned  # noqa: E402  Zoned (Pro) site: site/zoned/ -> public/zoned/, served at zoned.intheworksnews.com

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "site" / "pages"
CONTENT = ROOT / "content"
OUT = ROOT / "public"
BASE_URL = "https://intheworksnews.com"
# Where the ZONED nav button points. The Worker serves public/zoned/ at the zoned. subdomain once that
# custom domain is added; until then the same pages work at /zoned/ (all Zoned links are relative).
ZONED_URL = zoned.HOME_URL

# Every place we cover or plan to. status: live | soon
LOCATIONS = [
    {
        "slug": "lehi",  # URL + data folder; kept so sent issues, feeds and the app keep working
        "name": "North Utah County",
        "state": "UT",
        "tag": "NORTH UTAH COUNTY",
        "towns": "Lehi · Saratoga Springs · Eagle Mountain · American Fork · Vineyard",
        "footer": "North Utah County, Utah",
        # Towns the free Thursday email covers. The map and calendar can show more towns than this;
        # pages then say which towns the email covers (newsletter_note).
        "newsletter_towns": ["Lehi", "Saratoga Springs", "Eagle Mountain", "American Fork", "Vineyard"],
        "status": "live",
        # Development map: "preview" = built but unlisted + noindex; "live" = linked; None = no map yet.
        "map": "live",
        # Calendar page /<slug>/calendar/: "preview" = built but unlisted + noindex; "live" = linked.
        "calendar": "live",
        "blurb": "Utah County's fastest-growing towns, from Thanksgiving Point to the Pony Express.",
    },
    {
        "slug": "jeffersonville",
        "name": "Jeffersonville",
        "state": "IN",
        "tag": "JEFFERSONVILLE",
        "towns": "Jeffersonville · Sellersburg · Charlestown",
        "status": "soon",
        "when": "Early 2027",
        "blurb": "The Clark County growth corridor across the river from Louisville, including River Ridge.",
    },
]

CHEVRON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" '
           'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>')

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">\n'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
         '<link href="https://fonts.googleapis.com/css2?family=Overpass:wght@600;700;800;900'
         '&family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">')


def locations_menu(page_links=None):
    """Locations dropdown. With page_links it is the phone menu: the page's own links first."""
    items = []
    if page_links:
        items += [f'<a href="{h}">{html.escape(n)}</a>' for n, h in page_links] + ['<hr>']
    items += ['<a href="/">In the Works home<small>All locations, About, Zoned</small></a><hr>']
    for loc in LOCATIONS:
        if loc["status"] == "live":
            items.append(f'<a href="/{P(loc["slug"])}/">{loc["name"]}, {loc["state"]}<small>{loc["towns"]}</small></a>')
        else:
            items.append(f'<a href="/request/?location={loc["slug"]}">{loc["name"]} '
                         f'<span class="soon">· {loc["when"]}</span><small>{loc["towns"]}</small></a>')
    items.append('<hr><a href="/locations/">All locations</a>')
    items.append('<a href="/request/">Bring In the Works to your city</a>')
    label, cls = ("Menu", "menu mob") if page_links else ("Locations", "menu menu-loc")
    return (f'<details class="{cls}"><summary>{label}' + CHEVRON + '</summary>'
            '<div class="drop">' + "".join(items) + '</div></details>')


def header(meta):
    tag = meta.get("tag")
    home = meta.get("home", "/")
    label = "In the Works" + (f" {tag.title()}" if tag else "") + ", home"
    logo = f'<a class="logo" href="{home}" aria-label="{label}"><b>IN THE WORKS</b>'
    if tag:
        logo += f'<span class="tag">{tag}</span>'
    logo += '</a>'
    links = meta.get("nav") or [["About", "/#about"], ["Zoned", "/#zoned"]]
    # Zoned is the one highlighted nav item, in its own sub-brand style. The free signup
    # lives in each town page's hero, and signup_band() covers pages without a form.
    # Phones hide the inline links, so the "Menu" dropdown carries them plus the locations.
    nav = locations_menu() + locations_menu([l for l in links if l[0] != "Zoned"]) + "".join(
        f'<a class="zn" href="{ZONED_URL}" aria-label="Zoned, the Pro edition">ZONED<span class="zn-pro">PRO</span></a>'
        if t == "Zoned" else f'<a href="{h}">{t}</a>' for t, h in links)
    return (f'<header>\n<div class="wrap">\n{logo}\n<nav aria-label="Main">{nav}</nav>\n</div>\n</header>')


FRESH_FILES = ["projects.json", "meetings.json", "events.json"]


def data_updated(slug="lehi"):
    """Newest `updated` stamp among the files the map, calendar and meetings pages are built from."""
    dates = []
    for n in FRESH_FILES:
        f = CONTENT / slug / n
        if f.exists():
            dates.append(json.loads(f.read_text())["updated"])
    return max(dates) if dates else None


def footer(meta):
    where = meta.get("footer", "Local news for fast-growing towns")
    stamp = ""
    if meta.get("tag") and data_updated():
        import datetime as dt
        d = dt.date.fromisoformat(data_updated())
        stamp = f'<div class="fresh">Map, meetings and calendar data last refreshed {d.strftime("%b %-d, %Y")}.</div>\n'
    return ('<footer>\n<div class="wrap">\n'
            f'<div><a href="/" style="text-decoration:none"><b>IN THE WORKS</b></a> &nbsp;{where}</div>\n' + stamp +
            '<div><a href="/">Home</a> &nbsp;·&nbsp; ' + (f'<a href="{meta["home"]}about/">About</a> &nbsp;·&nbsp; ' if meta.get("tag") else '') + '<a href="/locations/">Locations</a> &nbsp;·&nbsp; <a href="/request/">Request your city</a>'
            ' &nbsp;·&nbsp; <a href="/privacy.html">Privacy</a> &nbsp;·&nbsp; <a href="/terms/">Terms</a> &nbsp;·&nbsp; '
            '<a href="mailto:hello@intheworksnews.com">hello@intheworksnews.com</a>'
            ' &nbsp;·&nbsp; © <span id="yr">2026</span> In the Works</div>\n'
            '</div>\n</footer>')


def signup_band(meta, body):
    """Town pages with no signup form or subscribe button get an obvious one before the footer."""
    if not meta.get("tag") or meta.get("no_signup") or "#subscribe" in body or 'id="subscribe"' in body:
        return ""
    loc = next((l for l in LOCATIONS if l["tag"] == meta["tag"]), None)
    towns = _and(loc.get("newsletter_towns") or []) if loc else ""
    return ('<section class="signup-band" aria-label="Subscribe"><div class="wrap">'
            f'<p><b>Get In the Works free every Thursday.</b> What\'s opening, building and happening'
            f'{" in " + html.escape(towns) if towns else ""}, in a 4-minute email.</p>'
            f'<a class="btn" href="{meta.get("cta", "/north-utah-county/#subscribe")}">Subscribe free</a></div></section>')


def page(meta, body):
    title = html.escape(meta["title"])
    desc = html.escape(meta.get("description", ""))
    url = BASE_URL + "/" + meta["out"].removesuffix("index.html")
    og_title = html.escape(meta.get("og_title", meta["title"]))
    body_attr = f' class="{meta["body_class"]}"' if meta.get("body_class") else ""
    extra_head = meta.get("head", "")
    robots = '<meta name="robots" content="noindex">\n' if meta.get("noindex") else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
{robots}<link rel="canonical" href="{url}">
<meta property="og:title" content="{og_title}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{BASE_URL}/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
{FONTS}
<link rel="stylesheet" href="/site.css">
{extra_head}</head>
<body{body_attr}>

{header(meta)}

{body.strip()}
{signup_band(meta, body)}
{footer(meta)}

<script src="/site.js"></script>
</body>
</html>
"""


def write(out, text):
    path = OUT / out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print("wrote", path.relative_to(ROOT))


def location_cards():
    cards = []
    for loc in LOCATIONS:
        if loc["status"] == "live":
            cards.append(
                f'<a class="loc" href="/{P(loc["slug"])}/"><div class="top"><b>IN THE WORKS</b>'
                f'<span class="tag">{loc["tag"]}</span></div><div class="bd">'
                f'<span class="st live">Live · every Thursday</span>'
                f'<h3>{loc["towns"].replace(" · ", ", ")}, {loc["state"]}</h3><p>{loc["blurb"]}</p>'
                f'<span class="go">Read and subscribe →</span></div></a>')
        else:
            cards.append(
                f'<a class="loc muted" href="/request/?location={loc["slug"]}"><div class="top"><b>IN THE WORKS</b>'
                f'<span class="tag">{loc["tag"]}</span></div><div class="bd">'
                f'<span class="st soon">Coming {loc["when"].lower()}</span>'
                f'<h3>{loc["towns"].replace(" · ", ", ")}, {loc["state"]}</h3><p>{loc["blurb"]}</p>'
                f'<span class="go">Tell me when it launches →</span></div></a>')
    cards.append(
        '<a class="loc ask" href="/request/"><div class="top"><b>Your city?</b></div><div class="bd">'
        '<p>We go where readers ask. Tell us where you live or work and we\'ll count your vote.</p>'
        '<span class="go">Request your city →</span></div></a>')
    return '<div class="locs">' + "".join(cards) + '</div>'


def issue_list(slug, limit=None):
    data_file = CONTENT / slug / "issues.json"
    issues = json.loads(data_file.read_text()) if data_file.exists() else []
    issues.sort(key=lambda i: i["date"], reverse=True)
    if limit:
        issues = issues[:limit]
    if not issues:
        return ('<div class="empty"><h3>Issue 1 lands Thursday, Dec 17.</h3>'
                '<p style="margin-top:6px;color:var(--body)">Every issue will be saved here after it goes out. '
                'Until then, <a href="/sample.html">read a sample issue</a>.</p></div>')
    rows = []
    for i in issues:
        rows.append(f'<li><a href="/{P(slug)}/issues/{i["date"]}/"><span class="d">{html.escape(i["display_date"])}'
                    f'<br>Issue {i["number"]}</span><div><h3>{html.escape(i["headline"])}</h3>'
                    f'<p>{html.escape(i["summary"])}</p></div></a></li>')
    return '<ul class="archive">' + "".join(rows) + '</ul>'


def meetings_table(slug):
    """Upcoming public meetings from content/<slug>/meetings.json (past dates are dropped at build time)."""
    import datetime as dt
    data = json.loads((CONTENT / slug / "meetings.json").read_text())
    today = dt.date.today()
    rows = []
    for m in sorted(data["meetings"], key=lambda m: (m["date"], m["city"])):
        day = dt.date.fromisoformat(m["date"])
        if day < today:
            continue
        status = ('<a href="%s">Agenda</a>' % html.escape(m["agenda"])) if m.get("agenda") else (
            '<span class="ok">On the adopted schedule</span>' if m.get("confirmed") else
            '<span class="tbc">Regular schedule; confirm when the agenda posts</span>')
        hi = f'<small>{html.escape(m["highlights"])}</small>' if m.get("highlights") else ""
        status += " · " + meeting_addcal(slug, m)
        rows.append(f'<li><span class="d">{day.strftime("%a, %b %-d")}<br><b>{html.escape(m["time"])}</b></span>'
                    f'<div><h3>{html.escape(m["city"])} {html.escape(m["body"])}</h3>{hi}<div class="mstat">{status}</div></div></li>')
    upd = dt.date.fromisoformat(data["updated"]).strftime("%b %-d, %Y")
    return f'<ul class="meetings">{"".join(rows)}</ul><p class="updated">Updated {upd}. Agendas are posted at least 24 hours ahead, usually several days, on the <a href="https://www.utah.gov/pmn/">Utah Public Notice Website</a>.</p>'


# ---------- development map + project pages ----------
STATUS_ORDER = ["review", "approved", "building", "done"]
MAP_HEAD = ('<link rel="stylesheet" href="/vendor/maplibre-gl-5.24.1/maplibre-gl.css">\n'
            '<script defer src="/vendor/maplibre-gl-5.24.1/maplibre-gl.js"></script>\n'
            '<script defer src="/map.js"></script>\n')


REG = None


def reg():
    """The project registry, validated once per build. A broken uniqueness rule stops the build."""
    global REG
    if REG is None:
        REG = registry.Registry(CONTENT)
        errs = REG.validate()
        if errs:
            raise SystemExit("Project registry problems (fix before building):\n  " + "\n  ".join(errs))
    return REG


def load_projects(slug):
    """Published projects for a corridor: reviewed only, with parcels, sources and geography joined in."""
    r = reg()
    if slug not in r.corridors:
        return None
    data = dict(r.corridors[slug])
    out = []
    for p in data["projects"]:
        if not p.get("reviewed"):
            continue  # new from a scrape and not yet checked: kept off the site and feeds
        site = r.site(p["site"])
        q = {k: v for k, v in p.items() if k not in ("reviewed",)}
        q["parcels"] = [("part of " if x.get("partial") else "") + x["parcel_no"] for x in r.parcels_of(p)]
        seen, srcs = set(), []
        for ref in (x for x in r.refs if x["project"] == p["id"]):  # in the order they were added
            if ref.get("url") and ref["url"] not in seen:
                seen.add(ref["url"])
                srcs.append({"label": ref.get("label") or ref["url"], "url": ref["url"]})
        q["sources"] = srcs
        q["precision"] = site.get("precision")
        q["geo"] = {k: v for k, v in (site.get("geo") or {}).items() if k != "pt"}
        out.append(q)
    data["projects"] = out
    return data


def _coords(geom):
    t, c = geom["type"], geom["coordinates"]
    if t == "Point":
        return [c]
    if t in ("LineString", "MultiPoint"):
        return c
    if t == "Polygon":
        return c[0]
    if t == "MultiPolygon":
        return [p for poly in c for p in poly[0]]
    raise ValueError(t)


def pin_for(geom):
    """A representative point: the point itself, the middle vertex of a line, or the bbox centre."""
    pts = _coords(geom)
    if geom["type"] == "Point":
        return pts[0]
    if geom["type"] == "LineString":
        return pts[len(pts) // 2]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [round((min(xs) + max(xs)) / 2, 6), round((min(ys) + max(ys)) / 2, 6)]


def project_url(slug, p):
    return f"/{P(slug)}/projects/{p['slug']}/"


def status_chip(data, st):
    return f'<span class="chip st-{st}">{html.escape(data["statuses"][st]["label"])}</span>'


def write_project_data(slug, data):
    """Publish the same data the pages use at stable URLs for the future app."""
    feats, seen = [], {}
    for p in data["projects"]:
        if not p.get("geometry"):
            continue
        pin = pin_for(p["geometry"])
        k = (round(pin[0], 5), round(pin[1], 5))
        n = seen[k] = seen.get(k, -1) + 1
        if n:  # several projects at one address: fan the pins out a little so each can be clicked
            pin = [round(pin[0] + 0.00018 * n, 6), round(pin[1] - 0.00008 * n, 6)]
        g = p.get("geo") or {}
        feats.append({"type": "Feature", "id": p["id"], "geometry": p["geometry"], "properties": {
            "id": p["id"], "slug": p["slug"], "title": p["title"], "city": p["city"], "type": p["type"],
            "status": p["status"], "status_label": data["statuses"][p["status"]]["label"],
            "stage": p["stage"], "url": project_url(slug, p), "approximate": bool(p.get("location_note")) and p.get("area") != "citywide",
            "citywide": p.get("area") == "citywide",
            "pin": pin, "corridor": slug, "site_id": p["site"], "parcels": ",".join(p["parcels"]),
            "precision": p.get("precision"), "application_no": p.get("application_no"),
            "cycle_key": p["cycle_key"], "first_seen": p.get("first_seen"), "last_seen": p.get("last_seen"),
            "state_fips": g.get("state"), "county_fips": g.get("county"), "cousub_geoid": g.get("cousub"),
            "place_geoid": g.get("place"), "cbsa": g.get("cbsa"), "csa": g.get("csa"), "zcta": g.get("zcta"),
            "tract": g.get("tract"), "geo_method": g.get("method")}})
    fc = {"type": "FeatureCollection", "updated": data["updated"], "view": data["view"], "features": feats}
    write(f"data/{slug}/projects.geojson", json.dumps(fc, ensure_ascii=False, separators=(",", ":")))
    pub = dict(data)
    pub["projects"] = [dict(p, url=BASE_URL + project_url(slug, p), short_url=f"{BASE_URL}/p/{p['id']}/")
                       for p in data["projects"]]
    write(f"data/{slug}/projects.json", json.dumps(pub, ensure_ascii=False, indent=1))
    stamps = {n[:-5]: json.loads((CONTENT / slug / n).read_text())["updated"]
              for n in FRESH_FILES if (CONTENT / slug / n).exists()}
    write(f"data/{slug}/freshness.json", json.dumps({"corridor": slug, "updated": max(stamps.values()), "files": stamps}, indent=1))
    mt = CONTENT / slug / "meetings.json"
    if mt.exists():
        write(f"data/{slug}/meetings.json", mt.read_text(encoding="utf-8"))


def project_list(slug):
    """Server-rendered list beside the map (works without JavaScript)."""
    data = load_projects(slug)
    items = sorted(data["projects"], key=lambda p: (STATUS_ORDER.index(p["status"]), p["city"], p["title"]))
    counts = {st: sum(1 for p in items if p["status"] == st) for st in STATUS_ORDER}
    chip = lambda st: (f'<label class="fchip st-{st}"><input type="checkbox" value="{st}" checked> '
                       f'{html.escape(data["statuses"][st]["label"])} <b>{counts[st]}</b></label>')
    # two rows of two; pills size to their text, each row spans the full width
    chips = "".join('<div class="strow">' + "".join(chip(st) for st in row if counts.get(st)) + '</div>'
                    for row in (("review", "done"), ("approved", "building")))
    def row(p):
        extra = " · citywide" if p.get("area") == "citywide" else ("" if p.get("geometry") else " · location not published yet")
        return (
            f'<li data-id="{p["id"]}" data-status="{p["status"]}" data-city="{html.escape(p["city"])}" data-town="{_slug(p["city"])}">'
            f'<a href="{project_url(slug, p)}"><span class="dot st-{p["status"]}" aria-hidden="true"></span>'
            f'<div><h3>{html.escape(p["title"])}</h3>'
            f'<p class="m">{html.escape(p["city"])} · {html.escape(p["type"])} · {html.escape(data["statuses"][p["status"]]["label"])}{extra}</p>'
            f'<p>{html.escape(p["stage"])}</p></div></a></li>')
    mapped = "".join(row(p) for p in items if p.get("geometry"))
    unmapped = [p for p in items if not p.get("geometry")]
    noaddr = (f'<details class="noaddr" id="noaddr"><summary>Location not yet published <b>{len(unmapped)}</b></summary>'
              f'<p class="m">The city has not published an exact address or area for these yet. They still count in the totals above, '
              f'and we will put them on the map when the location is known.</p>'
              f'<ul class="plist" id="plist-noaddr">{"".join(row(p) for p in unmapped)}</ul></details>') if unmapped else ""
    upd = __import__("datetime").date.fromisoformat(data["updated"]).strftime("%b %-d, %Y")
    return (f'<div class="pfilters" role="group" aria-label="Filter by status">{chips}</div>'
            f'<p class="legend"><span class="lg solid"></span> exact location <span class="lg hollow"></span> approximate <span class="lg wash"></span> citywide</p>'
            f'<ul class="plist" id="plist">{mapped}</ul>{noaddr}'
            f'<p class="updated">Updated {upd}, with each Thursday issue.</p>')


def parcel_link(pid):
    digits = re.sub(r"^part of ", "", pid).replace(":", "")
    if not re.fullmatch(r"\d{9}", digits):
        return html.escape(pid)
    return f'<a href="https://www.utahcounty.gov/LandRecords/Property.asp?av_serial={digits}">{html.escape(pid)}</a>'


def zoned_banner(p):
    """Pro upsell on project pages for people who work on or near projects. The claim is about when a project
    first appears (a city agenda), which the project record supports; we have no data for a lead time in months."""
    if p.get("status") == "done" or p.get("type") not in zoned.COMMERCIAL:
        return ""  # commercial project types only: that is who Zoned is for
    return ('<aside class="zbanner"><div><b>Are you a local contractor, broker or lender?</b>'
            '<span>Zoned shows you projects like this one when they first reach a city agenda, before the permit.</span></div>'
            '<a class="btn dark" href="https://zoned.intheworksnews.com/?ref=project">See Zoned &rarr;</a></aside>')


def build_project_pages():
    import datetime as dt
    for loc in LOCATIONS:
        data = load_projects(loc["slug"])
        if not data or not loc.get("map"):
            continue
        slug = loc["slug"]
        write_project_data(slug, data)
        noindex = loc["map"] != "live"
        nav = [["Map", f"/{P(slug)}/map/"], ["Calendar", f"/{P(slug)}/calendar/"], ["Past issues", f"/{P(slug)}/issues/"], ["Have your say", f"/{P(slug)}/meetings/"], ["Zoned", f"/{P(slug)}/#zoned"]]
        if noindex:
            nav = nav[1:]
        upd = dt.date.fromisoformat(data["updated"]).strftime("%b %-d, %Y")
        for p in data["projects"]:
            d = data["deciders"].get(p.get("decides") or "")
            if d:
                extra = f' <a href="{html.escape(d["link"])}">{html.escape(d.get("link_label") or "Agendas and comment form")}</a>' if d.get("link") else ""
                import urllib.parse as up
                acts = []
                body_name = d["body"].replace(d["city"] + " ", "")
                nm = next_meeting(slug, d["city"], body_name)
                if nm:
                    when = dt.date.fromisoformat(nm["date"]).strftime("%a, %b %-d")
                    acts.append(meeting_addcal(slug, nm, f"Add {when} meeting to calendar", "btnlike"))
                if d.get("email"):
                    q = up.urlencode({"subject": f'Public comment: {p["title"]}',
                                      "body": f'Regarding: {p["title"]} ({p["address"]}, {p["city"]})\n\n'
                                              f'[Your comment]\n\nName:\nAddress or neighborhood:\n'}, quote_via=up.quote)
                    acts.append(f'<a class="btn small ghost2" href="mailto:{d["email"]}?{q}">Email the {html.escape(body_name.lower())}</a>')
                actions = f'<div class="acts">{"".join(acts)}</div>' if acts else ""
                say = (f'<div class="say-box"><p class="sec" style="color:#7A5410">Who decides and how to weigh in</p>'
                       f'<h2>{html.escape(d["body"])}</h2>'
                       f'<p><b>Next meetings:</b> {html.escape(d["next"])}, {html.escape(d["where"])}. '
                       f'Check the agenda to see if this item is on it.</p>'
                       f'<p><b>To comment:</b> {html.escape(d["comment"])}{extra}</p>{actions}'
                       f'<p class="fine2">More on meetings and contacts: <a href="/{P(slug)}/meetings/">Have your say</a></p></div>')
            else:
                say = ('<div class="say-box quiet"><p><b>No public vote ahead.</b> This one is in staff review, '
                       'permitting or construction. We\'ll update this page when something changes.</p></div>')
            details = [f'<dt>Where</dt><dd>{html.escape(p["address"])}, {html.escape(p["city"])}</dd>',
                       f'<dt>Type</dt><dd>{html.escape(p["type"])}</dd>']
            if p.get("parcels"):
                details.append('<dt>Parcels</dt><dd>' + ", ".join(parcel_link(x) for x in p["parcels"]) + '</dd>')
            details.append('<dt>Sources</dt><dd>' + "<br>".join(
                f'<a href="{html.escape(s["url"])}">{html.escape(s["label"])}</a>' for s in p["sources"]) + '</dd>')
            note = f'<p class="locnote">{html.escape(p["location_note"])}</p>' if p.get("location_note") else ""
            if not p.get("geometry"):
                note = ('<div class="pmap small nomap"><p>Not on the map yet. The city hasn\'t published an exact location; '
                        'we\'ll add it when it does.</p></div>')
            mapdiv = (f'<div class="pmap small" id="map" data-src="/data/{slug}/projects.geojson" data-focus="{p["id"]}" '
                      f'role="region" aria-label="Map of {html.escape(p["title"])}"></div>{note}') if p.get("geometry") else ""
            body = (f'<main class="proj"><div class="wrap">'
                    f'<p class="crumbs"><a href="/{P(slug)}/">In the Works {loc["name"]}</a> › '
                    f'<a href="/{P(slug)}/map/#{p["slug"]}">Development map</a> › {html.escape(p["title"])}</p>'
                    f'<div class="pgrid"><div>'
                    f'{status_chip(data, p["status"])}'
                    f'<h1>{html.escape(p["title"])}</h1>'
                    f'<p class="where">{html.escape(p["address"])}, {html.escape(p["city"])}</p>'
                    f'<p class="stage"><b>Where it stands:</b> {html.escape(p["stage"])}</p>'
                    f'<p class="sum">{html.escape(p["summary"])}</p>'
                    f'{say}'
                    f'<dl class="pdl">{"".join(details)}</dl>'
                    f'<p class="updated">Updated {upd}. Spot something wrong? Email '
                    f'<a href="mailto:tips@intheworksnews.com">tips@intheworksnews.com</a>.</p>'
                    f'</div><div>{mapdiv or note}'
                    f'{zoned_banner(p)}'
                    f'<div class="pcta"><p><b>Follow projects like this every Thursday.</b> '
                    f'Free, about 4 minutes, straight from city agendas.</p>'
                    f'<a class="btn dark" href="/{P(slug)}/#subscribe">Get In the Works {loc["name"]}</a></div>'
                    f'</div></div></div></main>')
            meta = {"out": f'{P(slug)}/projects/{p["slug"]}/index.html',
                    "title": f'{p["title"]}, {p["city"]} · In the Works {loc["name"]}',
                    "description": f'{p["stage"]} {p["summary"]}'[:300],
                    "tag": loc["tag"], "home": f"/{P(slug)}/", "footer": loc["footer"], "nav": nav,
                    "cta": f"/{P(slug)}/#subscribe", "head": MAP_HEAD, "noindex": noindex}
            write(meta["out"], page(meta, body))
    build_redirects()


def redirect_page(to):
    t = html.escape(to)
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Moved</title>'
            f'<meta name="robots" content="noindex"><link rel="canonical" href="{BASE_URL}{t}">'
            f'<meta http-equiv="refresh" content="0; url={t}"><script>location.replace("{t}"+location.hash)</script>'
            f'</head><body><p>This project page moved to <a href="{t}">{BASE_URL}{t}</a>.</p></body></html>')


def build_redirects():
    """/p/<ID>/ short links for every published project, plus old slugs and merged IDs (aliases).
    Links in sent issues keep working whatever we rename or merge later."""
    r = reg()
    live = {}
    for c in r.corridors:
        data = load_projects(c)
        if not data or not next((l for l in LOCATIONS if l["slug"] == c and l.get("map")), None):
            continue
        for p in data["projects"]:
            live[p["id"]] = project_url(c, p)
            write(f'p/{p["id"]}/index.html', redirect_page(live[p["id"]]))
    for a in r.aliases:
        target = r.resolve(a["project"])
        if not target or target["id"] not in live:
            continue
        if a["kind"] == "slug":
            write(f'{P(a["corridor"])}/projects/{a["alias"]}/index.html', redirect_page(live[target["id"]]))
        else:
            write(f'p/{a["alias"]}/index.html', redirect_page(live[target["id"]]))


# ---------- calendar files (.ics) for public meetings ----------
CITY_HALLS = {"Lehi": "Lehi City Hall, 131 N. 100 E., Lehi, UT",
              "Saratoga Springs": "Saratoga Springs City Hall, 319 S. Saratoga Road, Saratoga Springs, UT",
              "Eagle Mountain": "Eagle Mountain City Hall, 1650 E. Stagecoach Run, Eagle Mountain, UT",
              "American Fork": "American Fork City Hall, 31 N. Church St., American Fork, UT",
              "Vineyard": "Vineyard City Hall, 125 S. Main St., Vineyard, UT",
              "Utah County": "Utah County Administration Building, Room 1400, 100 E. Center St., Provo, UT"}


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def meeting_addcal(slug, m, label="Add to calendar", cls=""):
    """Google / Apple / Outlook chooser for a meeting, from the corridor calendar (plain .ics link as a fallback)."""
    mid = f"m-{m['date']}-{_slug(m['city'])}-{_slug(m['body'])}"
    it = next((i for i in calendar_doc(slug)["items"] if i["id"] == mid), None)
    if not it:
        return f'<a class="cal" href="{meeting_ics_path(slug, m)}">{html.escape(label)}</a>'
    return ccal.addcal_html(it, label, cls)


def meeting_ics_path(slug, m):
    return f"/{P(slug)}/meetings/cal/{m['date']}-{_slug(m['city'])}-{_slug(m['body'])}.ics"


def _ics_escape(t):
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def write_meeting_ics(slug):
    """One .ics per upcoming meeting, times converted to UTC so every calendar app reads them the same."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    f = CONTENT / slug / "meetings.json"
    if not f.exists():
        return
    tz, utc = ZoneInfo("America/Denver"), dt.timezone.utc
    data = json.loads(f.read_text())
    # DTSTAMP from the data's "updated" date so rebuilds don't churn the files
    stamp = (data.get("updated") or dt.date.today().isoformat()).replace("-", "") + "T000000Z"
    for m in data["meetings"]:
        day = dt.date.fromisoformat(m["date"])
        if day < dt.date.today():
            continue
        times = [(int(h) % 12 + (12 if ap == "PM" else 0), int(mm or 0))
                 for h, mm, ap in re.findall(r"(\d{1,2})(?::(\d\d))?\s*(AM|PM)", m["time"])]
        if not times:
            continue
        start = dt.datetime.combine(day, dt.time(*times[0]), tz)
        end = dt.datetime.combine(day, dt.time(*times[-1]), tz) + dt.timedelta(hours=2)
        desc = f"{m['time']}. Open to the public."
        if m.get("highlights"):
            desc += f" On the agenda: {m['highlights']}."
        if m.get("agenda"):
            desc += f" Agenda: {m['agenda']}"
        elif not m.get("confirmed"):
            desc += " Date follows the regular schedule; confirm when the agenda posts."
        desc += f" Meetings and how to comment: {BASE_URL}/{P(slug)}/meetings/"
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//In the Works//Meetings//EN", "CALSCALE:GREGORIAN",
                 "METHOD:PUBLISH", "BEGIN:VEVENT",
                 f"UID:{m['date']}-{_slug(m['city'])}-{_slug(m['body'])}@intheworksnews.com",
                 f"DTSTAMP:{stamp}",
                 f"DTSTART:{start.astimezone(utc).strftime('%Y%m%dT%H%M%SZ')}",
                 f"DTEND:{end.astimezone(utc).strftime('%Y%m%dT%H%M%SZ')}",
                 f"SUMMARY:{_ics_escape(m['city'] + ' ' + m['body'])}",
                 f"LOCATION:{_ics_escape(m.get('where') or CITY_HALLS.get(m['city'], m['city']))}",
                 f"DESCRIPTION:{_ics_escape(desc)}",
                 f"URL:{m.get('agenda') or BASE_URL + '/' + P(slug) + '/meetings/'}",
                 "END:VEVENT", "END:VCALENDAR"]
        folded = []
        for ln in lines:  # RFC 5545: fold lines longer than 75 octets
            b = ln.encode()
            while len(b) > 74:
                cut = 74
                while (b[cut] & 0xC0) == 0x80:
                    cut -= 1
                folded.append(b[:cut].decode()); b = b" " + b[cut:]
            folded.append(b.decode())
        write(meeting_ics_path(slug, m).lstrip("/"), "\r\n".join(folded) + "\r\n")


def next_meeting(slug, city, body):
    import datetime as dt
    f = CONTENT / slug / "meetings.json"
    if not f.exists():
        return None
    up = [m for m in json.loads(f.read_text())["meetings"]
          if m["city"] == city and m["body"] == body and dt.date.fromisoformat(m["date"]) >= dt.date.today()]
    return min(up, key=lambda m: m["date"]) if up else None


# ---------- local sponsors directory ----------
def sponsors_section(slug):
    """'Local sponsors' band for a town page. Hidden when empty unless empty_state is true."""
    import datetime as dt
    f = CONTENT / slug / "sponsors.json"
    if not f.exists():
        return ""
    data = json.loads(f.read_text())
    today = dt.date.today().isoformat()
    active = [s for s in data["sponsors"] if s.get("start", "") <= today <= s.get("end", "9999")]
    write(f"data/{slug}/sponsors.json", json.dumps({"sponsors": active}, ensure_ascii=False, indent=1))
    if not active and not data.get("empty_state"):
        return ""
    cards = "".join(
        f'<a class="spon" href="{html.escape(s["url"])}" rel="sponsored noopener" target="_blank">'
        f'<span class="lbl">Sponsor</span><h3>{html.escape(s["name"])}</h3>'
        + (f'<p>{html.escape(s["blurb"])}</p>' if s.get("blurb") else "")
        + (f'<p class="offer">{html.escape(s["offer"])}</p>' if s.get("offer") else "")
        + '</a>' for s in active)
    if not active:
        cards = ('<div class="spon ask"><h3>Your business here</h3><p>Two founding sponsor spots are open, '
                 'with a locked-in rate. Sponsors appear in every Thursday issue and are listed here for the length of '
                 'their sponsorship.</p><a href="mailto:sponsor@intheworksnews.com">sponsor@intheworksnews.com</a></div>')
    return ('<section id="sponsors" class="sponsors" aria-labelledby="h-spon"><div class="wrap" style="display:block">'
            '<p class="kicker">Local sponsors</p><h2 id="h-spon">The businesses that keep this free.</h2>'
            '<p class="intro">In the Works is free for residents because these local businesses sponsor it. '
            'Sponsors never pick or shape our coverage.</p>'
            f'<div class="spons">{cards}</div></div></section>')


# ---------- corridor calendar ----------
CAL = {}


def calendar_doc(slug):
    """Merged calendar for a corridor, built once per run; writes the JSON, the full .ics and one-item .ics files."""
    if slug in CAL:
        return CAL[slug]
    import datetime as dt
    loc = next(l for l in LOCATIONS if l["slug"] == slug)
    data = load_projects(slug)
    items = ccal.build_items(CONTENT, slug, BASE_URL, data["projects"] if data else [])
    sources = [CONTENT / slug / n for n in ("meetings.json", "events.json")]
    dates = [json.loads(f.read_text()).get("updated") for f in sources if f.exists()] + ([data["updated"]] if data else [])
    updated = max(d for d in dates if d) if any(dates) else dt.date.today().isoformat()
    doc = ccal.calendar_doc(slug, loc["name"], items, BASE_URL, updated)
    write(f"data/{slug}/calendar.json", json.dumps(doc, ensure_ascii=False, indent=1))
    write(f"data/{slug}/calendar.ics", ccal.ics(doc["name"], items, updated))
    import shutil
    shutil.rmtree(OUT / P(slug) / "calendar" / "i", ignore_errors=True)  # items that left the window
    for i in items:
        write(f"{P(slug)}/calendar/i/{i['id']}.ics", ccal.ics(doc["name"], [i], updated))
    CAL[slug] = doc
    return doc



# ---------- town front page: auto-built from issues, projects and the calendar ----------
def _fmt_day(iso):
    import datetime as dt
    d = dt.date.fromisoformat(iso)
    return d.strftime("%a, %b ") + str(d.day)


def _project_dates(p):
    ds = [p.get("last_seen"), p.get("first_seen")] + [m.get("date") for m in p.get("milestones") or []]
    return max(d for d in ds if d) if any(ds) else ""


def front_top(slug, n=4):
    """Top stories: projects in the latest sent issue, in the order the issue covers them.
    Before the first issue is sent, falls back to projects tagged for the upcoming issue."""
    data = load_projects(slug)
    if not data:
        return ""
    by_slug = {p["slug"]: p for p in data["projects"]}
    idx = CONTENT / slug / "issues.json"
    issues = sorted(json.loads(idx.read_text()), key=lambda i: i["date"]) if idx.exists() else []
    picks, head, note = [], "", ""
    if issues:
        last = issues[-1]
        frag = CONTENT / slug / "issues" / f"{last['date']}.html"
        text = frag.read_text(encoding="utf-8") if frag.exists() else ""
        for m in re.finditer(r"/(?:%s|%s)/projects/([a-z0-9-]+)/" % (re.escape(slug), re.escape(P(slug))), text):
            if m.group(1) in by_slug and by_slug[m.group(1)] not in picks:
                picks.append(by_slug[m.group(1)])
        if not picks:
            picks = [p for p in data["projects"] if p.get("first_issue") == last["number"]]
        head = f"From Issue {last['number']}, {html.escape(last['display_date'])}"
        note = f'<a href="/{P(slug)}/issues/{last["date"]}/">Read the full issue</a>'
    if not picks:
        nxt = max((p.get("first_issue") or 0 for p in data["projects"]), default=0)
        # file order = the order the upcoming issue covers them (lead first)
        picks = [p for p in data["projects"] if nxt and p.get("first_issue") == nxt]
        head = "What we're watching"
        note = "Issue 1 lands Thursday, Dec 17." if nxt == 1 else ""
    if not picks:
        return ""
    cards = []
    for p in picks[:n * 3]:
        cards.append(f'<li data-town="{_slug(p["city"])}"><a href="{project_url(slug, p)}">{status_chip(data, p["status"])}'
                     f'<span class="fc-city">{html.escape(p["city"])}</span>'
                     f'<h3>{html.escape(p["title"])}</h3><p>{html.escape(p.get("stage") or p.get("summary") or "")}</p></a></li>')
    return (f'<div class="fhead"><h2 id="h-top">{head}</h2>'
            f'<p>{note}{" · " if note else ""}<a href="/{P(slug)}/map/">All {len(data["projects"])} projects on the map</a></p></div>'
            f'<ul class="fcards" data-limit="{n}">{"".join(cards)}</ul>')


def front_upcoming(slug, days=10, limit=8, pool=40):
    """Next few days from the corridor calendar. Repeating events show once. site.js hides past days."""
    import datetime as dt
    doc = calendar_doc(slug)
    today = dt.date.today()
    end = (today + dt.timedelta(days=days)).isoformat()
    seen, rows = set(), []
    window = [i for i in doc["items"] if today.isoformat() <= i["date"] <= end]
    from collections import Counter
    runs = Counter(i.get("series") for i in window if i.get("series"))
    for i in sorted(doc["items"], key=lambda x: (x["date"], x.get("start_utc") or "")):
        if not (today.isoformat() <= i["date"] <= end):
            continue
        key = i.get("series") or i["title"]
        if key in seen:
            continue
        seen.add(key)
        url = (i["projects"][0]["url"].replace(BASE_URL, "") if i.get("projects") else i.get("url")) or f"/{P(slug)}/calendar/"
        ext = "" if url.startswith("/") else ' rel="noopener"'
        repeats = runs.get(i.get("series"), 0) > 1
        when = "" if repeats else (i.get("time_text") or "")
        more = " · more dates" if repeats else ""
        cat = (i.get("categories") or ["events"])[0]
        rows.append(f'<li data-date="{i["date"]}" data-town="{_slug(i["city"])}" class="c-{cat}"{" hidden" if len(rows) >= limit else ""}><span class="d">{_fmt_day(i["date"])}</span>'
                    f'<div><a href="{html.escape(url)}"{ext}>{html.escape(i["title"])}</a>'
                    f'<small>{html.escape(i["city"])}{" · " + html.escape(when) if when else ""}{more}</small></div></li>')
        if len(rows) >= pool:
            break
    body = "".join(rows) or '<li class="none">Nothing on the calendar in the next few days.</li>'
    return (f'<h2 id="h-soon">Coming up</h2><ul class="flist soon" data-limit="{limit}">{body}</ul>'
            f'<p class="fmore"><a href="/{P(slug)}/calendar/">Full calendar: meetings, events and closures</a></p>')


def front_recent(slug, limit=6, skip=(), pool=30):
    """Projects most recently updated on the map (latest sighting or milestone)."""
    data = load_projects(slug)
    if not data:
        return ""
    ps = sorted(data["projects"], key=_project_dates, reverse=True)
    rows = []
    for p in ps:
        if p["slug"] in skip:
            continue
        d = _project_dates(p)
        rows.append(f'<li data-town="{_slug(p["city"])}"{" hidden" if len(rows) >= limit else ""}><span class="d">{_fmt_day(d) if d else ""}</span><div><a href="{project_url(slug, p)}">'
                    f'{html.escape(p["title"])}</a><small>{html.escape(p["city"])} · '
                    f'{html.escape(data["statuses"][p["status"]]["label"])}</small></div></li>')
        if len(rows) >= pool:
            break
    return (f'<h2 id="h-recent">Recently updated on the map</h2><ul class="flist" data-limit="{limit}">{"".join(rows)}</ul>'
            f'<p class="fmore"><a href="/{P(slug)}/map/">Open the map</a></p>')


# ---------- towns: one picker shared by the front page, map and calendar ----------
def _and(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def market_towns(slug):
    """Towns the site shows for a market: newsletter towns first (in the email's order), then any
    other town that has projects or calendar items, A to Z."""
    loc = next(l for l in LOCATIONS if l["slug"] == slug)
    first = list(loc.get("newsletter_towns") or [])
    seen = {p["city"] for p in (load_projects(slug) or {}).get("projects", [])}
    seen |= {t["name"] for t in calendar_doc(slug)["towns"]}
    return first + sorted(seen - set(first))


def newsletter_note(slug, where):
    """Says which towns the Thursday email covers. On the map and calendar it only shows when the
    site covers towns the email doesn't, so it stays out of the way until it matters."""
    loc = next(l for l in LOCATIONS if l["slug"] == slug)
    nl = loc.get("newsletter_towns") or []
    extra = [t for t in market_towns(slug) if t not in nl]
    if not nl:
        return ""
    if where == "hero":
        return (f'<p class="nlnote">The email covers {html.escape(_and(nl))}.'
                + (f' The map and calendar also include {html.escape(_and(extra))}.' if extra else "") + '</p>')
    if not extra:
        return ""
    return (f'<p class="nlnote">The Thursday email covers {html.escape(_and(nl))}. '
            f'{html.escape(_and(extra))} {"is" if len(extra) == 1 else "are"} on the map and calendar only, for now.</p>')


def town_pick(slug, where):
    """Town buttons. Picking towns on any page carries over to the others (remembered in the browser)."""
    loc = next(l for l in LOCATIONS if l["slug"] == slug)
    nl = set(loc.get("newsletter_towns") or [])
    towns = market_towns(slug)
    boxes = ['<label class="tp-all"><input type="checkbox" value="" checked> All towns</label>']
    for t in towns:
        boxes.append(f'<label><input type="checkbox" value="{_slug(t)}" data-name="{html.escape(t)}"> {html.escape(t)}</label>')
    bar = (f'<details class="townpick tp-{where}" data-market="{slug}"><summary><span class="tpl">Towns</span>'
           f'<span class="tp-sum">All towns</span>{CHEVRON}</summary>'
           f'<div class="tp-drop" role="group" aria-label="Choose towns">{"".join(boxes)}</div></details>')
    note = newsletter_note(slug, where)
    if where == "front":
        return f'<section class="front-towns" aria-label="Choose towns"><div class="wrap">{bar}{note}</div></section>'
    return bar + note


def front_page(slug):
    top = front_top(slug)
    shown = set(re.findall(r"/(?:%s|%s)/projects/([a-z0-9-]+)/" % (re.escape(slug), re.escape(P(slug))), top))
    return (f'<section class="front-top" aria-labelledby="h-top"><div class="wrap">{top}</div></section>'
            f'<section class="front-week"><div class="wrap">'
            f'<div aria-labelledby="h-soon">{front_upcoming(slug)}</div>'
            f'<div aria-labelledby="h-recent">{front_recent(slug, skip=shown)}</div></div></section>')


def expand(body):
    """Fill {{placeholders}} used by page files."""
    body = body.replace("{{location_cards}}", location_cards())
    body = re.sub(r"\{\{front:([a-z-]+)\}\}", lambda m: front_page(m.group(1)), body)
    body = re.sub(r"\{\{sponsors:([a-z-]+)\}\}", lambda m: sponsors_section(m.group(1)), body)
    body = re.sub(r"\{\{projects:([a-z-]+)\}\}", lambda m: project_list(m.group(1)), body)
    body = re.sub(r"\{\{townpick:([a-z-]+):([a-z]+)\}\}", lambda m: town_pick(m.group(1), m.group(2)), body)
    body = re.sub(r"\{\{newsnote:([a-z-]+):([a-z]+)\}\}", lambda m: newsletter_note(m.group(1), m.group(2)), body)
    body = re.sub(r"\{\{calendar:([a-z-]+)\}\}", lambda m: ccal.page_html(
        calendar_doc(m.group(1)), m.group(1), towns_html=town_pick(m.group(1), "calendar")), body)
    body = re.sub(r"\{\{meetings:([a-z-]+)\}\}", lambda m: meetings_table(m.group(1)), body)
    body = re.sub(r"\{\{issues:([a-z-]+)(?::(\d+))?\}\}",
                  lambda m: issue_list(m.group(1), int(m.group(2)) if m.group(2) else None), body)
    return body


def build_pages():
    for src in sorted(PAGES.glob("*.html")):
        text = src.read_text(encoding="utf-8")
        m = re.match(r"\s*<!--(\{.*?\})-->", text, re.S)
        if not m:
            raise SystemExit(f"{src.name}: missing JSON header")
        meta = json.loads(m.group(1))
        write(meta["out"], page(meta, expand(text[m.end():])))


def build_issue_pages():
    for loc in LOCATIONS:
        data_file = CONTENT / loc["slug"] / "issues.json"
        if not data_file.exists():
            continue
        for i in json.loads(data_file.read_text()):
            frag = (CONTENT / loc["slug"] / "issues" / f'{i["date"]}.html').read_text(encoding="utf-8")
            meta = {
                "out": f'{P(loc["slug"])}/issues/{i["date"]}/index.html',
                "title": f'{i["headline"]} · In the Works {loc["name"]} · {i["display_date"]}',
                "og_title": i["headline"],
                "description": i["summary"],
                "tag": loc["tag"], "home": f'/{P(loc["slug"])}/', "footer": loc["footer"],
                "nav": ([["Map", f'/{P(loc["slug"])}/map/']] if loc.get("map") == "live" else []) + ([["Calendar", f'/{P(loc["slug"])}/calendar/']] if loc.get("calendar") == "live" else []) + [["Past issues", f'/{P(loc["slug"])}/issues/'], ["Have your say", f'/{P(loc["slug"])}/meetings/'], ["Zoned", f'/{P(loc["slug"])}/#zoned']],
                "cta": f'/{P(loc["slug"])}/#subscribe',
                "body_class": "issue-page", "head": f"<style>{i.get('css', '')}</style>\n",
            }
            body = (f'<main class="page" style="max-width:680px">'
                    f'<p class="crumbs"><a href="/{P(loc["slug"])}/">In the Works {loc["name"]}</a> › '
                    f'<a href="/{P(loc["slug"])}/issues/">Past issues</a> › Issue {i["number"]}</p>'
                    f'<div class="card">{frag}</div>'
                    f'<div class="links" style="justify-content:center;margin-top:32px">'
                    f'<a class="btn dark" href="/{P(loc["slug"])}/#subscribe">Get it free every Thursday</a></div></main>')
            write(meta["out"], page(meta, body))


if __name__ == "__main__":
    build_pages()
    build_issue_pages()
    build_project_pages()
    zoned.build(write, load_projects)
    for loc in LOCATIONS:
        write_meeting_ics(loc["slug"])
