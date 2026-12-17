#!/usr/bin/env python3
"""Project registry: keeps every development project unique and traceable.

The rule (agreed with Eric, Dec 15 2026): a project is unique by
    site + cycle + scope
  - site   = a piece of land (S-xxxxxxxx). Never changes. Parcel numbers hang off it with dates,
             so a county renumber or split adds parcels to the site instead of changing it.
  - cycle  = what changes when the project is actually new: the city's application/case number
             ("app:<city>:<number>"), or, until we know it, the date of the earliest public
             document we saw ("seen:YYYY-MM-DD").
  - scope  = phase / building / tenant label, only when several projects share a site and cycle.

Each project also has a permanent random ID (P-xxxxxxxx), stamped once and never recomputed, so
correcting an attribute never breaks a link, a map URL or a GIS join. Old slugs and merged IDs
live on as aliases (redirect pages).

Files (all JSON, shaped like the future PostGIS tables):
  content/<corridor>/projects.json   projects (editorial fields + identity fields)
  content/registry/sites.json        sites + parcel lineage
  content/registry/source_refs.json  every source item/document tied to a project
  content/registry/aliases.json      old slugs and merged IDs -> live project
  content/registry/review.json       weekly review list (ambiguous matches, conflicts, new projects)
  content/registry/changes.jsonl     append-only log of every change the tools make
  content/registry/organizations.json      companies/LLCs (O-xxxxxxxx) with state registry numbers
  content/registry/project_parties.json    project <-> organization, with role (developer, GC, ...)
  content/registry/org_relationships.json  child -> parent links (single-purpose LLC -> developer),
                                           with evidence and confidence; only reviewed links are facts

Matching (first rule with one clear answer wins; nothing is ever merged automatically):
  1. item-level source key seen before            -> attach
  2. same application number in the same city      -> attach (current or former value)
  3. same site (any parcel ever on it), exactly one
     open project there, and the names agree       -> attach
  4. several open projects on the site, or a
     similar name nearby / in the same city        -> review list
  5. nothing close                                  -> new project, unreviewed (hidden until reviewed)
Any attach that disagrees on another identifier (application number, parcel) is kept and also
put on the review list as a conflict.

CLI (run from the repo root):
  python3 tools/registry.py validate
  python3 tools/registry.py match items.json          # dry run: what would happen to each item
  python3 tools/registry.py ingest items.json         # apply
  python3 tools/registry.py review                    # open review items
  python3 tools/registry.py resolve R-xxxxxxxx attach P-xxxxxxxx | new | dismiss
  python3 tools/registry.py merge P-keep P-drop --note "why"
  python3 tools/registry.py correct P-xxxxxxxx field value --source "where the right value came from"
  python3 tools/registry.py add-parcel S-xxxxxxxx 58:039:0042 [--derived-from OLD] [--retire OLD]
  python3 tools/registry.py add-source P-xxxxxxxx URL "Label" [--date YYYY-MM-DD]
  python3 tools/registry.py mint P|S
See README "Project data and IDs" for the item format.
"""
import argparse
import datetime as dt
import difflib
import json
import math
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
REG = CONTENT / "registry"

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U
ID_RE = re.compile(r"^[PSRO]-[0-9A-HJKMNP-TV-Z]{8}$")
CYCLE_RE = re.compile(r"^(app:[a-z0-9-]+:[A-Z0-9-]+|seen:\d{4}-\d{2}-\d{2})$")
PRECISION = {"parcel", "point", "approximate", "route", "none"}
STATUSES = {"review", "approved", "building", "done"}
IDENTIFYING = {"title", "address", "application_no", "city"}  # former values stay matchable
NEAR_METERS = 150
# Organizations (Zoned): who is behind a project. Schema now, filled in later.
PARTY_ROLES = {"applicant", "owner", "developer", "general_contractor", "architect", "engineer", "tenant",
               "lender", "broker", "other"}
