#!/usr/bin/env python3
"""Build the static site into public/.

Each file in site/pages/ starts with a JSON header inside an HTML comment:

    <!--{"out": "lehi/index.html", "title": "...", "description": "...",
          "tag": "LEHI", "cta": "/lehi/#subscribe"}-->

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "site" / "pages"
CONTENT = ROOT / "content"
OUT = ROOT / "public"
BASE_URL = "https://intheworksnews.com"

# Every place we cover or plan to. status: live | soon
LOCATIONS = [
    {
        "slug": "lehi",
        "name": "Lehi",
        "state": "UT",
        "tag": "LEHI",
        "towns": "Lehi · Saratoga Springs · Eagle Mountain",
        "footer": "Lehi · Saratoga Springs · Eagle Mountain, Utah",
        "status": "live",
        "blurb": "Utah County's fastest-growing corridor, from Thanksgiving Point to the Pony Express.",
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


def locations_menu():
    items = ['<a href="/">In the Works home<small>All locations, About, Zoned</small></a><hr>']
    for loc in LOCATIONS:
        if loc["status"] == "live":
            items.append(f'<a href="/{loc["slug"]}/">{loc["name"]}, {loc["state"]}<small>{loc["towns"]}</small></a>')
        else:
            items.append(f'<a href="/request/?location={loc["slug"]}">{loc["name"]} '
                         f'<span class="soon">· {loc["when"]}</span><small>{loc["towns"]}</small></a>')
    items.append('<hr><a href="/locations/">All locations</a>')
    items.append('<a href="/request/">Bring In the Works to your city</a>')
    return ('<details class="menu"><summary>Locations' + CHEVRON + '</summary>'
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
    nav = locations_menu() + "".join(f'<a href="{h}">{t}</a>' for t, h in links)
    nav += f'<a class="cta" href="{meta.get("cta", "/lehi/#subscribe")}">{meta.get("cta_text", 'Subscribe<span class="long"> free</span>')}</a>'
    return (f'<header>\n<div class="wrap">\n{logo}\n<nav aria-label="Main">{nav}</nav>\n</div>\n</header>')


def footer(meta):
    where = meta.get("footer", "Local news for fast-growing towns")
    return ('<footer>\n<div class="wrap">\n'
            f'<div><a href="/" style="text-decoration:none"><b>IN THE WORKS</b></a> &nbsp;{where}</div>\n'
            '<div><a href="/">Home</a> &nbsp;·&nbsp; <a href="/locations/">Locations</a> &nbsp;·&nbsp; <a href="/request/">Request your city</a>'
            ' &nbsp;·&nbsp; <a href="/privacy.html">Privacy</a> &nbsp;·&nbsp; <a href="/terms/">Terms</a> &nbsp;·&nbsp; '
            '<a href="mailto:hello@intheworksnews.com">hello@intheworksnews.com</a>'
            ' &nbsp;·&nbsp; © <span id="yr">2026</span> In the Works</div>\n'
            '</div>\n</footer>')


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
                f'<a class="loc" href="/{loc["slug"]}/"><div class="top"><b>IN THE WORKS</b>'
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
        rows.append(f'<li><a href="/{slug}/issues/{i["date"]}/"><span class="d">{html.escape(i["display_date"])}'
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
        rows.append(f'<li><span class="d">{day.strftime("%a, %b %-d")}<br><b>{html.escape(m["time"])}</b></span>'
                    f'<div><h3>{html.escape(m["city"])} {html.escape(m["body"])}</h3>{hi}<p>{status}</p></div></li>')
    upd = dt.date.fromisoformat(data["updated"]).strftime("%b %-d, %Y")
    return f'<ul class="meetings">{"".join(rows)}</ul><p class="updated">Updated {upd}. Agendas are posted at least 24 hours ahead, usually several days, on the <a href="https://www.utah.gov/pmn/">Utah Public Notice Website</a>.</p>'


def expand(body):
    """Fill {{placeholders}} used by page files."""
    body = body.replace("{{location_cards}}", location_cards())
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
                "out": f'{loc["slug"]}/issues/{i["date"]}/index.html',
                "title": f'{i["headline"]} · In the Works {loc["name"]} · {i["display_date"]}',
                "og_title": i["headline"],
                "description": i["summary"],
                "tag": loc["tag"], "home": f'/{loc["slug"]}/', "footer": loc["footer"],
                "nav": [["Past issues", f'/{loc["slug"]}/issues/'], ["Have your say", f'/{loc["slug"]}/meetings/'], ["Zoned", f'/{loc["slug"]}/#zoned']],
                "cta": f'/{loc["slug"]}/#subscribe',
                "body_class": "issue-page", "head": f"<style>{i.get('css', '')}</style>\n",
            }
            body = (f'<main class="page" style="max-width:680px">'
                    f'<p class="crumbs"><a href="/{loc["slug"]}/">In the Works {loc["name"]}</a> › '
                    f'<a href="/{loc["slug"]}/issues/">Past issues</a> › Issue {i["number"]}</p>'
                    f'<div class="card">{frag}</div>'
                    f'<div class="links" style="justify-content:center;margin-top:32px">'
                    f'<a class="btn dark" href="/{loc["slug"]}/#subscribe">Get it free every Thursday</a></div></main>')
            write(meta["out"], page(meta, body))


if __name__ == "__main__":
    build_pages()
    build_issue_pages()
