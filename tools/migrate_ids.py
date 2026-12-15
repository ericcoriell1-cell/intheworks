#!/usr/bin/env python3
"""One-time migration (Dec 15 2026): slug-keyed projects -> permanent IDs + sites + source refs.

Before: content/<corridor>/projects.json projects keyed by a readable slug in "id", with their
own "parcels" and "sources". After: "id" is a permanent P-xxxxxxxx, the slug moves to "slug"
(page URLs unchanged), parcels live on the site (content/registry/sites.json) and sources live in
content/registry/source_refs.json. Nothing is merged. Safe to re-run: it stops if already migrated.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry as R  # noqa: E402

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DEFAULT_DATE = "2026-12-15"
STATE = {"lehi": ("UT", "Utah"), "jeffersonville": ("IN", "Clark")}


def label_date(label):
    """'Planning commission staff report (Dec 10)' -> 2026-12-10. Undated -> None."""
    m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})(?:, (\d{4}))?", label)
    if not m:
        return None
    return f"{m.group(3) or 2026}-{MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"


def precision(p):
    g = p.get("geometry")
    if not g:
        return "none"
    if p.get("location_note"):
        return "approximate"
    if g["type"] in ("Polygon", "MultiPolygon"):
        return "parcel"
    if g["type"] == "LineString":
        return "route"
    return "point"


def main():
    reg = R.Registry()
    if any(p.get("slug") for p in reg.projects):
        sys.exit("Already migrated (projects have slugs).")
    from build import pin_for  # representative point, same as the map uses

    # which notices/files are cited by exactly one project -> item level
    cites = {}
    for p in reg.projects:
        for s in p["sources"]:
            cites.setdefault(R.source_from_url(s["url"])[:2], set()).add(p["id"])

    parcel_site = {}
    for corridor, data in reg.corridors.items():
        state, county = STATE[corridor]
        new = []
        for p in data["projects"]:
            dates = [d for d in (label_date(s["label"]) for s in p["sources"]) if d]
            first, last = (min(dates), max(dates)) if dates else (DEFAULT_DATE, DEFAULT_DATE)
            # site: reuse when a parcel is already on one (projects sharing land share a site)
            parcels = [x for x in p.get("parcels", [])]
            sid = next((parcel_site[R.norm_parcel(x)] for x in parcels if R.norm_parcel(x) in parcel_site), None)
            if not sid:
                sid = reg.mint("S")
                reg.sites.append({
                    "id": sid, "state": state, "county": county, "precision": precision(p),
                    "anchor_pt": pin_for(p["geometry"]) if p.get("geometry") else None,
                    "parcels": [], "note": p.get("location_note")})
            site = reg.site(sid)
            for x in parcels:
                k = R.norm_parcel(x)
                if k not in parcel_site:
                    entry = {"parcel_no": re.sub(r"(?i)^part of\s+", "", x), "first_seen": first}
                    if x.lower().startswith("part of"):
                        entry["partial"] = True
                    site["parcels"].append(entry)
                    parcel_site[k] = sid
            pid = reg.mint("P")
            q = {"id": pid, "slug": p["id"]}
            q.update({k: v for k, v in p.items() if k not in ("id", "parcels", "sources")})
            q.update({"site": sid, "cycle_key": f"seen:{first}", "application_no": None, "scope": "",
                      "first_seen": first, "last_seen": last, "reviewed": True})
            for s in p["sources"]:
                system, key, _ = R.source_from_url(s["url"])
                level = "item" if system == "utah-pmn-notice" and len(cites[(system, key)]) == 1 else "document"
                reg.refs.append({"system": system, "key": key, "level": level, "project": pid,
                                 "url": s["url"], "label": s["label"],
                                 "first_seen": label_date(s["label"]) or first,
                                 "last_seen": label_date(s["label"]) or last})
            reg.log("migrated", project=pid, slug=p["id"], site=sid)
            new.append(q)
        # several projects on one site with the same first-seen date: tell them apart by scope
        groups = {}
        for q in new:
            groups.setdefault((q["site"], q["cycle_key"]), []).append(q)
        for g in groups.values():
            if len(g) > 1:
                for q in g:
                    q["scope"] = q["title"]
        data["projects"] = new
        data["note"] = (data.get("note", "") + " id is the permanent project ID (never changes); slug is the page "
                        "name. Parcels, sources and geography live in content/registry/ (see README).").strip()
    errs = reg.validate()
    if errs:
        sys.exit("\n".join(errs))
    reg.save()
    print(f"Migrated {len(reg.projects)} projects onto {len(reg.sites)} sites with {len(reg.refs)} source refs.")


if __name__ == "__main__":
    main()
