#!/usr/bin/env python3
"""Tests for the project registry's matching rules.   python3 tools/test_registry.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry as R  # noqa: E402

SITES = [
    {"id": "S-AAAAAAA1", "state": "UT", "county": "Utah", "precision": "parcel", "anchor_pt": [-111.90, 40.36],
     "parcels": [{"parcel_no": "71:036:0003", "first_seen": "2026-12-08"}]},
    {"id": "S-AAAAAAA2", "state": "UT", "county": "Utah", "precision": "parcel", "anchor_pt": [-111.95, 40.40],
     "parcels": [{"parcel_no": "58:039:0042", "first_seen": "2026-12-08"}]},
    {"id": "S-AAAAAAA3", "state": "UT", "county": "Utah", "precision": "parcel", "anchor_pt": [-111.99, 40.30],
     "parcels": [{"parcel_no": "43:321:0009", "first_seen": "2010-01-01"}]},
]


def proj(pid, slug, title, site, cycle, status="review", scope="", app=None, city="Saratoga Springs"):
    return {"id": pid, "slug": slug, "title": title, "city": city, "type": "Retail", "status": status,
            "stage": "", "summary": "", "address": "", "decides": None, "geometry": None, "site": site,
            "cycle_key": cycle, "application_no": app, "scope": scope, "first_seen": "2026-12-08",
            "last_seen": "2026-12-08", "reviewed": True}


PROJECTS = [
    proj("P-AAAAAAA1", "atec", "ATEC West", "S-AAAAAAA1", "seen:2026-12-08", scope="ATEC West"),
    proj("P-AAAAAAA2", "emi-health", "EMI Health", "S-AAAAAAA1", "seen:2026-12-08", scope="EMI Health"),
    proj("P-AAAAAAA3", "west-lake-market", "West Lake Market shopping center", "S-AAAAAAA2",
         "app:saratoga-springs:PC-26-13", app="PC-26-13"),
    proj("P-AAAAAAA4", "old-mcdonalds", "McDonald's Jacobs Ranch", "S-AAAAAAA3", "seen:2010-01-01", status="done"),
]
REFS = [{"system": "utah-pmn-notice", "key": "1128313", "level": "item", "project": "P-AAAAAAA3",
         "url": "https://www.utah.gov/pmn/sitemap/notice/1128313.html", "label": "Notice",
         "first_seen": "2026-12-08", "last_seen": "2026-12-08"}]


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "lehi").mkdir()
        (root / "registry").mkdir()
        (root / "lehi" / "projects.json").write_text(json.dumps({"projects": json.loads(json.dumps(PROJECTS))}))
        for name, key, val in (("sites.json", "sites", SITES), ("source_refs.json", "refs", REFS),
                               ("aliases.json", "aliases", []), ("review.json", "items", [])):
            (root / "registry" / name).write_text(json.dumps({key: val}))
        self.root = root
        self.r = R.Registry(root)

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, **kw):
        base = {"source": {"system": "test", "key": kw.pop("key", "x1"), "level": "item"},
                "city": "Saratoga Springs", "date": "2027-01-05"}
        base.update(kw)
        return base

    def test_fixture_valid(self):
        self.assertEqual(self.r.validate(), [])

    def test_rule1_known_source_even_with_misread_values(self):
        it = self.item(key="1128313", name="Westlake Mkt", application_no="PC-26-18")
        it["source"]["system"] = "utah-pmn-notice"
        m = self.r.match(it)
        self.assertEqual((m["decision"], m["project"], m["rule"]), ("attach", "P-AAAAAAA3", 1))
        self.assertTrue(any(c["field"] == "application_no" for c in m["conflicts"]))

    def test_rule2_application_number(self):
        m = self.r.match(self.item(name="Something else", application_no="pc 26 13"))
        self.assertEqual((m["decision"], m["project"], m["rule"]), ("attach", "P-AAAAAAA3", 2))

    def test_corrected_value_still_matches_old_spelling(self):
        self.r.correct("P-AAAAAAA3", "application_no", "PC-26-31", "staff report p.2 shows 31")
        self.assertEqual(self.r.project("P-AAAAAAA3")["cycle_key"], "app:saratoga-springs:PC-26-31")
        for app in ("PC-26-31", "PC-26-13"):
            m = self.r.match(self.item(name="x", application_no=app))
            self.assertEqual((m["decision"], m["project"]), ("attach", "P-AAAAAAA3"), app)
        self.assertEqual(self.r.validate(), [])

    def test_rule3_single_open_project_on_site(self):
        m = self.r.match(self.item(name="West Lake Market", parcels=["580390042"]))
        self.assertEqual((m["decision"], m["project"], m["rule"]), ("attach", "P-AAAAAAA3", 3))

    def test_shared_site_goes_to_review(self):
        m = self.r.match(self.item(name="EMI Health clinic", parcels=["71:036:0003"]))
        self.assertEqual(m["decision"], "review")
        self.assertIn("P-AAAAAAA2", m["candidates"])

    def test_redevelopment_on_closed_site_is_new_project_same_site(self):
        res = self.r.ingest("lehi", [self.item(name="Chick-fil-A Jacobs Ranch", parcels=["43:321:0009"])])[0]
        self.assertEqual(res["decision"], "new")
        p = self.r.project(res["project"])
        self.assertEqual(p["site"], "S-AAAAAAA3")
        self.assertFalse(p["reviewed"])
        self.assertNotEqual(p["cycle_key"], "seen:2010-01-01")
        self.assertEqual(self.r.validate(), [])

    def test_same_name_different_building_number_is_not_a_match(self):
        self.assertFalse(R.names_agree("Jacobs Ranch Building 7", "Jacobs Ranch Building 8"))
        self.assertTrue(R.names_agree("West Lake Market", "West Lake Market shopping center"))

    def test_nearby_similar_name_goes_to_review(self):
        m = self.r.match(self.item(name="West Lake Market", point=[-111.9501, 40.4001]))
        self.assertEqual((m["decision"], m["rule"]), ("review", 4))

    def test_nothing_close_is_new_and_unreviewed(self):
        res = self.r.ingest("lehi", [self.item(name="Brand new gym", point=[-112.2, 40.2])])[0]
        self.assertEqual(res["decision"], "new")
        self.assertEqual(self.r.review[-1]["kind"], "new_project")

    def test_duplicate_composite_key_is_refused(self):
        self.r.corridors["lehi"]["projects"][1]["scope"] = "ATEC West"
        self.assertTrue(any("same site + cycle + scope" in e for e in self.r.validate()))

    def test_parcel_split_keeps_matching(self):
        s = self.r.site("S-AAAAAAA2")
        s["parcels"][0]["retired"] = "2027-02-01"
        s["parcels"].append({"parcel_no": "58:039:0101", "first_seen": "2027-02-01", "derived_from": "58:039:0042"})
        for parcel in ("58:039:0101", "58:039:0042"):
            m = self.r.match(self.item(name="West Lake Market", parcels=[parcel]))
            self.assertEqual(m.get("project"), "P-AAAAAAA3", parcel)

    def test_merge_leaves_alias_and_redirect_target(self):
        res = self.r.ingest("lehi", [self.item(key="dup", name="Westlake retail center", point=[-112.2, 40.2])])[0]
        dup = res["project"]
        self.r.merge("P-AAAAAAA3", dup, note="same project")
        self.assertIsNone(self.r.project(dup))
        self.assertEqual(self.r.resolve(dup)["id"], "P-AAAAAAA3")
        m = self.r.match(self.item(key="dup", name="anything"))
        self.assertEqual((m["decision"], m["project"]), ("attach", "P-AAAAAAA3"))
        self.assertEqual(self.r.validate(), [])

    def test_save_roundtrip_and_change_log(self):
        self.r.correct("P-AAAAAAA1", "title", "ATEC West campus", "city list Jan 5")
        self.r.save()
        r2 = R.Registry(self.root)
        self.assertEqual(r2.project("P-AAAAAAA1")["former"]["title"], ["ATEC West"])
        log = (self.root / "registry" / "changes.jsonl").read_text().strip().splitlines()
        self.assertEqual(json.loads(log[-1])["action"], "corrected")

    def test_org_links_need_evidence_and_only_reviewed_count(self):
        self.r.orgs += [{"id": "O-AAAAAAA1", "name": "West Lake Market LLC", "kind": "llc",
                         "registrations": [{"registry": "UT-DOC", "number": "1234567-0160"}]},
                        {"id": "O-AAAAAAA2", "name": "Big Developer Inc", "kind": "corporation"},
                        {"id": "O-AAAAAAA3", "name": "Big Holdings", "kind": "corporation"}]
        self.r.parties.append({"project": "P-AAAAAAA3", "org": "O-AAAAAAA1", "role": "applicant"})
        link = {"child": "O-AAAAAAA1", "parent": "O-AAAAAAA2", "relation": "manager", "confidence": 0.9,
                "reviewed": False, "evidence": []}
        self.r.org_links.append(link)
        self.assertTrue(any("needs evidence" in e for e in self.r.validate()))
        link["evidence"] = [{"kind": "registered_agent", "detail": "same manager on UT filing", "date": "2027-01-05"}]
        self.r.org_links.append({"child": "O-AAAAAAA2", "parent": "O-AAAAAAA3", "relation": "parent",
                                 "confidence": 1, "reviewed": True, "evidence": [{"kind": "filing"}]})
        self.assertEqual(self.r.validate(), [])
        self.assertEqual(self.r.parents("O-AAAAAAA1"), [])  # unreviewed link is only a suggestion
        link["reviewed"] = True
        self.assertEqual(self.r.parents("O-AAAAAAA1"), ["O-AAAAAAA2", "O-AAAAAAA3"])
        self.r.orgs[1]["registrations"] = [{"registry": "UT-DOC", "number": "1234567-0160"}]
        self.assertTrue(any("on two organizations" in e for e in self.r.validate()))


if __name__ == "__main__":
    unittest.main()