ORG_RELATIONS = {"parent", "affiliate", "manager", "member", "same_principal", "same_registered_agent"}
ORG_KINDS = {"llc", "corporation", "partnership", "trust", "government", "nonprofit", "individual_dba", "unknown"}
STOP = {"the", "a", "an", "of", "at", "and", "in", "on", "for", "to", "saratoga", "springs", "lehi",
        "eagle", "mountain", "city", "project", "site", "plan", "proposed", "new"}


def today():
    return dt.date.today().isoformat()


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slugify(t):
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60] or "project"


def norm_parcel(p):
    """'58:039:0042' and '580390042' are the same parcel. 'part of X' -> X."""
    p = re.sub(r"(?i)^part of\s+", "", p.strip())
    return re.sub(r"[^0-9A-Za-z]", "", p).upper()


def norm_app(a):
    return re.sub(r"[^A-Z0-9-]", "", (a or "").upper().replace(" ", "-")) or None


def city_key(c):
    return slugify(c or "")


def name_tokens(t):
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower().replace("'", "")) if w not in STOP]


def names_agree(a, b):
    """Similar names, and any numbers in them (building 7 vs 8, phase 3A vs 4) must match."""
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return False
    na, nb = {w for w in ta if any(c.isdigit() for c in w)}, {w for w in tb if any(c.isdigit() for c in w)}
    if na and nb and na != nb:
        return False
    sa, sb = set(ta), set(tb)
    jac = len(sa & sb) / len(sa | sb)
    ratio = difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    contained = sa <= sb or sb <= sa
    return jac >= 0.5 or ratio >= 0.75 or (contained and min(len(sa), len(sb)) >= 1 and len(sa & sb) >= 1)


