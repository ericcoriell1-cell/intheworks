import datetime as dt
import json
import pathlib

from conftest import FIXTURES
from collectors.base import Item
from collectors.sources.tx_open_data import (TexasSalesTaxPermits, TexasTabcPending, clean_salestax, clean_tabc,
                                             soql_in)
from collectors.sources.tx_tabs import TexasTabs, parse_project, search_form

CATALOG = {s["source_id"]: s for s in json.loads(
    (pathlib.Path(__file__).resolve().parent.parent / "config" / "sources.json").read_text())["sources"]}
PROJECT_HTML = (FIXTURES / "tx_tabs_project_TABS2027008138.html").read_text()


def test_tabs_project_fields():
    rec = parse_project(PROJECT_HTML, "TABS2027008138")
    assert rec["registration_date"] == "2026-12-15"
    assert rec["estimated_cost"] == 3500000.0
    assert rec["square_feet"] == 10378
    assert rec["start_date"] == "2027-02-01" and rec["completion_date"] == "2027-10-31"
    assert rec["type_of_work"] == "New Construction"
    assert rec["owner_name"].startswith("RADIANT ROOTS")
    assert rec["design_firm_name"] == "Heights Venture Architects, LLP"
    assert rec["city"] == "Royse City" and rec["zip"] == "75189" and rec["county"] == "Collin"


def test_tabs_never_keeps_people_or_phones():
    blob = json.dumps(parse_project(PROJECT_HTML, "TABS2027008138"))
    assert "Pat Example" not in blob and "SAM EXAMPLE" not in blob
    assert "555" not in blob and "THROWBRIDGE" not in blob  # owner phone + street address dropped


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeHttp:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def post(self, url, data):
        self.calls.append(data)
        return FakeResp(self.pages.pop(0))

    def get(self, url, **params):
        self.calls.append(params)
        return FakeResp(self.pages.pop(0))


class Ctx:
    def __init__(self, http):
        self.http = http


def test_tabs_discover_pages_by_county():
    page = json.loads((FIXTURES / "tx_tabs_search.json").read_text())
    http = FakeHttp([{**page, "recordsFiltered": 3}])
    src = TexasTabs({"counties": [{"tabs_county": 2043, "jurisdiction_id": "tx-collin-county"}]})
    items = list(src.discover(Ctx(http)))
    assert [i.key for i in items] == [r["ProjectNumber"] for r in page["data"]]
    assert http.calls[0]["LocationCounty"] == "2043" and http.calls[0]["length"] == "100"
    rec = next(src.parse(None, items[0], PROJECT_HTML))
    assert rec.table == "permits" and rec.jurisdiction_id == "tx-collin-county"


def test_search_form_date_format():
    assert search_form(2101, dt.date(2026, 12, 1), 0)["RegistrationDateBegin"] == "12/01/2026"


def test_salestax_privacy_and_keys():
    rows = json.loads((FIXTURES / "tx_salestax_sample.json").read_text())
    for row in rows:
        r = clean_salestax(row)
        assert "taxpayer_address" not in r and "taxpayer_zip_code" not in r
        if row["taxpayer_organization_type"] == "IS":
            assert "taxpayer_name" not in r and "outlet_address" not in r
            assert r["outlet_name"] and r["outlet_naics_code"]
    src = TexasSalesTaxPermits(CATALOG["tx-salestax"]["config"])
    items = list(src.discover(Ctx(FakeHttp([rows]))))
    assert items[0].key == f"{rows[0]['taxpayer_number']}-{rows[0]['outlet_number']}"
    assert items[0].data["jurisdiction_id"] == "tx-collin-county"
    rec = next(src.parse(None, items[0], src.fetch(None, items[0])))
    assert rec.table == "filings" and rec.data["kind"] == "sales_tax_permit"


def test_tabc_drops_phone():
    rows = json.loads((FIXTURES / "tx_tabc_pending_sample.json").read_text())
    assert all("phone" not in clean_tabc(r) for r in rows)
    src = TexasTabcPending(CATALOG["tx-tabc"]["config"])
    items = list(src.discover(Ctx(FakeHttp([rows]))))
    assert {i.data["jurisdiction_id"] for i in items} <= {"tx-collin-county", "tx-fort-bend-county"}


def test_soql_quotes():
    assert soql_in("county", ["Fort Bend", "O'Brien"]) == "county in('Fort Bend','O''Brien')"


def test_tx_catalog_covers_the_seven_counties():
    want = {"tx-collin-county", "tx-denton-county", "tx-tarrant-county", "tx-harris-county",
            "tx-fort-bend-county", "tx-waller-county", "tx-williamson-county"}
    for sid in ("tx-tabs", "tx-salestax", "tx-tabc"):
        assert set(CATALOG[sid]["jurisdictions"]) == want
