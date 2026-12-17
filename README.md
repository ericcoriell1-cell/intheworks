# In the Works: intheworksnews.com

Site for In the Works (free weekly local editions) and Zoned (Pro). Cloudflare Workers Builds
deploys every push to `main`.

## Layout
- `site/pages/*.html`: page bodies. Each starts with a JSON header (output path, title, nav).
- `tools/build.py`: wraps pages in the shared header/nav/footer and writes `public/`.
  Locations (live and coming soon) are listed at the top of this file.
- `content/<location>/issues.json` + `content/<location>/issues/<date>.html`: the issue archive.
- `tools/publish_issue.py`: adds a sent issue to the archive (see its docstring).
- `public/`: what gets served. Generated HTML is committed, so Cloudflare needs no build step.
  `site.css`, `site.js`, `og.png` are edited by hand.
- `content/<location>/projects.json`: the free development map (major projects only). `build.py`
  writes the map's list, one page per project at `/<location>/projects/<id>/`, and the app-ready
  data at `/data/<location>/projects.json` + `projects.geojson` (+ `meetings.json`).
  Map = `public/map.js` + vendored MapLibre GL 5.24.1 (`public/vendor/`) on OpenFreeMap tiles
  (free, no API key). `LOCATIONS[...]["map"]`: "preview" (unlisted, noindex) or "live" (in nav).
  Parcel outlines come from UGRC's free Utah parcel layer (Parcels_Utah FeatureServer).
- **Zoned site** (`zoned.intheworksnews.com`): self-contained so it can move to its own domain
  (Eric owns zonedintel.com). Pages `site/zoned/*.html`, data `content/zoned/plans.json` +
  `coverage.json`, builder `tools/zoned.py` (called by build.py), output `public/zoned/` with its own
  `zoned.css`/`zoned.js`. All Zoned-internal links are relative, so the same files work at
  `/zoned/` and on the subdomain. `src/worker.js` serves `ZONED_HOST` from `public/zoned/`,
  301s `ZONED_ALIASES` (zonedintel.com) to it, and (when `ZONED_REDIRECT` = "1") forwards
  `intheworksnews.com/zoned/*` there; the worker now runs first on every request. Go-live: add
  `zoned.intheworksnews.com` (and zonedintel.com, www.) as Custom Domains on the Worker, then set
  `ZONED_REDIRECT` = "1" and `SUBDOMAIN_LIVE = True` in tools/zoned.py. Shared login later: one
  session cookie scoped to `.intheworksnews.com`.
- `src/worker.js`: runs only for `/api/*`. `POST /api/request` saves "request your city"
  votes to the D1 database `intheworks` (created automatically on first deploy).

## Project data and IDs (data quality first)
Design doc (approved by Eric, Dec 15 2026): https://claude.ai/artifact/7roTrBhZHWy7s7g233aWEx

**The rule.** A project is unique by **site + cycle + scope**:
- *site* (`S-XXXXXXXX`, `content/registry/sites.json`): the land. Never changes. Parcel numbers hang off
  it with dates (`first_seen`, `retired`, `derived_from`), so county splits and renumbers add parcels
  instead of changing the site.
- *cycle* (`cycle_key`): changes when the project is actually new. `app:<city>:<NUMBER>` once we know the
  city's application/case number, otherwise `seen:YYYY-MM-DD` (date of the earliest public document).
  Same land redeveloped years later = new application = new project on the same site.
- *scope*: phase/building/tenant label, only when several projects share a site and cycle.

Every project also has a permanent random ID (`P-XXXXXXXX`) stamped once and never recomputed. It is
the feature ID in the GeoJSON and the key in every table. `slug` is only the page name
(`/lehi/projects/<slug>/`); renames and merges leave aliases (`content/registry/aliases.json`) that
build as redirect pages, and `/p/<ID>/` always works. `tools/build.py` refuses to build if the rule
is broken anywhere (`python3 tools/registry.py validate`).

**Files** (shaped like the future PostGIS tables; see the design doc for the table mapping):