def meters(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def source_from_url(url):
    """Known sources -> (system, key, level). level 'item' = one project per key; 'document' = shared."""
    m = re.search(r"utah\.gov/pmn/files/(\d+)", url)
    if m:
        return "utah-pmn-file", m.group(1), "document"
    m = re.search(r"utah\.gov/pmn/sitemap/notice/(\d+)", url)
    if m:
        return "utah-pmn-notice", m.group(1), "document"
    m = re.search(r"saratogasprings-ut\.gov/DocumentCenter/View/(\d+)", url)
    if m:
        return "saratoga-doc", m.group(1), "document"
    return "url", url, "document"


# ---------------------------------------------------------------- storage
class Registry:
    def __init__(self, root=CONTENT):
        self.content = Path(root)
        self.reg = self.content / "registry"
        self.corridors = {}  # corridor -> projects.json dict
        for f in sorted(self.content.glob("*/projects.json")):
            self.corridors[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
        self.sites = self._load("sites.json", "sites")
        self.refs = self._load("source_refs.json", "refs")
        self.aliases = self._load("aliases.json", "aliases")
        self.review = self._load("review.json", "items")
        self.orgs = self._load("organizations.json", "organizations")
        self.parties = self._load("project_parties.json", "parties")
        self.org_links = self._load("org_relationships.json", "relationships")
        self._log = []
        self._dirty_corridors = set()

    def _load(self, name, key):
        f = self.reg / name
        return json.loads(f.read_text(encoding="utf-8"))[key] if f.exists() else []

    # lookups
    @property
    def projects(self):
        return [p for c in self.corridors.values() for p in c["projects"]]

    def project(self, pid):
        return next((p for p in self.projects if p["id"] == pid), None)

    def corridor_of(self, pid):
        return next(c for c, d in self.corridors.items() if any(p["id"] == pid for p in d["projects"]))

    def site(self, sid):
        return next((s for s in self.sites if s["id"] == sid), None)

    def resolve(self, ident):
        """Live project for an ID, slug or alias (follows merges)."""
        p = self.project(ident)
        if p:
            return p
        for a in self.aliases:
            if a["alias"] == ident:
                return self.resolve(a["project"])
        return next((p for p in self.projects if p.get("slug") == ident), None)

    def project_sites(self, p):
        return [p["site"]] + list(p.get("extra_sites") or [])

    def parcels_of(self, p, current_only=True):
        out = []
        for sid in self.project_sites(p):
            s = self.site(sid)
            for x in (s or {}).get("parcels", []):
                if not current_only or not x.get("retired"):
                    out.append(x)
        return out

    def anchor(self, p):
        s = self.site(p["site"])
        return (s or {}).get("anchor_pt")

    def is_open(self, p):
        return p["status"] != "done" and not p.get("outcome")

    def mint(self, prefix):
        taken = {p["id"] for p in self.projects} | {s["id"] for s in self.sites} | \
                {a["alias"] for a in self.aliases} | {r["id"] for r in self.review} | {o["id"] for o in self.orgs}
        while True:
            i = f"{prefix}-" + "".join(secrets.choice(ALPHABET) for _ in range(8))
            if i not in taken:
                return i

    def log(self, action, **kw):
        self._log.append({"at": now(), "action": action, **kw})

    def save(self):
        self.reg.mkdir(parents=True, exist_ok=True)
        for c in self._dirty_corridors or self.corridors:
            f = self.content / c / "projects.json"
            f.write_text(json.dumps(self.corridors[c], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        for name, key, val in (("sites.json", "sites", self.sites), ("source_refs.json", "refs", self.refs),
                               ("aliases.json", "aliases", self.aliases), ("review.json", "items", self.review),
                               ("organizations.json", "organizations", self.orgs),
                               ("project_parties.json", "parties", self.parties),
                               ("org_relationships.json", "relationships", self.org_links)):
            (self.reg / name).write_text(json.dumps({key: val}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if self._log:
            with open(self.reg / "changes.jsonl", "a", encoding="utf-8") as fh:
                for e in self._log:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            self._log = []

    # ------------------------------------------------------------ validation
    def validate(self):
        """Hard rules. Returns a list of problems (empty = OK). build.py refuses to build otherwise."""
        errs = []
        ids, keys, slugs = {}, {}, {}
        site_ids = {s["id"] for s in self.sites}
        for c, d in self.corridors.items():
            for p in d["projects"]:
                pid = p.get("id", "")
                where = f"{c}/{pid or p.get('slug')}"
                if not ID_RE.match(pid) or not pid.startswith("P-"):
                    errs.append(f"{where}: id must look like P-XXXXXXXX")
                if pid in ids:
                    errs.append(f"{where}: duplicate id (also in {ids[pid]})")
                ids[pid] = c
                if not p.get("slug") or p["slug"] != slugify(p["slug"]):
                    errs.append(f"{where}: slug missing or not url-safe")
                elif (c, p["slug"]) in slugs:
                    errs.append(f"{where}: slug '{p['slug']}' already used by {slugs[(c, p['slug'])]}")
                slugs[(c, p.get("slug"))] = pid
                for sid in self.project_sites(p):
                    if sid not in site_ids:
                        errs.append(f"{where}: site {sid} does not exist")
                if not CYCLE_RE.match(p.get("cycle_key") or ""):
                    errs.append(f"{where}: cycle_key must be app:<city>:<NUMBER> or seen:YYYY-MM-DD")
                if p.get("application_no"):
                    want = f"app:{city_key(p['city'])}:{norm_app(p['application_no'])}"
                    if p.get("cycle_key") != want:
                        errs.append(f"{where}: application_no is known, so cycle_key must be {want}")
                if p.get("status") not in STATUSES:
                    errs.append(f"{where}: status must be one of {sorted(STATUSES)}")
                k = (p.get("site"), p.get("cycle_key"), p.get("scope") or "")
                if k in keys:
                    errs.append(f"{where}: same site + cycle + scope as {keys[k]} {k}. "
                                "Merge them, or give each a scope (phase/building/tenant).")
                keys[k] = pid
                if p.get("phase_of") and p["phase_of"] not in ids and not any(
                        q["id"] == p["phase_of"] for q in self.projects):
                    errs.append(f"{where}: phase_of {p['phase_of']} does not exist")
        for s in self.sites:
            if not ID_RE.match(s["id"]) or not s["id"].startswith("S-"):
                errs.append(f"site {s['id']}: id must look like S-XXXXXXXX")
            if s.get("precision") not in PRECISION:
                errs.append(f"site {s['id']}: precision must be one of {sorted(PRECISION)}")
        if len(site_ids) != len(self.sites):
            errs.append("sites.json: duplicate site ids")
        seen = {}
        for r in self.refs:
            if r["project"] not in ids:
                errs.append(f"source ref {r['system']}:{r['key']}: project {r['project']} does not exist")
            if r.get("level") == "item":
                k = (r["system"], r["key"])
                if k in seen and seen[k] != r["project"]:
                    errs.append(f"source item {k} is tied to two projects ({seen[k]}, {r['project']})")
                seen[k] = r["project"]
        for a in self.aliases:
            if a["project"] not in ids and not any(b["alias"] == a["project"] for b in self.aliases):
                errs.append(f"alias {a['alias']}: target {a['project']} does not exist")
            if a.get("kind") == "slug" and slugs.get((a.get("corridor"), a["alias"])) not in (None, a["project"]):
                errs.append(f"alias {a['alias']}: is also the live slug of another project")
            if a.get("kind") == "id" and a["alias"] in ids:
                errs.append(f"alias {a['alias']}: merged id is still a live project")
        errs += self._validate_orgs(ids)
        return errs

    def _validate_orgs(self, ids):
        errs, oids, regs = [], set(), {}
        for o in self.orgs:
            if not ID_RE.match(o.get("id", "")) or not o["id"].startswith("O-"):
                errs.append(f"organization {o.get('id')}: id must look like O-XXXXXXXX")
            if o["id"] in oids:
                errs.append(f"organization {o['id']}: duplicate id")
            oids.add(o["id"])
            if o.get("kind", "unknown") not in ORG_KINDS:
                errs.append(f"organization {o['id']}: kind must be one of {sorted(ORG_KINDS)}")
            for rid in o.get("registrations", []):  # e.g. {"registry": "UT-DOC", "number": "1234567-0160"}
                k = (rid["registry"], rid["number"])
                if k in regs and regs[k] != o["id"]:
                    errs.append(f"registration {k} is on two organizations ({regs[k]}, {o['id']}): merge them")
                regs[k] = o["id"]
        seen = set()
        for x in self.parties:
            if x["project"] not in ids:
                errs.append(f"party {x}: project does not exist")
            if x["org"] not in oids:
                errs.append(f"party {x}: organization does not exist")
            if x.get("role") not in PARTY_ROLES:
                errs.append(f"party {x}: role must be one of {sorted(PARTY_ROLES)}")
            k = (x["project"], x["org"], x.get("role"))
            if k in seen:
                errs.append(f"party {k}: listed twice")
            seen.add(k)
        for x in self.org_links:
            if x["child"] not in oids or x["parent"] not in oids:
                errs.append(f"relationship {x.get('child')}->{x.get('parent')}: organization does not exist")
            if x["child"] == x["parent"]:
                errs.append(f"relationship {x['child']}: an organization can't be its own parent")
            if x.get("relation") not in ORG_RELATIONS:
                errs.append(f"relationship {x.get('child')}: relation must be one of {sorted(ORG_RELATIONS)}")
            if not x.get("evidence"):
                errs.append(f"relationship {x['child']}->{x['parent']}: needs evidence (filing, shared agent ...)")
            if not 0 <= float(x.get("confidence", -1)) <= 1:
                errs.append(f"relationship {x['child']}->{x['parent']}: confidence must be 0..1")
            if not isinstance(x.get("reviewed"), bool):
                errs.append(f"relationship {x['child']}->{x['parent']}: reviewed must be true or false")
        return errs

    def parents(self, oid, reviewed_only=True):
        """Walk child -> parent links up to the top (cycle-safe). Unreviewed links are suggestions only."""
        out, todo, seen = [], [oid], {oid}
        while todo:
            cur = todo.pop()
            for x in self.org_links:
                if x["child"] == cur and x["relation"] in ("parent", "manager", "member") and \
                        (x["reviewed"] or not reviewed_only) and x["parent"] not in seen:
                    seen.add(x["parent"])
                    out.append(x["parent"])
                    todo.append(x["parent"])
        return out

    # ------------------------------------------------------------ matching
    def _former(self, p, field):
        return [v for v in (p.get("former") or {}).get(field, [])]

    def _sites_for_parcels(self, parcels, county=None):
        want = {norm_parcel(x) for x in parcels or []}
        return [s for s in self.sites if any(norm_parcel(x["parcel_no"]) in want for x in s.get("parcels", []))
                and (county is None or s.get("county") in (None, county))]

    def _projects_on(self, sid):
        return [p for p in self.projects if sid in self.project_sites(p)]

    def _conflicts(self, p, item):
        out = []
        ia, pa = norm_app(item.get("application_no")), norm_app(p.get("application_no"))
        if ia and pa and ia != pa and ia not in [norm_app(x) for x in self._former(p, "application_no")]:
            out.append({"field": "application_no", "record": p.get("application_no"), "item": item["application_no"]})
        if item.get("parcels"):
            mine = {norm_parcel(x["parcel_no"]) for x in self.parcels_of(p, current_only=False)}
            new = {norm_parcel(x) for x in item["parcels"]}
            if mine and not (mine & new):
                out.append({"field": "parcels", "record": sorted(mine), "item": sorted(new)})
        if item.get("name") and not names_agree(item["name"], p["title"]) and not any(
                names_agree(item["name"], t) for t in self._former(p, "title")):
            out.append({"field": "title", "record": p["title"], "item": item["name"]})
        return out

    def match(self, item):
        """Decide where a scraped item belongs. Pure: changes nothing."""
        src = item.get("source") or {}
        city = city_key(item.get("city"))
        # 1. item-level source key
        if src.get("level", "item") == "item" and src.get("system") and src.get("key"):
            for r in self.refs:
                if r.get("level") == "item" and r["system"] == src["system"] and str(r["key"]) == str(src["key"]):
                    p = self.resolve(r["project"])
                    return {"decision": "attach", "project": p["id"], "rule": 1,
                            "conflicts": self._conflicts(p, item)}
        # 2. application number in the same city (current or former)
        app = norm_app(item.get("application_no"))
        if app:
            hits = [p for p in self.projects if city_key(p["city"]) == city and app in
                    [norm_app(p.get("application_no"))] + [norm_app(x) for x in self._former(p, "application_no")]]
            if len(hits) == 1:
                return {"decision": "attach", "project": hits[0]["id"], "rule": 2,
                        "conflicts": [c for c in self._conflicts(hits[0], item) if c["field"] != "application_no"]}
            if len(hits) > 1:
                return {"decision": "review", "rule": 2, "reason": "application number on several projects",
                        "candidates": [p["id"] for p in hits]}
        # 3./4. same site
        sites = self._sites_for_parcels(item.get("parcels"), item.get("county"))
        if sites:
            on = {p["id"]: p for s in sites for p in self._projects_on(s["id"])}
            open_ = [p for p in on.values() if self.is_open(p)]
            agree = [p for p in open_ if item.get("name") and (names_agree(item["name"], p["title"]) or any(
                names_agree(item["name"], t) for t in self._former(p, "title")))]
            if len(open_) == 1 and agree:
                p = agree[0]
                return {"decision": "attach", "project": p["id"], "rule": 3, "conflicts": self._conflicts(p, item)}
            if open_:
                return {"decision": "review", "rule": 4, "candidates": [p["id"] for p in (agree or open_)],
                        "reason": ("several open projects on this site" if len(open_) > 1
                                   else "open project on this site, but the names differ")}
            return {"decision": "new", "rule": 5, "site": sites[0]["id"],
                    "reason": "site known; earlier projects there are closed",
                    "candidates": list(on)}
        # 4. nearby or same-city name match
        cands = []
        for p in self.projects:
            if not item.get("name") or not names_agree(item["name"], p["title"]):
                continue
            a = self.anchor(p)
            if item.get("point") and a:
                if meters(item["point"], a) <= NEAR_METERS:
                    cands.append(p["id"])
            elif city_key(p["city"]) == city:
                cands.append(p["id"])
        if item.get("point"):
            for p in self.projects:
                a = self.anchor(p)
                if a and p["id"] not in cands and meters(item["point"], a) <= 40 and self.is_open(p):
                    cands.append(p["id"])  # practically the same spot, whatever the name
        if cands:
            return {"decision": "review", "rule": 4, "candidates": cands,
                    "reason": "similar name nearby or in the same city"}
        return {"decision": "new", "rule": 5, "reason": "no existing project is close"}

    # ------------------------------------------------------------ writes
    def add_ref(self, pid, src, date=None):
        system, key, level = src.get("system"), src.get("key"), src.get("level")
        if not system:
            system, key, level = source_from_url(src["url"])
        level = level or "item"
        date = date or today()
        for r in self.refs:
            if r["system"] == system and str(r["key"]) == str(key) and r["project"] == pid:
                r["last_seen"] = max(r.get("last_seen") or date, date)
                return r
        r = {"system": system, "key": str(key), "level": level, "project": pid,
             "url": src.get("url"), "label": src.get("label"), "first_seen": date, "last_seen": date}
        self.refs.append(r)
        self.log("source_attached", project=pid, source=f"{system}:{key}", level=level)
        return r

    def add_review(self, kind, item, result, project=None):
        rid = self.mint("R")
        self.review.append({"id": rid, "created": today(), "status": "open", "kind": kind,
                            "reason": result.get("reason") or kind, "rule": result.get("rule"),
                            "project": project, "candidates": result.get("candidates", []),
                            "conflicts": result.get("conflicts", []), "item": item})
        return rid

    def new_site(self, item, sid=None):
        sid = sid or self.mint("S")
        d = item.get("date") or today()
        precision = "parcel" if item.get("parcels") else ("point" if item.get("point") else "none")
        self.sites.append({"id": sid, "state": item.get("state"), "county": item.get("county"),
                           "precision": precision,
                           "anchor_pt": item.get("point"),
                           "parcels": [{"parcel_no": x, "first_seen": d} for x in item.get("parcels") or []],
                           "note": None})
        self.log("site_created", site=sid)
        return sid

    def new_project(self, corridor, item, site=None):
        pid = self.mint("P")
        sid = site or self.new_site(item)
        d = item.get("date") or today()
        app = norm_app(item.get("application_no"))
        slug = slugify(item.get("name") or pid)
        taken = {p["slug"] for p in self.corridors[corridor]["projects"]} | \
                {a["alias"] for a in self.aliases if a.get("kind") == "slug"}
        base, n = slug, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        cycle = f"app:{city_key(item.get('city'))}:{app}" if app else f"seen:{d}"
        scope = ""
        keys = {(p["site"], p["cycle_key"], p.get("scope") or "") for p in self.projects}
        if (sid, cycle, "") in keys:
            scope = item.get("name") or pid
        p = {"id": pid, "slug": slug, "title": item.get("name") or "(untitled)", "city": item.get("city"),
             "type": item.get("type") or "Unknown", "status": item.get("status") or "review",
             "stage": item.get("stage") or "", "summary": item.get("summary") or "",
             "address": item.get("address") or "", "decides": None, "geometry": item.get("geometry"),
             "site": sid, "cycle_key": cycle, "application_no": item.get("application_no"), "scope": scope,
             "first_seen": d, "last_seen": d, "reviewed": False}
        self.corridors[corridor]["projects"].append(p)
        self._dirty_corridors.add(corridor)
        self.log("project_created", project=pid, corridor=corridor, site=sid, cycle_key=cycle)
        return p

    def ingest(self, corridor, items):
        out = []
        for item in items:
            res = self.match(item)
            d = item.get("date") or today()
            if res["decision"] == "attach":
                p = self.project(res["project"])
                self.add_ref(p["id"], item["source"], d)
                p["last_seen"] = max(p.get("last_seen") or d, d)
                self._dirty_corridors.add(self.corridor_of(p["id"]))
                if res.get("conflicts"):
                    res["review"] = self.add_review("conflict", item, res, project=p["id"])
            elif res["decision"] == "review":
                res["review"] = self.add_review("ambiguous", item, res)
            else:
                p = self.new_project(corridor, item, site=res.get("site"))
                self.add_ref(p["id"], item["source"], d)
                res["project"] = p["id"]
                res["review"] = self.add_review("new_project", item, res, project=p["id"])
            out.append(res)
        return out

    def correct(self, pid, field, value, source):
        p = self.project(pid)
        old = p.get(field)
        if old == value:
            return
        if field in IDENTIFYING and old:
            p.setdefault("former", {}).setdefault(field, [])
            if old not in p["former"][field]:
                p["former"][field].append(old)
        p[field] = value
        if field == "application_no":
            p["cycle_key"] = f"app:{city_key(p['city'])}:{norm_app(value)}" if value else p["cycle_key"]
        self._dirty_corridors.add(self.corridor_of(pid))
        self.log("corrected", project=pid, field=field, old=old, new=value, source=source)

    def merge(self, keep, drop, note=""):
        k, d = self.project(keep), self.project(drop)
        if not k or not d:
            raise SystemExit("both projects must exist")
        for r in self.refs:
            if r["project"] == drop:
                r["project"] = keep
        for a in self.aliases:
            if a["project"] == drop:
                a["project"] = keep
        for x in self.parties:
            if x["project"] == drop:
                x["project"] = keep
        self.parties = [x for i, x in enumerate(self.parties) if (x["project"], x["org"], x.get("role")) not in
                        {(y["project"], y["org"], y.get("role")) for y in self.parties[:i]}]
        dc = self.corridor_of(drop)
        self.aliases.append({"alias": drop, "kind": "id", "project": keep, "created": today(), "note": note})
        self.aliases.append({"alias": d["slug"], "kind": "slug", "corridor": dc, "project": keep, "created": today()})
        for sid in self.project_sites(d):
            if sid not in self.project_sites(k):
                k.setdefault("extra_sites", []).append(sid)
        for f in IDENTIFYING:
            if d.get(f) and d.get(f) != k.get(f):
                k.setdefault("former", {}).setdefault(f, [])
                if d[f] not in k["former"][f]:
                    k["former"][f].append(d[f])
        k["first_seen"] = min(k.get("first_seen") or "9", d.get("first_seen") or "9")
        k["last_seen"] = max(k.get("last_seen") or "", d.get("last_seen") or "")
        self.corridors[dc]["projects"] = [p for p in self.corridors[dc]["projects"] if p["id"] != drop]
        self._dirty_corridors |= {dc, self.corridor_of(keep)}
        self.log("merged", project=keep, merged=drop, note=note)

    def rename_slug(self, pid, new_slug):
        p = self.project(pid)
        c = self.corridor_of(pid)
        if p["slug"] != new_slug:
            self.aliases.append({"alias": p["slug"], "kind": "slug", "corridor": c, "project": pid, "created": today()})
            self.correct(pid, "slug", new_slug, "slug renamed")


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    for name in ("match", "ingest"):
        s = sub.add_parser(name)
        s.add_argument("items", help="JSON file: {\"corridor\": \"lehi\", \"items\": [...]}")
    sub.add_parser("review")
    s = sub.add_parser("resolve")
    s.add_argument("review_id")
    s.add_argument("action", choices=["attach", "new", "dismiss"])
    s.add_argument("project", nargs="?")
    s = sub.add_parser("merge")
    s.add_argument("keep")
    s.add_argument("drop")
    s.add_argument("--note", default="")
    s = sub.add_parser("correct")
    s.add_argument("project")
    s.add_argument("field")
    s.add_argument("value")
    s.add_argument("--source", required=True)
    s = sub.add_parser("rename")
    s.add_argument("project")
    s.add_argument("slug")
    s = sub.add_parser("add-parcel")
    s.add_argument("site")
    s.add_argument("parcel")
    s.add_argument("--derived-from")
    s.add_argument("--retire", action="append", default=[])
    s = sub.add_parser("add-source")
    s.add_argument("project")
    s.add_argument("url")
    s.add_argument("label")
    s.add_argument("--date")
    s.add_argument("--item-key", help="system:key when this URL/row is about this one project only")
    s = sub.add_parser("mint")
    s.add_argument("prefix", choices=["P", "S"])
    a = ap.parse_args(argv)

    r = Registry()
    if a.cmd == "validate":
        errs = r.validate()
        for e in errs:
            print("ERROR", e)
        open_n = sum(1 for x in r.review if x["status"] == "open")
        print(f"{len(r.projects)} projects, {len(r.sites)} sites, {len(r.refs)} source refs, "
              f"{len(r.aliases)} aliases, {open_n} open review items: {'FAILED' if errs else 'OK'}")
        return 1 if errs else 0
    if a.cmd in ("match", "ingest"):
        spec = json.loads(Path(a.items).read_text(encoding="utf-8"))
        if a.cmd == "match":
            for it in spec["items"]:
                print(json.dumps({"item": it.get("name"), **r.match(it)}, ensure_ascii=False))
            return 0
        res = r.ingest(spec["corridor"], spec["items"])
        errs = r.validate()
        if errs:
            print("\n".join("ERROR " + e for e in errs))
            return 1
        r.save()
        for it, x in zip(spec["items"], res):
            print(json.dumps({"item": it.get("name"), **x}, ensure_ascii=False))
        return 0
    if a.cmd == "review":
        for x in r.review:
            if x["status"] == "open":
                print(f"{x['id']}  {x['kind']:<12} {x['reason']}: {x['item'].get('name')!r} "
                      f"project={x.get('project')} candidates={x.get('candidates')} conflicts={x.get('conflicts')}")
        return 0
    if a.cmd == "resolve":
        x = next(i for i in r.review if i["id"] == a.review_id)
        item = x["item"]
        if a.action == "attach":
            pid = a.project or x.get("project")
            r.add_ref(pid, item["source"], item.get("date"))
            if x["kind"] == "new_project" and x.get("project") and x["project"] != pid:
                r.merge(pid, x["project"], note=f"review {x['id']}")
        elif a.action == "new":
            if x["kind"] == "new_project":
                r.project(x["project"])["reviewed"] = True
                r._dirty_corridors.add(r.corridor_of(x["project"]))
            else:
                p = r.new_project(a.project or next(iter(r.corridors)), item)
                r.add_ref(p["id"], item["source"], item.get("date"))
        x["status"] = f"resolved:{a.action}"
        x["resolved"] = today()
        r.log("review_resolved", review=x["id"], resolution=a.action, project=a.project or x.get("project"))
    elif a.cmd == "merge":
        r.merge(a.keep, a.drop, a.note)
    elif a.cmd == "correct":
        val = json.loads(a.value) if a.value[:1] in "[{" or a.value in ("null", "true", "false") else a.value
        r.correct(a.project, a.field, val, a.source)
    elif a.cmd == "rename":
        r.rename_slug(a.project, a.slug)
    elif a.cmd == "add-parcel":
        s = r.site(a.site)
        for x in s["parcels"]:
            if norm_parcel(x["parcel_no"]) in {norm_parcel(y) for y in a.retire}:
                x["retired"] = today()
        s["parcels"].append({"parcel_no": a.parcel, "first_seen": today(),
                             **({"derived_from": a.derived_from} if a.derived_from else {})})
        r.log("parcel_added", site=a.site, parcel=a.parcel, derived_from=a.derived_from, retired=a.retire)
    elif a.cmd == "add-source":
        src = {"url": a.url, "label": a.label}
        if a.item_key:
            src["system"], src["key"] = a.item_key.split(":", 1)
            src["level"] = "item"
        r.add_ref(a.project, src, a.date)
        p = r.project(a.project)
        if a.date:
            p["last_seen"] = max(p.get("last_seen") or a.date, a.date)
        r._dirty_corridors.add(r.corridor_of(a.project))
    elif a.cmd == "mint":
        print(r.mint(a.prefix))
        return 0
    errs = r.validate()
    if errs:
        print("\n".join("ERROR " + e for e in errs))
        print("Nothing saved.")
        return 1
    r.save()
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
