#!/usr/bin/env python3
"""Move the registry between the repo's JSON files and Supabase, losslessly.

  python3 tools/supabase_sync.py load            repo JSON -> database (replaces registry rows, one transaction)
  python3 tools/supabase_sync.py export [--out content]   database -> the same JSON files build.py reads
  python3 tools/supabase_sync.py verify          load, export to a temp folder, and compare with the repo

DATABASE_URL must be an admin connection (Claude's admin role or the Supabase owner).
`verify` is the migration gate: it must report zero differences before the database becomes
the source of truth. After cutover, `export` (run by the scheduled GitHub Action) is the only
writer of content/registry/*.json and content/<corridor>/projects.json.
"""
import argparse
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"

REGISTRY_FILES = {  # file -> top-level key
    "sites.json": "sites", "source_refs.json": "refs", "aliases.json": "aliases", "review.json": "items",
    "organizations.json": "organizations", "project_parties.json": "parties",
    "org_relationships.json": "relationships",
}
PROJECT_COLS = {"id": "project_id", "slug": "slug", "title": "title", "city": "city", "type": "type", "status": "status",
                "stage": "stage", "summary": "summary", "address": "address", "decides": "decides",
                "location_note": "location_note", "first_issue": "first_issue", "site": "site_id",
                "cycle_key": "cycle_key", "application_no": "application_no", "scope": "scope",
                "first_seen": "first_seen", "last_seen": "last_seen", "reviewed": "reviewed"}
CORRIDOR_FILES = ("meetings", "sponsors")  # hand-edited content kept whole


def connect():
    import psycopg
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)  # load() runs in its own transaction
    conn.execute("set search_path = public, extensions")  # PostGIS functions, wherever it is installed
    return conn


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def J(v):
    from psycopg.types.json import Jsonb
    return Jsonb(v)


def JS(v):
    """For json (not jsonb) columns, which keep key order so exports match the files byte for byte."""
    from psycopg.types.json import Json
    return Json(v)