| File | What | Unique on |
| --- | --- | --- |
| `content/<corridor>/projects.json` | editorial fields + `id`, `slug`, `site`, `extra_sites`, `cycle_key`, `application_no`, `scope`, `first_seen`, `last_seen`, `reviewed`, `former` | `id`; `site`+`cycle_key`+`scope` |
| `content/registry/sites.json` | sites, parcel lineage, `anchor_pt`, `precision`, `geo` | `id` |
| `content/registry/source_refs.json` | every source tied to a project. `level: item` = about one project (unique); `document` = shared packet/list | `system`+`key` for items |
| `content/registry/aliases.json` | old slugs and merged IDs | `alias` |
| `content/registry/review.json` | weekly review list | `id` |
| `content/registry/changes.jsonl` | append-only log of every tool change (who/what/source) | |
| `content/registry/geographies.json` | Census lookup table (names, parents, county to metro) | `type:geoid` |
| `content/registry/organizations.json` | companies and LLCs (`O-XXXXXXXX`), `kind`, `registrations` (state registry + number, e.g. `UT-DOC` / `IN-SOS`), addresses, principals | `id`; each registration on one org |
| `content/registry/project_parties.json` | project to organization with `role`: applicant, owner, developer, general_contractor, architect, engineer, tenant, lender, broker, other | `project`+`org`+`role` |
| `content/registry/org_relationships.json` | `child` to `parent` (`relation`: parent, manager, member, affiliate, same_principal, same_registered_agent) with `evidence` (filings, shared agent/principal/address), `confidence` 0-1, `reviewed` | |

Edit editorial fields (title, stage, summary, status) in `projects.json` by hand as before. Change
identity fields with the tool, so old values stay matchable and the change is logged:

    python3 tools/registry.py correct P-XXXXXXXX application_no PC-26-31 --source "staff report p.2"
    python3 tools/registry.py rename P-XXXXXXXX new-slug          # old URL keeps working
    python3 tools/registry.py add-parcel S-XXXXXXXX 58:039:0101 --derived-from 58:039:0042 --retire 58:039:0042
    python3 tools/registry.py add-source P-XXXXXXXX URL "Label" --date 2027-01-05
    python3 tools/registry.py merge P-KEEP P-DROP --note "same project"

**Matching scraped items.** Scrapers (or the weekly agent) write candidate items and run
`python3 tools/registry.py match items.json` (dry run) then `ingest items.json`:

    {"corridor": "lehi", "items": [{"source": {"system": "utah-pmn-notice", "key": "1130251", "level": "item",
       "url": "...", "label": "City council agenda, Dec 15"}, "name": "Stadion data centers",
       "city": "Eagle Mountain", "application_no": null, "parcels": ["59:068:0004"],
       "point": [-112.01, 40.27], "date": "2026-12-15"}]}

Rules, first clear answer wins: (1) item source key seen before, (2) same application number in the
same city (current or former value), (3) same site with exactly one open project and agreeing names,
(4) otherwise anything similar goes to the review list, (5) nothing close = new project with
`reviewed: false` (kept off the site and feeds until reviewed). Nothing is merged automatically; an
attach that disagrees on another identifier is kept and flagged as a conflict. Work the list with
`registry.py review` and `registry.py resolve R-XXXXXXXX attach P-… | new | dismiss`.
Tests: `python3 tools/test_registry.py`.

**Geography and roll-ups.** `python3 tools/geo.py` tags each site with Census codes by
point-in-polygon from the site's own point (TIGERweb Current): state, county, county subdivision
(township/CCD), incorporated place (null if unincorporated), CDP, CBSA metro/micro, CSA, ZCTA, tract.
The source's city stays on the project as `city` (who handles it); disagreements go on the review
list. Sites with no point use the named city's internal point (`method: city-label`, no ZIP/tract).
`geo.py load-delineation` loads every US county's metro (Census list1, 2023), so a metro =
its counties exactly; `geo.py check` verifies every site; `geo.py rollup cbsa 31140` lists projects in
an area at any level. Re-run `geo.py` after adding sites; `--refresh` once a year after Census updates.
The GeoJSON carries all codes (`state_fips`, `county_fips`, `place_geoid`, `cbsa`, …) for GIS joins.

**Who is behind a project (Zoned).** Projects list their parties (applicant, owner, developer, GC ...)
as organizations. Single-purpose LLCs are linked up to parent developers through
`org_relationships.json`. A link is only a suggestion until a person marks it `reviewed: true`; it
must carry evidence (state filing, shared registered agent, principal or address) and a confidence.
`Registry.parents(org)` walks reviewed links to the top. The schema is in place and validated; it is
empty until the business-entity enrichment (Utah Division of Corporations, Indiana SOS) is built.

Follow-ups: data audit schedule; hosted PostGIS when permit records arrive.

