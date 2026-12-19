import datetime as dt
import export_content as x

TODAY = dt.date(2026, 12, 19)


def test_body_names():
    assert x.body_name("City Council") == "City Council"
    assert x.body_name("Planning Commission") == "Planning Commission"
    assert x.body_name("City Council Work Session") is None
    assert x.body_name("Development Review Committee") is None


def test_meetings_overlay_keeps_editorial_and_adds_posted():
    existing = {"updated": "2026-12-16", "note": "n", "meetings": [
        {"date": "2026-12-10", "time": "6 PM", "city": "Lehi", "body": "City Council", "confirmed": True},
        {"date": "2027-01-05", "time": "6 PM", "city": "Saratoga Springs", "body": "City Council", "confirmed": False,
         "highlights": "keep me", "projects": ["P-1"]}]}
    notices = [
        {"entity": "Saratoga Springs", "public_body": "City Council", "event_start": "2027-01-05T18:30:00-07:00",
         "url": "https://www.utah.gov/pmn/sitemap/notice/1.html"},
        {"entity": "Vineyard", "public_body": "City Council", "event_start": "2027-01-12T18:00:00-07:00",
         "url": "https://www.utah.gov/pmn/sitemap/notice/2.html"},
        {"entity": "Lehi", "public_body": "Development Review Committee", "event_start": "2027-01-05T10:00:00-07:00", "url": "u"}]
    out = x.merge_meetings(existing, notices, TODAY)
    assert out["updated"] == "2026-12-19"
    assert [m["date"] for m in out["meetings"]] == ["2027-01-05", "2027-01-12"]    # past dropped, DRC ignored
    ss = out["meetings"][0]
    assert ss["time"] == "6:30 PM" and ss["confirmed"] and ss["agenda"].endswith("1.html")
    assert ss["highlights"] == "keep me" and ss["projects"] == ["P-1"]
    assert out["meetings"][1]["city"] == "Vineyard"


def test_events_refuse_to_wipe_on_thin_data():
    row = {"uid": "a@2026-12-20T10:00", "source": "S", "city": "Lehi", "title": "T", "start": "2026-12-20T10:00",
           "end": None, "all_day": False, "location": None, "description": None, "url": None, "categories": []}
    assert x.build_events([row], TODAY, "n") is None
    rows = [{**row, "uid": f"{i}@2026-12-20T10:00", "title": f"T{i}"} for i in range(12)]
    out = x.build_events(rows, TODAY, "n")
    assert len(out["events"]) == 12 and out["events"][0]["id"].startswith("ev-")