def load(conn, content=CONTENT):
    reg = content / "registry"
    data = {f: read_json(reg / f)[k] if (reg / f).exists() else [] for f, k in REGISTRY_FILES.items()}
    corridors = {f.parent.name: read_json(f) for f in sorted(content.glob("*/projects.json"))}
    with conn.transaction():
        for t in ("milestones", "project_sites", "source_refs", "project_aliases", "project_parties", "org_relationships",
                  "org_registrations", "organizations", "review_queue", "project_changes", "projects", "site_parcels",
                  "sites", "geographies", "corridor_files"):
            conn.execute(f"delete from registry.{t}")
        geo = read_json(reg / "geographies.json")
        conn.execute("insert into registry.corridor_files (corridor, file, data) values ('_registry', 'geographies.meta', %s)",
                     (JS({k: v for k, v in geo.items() if k != "geographies"}),))
        with conn.cursor() as cur:
            cur.executemany("insert into registry.geographies (geo_key, type, geoid, name, data) values (%s, %s, %s, %s, %s)",
                            [(k, v.get("type"), v.get("geoid"), v.get("name"), JS(v)) for k, v in geo["geographies"].items()])
        for i, s in enumerate(data["sites.json"]):
            pt = s.get("anchor_pt")
            conn.execute(
                """insert into registry.sites (site_id, state, county, precision, anchor_pt, note, geo, ord)
                   values (%s, %s, %s, %s, case when %s::float8 is null then null
                           else st_setsrid(st_makepoint(%s, %s), 4326) end, %s, %s, %s)""",
                (s["id"], s.get("state"), s.get("county"), s.get("precision"), pt and pt[0], pt and pt[0], pt and pt[1],
                 s.get("note"), JS(s["geo"]) if "geo" in s else None, i))
            for j, p in enumerate(s.get("parcels", [])):
                extra = {k: v for k, v in p.items() if k not in ("parcel_no", "first_seen", "partial")}
                if extra:
                    raise SystemExit(f"site {s['id']}: parcel fields without a column: {sorted(extra)}")
                conn.execute("""insert into registry.site_parcels (site_id, county, parcel_no, first_seen, partial, ord)
                                values (%s, %s, %s, %s, %s, %s)""",
                             (s["id"], s.get("county") or "", p["parcel_no"], p["first_seen"], p.get("partial"), j))
            unknown = set(s) - {"id", "state", "county", "precision", "anchor_pt", "parcels", "note", "geo"}
            if unknown:
                raise SystemExit(f"site {s['id']}: fields without a column: {sorted(unknown)}")
        for corridor, doc in corridors.items():
            meta = {k: v for k, v in doc.items() if k != "projects"}
            conn.execute("insert into registry.corridor_files (corridor, file, data) values (%s, 'projects.meta', %s)",
                         (corridor, JS(meta)))
            for i, p in enumerate(doc["projects"]):
                cols = {c: p.get(k) for k, c in PROJECT_COLS.items()}
                extra = {k: v for k, v in p.items() if k not in PROJECT_COLS and k not in ("geometry", "milestones")}
                site_pt = None
                if p.get("site"):
                    site_pt = next((s.get("anchor_pt") for s in data["sites.json"] if s["id"] == p["site"]), None)
                g = p.get("geometry")
                # the project's own shape only when it is not just its site's pin
                own = None if (g is None or (g["type"] == "Point" and g["coordinates"] == site_pt)) else g
                extra["_order"] = list(p)  # the file's key order, so exports diff cleanly
                absent = [k for k in PROJECT_COLS if k not in p]
                if absent:
                    extra["_absent"] = absent  # keys the file leaves out (as opposed to null), so export matches
                if g is None and site_pt is not None:
                    extra["_geometry_null"] = True  # listed, "not on the map yet", even though the site has a pin
                conn.execute(
                    f"""insert into registry.projects (corridor, {', '.join(cols)}, geom, extra, ord)
                        values (%s, {', '.join(['%s'] * len(cols))},
                                case when %s::text is null then null
                                     else st_setsrid(st_geomfromgeojson(%s), 4326) end, %s, %s)""",
                    (corridor, *[v if v is not None or c != "scope" else "" for c, v in cols.items()],
                     own and json.dumps(own), own and json.dumps(own), J(extra), i))
                if p.get("site"):
                    conn.execute("insert into registry.project_sites values (%s, %s) on conflict do nothing", (p["id"], p["site"]))
                for j, m in enumerate(p.get("milestones", [])):
                    conn.execute("""insert into registry.milestones (project_id, date, kind, label, body, extra, ord)
                                    values (%s, %s, %s, %s, %s, %s, %s)""",
                                 (p["id"], m["date"], m["kind"], m["label"], m.get("body"),
                                  J({k: v for k, v in m.items() if k not in ("date", "kind", "label", "body")}), j))
            for name in CORRIDOR_FILES:
                f = content / corridor / f"{name}.json"
                if f.exists():
                    conn.execute("insert into registry.corridor_files (corridor, file, data, raw_text) values (%s, %s, %s, %s)",
                                 (corridor, name, JS(read_json(f)), f.read_text(encoding="utf-8")))
        for i, r in enumerate(data["source_refs.json"]):
            conn.execute("""insert into registry.source_refs (source_system, source_key, project_id, level, url, label,
                            first_seen, last_seen, ord) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                         (r["system"], r["key"], r["project"], r.get("level"), r.get("url"), r.get("label"),
                          r.get("first_seen"), r.get("last_seen"), i))
        for i, a in enumerate(data["aliases.json"]):
            conn.execute("""insert into registry.project_aliases (alias, kind, corridor, project_id, created, note, ord)
                            values (%s, %s, %s, %s, %s, %s, %s)""",
                         (a["alias"], a["kind"], a.get("corridor") or "", a["project"], a.get("created"), a.get("note"), i))
        for i, x in enumerate(data["review.json"]):
            # registry.py writes "resolved:<action>" (attach / new / dismiss); the table keeps the
            # plain state plus the action in resolution. data holds the item as written, so export
            # still round-trips byte for byte.
            st, _, action = (x.get("status") or "open").partition(":")
            if st == "resolved" and action == "dismiss":
                st = "dismissed"
            conn.execute("""insert into registry.review_queue (review_id, created, status, kind, data, ord, resolution)
                            values (%s, %s, %s, %s, %s, %s, %s)""",
                         (x["id"], x.get("created"), st, x["kind"], J(x), i,
                          J({"action": action, "on": x.get("resolved")}) if action else None))
        for i, o in enumerate(data["organizations.json"]):
            conn.execute("insert into registry.organizations (org_id, name, kind, data, ord) values (%s, %s, %s, %s, %s)",
                         (o["id"], o["name"], o.get("kind", "unknown"), J(o), i))
            for reg_ in o.get("registrations", []):
                conn.execute("insert into registry.org_registrations values (%s, %s, %s)", (reg_["registry"], reg_["number"], o["id"]))
        for i, x in enumerate(data["project_parties.json"]):
            conn.execute("""insert into registry.project_parties (project_id, org_id, role, evidence, data, ord)
                            values (%s, %s, %s, %s, %s, %s)""", (x["project"], x["org"], x["role"], x.get("evidence"), J(x), i))
        for i, x in enumerate(data["org_relationships.json"]):
            conn.execute("""insert into registry.org_relationships (child, parent, kind, evidence, confidence, reviewed, data, ord)
                            values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                         (x["child"], x["parent"], x["relation"], x["evidence"], x["confidence"], x["reviewed"], J(x), i))
        changes = reg / "changes.jsonl"
        if changes.exists():
            with conn.cursor() as cur:
                cur.executemany("insert into registry.project_changes (at, action, project_id, data) values (%s, %s, %s, %s)",
                                [(e["at"], e["action"], e.get("project"), JS(e))
                                 for e in map(json.loads, filter(None, changes.read_text(encoding="utf-8").splitlines()))])


