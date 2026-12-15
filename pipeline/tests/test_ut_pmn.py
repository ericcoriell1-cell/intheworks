import json
import pathlib

from conftest import FIXTURES
from collectors.sources.ut_pmn import parse_bodies, parse_notice, parse_notice_list

CATALOG = json.loads((pathlib.Path(__file__).resolve().parent.parent / "config" / "sources.json").read_text())


def test_bodies_include_development_review_committee():
    bodies = {b["body_id"]: b["body_name"] for b in parse_bodies((FIXTURES / "pmn_bodies_294.html").read_text())}
    assert bodies[8517] == "Development Review Committee"
    assert bodies[531] == "Planning Commission"


def test_notice_list():
    notices = parse_notice_list((FIXTURES / "pmn_notices_531.html").read_text())
    assert notices and all(isinstance(n["notice_id"], int) for n in notices)


def test_notice_detail_and_attachments():
    rec = parse_notice((FIXTURES / "pmn_notice_1086329.html").read_text(), 1086329)
    assert rec["entity"] and rec["public_body"]
    assert rec["event_start"].endswith(("-06:00", "-07:00"))  # Mountain time, not naive
    assert rec["attachments"] and rec["attachments"][0]["file_id"].isdigit()


def test_catalog_has_terms_for_every_source_and_pmn_covers_six_jurisdictions():
    for s in CATALOG["sources"]:
        assert s["terms_note"], s["source_id"]
    pmn = next(s for s in CATALOG["sources"] if s["source_id"] == "ut-pmn")
    assert {e["jurisdiction_id"] for e in pmn["config"]["entities"]} == {
        "ut-lehi", "ut-saratoga-springs", "ut-eagle-mountain", "ut-american-fork", "ut-vineyard", "ut-utah-county"}
