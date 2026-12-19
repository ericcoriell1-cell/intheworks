"""Saratoga Springs "RAP Sheet" (Report on Active Projects): the city's own list of every active project.

One public PDF (DocumentCenter/View/9855) that the city re-uploads at the same URL, with the report
date in its header. It is stored as one raw.documents row keyed `rap-sheet`: data holds the report
date and parsed rows (project, location, size, zone, status, section), pages hold the plain text for
search. A changed report changes the content hash, so the previous version is kept. The PDF is deleted
after parsing.
"""
from __future__ import annotations

import datetime as dt
import re

from ..base import Item, Record, Source

URL = "https://www.saratogasprings-ut.gov/DocumentCenter/View/9855"
HEADER = ["project", "location", "size", "zone", "status"]


def _cell(c):
    return re.sub(r"\s+", " ", c or "").strip()


def parse_rows(tables):
    """pdfplumber tables (rows of 6 cells: margin, project, location, size, zone, status) -> project rows.

    Three quirks of the city's layout: a section heading is a row with only its first cell filled; the
    size text often sits on the line below its project and lands in its own row, so a row with only a
    size is attached to the project above; blank spacer rows are ignored.
    """
    rows, section = [], None
    for table in tables:
        for r in table:
            cells = [_cell(c) for c in (list(r) + [None] * 6)[:6]]
            margin, project, location, size, zone, status = cells
            if not any(cells):
                continue
            if project.lower() == "project" and location.lower() == "location":
                continue
            if margin and not any(cells[1:]):
                section = margin
                continue
            if project or location:
                rows.append({"project": project, "location": location, "size": size, "zone": zone,
                             "status": status, "section": section})
            elif size and rows and not rows[-1]["size"]:
                rows[-1]["size"] = size
    return rows


def report_date(text):
    m = re.search(r"Report on Active Projects\s+([A-Z][a-z]+ \d{1,2}, \d{4})", text or "")
    if not m:
        return None
    return dt.datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()


class SaratogaRapSheet(Source):
    source_id = "ut-saratoga-rap"

    def discover(self, ctx):
        yield Item("rap-sheet", {"url": self.config.get("url", URL)})

    def fetch(self, ctx, item):
        return ctx.http.download(item.data["url"], ctx.workdir / "rap-sheet.pdf")

    def parse(self, ctx, item, path):
        import pdfplumber
        try:
            with pdfplumber.open(path) as pdf:
                texts = [p.extract_text() or "" for p in pdf.pages]
                tables = [t for p in pdf.pages for t in p.extract_tables()]
        finally:
            path.unlink(missing_ok=True)
        rows = parse_rows(tables)
        if not rows:
            raise ValueError("no project rows found: the report layout may have changed")
        date = report_date("\n".join(texts))
        yield Record("documents", item.key,
                     {"report_date": date, "row_count": len(rows), "rows": rows, "pages": len(texts)},
                     jurisdiction_id="ut-saratoga-springs", occurred_at=f"{date}T00:00:00-07:00" if date else None,
                     url=item.data["url"], pages=[(t, False) for t in texts])
