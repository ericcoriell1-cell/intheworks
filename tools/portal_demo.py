"""Sample data for the Zoned portal's demo mode (public/zoned/app/demo.json, used by ?demo=brief|pro|team).

Built from the same public files as the free map, shaped like public.portal_projects() returns.
Applicant and contractor names and contacts here are labeled SAMPLES (sample:true): real ones come only from the database, reviewed.
Meetings are the real public schedule; the demo works out each project's next decision meeting from them.
Run after the weekly project refresh:  python3 tools/portal_demo.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
C = ROOT / "content"
NOT_COMMERCIAL = {"Housing", "School", "Church", "Road", "Zoning", "Annexation", "Public safety", "Public works", "Park", "Library", "Utility", "Government"}


def main():
    doc = json.loads((C / "lehi" / "projects.json").read_text())
    refs = json.loads((C / "registry" / "source_refs.json").read_text())["refs"]
    sites = {s["id"]: s for s in json.loads((C / "registry" / "sites.json").read_text())["sites"]}
    out = []
    for p in doc["projects"]:
        if not p.get("reviewed"):
            continue
        site = sites.get(p.get("site")) or {}
        q = {k: p.get(k) for k in ("id", "slug", "title", "city", "type", "status", "stage", "summary", "address",
                                   "decides", "location_note", "application_no", "first_seen", "last_seen", "geometry")}
        q["decider"] = doc.get("deciders", {}).get(p.get("decides"))
        q["parcels"] = [x["parcel_no"] for x in site.get("parcels", [])] or None
        q["milestones"] = [{k: m[k] for k in ("date", "kind", "label", "body") if m.get(k)} for m in p.get("milestones", [])] or None
        q["sources"] = sorted(({"label": r.get("label"), "url": r["url"], "date": r.get("last_seen")}
                               for r in refs if r["project"] == p["id"] and r.get("url")),
                              key=lambda r: r["date"] or "", reverse=True) or None
        out.append({k: v for k, v in q.items() if v is not None})
    out.sort(key=lambda p: p.get("last_seen") or "", reverse=True)
    n = 0
    for p in out:
        if p.get("status") in ("review", "approved", "building") and p.get("type") not in NOT_COMMERCIAL:
            n += 1
            p["parties"] = [
                {"role": "applicant", "name": f"Sample Development Co. {n}", "kind": "llc", "sample": True,
                 "contacts": [{"kind": "email", "value": f"sample-applicant-{n}@example.com", "label": "Business email", "verified": True},
                              {"kind": "phone", "value": f"(555) 010-{n:04d}", "label": "Office", "verified": True}]},
                {"role": "general_contractor", "name": f"Sample Builders {n}", "kind": "company", "sample": True,
                 "contacts": [{"kind": "phone", "value": f"(555) 011-{n:04d}", "label": "Office", "verified": True}]},
            ]
    meetings = json.loads((C / "lehi" / "meetings.json").read_text())
    path = ROOT / "public" / "zoned" / "app" / "demo.json"
    path.write_text(json.dumps({"note": "Sample data for the portal demo. Not live.", "meetings": meetings["meetings"], "projects": out}, ensure_ascii=False) + "\n")
    print(f"{path.relative_to(ROOT)}: {len(out)} projects")


if __name__ == "__main__":
    main()
