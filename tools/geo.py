#!/usr/bin/env python3
"""Tag every site with official Census geography, so any area rolls up exactly.

Each site gets a "geo" block, assigned by point-in-polygon from the site's own point (not from
the city name a source printed):
    state (FIPS, 2 digits)      county (5)        cousub (10, county subdivision: township/CCD)
    place (7, incorporated city/town, null if unincorporated)   cdp (7, census-designated place)
    cbsa (5, metro or micro area) + cbsa_kind      csa (3, combined area)
    zcta (5, ZIP code area)     tract (11)
    method: "point" (from the site's point) or "city-label" (no point yet: the reported city's
            own internal point; zcta and tract left empty)
    as_of: date of the lookup; source: Census TIGERweb "Current" boundaries.

The city a source names stays on the project as "city" (the jurisdiction handling it). When it
disagrees with the Census place (annexation, unincorporated land, boundary not yet updated), a
"jurisdiction_mismatch" item goes on the review list.

content/registry/geographies.json is the lookup table: names and parents for every state, county,
place, county subdivision, CBSA and CSA we have touched, so "everything in the Provo-Orem-Lehi
metro" is a join: sites where geo.cbsa = 39340 (CBSAs are made of whole counties, so county ->
cbsa is exact).

Usage (repo root):
  python3 tools/geo.py            # tag sites that have no geo yet, or whose point changed
  python3 tools/geo.py --refresh  # re-tag every site (e.g. once a year after Census updates)
  python3 tools/geo.py rollup cbsa 39340   # list projects in an area (any level)
  python3 tools/geo.py load-delineation    # every US county -> metro/CSA (Census list1, 2023)
  python3 tools/geo.py check               # every site tagged, county/metro consistent
"""
import argparse
import concurrent.futures as cf
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry as R  # noqa: E402

BASE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Current/MapServer"
LAYERS = {"state": 80, "county": 82, "cousub": 22, "place": 28, "cdp": 30,
          "metro": 93, "micro": 91, "csa": 97, "zcta": 2, "tract": 8}
FIPS = {"UT": "49", "IN": "18", "KY": "21", "TX": "48"}
GEOFILE = R.REG / "geographies.json"


def query(layer, where=None, point=None):
    q = {"outFields": "*", "returnGeometry": "false", "f": "json"}
    if point:
        q.update(geometry=f"{point[0]},{point[1]}", geometryType="esriGeometryPoint", inSR="4326",
                 spatialRel="esriSpatialRelIntersects")
    if where:
        q["where"] = where
    url = f"{BASE}/{LAYERS[layer]}/query?" + urllib.parse.urlencode(q)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                d = json.load(r)
            if "error" in d:
                raise RuntimeError(d["error"])
            return [f["attributes"] for f in d.get("features", [])]
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def lookup_point(pt):
    with cf.ThreadPoolExecutor(5) as ex:
        res = dict(zip(LAYERS, ex.map(lambda l: query(l, point=pt), LAYERS)))
    one = lambda k: res[k][0] if res[k] else None  # noqa: E731
    return {k: one(k) for k in LAYERS}


def city_point(city, state):
    """Internal point of the incorporated place a source names (fallback for sites with no point)."""
    name = city.replace("'", "''")
    rows = query("place", where=f"BASENAME='{name}' AND STATE='{FIPS[state]}'")
    if len(rows) != 1:
        return None
    return [float(rows[0]["INTPTLON"]), float(rows[0]["INTPTLAT"])]


def build_geo(hit, method, as_of):
    g = lambda k, f="GEOID": hit[k][f] if hit.get(k) else None  # noqa: E731
    cbsa = hit.get("metro") or hit.get("micro")
    geo = {"state": g("state"), "county": g("county"), "cousub": g("cousub"), "place": g("place"),
           "cdp": g("cdp"), "cbsa": cbsa["GEOID"] if cbsa else None,
           "cbsa_kind": ("metro" if hit.get("metro") else "micro") if cbsa else None,
           "csa": g("csa"), "zcta": g("zcta"), "tract": g("tract"),
           "method": method, "as_of": as_of, "source": "Census TIGERweb Current"}
    if method != "point":
        geo["zcta"] = geo["tract"] = None
    return geo