## Corridor calendar (`/<corridor>/calendar/`)
One dated feed per corridor, merged at build time by `tools/corridor_calendar.py` from:
- `content/<corridor>/meetings.json` → **Public meetings** (a meeting may list `"projects": ["P-…"]`);
- each project's optional `milestones` in `projects.json`
  (`{"date", "kind": hearing|vote|review|agenda|opening|deadline, "label", "body"?, "time"?, "source"?}`)
  → **Project milestones**. A milestone on the same day/city/body as a listed meeting folds into it;
- `content/<corridor>/events.json` → **Community events** / **Closures**. Generated, don't edit: run
  `python3 tools/import_events.py <corridor> <events_upcoming.json>` with the events scraper's output.

Published: `/data/<corridor>/calendar.json` (schema `intheworks.calendar/1`, field notes in `schema_doc`;
window = past 31 days to 120 days ahead), `/data/<corridor>/calendar.ics` (all public items), one-item
files at `/<corridor>/calendar/i/<id>.ics`, and filtered subscription feeds from the worker:
`/api/calendar/<corridor>.ics?cat=meetings,projects&town=lehi,eagle-mountain` (`src/calendar.js`;
output matches the static .ics when unfiltered). The page's "Add to my calendar" builder turns a
choice of categories and towns into Google / Apple (webcal) / Outlook links.
Tiers: each item has `access` (`public` today). Zoned Brief/Pro feeds will add `&token=` per subscriber
once the members area exists, and the worker will include items up to that subscriber's tier.
`LOCATIONS[...]["calendar"]`: "preview" (unlisted, noindex) or "live" (add "Calendar" to the nav).
Weekly with the issue: run the events scraper, import events, update meetings + milestones, build.

## Workflow
    python3 tools/build.py        # after editing site/pages or content (validates the project registry)
    python3 tools/geo.py          # after adding sites: tag Census geography
    npx wrangler dev              # optional local preview with a local database

## Staging: check before it goes live (agreed with Eric, 2026-12-16)
Merging to `main` deploys straight to intheworksnews.com and zoned.intheworksnews.com, so nothing
merges unchecked.

- **Site preview.** Every pushed branch gets a Workers Builds preview URL,
  `<branch>-intheworks.<account>.workers.dev` (the commit's "Workers Builds: intheworks" check links
  the build). Preview hosts show a "Preview" bar, send noindex, serve `/zoned/` in place, never write
  to the live D1 database, and point the Zoned portal and calendar feed at the staging database.
- **Database.** Supabase staging project `koxordlfqmcpobtlnmdq` (intheworks-staging, free; pauses
  after a week idle, restore it from the dashboard or the Supabase connector). Live project is
  `gluxciaitkjmewlcogli`. A new migration goes: CI on a throwaway PostGIS database (pipeline tests)
  -> staging (same name, via the Supabase connector) -> live only after Eric's OK at merge time.
- **Scrapers.** No Railway staging. To test a collector change, run it once locally or as a one-off
  Railway run with `DATABASE_URL` pointed at staging.
- **Rule for every agent:** before merging, share the preview link (and the staging migration result
  if the change touches the database) with Eric, and merge only after he says it looks good.

## Roadmap (agreed with Eric, Dec 2026)
1. **Done:** brand home, Locations, /lehi, issue archive, request-your-city, Have your say (meetings).
2. **Phase 2 (moved up to Dec 2026):** project tracker pages + interactive development map per corridor
   (parcel outlines, popups with details, next hearing and how to comment).
3. **Phase 3:** Zoned members area: searchable rezonings/permits/transfers, CSV export.
4. **Later:** phone app.

### Build everything app-ready
A future iOS/Android app should reuse the site's data and accounts, not duplicate them:
- **Data as JSON first.** Issues, projects, meetings and events live as structured JSON in
  `content/`; HTML is generated from it. Publish the same JSON at stable public URLs
  (e.g. `/data/lehi/meetings.json`) so an app can read exactly what the site shows.
- **Installable site first.** Add a web app manifest + service worker so the site can be
  "added to home screen" with push notifications before building native apps.
- **Accounts and billing live on the web.** Zoned login (email link) and Stripe billing run
  on our own site/API, so an app only signs people in (reader-app model) and doesn't need
  app-store payments.
- **One API.** Anything interactive goes through `src/worker.js` under `/api/*`, which an app
  can call too.

## Data platform (Supabase + Railway, in progress)

Approved 2026-12-15: Supabase (Postgres + PostGIS) becomes the single data store and every
collector runs on Railway behind one standard interface. See `pipeline/README.md` (collectors),
`supabase/README.md` (schema) and `tools/supabase_sync.py` (lossless repo JSON <-> database).
Until cutover (~Jan 11) the JSON files in `content/` stay the source of truth.
