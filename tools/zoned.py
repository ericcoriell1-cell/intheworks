"""Zoned (the Pro edition) site.

Zoned is built as its own small site so it can move to its own domain later without a rewrite:

  site/zoned/*.html      page bodies, each with a JSON header like the main site's pages
  content/zoned/*.json   plans + prices, corridors + sources (also published at data/plans.json etc.)
  public/zoned/          output, with its own zoned.css and zoned.js (no dependency on site.css/site.js)

Every link between Zoned pages and to its own assets is RELATIVE ({{z}} = path back to the Zoned
root), so the same files work at intheworksnews.com/zoned/ and at zoned.intheworksnews.com/ (the
Worker maps that host onto public/zoned/, see src/worker.js). Links to the free In the Works site
are absolute (MAIN). Shared login later: one session cookie scoped to .intheworksnews.com.

Placeholders a page can use: {{z}}, {{main}}, {{waitlist}}, {{plans}}, {{plans_mini}}, {{compare}},
{{founding}}, {{coverage}}, {{sources}}, {{founding_spots}}, {{founding_price}}.
Corridor pages (/<slug>/) are generated from coverage.json by corridor_page().
"""
import html
from paths import site_path  # free-site page path per data slug
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "site" / "zoned"
CONTENT = ROOT / "content" / "zoned"

MAIN = "https://intheworksnews.com"
# Flip to True once zoned.intheworksnews.com is added as a Custom Domain on the Worker (and set
# ZONED_REDIRECT in wrangler.jsonc so intheworksnews.com/zoned/* forwards there).
SUBDOMAIN_LIVE = True
SITE_URL = "https://zoned.intheworksnews.com" if SUBDOMAIN_LIVE else MAIN + "/zoned"
HOME_URL = SITE_URL + "/" if SUBDOMAIN_LIVE else "/zoned/"  # used by the free site's ZONED button

EMAIL = "zoned@intheworksnews.com"
WAITLIST_FORM = "d752f263-ea47-4b38-9384-bbd704fc6da8"  # beehiiv: email, Company, What do you do?

NAV = [["Sample issue", "sample/"], ["Pricing", "pricing/"], ["Coverage", "coverage/"],
       ["How the data works", "data/"], ["FAQ", "faq/"]]

SOURCE_STATUS = {"live": ("In every issue", "ok"), "requested": ("Records requested", "wait"), "planned": ("Coming", "wait")}
CORRIDOR_STATUS = {"launching": "Launching", "live": "Live", "soon": "Coming"}
CHECK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" '
         'stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5L20 7"/></svg>')
FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">\n'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
         '<link href="https://fonts.googleapis.com/css2?family=Overpass:wght@700;800;900'
         '&family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">')


def load(name):
    return json.loads((CONTENT / name).read_text(encoding="utf-8"))


def esc(t):
    return html.escape(str(t))


def money(n):
    return f"${n:,}"


Z = "{{z}}"
M = "{{main}}"


# ---------- page chrome ----------
def header(here):
    cur = ' aria-current="page"'
    links = "".join(f'<a href="{Z}{h}"{cur if here == h else ""}>{t}</a>' for t, h in NAV)
    drop = "".join(f'<a href="{Z}{h}">{t}</a>' for t, h in NAV)
    return ('<header class="zhead"><div class="wrap">'
            f'<a class="zlogo" href="{Z}" aria-label="Zoned, by In the Works, home"><b>ZONED</b>'
            '<span class="zn-pro">PRO</span><small>by In the Works</small></a>'
            f'<nav aria-label="Zoned">{links}'
            '<details class="zmenu"><summary>Menu</summary><div class="drop">'
            f'{drop}<a href="{Z}founding/">Founding offer</a><hr>'
            f'<a href="{M}/">In the Works<small>The free weekly edition for residents</small></a></div></details>'
            f'<a class="cta" href="{Z}founding/">Join the waitlist</a></nav></div></header>')