def remember(table, hit, geo):
    """Add names + parents to the lookup table (geographies.json)."""
    def put(kind, attrs, **parents):
        if not attrs:
            return
        key = f"{kind}:{attrs['GEOID']}"
        e = table.setdefault(key, {"type": kind, "geoid": attrs["GEOID"], "name": attrs["NAME"]})
        for k, v in parents.items():
            if v is None:
                continue
            if k == "counties":
                e.setdefault("counties", [])
                if v not in e["counties"]:
                    e["counties"].append(v)
            else:
                e[k] = v
    put("state", hit.get("state"))
    put("county", hit.get("county"), state=geo["state"], cbsa=geo["cbsa"])
    put("cousub", hit.get("cousub"), county=geo["county"],
        functional=(hit["cousub"] or {}).get("FUNCSTAT") == "A" if hit.get("cousub") else None)
    put("place", hit.get("place"), state=geo["state"], counties=geo["county"])
    put("cdp", hit.get("cdp"), state=geo["state"], counties=geo["county"])
    cb = hit.get("metro") or hit.get("micro")
    put("cbsa", cb, cbsa_kind=geo["cbsa_kind"], csa=geo["csa"])
    put("csa", hit.get("csa"))


def place_name(table, geo):
    for k in ("place", "cdp", "cousub"):
        if geo.get(k):
            n = table.get(f"{k}:{geo[k]}", {}).get("name", "")
            return n, k
    return "", None


