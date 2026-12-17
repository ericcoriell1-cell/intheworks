"""TDLR TABS: Texas Architectural Barriers registry (www.tdlr.texas.gov/TABS).

Every commercial or public building project in Texas with an estimated cost of $50,000 or more
must be registered here before construction, so it is the earliest statewide signal of a
commercial project: name, address, cost, square footage, start and finish dates, owner and
design firm.

  POST /TABS/Search/SearchProjects     DataTables JSON, filtered by county + registration date
  GET  /TABS/Search/Project/<number>   project detail page (public, no login)

Kept: project and organization fields. Not kept: names and phone numbers of the people on the
record (filer, owner contact, accessibility specialist), and owner phone/address.

Contact policy (Eric, 2026-12-17): Zoned Pro/Team may show BUSINESS phones and emails from public
filings (company, GC, design firm), but never personal ones (an individual's cell, a homeowner).
Adding owner/design-firm phones here needs a business-vs-personal check and the removal list
described in the site terms ("Business contact details in Zoned") before anything is shown.
"""
from __future__ import annotations

import datetime as dt
import re

from bs4 import BeautifulSoup

from ..base import Item, Record, Source

BASE = "https://www.tdlr.texas.gov"
SEARCH = f"{BASE}/TABS/Search/SearchProjects"
PAGE = 100

STATUS = {3001: "Inspection Completed", 3002: "Inspection Process", 3003: "Inspection Scheduled",
          3004: "Preliminary Plan Review", 3005: "Miscellaneous", 3006: "Preliminary Review Pending",
          3007: "Project Closed", 3008: "Project Registered", 3009: "Review Complete", 3010: "Review Pending"}
WORK = {9001: "New Construction", 9002: "Renovation/Alteration", 9003: "Additions to Existing Building",
        9004: "Historic Preservation", 9005: "Public Right of Way"}

# Detail-page labels kept, per section. Everything else on the page (people, phones) is dropped.
KEEP = {
    "project": {"Project Name:": "project_name", "Facility Name:": "facility_name",
                "Location Address:": "location_address", "Location County:": "county",
                "Start Date:": "start_date", "Completion Date:": "completion_date",
                "Estimated Cost:": "estimated_cost", "Type of Work:": "type_of_work",
                "Type of Funds:": "type_of_funds", "Scope of Work:": "scope_of_work",
                "Square Footage:": "square_feet", "Are the private funds provided by the tenant?": "tenant_funded",
                "Current Status:": "status"},
    "owner": {"Owner Name:": "owner_name"},
    "tenant": {"Tenant Name:": "tenant_name", "Tenant:": "tenant_name", "Name:": "tenant_name"},
    "designer": {"Design Firm Name:": "design_firm_name", "Design Firm Address:": "design_firm_address"},
    "ras": {"RAS #:": "ras_number"},
}


def search_form(county_code: int, since: dt.date, start: int, length: int = PAGE) -> dict:
    return {"draw": "1", "start": str(start), "length": str(length),
            "order[0][column]": "3", "order[0][dir]": "desc", "columns[3][data]": "ProjectCreatedOn",
            "LocationCounty": str(county_code), "RegistrationDateBegin": since.strftime("%m/%d/%Y")}


def _date(s):
    if not s:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(s.strip()[:19], fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _money(s):
    s = re.sub(r"[^\d.]", "", s or "")
    return float(s) if s else None


def _int(s):
    s = re.sub(r"[^\d]", "", (s or "").split("ft")[0])
    return int(s) if s else None


def parse_project(html: str, number: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    out = {"project_number": number, "registration_date": None}
    m = re.search(r"Registration Date:\s*(\d{1,2}/\d{1,2}/\d{4})", soup.get_text(" ", strip=True))
    if m:
        out["registration_date"] = _date(m.group(1))
    for section, labels in KEEP.items():
        box = soup.select_one(f".project-details-{section}")
        if not box:
            continue
        for dt_el in box.find_all("dt"):
            key = labels.get(dt_el.get_text(strip=True))
            if not key:
                continue
            parts = []  # a value can span several <dd> (street, then city line)
            for sib in dt_el.find_next_siblings():
                if sib.name != "dd":
                    break
                parts.append(re.sub(r"\s+", " ", sib.get_text(" ", strip=True)).strip())
            out[key] = ", ".join(p for p in parts if p) or None
    tenant = soup.select_one(".project-details-tenant")
    if tenant and not out.get("tenant_name") and not tenant.find("dt"):
        txt = " ".join(p.get_text(" ", strip=True) for p in tenant.find_all("p")).strip()
        out["tenant_name"] = None if txt.lower() in ("", "not assigned") else txt
    out["estimated_cost"] = _money(out.get("estimated_cost"))
    out["square_feet"] = _int(out.get("square_feet"))
    out["start_date"] = _date(out.get("start_date"))
    out["completion_date"] = _date(out.get("completion_date"))
    addr = out.get("location_address") or ""
    m = re.search(r"^(.*?),\s*([A-Za-z .'-]+),\s*(?:TX|Texas)\s+(\d{5})", addr)
    if m:
        out["street"], out["city"], out["zip"] = m.group(1).strip(), m.group(2).strip(), m.group(3)
    out["url"] = f"{BASE}/TABS/Search/Project/{number}"
    return out


class TexasTabs(Source):
    """config: {"counties": [{"tabs_county": 2043, "jurisdiction_id": "tx-collin-county"}, ...],
                "lookback_days": 21}"""
    source_id = "tx-tabs"

    def discover(self, ctx):
        since = dt.date.today() - dt.timedelta(days=int(self.config.get("lookback_days", 21)))
        for c in self.config["counties"]:
            start = 0
            while True:
                page = ctx.http.post(SEARCH, search_form(c["tabs_county"], since, start)).json()
                rows = page.get("data") or []
                for row in rows:
                    yield Item(row["ProjectNumber"], {"jurisdiction_id": c["jurisdiction_id"], "row": row})
                start += len(rows)
                if not rows or start >= int(page.get("recordsFiltered") or 0):
                    break

    def fetch(self, ctx, item):
        return ctx.http.get(f"{BASE}/TABS/Search/Project/{item.key}").text

    def parse(self, ctx, item, html):
        rec = parse_project(html, item.key)
        row = item.data.get("row") or {}
        rec["status_code"] = row.get("ProjectStatus")
        rec["work_code"] = row.get("TypeOfWork")
        rec["tabs_city_code"] = row.get("City")
        rec.setdefault("status", STATUS.get(row.get("ProjectStatus")))
        yield Record("permits", item.key, rec, jurisdiction_id=item.data["jurisdiction_id"],
                     occurred_at=rec["registration_date"], url=rec["url"])
