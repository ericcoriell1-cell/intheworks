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
- `src/worker.js`: runs only for `/api/*`. `POST /api/request` saves "request your city"
  votes to the D1 database `intheworks` (created automatically on first deploy).

## Workflow
    python3 tools/build.py        # after editing site/pages or content
    npx wrangler dev              # optional local preview with a local database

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