def tag(refresh=False):
    reg = R.Registry()
    table = json.loads(GEOFILE.read_text())["geographies"] if GEOFILE.exists() else {}
    as_of = R.today()
    done = 0
    for s in reg.sites:
        pt, method = s.get("anchor_pt"), "point"
        if s.get("geo") and not refresh and s["geo"].get("method") == "point" and s["geo"].get("pt") == pt:
            continue
        if s.get("geo") and not refresh and not pt:
            continue
        if not pt:
            owners = [p for p in reg.projects if s["id"] in reg.project_sites(p)]
            pt = city_point(owners[0]["city"], s["state"]) if owners else None
            method = "city-label"
            if not pt:
                print(f"{s['id']}: no point and no matching city; left untagged")
                continue
        hit = lookup_point(pt)
        geo = build_geo(hit, method, as_of)
        if method == "point":
            geo["pt"] = pt
        s["geo"] = geo
        remember(table, hit, geo)
        done += 1
    # jurisdiction check: the city a source names vs the Census place the land is in
    open_keys = {(x["project"], x["kind"]) for x in reg.review if x["status"] == "open"}
    for p in reg.projects:
        s = reg.site(p["site"])
        geo = (s or {}).get("geo")
        if not geo or geo["method"] != "point":
            continue
        name, kind = place_name(table, geo)
        if kind == "place" and name.lower().startswith(p["city"].lower()):
            continue
        if (p["id"], "jurisdiction_mismatch") in open_keys:
            continue
        reg.add_review("jurisdiction_mismatch", {"name": p["title"], "city": p["city"]},
                       {"reason": f"source says {p['city']}; Census puts the point in "
                                  f"{name or 'no incorporated place'}"
                                  f"{'' if kind == 'place' else ' (unincorporated)'}"}, project=p["id"])
    GEOFILE.write_text(json.dumps({"source": "Census TIGERweb Current (tigerWMS_Current)",
                                   "geographies": dict(sorted(table.items()))},
                                  ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    reg.log("geo_tagged", sites=done, as_of=as_of)
    reg.save()
    print(f"Tagged {done} sites. Lookup table has {len(table)} geographies.")


DELINEATION = ("https://www2.census.gov/programs-surveys/metro-micro/geographies/reference-files/"
               "2023/delineation-files/list1_2023.xlsx")


def load_delineation():
    """Every US county -> its CBSA (metro/micro) and CSA, from the Census delineation file (July 2023,
    the vintage TIGERweb Current uses). Makes "all counties in a metro" complete, not just the ones
    we have projects in."""
    import io
    import openpyxl
    with urllib.request.urlopen(DELINEATION, timeout=120) as r:
        wb = openpyxl.load_workbook(io.BytesIO(r.read()), read_only=True)
    rows = list(wb.active.iter_rows(values_only=True))
    hdr = next(i for i, r in enumerate(rows) if r and r[0] == "CBSA Code")
    cols = {name: i for i, name in enumerate(rows[hdr])}
    table = json.loads(GEOFILE.read_text())["geographies"] if GEOFILE.exists() else {}
    n = 0
    for r in rows[hdr + 1:]:
        if not r or not r[0] or not str(r[0]).isdigit():
            continue
        cbsa, csa = str(r[cols["CBSA Code"]]), r[cols["CSA Code"]]
        csa = str(csa) if csa else None
        county = f'{int(r[cols["FIPS State Code"]]):02d}{int(r[cols["FIPS County Code"]]):03d}'
        kind = "metro" if "Metro" in r[cols["Metropolitan/Micropolitan Statistical Area"]] else "micro"
        suffix = " Metro Area" if kind == "metro" else " Micro Area"
        e = table.setdefault(f"cbsa:{cbsa}", {"type": "cbsa", "geoid": cbsa, "name": r[cols["CBSA Title"]] + suffix})
        e.update(cbsa_kind=kind, csa=csa)
        e.setdefault("counties", [])
        if county not in e["counties"]:
            e["counties"].append(county)
        if csa:
            table.setdefault(f"csa:{csa}", {"type": "csa", "geoid": csa, "name": r[cols["CSA Title"]] + " CSA"})
        c = table.setdefault(f"county:{county}", {"type": "county", "geoid": county,
                                                  "name": f'{r[cols["County/County Equivalent"]]}, {r[cols["State Name"]]}'})
        c.update(state=county[:2], cbsa=cbsa, central=r[cols["Central/Outlying County"]] == "Central")
        n += 1
    GEOFILE.write_text(json.dumps({"source": "Census TIGERweb Current (tigerWMS_Current); county-CBSA from "
                                             "Census delineation file list1_2023",
                                   "geographies": dict(sorted(table.items()))},
                                  ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Loaded {n} county-to-metro rows.")


def check():
    """Every tagged site's county must belong to the CBSA it was tagged with (per the delineation)."""
    reg = R.Registry()
    table = json.loads(GEOFILE.read_text())["geographies"]
    bad = []
    for s in reg.sites:
        g = s.get("geo")
        if not g:
            bad.append(f"{s['id']}: no geography")
            continue
        want = table.get(f"county:{g['county']}", {}).get("cbsa")
        if want != g["cbsa"]:
            bad.append(f"{s['id']}: county {g['county']} is in CBSA {want}, site says {g['cbsa']}")
    print("\n".join(bad) or f"{len(reg.sites)} sites: geography consistent")
    return 1 if bad else 0


def rollup(level, geoid):
    reg = R.Registry()
    rows = []
    for c, d in reg.corridors.items():
        for p in d["projects"]:
            geo = (reg.site(p["site"]) or {}).get("geo") or {}
            if geo.get(level) == geoid:
                rows.append((c, p["id"], p["city"], p["title"]))
    for r in sorted(rows):
        print("\t".join(r))
    print(f"{len(rows)} projects")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="tag", choices=["tag", "rollup", "load-delineation", "check"])
    ap.add_argument("level", nargs="?")
    ap.add_argument("geoid", nargs="?")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    if a.cmd == "rollup":
        rollup(a.level, a.geoid)
    elif a.cmd == "load-delineation":
        load_delineation()
    elif a.cmd == "check":
        sys.exit(check())
    else:
        tag(a.refresh)
