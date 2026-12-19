import datetime as dt
import json

from collectors import freshness as fr
from collectors.__main__ import catalog
from collectors.sources import SOURCES

NOW = dt.datetime(2026, 12, 19, 12, tzinfo=dt.timezone.utc)


def test_cron_gaps():
    assert fr.cron_max_gap_hours("0 11,20 * * *") == 15
    assert fr.cron_max_gap_hours("0 10 * * 1") == 168
    assert fr.cron_max_gap_hours("20 * * * *") == 1
    assert fr.cron_max_gap_hours("manual") is None


def test_every_catalog_schedule_parses():
    for s in catalog().values():
        if s["schedule"] not in (None, "manual"):
            assert fr.cron_max_gap_hours(s["schedule"]) > 0, s["source_id"]


def entry(sid, sched="0 11 * * *", status="active", method="scraper"):
    return {"source_id": sid, "schedule": sched, "status": status, "method": method}


def states(cat, runs, built):
    return {f.id: f.state for f in fr.check_runs(cat, runs, built, NOW)}


def test_run_states():
    ago = lambda h: NOW - dt.timedelta(hours=h)
    cat = [entry("a"), entry("b"), entry("c"), entry("d"), entry("e"), entry("f", "manual", method="manual"),
           entry("g", status="blocked")]
    runs = {"a": {"last_ok": ago(10), "last_status": "ok"},
            "b": {"last_ok": ago(100), "last_status": "ok"},
            "c": {"last_ok": ago(100), "last_status": "failed"},
            "e": {"last_ok": None, "last_status": "failed"}}
    got = states(cat, runs, {"a", "b", "c", "e", "g"})
    assert got == {"a": fr.OK, "b": fr.LATE, "c": fr.FAILING, "d": fr.NOT_BUILT, "e": fr.NEVER,
                   "f": fr.MANUAL, "g": fr.BLOCKED}


def test_not_built_is_not_a_problem_but_is_counted():
    f = fr.check_runs([entry("x")], {}, set(), NOW)
    assert fr.summarize(f)["problems"] == 0 and fr.summarize(f)["counts"] == {fr.NOT_BUILT: 1}


def test_content_rules(tmp_path):
    (tmp_path / "lehi").mkdir()
    today = dt.date(2026, 12, 19)

    def put(name, key, items, updated):
        (tmp_path / "lehi" / name).write_text(json.dumps({"updated": updated, key: items}))

    put("meetings.json", "meetings", [{"date": "2026-12-22"}], "2026-12-16")
    put("events.json", "events", [{"start": "2026-12-20T10:00"}], "2026-12-01")      # old stamp
    put("projects.json", "projects", [], "2026-12-19")
    got = {f.id: f for f in fr.check_content(tmp_path, today)}
    assert got["lehi/meetings.json"].state == fr.OK
    assert got["lehi/events.json"].state == fr.STALE and "days old" in got["lehi/events.json"].detail
    assert got["lehi/projects.json"].state == fr.OK
    put("meetings.json", "meetings", [{"date": "2027-03-01"}], "2026-12-19")
    assert fr.check_content(tmp_path, today)[0].state == fr.STALE


def test_live_content_dir_parses():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "content"
    assert {f.id for f in fr.check_content(root, dt.date(2026, 12, 19))} == set(fr.CONTENT_RULES)
