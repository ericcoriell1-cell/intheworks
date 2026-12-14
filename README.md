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
- `src/worker.js`: runs only for `/api/*`. `POST /api/request` saves "request your city"
  votes to the D1 database `intheworks` (created automatically on first deploy).

## Workflow
    python3 tools/build.py        # after editing site/pages or content
    npx wrangler dev              # optional local preview with a local database