def export(conn, out=CONTENT):
    reg = out / "registry"
    reg.mkdir(parents=True, exist_ok=True)

    def write(path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    sites = []
    for sid, state, county, prec, lon, lat, note, geo in conn.execute(
            """select site_id, state, county, precision, st_x(anchor_pt), st_y(anchor_pt), note, geo
               from registry.sites order by ord, site_id"""):
        parcels = [{k: v for k, v in (("parcel_no", pn), ("first_seen", fs.isoformat()), ("partial", part)) if v is not None}
                   for pn, fs, part in conn.execute(
                       "select parcel_no, first_seen, partial from registry.site_parcels where site_id = %s order by ord", (sid,))]
        s = {"id": sid, "state": state, "county": county, "precision": prec,
             "anchor_pt": [lon, lat] if lon is not None else None, "parcels": parcels, "note": note, "geo": geo}
        sites.append({k: v for k, v in s.items() if v is not None or k in ("anchor_pt", "note")})
    write(reg / "sites.json", {"sites": sites})
    refs = [{k: v for k, v in r.items() if v is not None} for r in (
        {"system": a, "key": b, "level": c, "project": d, "url": e, "label": f,
         "first_seen": g and g.isoformat(), "last_seen": h and h.isoformat()}
        for a, b, c, d, e, f, g, h in conn.execute(
            """select source_system, source_key, level, project_id, url, label, first_seen, last_seen
               from registry.source_refs order by ord, source_system, source_key"""))]
    write(reg / "source_refs.json", {"refs": refs})
    write(reg / "aliases.json", {"aliases": [{k: v for k, v in {"alias": a, "kind": b, "corridor": c or None, "project": d,
                                              "created": e and e.isoformat(), "note": f}.items() if v is not None}
                                             for a, b, c, d, e, f in conn.execute(
        "select alias, kind, corridor, project_id, created, note from registry.project_aliases order by ord")]})
    write(reg / "review.json", {"items": [d for (d,) in conn.execute("select data from registry.review_queue order by ord")]})
    write(reg / "organizations.json", {"organizations": [d for (d,) in conn.execute("select data from registry.organizations order by ord")]})
    write(reg / "project_parties.json", {"parties": [d for (d,) in conn.execute("select data from registry.project_parties order by ord")]})
    write(reg / "org_relationships.json", {"relationships": [d for (d,) in conn.execute("select data from registry.org_relationships order by ord")]})
    (geo_meta,) = conn.execute("select data from registry.corridor_files where corridor = '_registry' and file = 'geographies.meta'").fetchone()
    write(reg / "geographies.json", {**geo_meta, "geographies": {k: d for k, d in conn.execute(
        "select geo_key, data from registry.geographies order by geo_key")}})
    with open(reg / "changes.jsonl", "w", encoding="utf-8") as fh:
        for (d,) in conn.execute("select data from registry.project_changes order by id"):
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    for corridor, meta in conn.execute(
            "select corridor, data from registry.corridor_files where file = 'projects.meta' order by corridor").fetchall():
        projects = []
        for row in conn.execute(
                f"""select {', '.join(PROJECT_COLS.values())}, st_asgeojson(p.geom, 15)::jsonb,
                           st_asgeojson(s.anchor_pt, 15)::jsonb, p.extra
                    from registry.projects p left join registry.sites s using (site_id)
                    where corridor = %s order by p.ord, project_id""", (corridor,)).fetchall():
            *vals, own, pin, extra = row
            extra = dict(extra)
            order = extra.pop("_order", None)
            absent = set(extra.pop("_absent", []))
            p = {}
            for k, v in zip(PROJECT_COLS, vals):
                if k not in absent:
                    p[k] = v.isoformat() if hasattr(v, "isoformat") else v
            geometry = None if extra.pop("_geometry_null", False) else (own or pin)
            p["geometry"] = geometry
            p.update(extra)
            ms = [{**{k: v for k, v in (("date", d.isoformat()), ("kind", k_), ("label", l), ("body", b)) if v is not None}, **x}
                  for d, k_, l, b, x in conn.execute(
                      "select date, kind, label, body, extra from registry.milestones where project_id = %s order by ord", (p["id"],))]
            if ms:
                p["milestones"] = ms
            if order:
                p = {**{k: p[k] for k in order if k in p}, **{k: v for k, v in p.items() if k not in order}}
            projects.append(p)
        write(out / corridor / "projects.json", {**meta, "projects": projects})
        for name, d, raw in conn.execute(
                "select file, data, raw_text from registry.corridor_files where corridor = %s and file <> 'projects.meta'",
                (corridor,)).fetchall():
            if raw is not None and json.loads(raw) == d:
                (out / corridor / f"{name}.json").write_text(raw, encoding="utf-8")  # unchanged: keep hand formatting
            else:
                write(out / corridor / f"{name}.json", d)


def normalize(obj):
    """Compare JSON by content: key order inside objects does not matter; list order does."""
    if isinstance(obj, dict):
        return {k: normalize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [normalize(v) for v in obj]
    if isinstance(obj, float):
        return round(obj, 9)
    return obj


def diff(a, b, path="$", out=None, limit=20):
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: {'missing in export' if k not in b else 'extra in export'}")
            else:
                diff(a[k], b[k], f"{path}.{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out, limit)
    elif normalize(a) != normalize(b):
        out.append(f"{path}: repo={json.dumps(a)[:120]} export={json.dumps(b)[:120]}")
    return out


def verify(conn):
    load(conn)
    with tempfile.TemporaryDirectory() as td:
        export(conn, pathlib.Path(td))
        files = sorted(p.relative_to(CONTENT) for p in CONTENT.glob("registry/*.json")) + \
            sorted(p.relative_to(CONTENT) for p in CONTENT.glob("*/projects.json")) + \
            sorted(p.relative_to(CONTENT) for n in CORRIDOR_FILES for p in CONTENT.glob(f"*/{n}.json"))
        problems = 0
        for rel in files:
            got = pathlib.Path(td) / rel
            if not got.exists():
                print(f"MISSING {rel}")
                problems += 1
                continue
            d = diff(read_json(CONTENT / rel), read_json(got))
            print(f"{'OK  ' if not d else 'DIFF'} {rel}" + "".join(f"\n       {x}" for x in d))
            problems += bool(d)
        a = (CONTENT / "registry" / "changes.jsonl").read_text(encoding="utf-8").splitlines()
        b = (pathlib.Path(td) / "registry" / "changes.jsonl").read_text(encoding="utf-8").splitlines()
        same = [json.loads(x) for x in a if x] == [json.loads(x) for x in b if x]
        print(f"{'OK  ' if same else 'DIFF'} registry/changes.jsonl")
        problems += not same
        counts = conn.execute("""select (select count(*) from registry.projects), (select count(*) from registry.sites),
                                        (select count(*) from registry.source_refs), (select count(*) from registry.geographies)""").fetchone()
        print("rows: projects=%d sites=%d source_refs=%d geographies=%d" % counts)
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["load", "export", "verify"])
    ap.add_argument("--out", default=str(CONTENT))
    a = ap.parse_args()
    with connect() as conn:
        if a.cmd == "load":
            load(conn)
        elif a.cmd == "export":
            export(conn, pathlib.Path(a.out))
        else:
            sys.exit(1 if verify(conn) else 0)


if __name__ == "__main__":
    main()