def footer():
    links = " · ".join(f'<a href="{Z}{h}">{t}</a>' for t, h in NAV + [["Founding offer", "founding/"]])
    return ('<footer class="zfoot"><div class="wrap">'
            f'<div class="zf1"><a href="{Z}" class="zfl"><b>ZONED</b><span class="zn-pro">PRO</span></a>'
            '<p>Development intelligence for fast-growing towns, from the public record. A product of '
            f'<a href="{M}/">In the Works</a>.</p></div>'
            f'<div class="zf2"><p>{links}</p>'
            f'<p><a href="mailto:{EMAIL}">{EMAIL}</a> · <a href="{M}/privacy.html">Privacy</a> · '
            f'<a href="{M}/terms/">Terms</a> · © <span id="yr">2026</span> In the Works</p></div>'
            '</div></footer>')


def page(meta, body):
    out = meta["out"]
    depth = out.count("/")
    z = "../" * depth or "./"
    here = out.removesuffix("index.html")
    url = SITE_URL + "/" + here
    desc = esc(meta.get("description", ""))
    title = esc(meta["title"])
    og = esc(meta.get("og_title", meta["title"]))
    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">
<meta property="og:title" content="{og}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{MAIN}/og.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#141816">
{FONTS}
<link rel="stylesheet" href="{Z}zoned.css">
</head>
<body class="{meta.get("body_class", "")}">
{header(here)}
{body.strip()}
{footer()}
<script src="{Z}zoned.js"></script>
</body>
</html>
"""
    return expand(doc).replace(Z, z).replace(M, MAIN)


# ---------- blocks ----------
def waitlist():
    return (f'<div class="bh-form zform"><script async src="https://subscribe-forms.beehiiv.com/v3/loader.js" '
            f'data-beehiiv-form="{WAITLIST_FORM}"></script></div>')


def plans_cards(mini=False):
    d = load("plans.json")
    cards = []
    for p in d["plans"]:
        save = p["monthly"] * 12 - p["annual"]
        seats = (f'Up to {p["seats"]} people' if p["id"] == "team"
                 else f'{p["seats"]} ' + ("people" if p["seats"] > 1 else "person"))
        feats = p["features"][:3] if mini else p["features"]
        badge = '<span class="zbadge">Most popular</span>' if p.get("highlight") else ""
        lis = "".join(f"<li>{CHECK}<span>{esc(f)}</span></li>" for f in feats)
        cards.append(
            f'<div class="zplan{" hi" if p.get("highlight") else ""}">{badge}<h3>{esc(p["name"])}</h3>'
            f'<p class="for">{esc(p["for"])}</p>'
            f'<p class="price"><span class="pm">{money(p["monthly"])}<small>/month</small></span>'
            f'<span class="py">{money(p["annual"])}<small>/year</small></span></p>'
            f'<p class="alt"><span class="pm">or {money(p["annual"])}/year, 2 months free</span>'
            f'<span class="py">2 months free, saves {money(save)}</span> · {seats}</p>'
            f'<ul>{lis}</ul></div>')
    return f'<div class="zplans{" mini" if mini else ""}">' + "".join(cards) + "</div>"


def founding_box():
    f = load("plans.json")["founding"]
    return (f'<div class="zfound"><div><p class="zk">Founding offer · {f["spots"]} spots</p>'
            f'<h3>Pro for {money(f["annual"])} a year.</h3><p>{esc(f["summary"])}</p></div>'
            f'<a class="btn" href="{Z}founding/">Claim a spot on the waitlist</a></div>')


COMPARE = [
    ("Monday Zoned issue for your market", "y", "y", "y"),
    ("Site plans, plats, rezonings and public contracts", "y", "y", "y"),
    ("Address, applicant, hearing date, map and parcel links", "y", "y", "y"),
    ("Every project tracked from concept plan to final approval", "y", "y", "y"),
    ("Same-day alerts when a rezoning or site plan hits an agenda", "", "y", "y"),
    ("Commercial permits and transfers, added as city records arrive", "", "y", "y"),
    ("Weekly spreadsheet download (CSV)", "", "y", "y"),
    ("CRM-ready exports", "", "", "y"),
    ("Quarterly market briefing deck", "", "", "y"),
    ("Pay by invoice", "", "", "y"),
    ("People included", "1", "2 (+$49/mo each extra)", "Up to 6"),
]


def compare_table():
    def cell(c):
        if c == "y":
            return f'<td class="y">{CHECK}<span class="sr">Included</span></td>'
        if c == "":
            return '<td class="n"><span aria-hidden="true">·</span><span class="sr">Not included</span></td>'
        return f"<td>{esc(c)}</td>"
    rows = "".join(f'<tr><th scope="row">{esc(label)}</th>{"".join(cell(c) for c in cells)}</tr>'
                   for label, *cells in COMPARE)
    return ('<div class="ztable-wrap"><table class="ztable cmp"><caption class="sr">What each plan includes</caption>'
            '<thead><tr><th scope="col">What you get</th><th scope="col">Brief</th><th scope="col">Pro</th>'
            f'<th scope="col">Team</th></tr></thead><tbody>{rows}</tbody></table></div>')


def coverage_cards():
    cards = []
    for c in load("coverage.json")["corridors"]:
        st = CORRIDOR_STATUS.get(c["status"], c["status"])
        cards.append(
            f'<a class="zcorr {c["status"]}" href="{Z}{c["slug"]}/"><span class="zst">{st} · {esc(c["when"])}</span>'
            f'<h3>{esc(c["name"])}, {c["state"]}</h3><p class="towns">{" · ".join(map(esc, c["cities"]))}</p>'
            f'<p>{esc(c["blurb"])}</p><span class="go">What\'s covered →</span></a>')
    cards.append(f'<a class="zcorr ask" href="{M}/request/"><span class="zst">Your market?</span>'
                 '<h3>Request a market</h3><p>We add markets where contractors, brokers and developers ask '
                 'for them. Tell us where you work.</p><span class="go">Request your city →</span></a>')
    return '<div class="zcorrs">' + "".join(cards) + "</div>"


def sources_table(c):
    rows = []
    for s in c["sources"]:
        label, cls = SOURCE_STATUS[s["status"]]
        rows.append(f'<tr><th scope="row">{esc(s["what"])}</th><td>{esc(s["from"])}</td>'
                    f'<td>{esc(s["cadence"])}</td><td><span class="zchip {cls}">{label}</span></td></tr>')
    return ('<div class="ztable-wrap"><table class="ztable"><thead><tr><th scope="col">What</th>'
            '<th scope="col">Where it comes from</th><th scope="col">How often</th><th scope="col">Status</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def all_sources():
    out = []
    for c in load("coverage.json")["corridors"]:
        st = CORRIDOR_STATUS.get(c["status"], c["status"])
        cls = "wait" if c["status"] == "soon" else "ok"
        out.append(f'<h3 class="zsrc-h"><a href="{Z}{c["slug"]}/">{esc(c["name"])}, {c["state"]}</a> '
                   f'<span class="zchip {cls}">{st} · {esc(c["when"])}</span></h3>' + sources_table(c))
    return "".join(out)


_LOAD = None  # set by build(): the free site's load_projects
# Project types that count as commercial for the proof banner (everything else: housing, annexations,
# zoning, schools, roads, churches, public works).
COMMERCIAL = {"Retail", "Restaurant", "Office and industrial", "Medical", "Business park", "Office", "Business",
              "Fitness", "Childcare", "Health and beauty", "Veterinary", "Mixed use", "Funeral home", "Data centers"}


def proof_strip():
    """Live-data proof: commercial projects on the map today, computed from the published registry at build time.
    No square footage or dollar totals: the registry has no structured size or value field."""
    data = _LOAD("lehi") if _LOAD else None
    ps = [p for p in (data or {}).get("projects", []) if p["type"] in COMMERCIAL and p["status"] != "done"]
    if not ps:
        return ""
    cov = next(c for c in load("coverage.json")["corridors"] if c.get("data_slug") == "lehi")
    towns = [t for t in cov["cities"] if "unincorporated" not in t]
    by = Counter(p["city"] for p in ps)
    asof = (data or {}).get("updated") or max(p["last_seen"] for p in ps)
    d = __import__("datetime").date.fromisoformat(asof)
    when = f"{d.strftime('%b')} {d.day}"
    n_rev = sum(p["status"] == "review" for p in ps)
    split = " · ".join(f"{esc(t)} {by.get(t, 0)}" for t in sorted(towns, key=lambda t: -by.get(t, 0)))
    return (f'<section class="zproof" aria-label="Zoned tracker, live count"><div class="wrap">'
            f'<div><b>{len(ps)}</b><span>commercial projects tracked in North Utah County right now</span></div>'
            f'<div><b>{len(towns)}</b><span>towns covered, with the tracker count for each below</span></div>'
            f'<div><b>{n_rev}</b><span>commercial projects still in city review, while a call can still win the work</span></div>'
            f'<p>By town: {split}. Counted from our project tracker as of {when}.</p>'
            f'</div></section>')


def expand(text):
    f = load("plans.json")["founding"]
    blocks = {"waitlist": waitlist, "plans_mini": lambda: plans_cards(True), "plans": plans_cards,
              "compare": compare_table, "founding": founding_box, "coverage": coverage_cards,
              "sources": all_sources, "proof": proof_strip}
    for key, fn in blocks.items():
        if "{{" + key + "}}" in text:
            text = text.replace("{{" + key + "}}", fn())
    return text.replace("{{founding_spots}}", str(f["spots"])).replace("{{founding_price}}", money(f["annual"]))


# ---------- generated corridor pages ----------
def corridor_page(c, load_projects):
    slug = c["slug"]
    dslug = c.get("data_slug", slug)  # the free edition's corridor (map, project pages, project data)
    st = CORRIDOR_STATUS.get(c["status"], c["status"])
    data = load_projects(dslug) if c["status"] in ("launching", "live") else None
    stats = watch = ""
    if data and data.get("projects"):
        ps = data["projects"]
        by = Counter(p["status"] for p in ps)
        labels = data["statuses"]
        cells = [f'<div><b>{len(ps)}</b><span>projects on our free map</span></div>']
        cells += [f'<div><b>{by[k]}</b><span>{esc(labels[k]["label"].lower())}</span></div>'
                  for k in ("review", "approved", "building") if by.get(k)]
        stats = ('<section class="zsec"><div class="wrap"><div class="zstats">' + "".join(cells) + '</div>'
                 f'<p class="zfine">Counts from the free <a href="{M}/{site_path(dslug)}/map/">In the Works development map</a>, '
                 'updated weekly. Zoned adds the smaller commercial items, applicants, public contracts and permit '
                 'records the free map leaves out.</p></div></section>')
        pend = [p for p in ps if p["status"] == "review"][:6]
        if pend:
            items = "".join(
                f'<div class="r"><em>{esc((p.get("type") or "Project").upper())}</em><div>'
                f'<a href="{M}/{site_path(dslug)}/projects/{p["slug"]}/">{esc(p["title"])}</a>'
                f'<small>{esc(p["city"])} · {esc(p.get("stage") or "")}</small></div></div>' for p in pend)
            watch = ('<section class="zsec light"><div class="wrap zsplit"><div><p class="zk dark">Under review now</p>'
                     '<h2>Waiting on a city decision.</h2><p class="intro">A few of the projects in front of planning '
                     'commissions and councils right now. Zoned lists every item like these each Monday, with the '
                     'applicant, the request and the next hearing.</p>'
                     f'<p class="links"><a class="btn zdark" href="{Z}sample/">Read a sample issue</a></p></div>'
                     f'<div class="zledger">{items}</div></div></section>')
    bodies = "".join(f"<li>{esc(b)}</li>" for b in c["bodies"])
    towns = "".join(f"<span>{esc(t)}</span>" for t in c["cities"])
    cities = f'{", ".join(c["cities"][:-1])} and {c["cities"][-1]}'
    if c["status"] == "soon":
        lead = (f'Zoned {esc(c["name"])} is coming {esc(c["when"].lower())}. We are already collecting the '
                'agendas, land sales and records listed below. Ask to hear when it launches and we\'ll count your vote.')
        cta = (f'<a class="btn" href="{M}/request/?location={dslug}">Tell me when it launches</a>'
               f'<a class="btn ghost" href="{Z}sample/">See a sample issue</a>')
    else:
        lead = (f'Every Monday: the commercial projects, rezonings and public contracts moving through {esc(cities)}. '
                f'First issues go out {esc(c["when"])}.')
        cta = (f'<a class="btn" href="{Z}founding/">Join the waitlist</a>'
               f'<a class="btn ghost" href="{Z}sample/">Read a sample issue</a>')
    body = (f'<main><section class="zhero small"><div class="wrap">'
            f'<p class="crumbs"><a href="{Z}">Zoned</a> › <a href="{Z}coverage/">Coverage</a> › {esc(c["name"])}</p>'
            f'<p class="zk">{st} · {esc(c["when"])}</p><h1>Zoned {esc(c["name"])}, {c["state"]}</h1>'
            f'<p class="lede">{lead}</p><div class="ztowns">{towns}</div><p class="links">{cta}</p></div></section>'
            + stats + watch
            + '<section class="zsec light"><div class="wrap"><p class="zk dark">Sources</p>'
            f'<h2>What feeds Zoned {esc(c["name"])}.</h2><p class="intro">Every item links back to its public '
            'source. The status column shows what is flowing today and what is still on its way.</p>'
            + sources_table(c)
            + f'<div class="zcols"><div><h3>Meetings we read</h3><ul class="zlist">{bodies}</ul></div>'
            f'<div><h3>Parcels and {esc(c["county"])} records</h3><p>Items carry county parcel numbers where they exist, '
            'so you can pull ownership, acreage and zoning in one click. '
            f'<a href="{Z}data/">How the data works</a>.</p></div></div></div></section>'
            '<section class="zsec zcta"><div class="wrap"><div><h2>Want this market in your inbox?</h2>'
            '<p>Join the waitlist for free sample issues and a shot at founding pricing.</p></div>'
            f'<a class="btn" href="{Z}founding/">Join the waitlist</a></div></section></main>')
    meta = {"out": f"{slug}/index.html",
            "title": f"Zoned {c['name']}, {c['state']}: commercial projects, rezonings and approvals",
            "og_title": f"Zoned {c['name']}, {c['state']}",
            "description": f"What Zoned covers in {cities}: sources, update schedule and launch date."}
    return meta, body


def redirect_page(rel, absolute):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Moved</title>'
            f'<meta name="robots" content="noindex"><link rel="canonical" href="{absolute}">'
            f'<meta http-equiv="refresh" content="0; url={rel}"></head><body>'
            f'<p>This page moved to <a href="{rel}">{absolute}</a>.</p>'
            f'<script>location.replace("{rel}" + location.hash)</script></body></html>\n')


def build(write, load_projects):
    """Write public/zoned/: pages from site/zoned/, one page per corridor, and app-ready data."""
    global _LOAD
    _LOAD = load_projects
    for src in sorted(PAGES.glob("*.html")):
        text = src.read_text(encoding="utf-8")
        m = re.match(r"\s*<!--(\{.*?\})-->", text, re.S)
        if not m:
            raise SystemExit(f"site/zoned/{src.name}: missing JSON header")
        meta = json.loads(m.group(1))
        write("zoned/" + meta["out"], page(meta, text[m.end():]))
    for c in load("coverage.json")["corridors"]:
        meta, body = corridor_page(c, load_projects)
        write("zoned/" + meta["out"], page(meta, body))
        for old in c.get("old_slugs", []):  # renamed markets: old URLs keep working
            write(f"zoned/{old}/index.html", redirect_page(f"../{c['slug']}/", f"{SITE_URL}/{c['slug']}/"))
    for name in ("plans.json", "coverage.json"):
        write(f"zoned/data/{name}", json.dumps(load(name), indent=1, ensure_ascii=False) + "\n")
