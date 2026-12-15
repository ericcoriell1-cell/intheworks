"""Utah Public Notice Website (utah.gov/pmn): every public body of the configured entities.

Ported from agenda-scraper/pmn_scraper.py v0.2. List and notice pages only: the site's search
page has reCAPTCHA and is never used.

  /pmn/list/publicBodies.html?id=<entity_id>  public bodies of an entity
  /pmn/list/notices.html?id=<body_id>         notices, upcoming + about 6 months back
  /pmn/sitemap/notice/<notice_id>.html        notice detail
  /pmn/files/<file_id>.<ext>                  attachments (text kept, file deleted)
"""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..base import Item, Record, Source
from ..textextract import extract_any

BASE = "https://www.utah.gov"
MT = ZoneInfo("America/Denver")


def _text(el):
    return re.sub(r"[ \t]+", " ", el.get_text("\n", strip=True)) if el else None


def parse_date(s):
    for fmt in ("%B %d, %Y %I:%M %p", "%Y/%m/%d %I:%M %p"):
        try:
            return dt.datetime.strptime(s.strip(), fmt).replace(tzinfo=MT).isoformat()
        except (ValueError, AttributeError):
            pass
    return None


def parse_bodies(html):
    soup = BeautifulSoup(html, "lxml")
    return [{"body_id": int(a["id"]), "body_name": a.get_text(strip=True)}
            for a in soup.select("#publicBodies li a") if a.get("id", "").isdigit()]


def parse_notice_list(html):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for row in soup.select("#browseResults table tbody tr"):
        a = row.find("a", href=re.compile(r"/pmn/sitemap/notice/\d+\.html"))
        if a:
            out.append({"notice_id": int(re.search(r"(\d+)\.html", a["href"]).group(1)), "title": a.get_text(strip=True)})
    return out


def parse_notice(html, notice_id):
    soup = BeautifulSoup(html, "lxml")
    fields = {}
    for dl in soup.select("main dl"):
        for dt_el in dl.find_all("dt"):
            fields[dt_el.get_text(strip=True)] = dt_el.find_next_sibling("dd")

    def f(key):
        return _text(fields.get(key))

    location = fields.get("Meeting Location")
    if location:
        for a in location.find_all("a"):
            a.decompose()
    body_id = soup.select_one("#publicBodyId")
    attachments = []
    for row in soup.select("table tbody tr"):
        a = row.find("a", href=re.compile(r"/pmn/files/"))
        if not a:
            continue
        cells = row.find_all("td")
        attachments.append({
            "url": BASE + a["href"],
            "file_id": a["href"].rsplit("/", 1)[-1].rsplit(".", 1)[0],
            "file_name": a.get_text(strip=True),
            "category": cells[1].get_text(strip=True) if len(cells) > 1 else None,
            "date_added": parse_date(cells[2].get_text(strip=True)) if len(cells) > 2 else None,
        })
    return {
        "notice_id": notice_id,
        "url": f"{BASE}/pmn/sitemap/notice/{notice_id}.html",
        "government_type": f("Government Type"),
        "entity": f("Entity"),
        "public_body": f("Public Body"),
        "public_body_id": int(body_id.get_text()) if body_id and body_id.get_text().isdigit() else None,
        "title": f("Notice Title"),
        "notice_types": [t.strip() for t in (f("Notice Type(s)") or "").split("\n") if t.strip()],
        "event_start": parse_date(f("Event Start Date & Time") or ""),
        "agenda_text": f("Description/Agenda"),
        "location": f("Meeting Location"),
        # Contact fields are the clerk's official notice contact; kept for "how to comment" lines.
        "contact_name": f("Contact Name"),
        "contact_email": f("Contact Email"),
        "contact_phone": f("Contact Phone"),
        "posted_on": parse_date(f("Notice Posted On") or ""),
        "last_edited_on": parse_date(f("Notice Last Edited On") or ""),
        "attachments": attachments,
    }


class UtahPublicNotices(Source):
    source_id = "ut-pmn"

    def bodies(self, ctx):
        pats = [re.compile(p) for p in self.config.get("exclude_body_name_patterns") or []]
        for ent in self.config["entities"]:
            html = ctx.http.get(f"{BASE}/pmn/list/publicBodies.html", id=ent["entity_id"], limit=10).text
            for b in parse_bodies(html):
                if ent.get("include_bodies") and b["body_id"] not in ent["include_bodies"]:
                    continue
                if any(p.search(b["body_name"]) for p in pats):
                    continue
                yield ent, b

    def discover(self, ctx):
        seen = set()
        for ent, body in self.bodies(ctx):
            html = ctx.http.get(f"{BASE}/pmn/list/notices.html", id=body["body_id"], page=0).text
            for n in parse_notice_list(html):
                if n["notice_id"] in seen:
                    continue
                seen.add(n["notice_id"])
                yield Item(str(n["notice_id"]), {"jurisdiction_id": ent["jurisdiction_id"], **body})

    def fetch(self, ctx, item):
        return ctx.http.get(f"{BASE}/pmn/sitemap/notice/{item.key}.html").text

    def parse(self, ctx, item, html):
        rec = parse_notice(html, int(item.key))
        jur = item.data["jurisdiction_id"]
        yield Record("notices", item.key, rec, jurisdiction_id=jur, occurred_at=rec["event_start"], url=rec["url"])
        for a in rec["attachments"]:
            if ctx.store.known("documents", self.source_id, a["file_id"]):
                continue  # attachments never change once posted; edits get a new file id
            try:
                yield self.document(ctx, a, rec, jur)
            except Exception as e:
                ctx.store.log_error(ctx.run_id, a["file_id"], f"attachment: {e.__class__.__name__}: {e}")
                ctx.log("attachment_failed", file_id=a["file_id"], error=str(e))

    def document(self, ctx, a, notice, jur):
        name = a["url"].rsplit("/", 1)[-1]
        path = ctx.http.download(a["url"], ctx.workdir / name)
        try:
            text, info = extract_any(path, self.config)
            size = path.stat().st_size
        finally:
            path.unlink(missing_ok=True)  # PDFs are never kept (Eric, 2026-12-11)
        pages = text.split("\f") if text else []
        data = {"file_id": a["file_id"], "file_name": a["file_name"], "category": a["category"],
                "date_added": a["date_added"], "notice_id": notice["notice_id"], "public_body": notice["public_body"],
                "public_body_id": notice["public_body_id"], "size_bytes": size, "text_pages": info.get("pages"),
                "ocr_pages": info.get("ocr_pages", 0), "ocr_method": info.get("ocr_method"),
                "text_error": info.get("error")}
        return Record("documents", a["file_id"], data, jurisdiction_id=jur, occurred_at=notice["event_start"],
                      url=a["url"], pages=[(p, False) for p in pages])
