"""Texas Open Data Portal (data.texas.gov, Socrata) feeds.

  tx-salestax   Comptroller "Active Sales Tax Permit Holders" (jrea-zgmq): new business outlets
                with name, address, NAICS code, permit date and first sales date. Updated weekly.
  tx-tabc       TABC "Pending Original New Primary and Subordinate License Applications"
                (mxm5-tdpj): new bars and restaurants before they open. Updated daily.

Privacy (Eric's rule, no private individuals' contact details):
  - sales tax: the taxpayer's mailing address is never kept. For individual sole owners
    (organization type IS) the person's name and both street addresses are dropped; the
    outlet's trade name, city, ZIP and NAICS code are kept.
  - TABC: business phone numbers are dropped.
"""
from __future__ import annotations

import datetime as dt

from ..base import Item, Record, Source

API = "https://data.texas.gov/resource/{}.json"
PAGE = 1000

SOLE_OWNER = {"IS"}
TAXPAYER_DROP = ("taxpayer_address", "taxpayer_city", "taxpayer_state", "taxpayer_zip_code", "taxpayer_county_code")


def _quote(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def soql_in(field: str, values) -> str:
    return f"{field} in({','.join(_quote(v) for v in values)})"


def clean_salestax(row: dict) -> dict:
    r = {k: v for k, v in row.items() if k not in TAXPAYER_DROP and not k.startswith(":")}
    if r.get("taxpayer_organization_type") in SOLE_OWNER:
        r.pop("taxpayer_name", None)
        r.pop("outlet_address", None)
    for k in ("outlet_permit_issue_date", "outlet_first_sales_date"):
        if r.get(k):
            r[k] = r[k][:10]
    return r


def clean_tabc(row: dict) -> dict:
    r = {k: v for k, v in row.items() if k != "phone" and not k.startswith(":")}
    for k in ("submission_date", "application_submission_date"):
        if r.get(k):
            r[k] = r[k][:10]
    return r


class _Socrata(Source):
    dataset = ""
    order = ""

    def where(self, since: dt.date) -> str:
        raise NotImplementedError

    def rows(self, ctx):
        since = dt.date.today() - dt.timedelta(days=int(self.config.get("lookback_days", 30)))
        offset = 0
        while True:
            page = ctx.http.get(API.format(self.dataset), **{"$where": self.where(since), "$order": self.order,
                                                             "$limit": PAGE, "$offset": offset}).json()
            yield from page
            if len(page) < PAGE:
                return
            offset += PAGE

    def fetch(self, ctx, item):
        return item.data["row"]  # the feed row is the whole record


class TexasSalesTaxPermits(_Socrata):
    """config: {"counties": {"043": "tx-collin-county", ...}, "lookback_days": 30}
    County codes are the Comptroller's 3-digit alphabetical codes (Collin 043, Harris 101)."""
    source_id = "tx-salestax"
    dataset = "jrea-zgmq"
    order = "outlet_permit_issue_date DESC, taxpayer_number, outlet_number"

    def where(self, since):
        return (f"outlet_permit_issue_date >= '{since.isoformat()}' AND "
                + soql_in("outlet_county_code", self.config["counties"]))

    def discover(self, ctx):
        for row in self.rows(ctx):
            key = f"{row['taxpayer_number']}-{row['outlet_number']}"
            yield Item(key, {"row": row, "jurisdiction_id": self.config["counties"].get(row.get("outlet_county_code"))})

    def parse(self, ctx, item, row):
        rec = clean_salestax(row)
        yield Record("filings", item.key, {"kind": "sales_tax_permit", **rec},
                     jurisdiction_id=item.data["jurisdiction_id"], occurred_at=rec.get("outlet_permit_issue_date"))


class TexasTabcPending(_Socrata):
    """config: {"counties": {"Collin": "tx-collin-county", ...}, "lookback_days": 120}"""
    source_id = "tx-tabc"
    dataset = "mxm5-tdpj"
    order = "submission_date DESC, application_id"

    def where(self, since):
        return f"submission_date >= '{since.isoformat()}' AND " + soql_in("county", self.config["counties"])

    def discover(self, ctx):
        for row in self.rows(ctx):
            yield Item(str(row["application_id"]), {"row": row, "jurisdiction_id": self.config["counties"].get(row.get("county"))})

    def parse(self, ctx, item, row):
        rec = clean_tabc(row)
        yield Record("filings", f"app-{item.key}", {"kind": "tabc_pending_application", **rec},
                     jurisdiction_id=item.data["jurisdiction_id"], occurred_at=rec.get("submission_date"))
