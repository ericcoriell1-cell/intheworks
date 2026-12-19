import datetime as dt
import json

from conftest import FIXTURES
from collectors.sources import SOURCES
from collectors.sources.ut_events import AmericanForkEvents, VineyardEvents, occurred, parse_ical, parse_revize, parse_tp

START = dt.datetime(2026, 12, 19)
END = START + dt.timedelta(days=60)


def test_ical_fixture_parses_with_stable_uids():
    evs = parse_ical((FIXTURES / "ut_af_cat14.ics").read_bytes(), START, END, "Library Closures")
    assert evs and all(e["title"] and e["start"] and "@" in e["uid"] for e in evs)
    assert len({e["uid"] for e in evs}) == len(evs)           # one row per date, no duplicates
    assert all(e["categories"] for e in evs)


def test_eagle_mountain_ical():
    evs = parse_ical((FIXTURES / "ut_em.ics").read_bytes(), START, END)
    assert evs and all(e["start"] >= "2026-12-19" for e in evs)


def test_revize_keeps_selected_calendars_and_window():
    raw = json.loads((FIXTURES / "ut_vineyard.json").read_text())
    evs = parse_revize(raw, START, END, ["2", "3"])
    titles = {e["title"] for e in evs}
    assert "Test Rec Event" in titles and "Council meeting" not in titles
    assert next(e for e in evs if e["title"] == "Test Rec Event")["description"] == "Bring a friend"


def test_occurred_has_mountain_offset():
    assert occurred("2026-12-20T10:00").endswith("-07:00") and occurred("2026-12-20").startswith("2026-12-20T00:00")


def test_parse_tp_ignores_blocks_without_modal():
    assert parse_tp("<html><div class='js-filterable-event'></div></html>", START, END) == []


def test_records_from_a_source_object():
    src = AmericanForkEvents({"categories": [14], "category_names": {"14": "Library Closures"}})
    items = list(src.discover(None))
    assert items[0].key.endswith("catID=14&feed=calendar")
    recs = list(src.parse(None, items[0], (FIXTURES / "ut_af_cat14.ics").read_bytes()))
    assert recs and recs[0].table == "events" and recs[0].jurisdiction_id == "ut-american-fork"


def test_all_event_sources_registered():
    for sid in ("ut-events-saratoga-springs", "ut-events-american-fork", "ut-events-eagle-mountain",
                "ut-events-vineyard", "ut-events-thanksgiving-point"):
        assert sid in SOURCES


def test_saratoga_rap_rows():
    import json
    from collectors.sources.ut_saratoga_rap import SaratogaRapSheet, parse_rows, report_date
    fx = json.loads((FIXTURES / "ut_rap_tables.json").read_text())
    rows = parse_rows(fx["tables"])
    assert len(rows) > 30 and all(r["project"] and r["location"] and r["size"] and r["status"] for r in rows)
    assert rows[0]["project"].startswith("Amma") and rows[0]["size"] == "1,800 sq ft"   # size row below the project is re-attached
    assert rows[0]["section"].startswith("Commercial")
    assert report_date(fx["text"]) == "2026-12-15"
    assert SaratogaRapSheet.source_id == "ut-saratoga-rap"
