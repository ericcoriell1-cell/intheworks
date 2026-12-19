# Data collectors (Railway)

Every source is one Python module behind the same interface; one Docker image runs them all on
Railway cron. Records land in Supabase (`raw.*` tables). Plan and decisions:
[Data platform plan](https://claude.ai/artifact/4mEmdSSwKuxG6KfyRgdPyc).

```
python -m collectors list                          # the source catalog (config/sources.json)
python -m collectors run ut-pmn --dry-run --limit 5 --out /tmp/pmn.jsonl   # no database needed
DATABASE_URL=... python -m collectors sync-sources # write the catalog to ops.sources (admin login only; the scraper login cannot change the catalog)
DATABASE_URL=... python -m collectors run ut-pmn   # a real run
DATABASE_URL=... python -m collectors health       # last run per source; exit 1 if any need a look
```

## Adding a source

1. Check the source's terms. Nothing behind a login, CAPTCHA or bot check is automated: mark it
   `manual_only` instead. Write what the terms allow in `terms_note`.
2. Add it to `config/sources.json` (method, schedule in UTC cron, jurisdictions, config).
3. Write `collectors/sources/<name>.py`: a `Source` subclass with `discover`, `fetch`, `parse`.
   Keys must be stable at the source (notice id, file id, feed uid), never row numbers.
4. Register it in `collectors/sources/__init__.py`, add a test with a saved fixture, and add a
   `railway/<service>.json` if it needs its own schedule.

## What the runner guarantees

- Upsert on (source_id, source_key): re-runs never duplicate. Edits change `content_hash`; the old
  version is kept in `raw.versions`.
- Retries with backoff on network and 5xx errors; one bad item is logged in `ops.run_errors` and
  skipped, never half-written.
- 401/403/429 or a bot-check page stops the run and marks the source `blocked`. It is never
  retried or worked around; a person decides what to do.
- One `ops.scrape_runs` row per run (seen, new, changed, failed, status). A run that returns zero
  items is flagged.
- PDFs are deleted after text extraction. Text goes to `raw.document_pages` (full-text search).
  OCR (OCRmyPDF + Tesseract) runs only on pages with no text layer.

## Railway setup (one service per schedule)

Each service uses this repo, **Root Directory** `/pipeline`, and **Config file**
`/pipeline/railway/<service>.json` (cron and start command live there, so changes are reviewed in
pull requests). Shared variable `DATABASE_URL` = the `scraper` role's connection string (Session
pooler). Cron times are UTC; `0 12 * * 1` is Monday 5 AM Mountain.

| Service | Config | Runs |
| --- | --- | --- |
| ut-notices | `railway/ut-notices.json` | Utah PMN, daily 4 AM and 1 PM MT |
| tx-state | `railway/tx-state.json` | Texas statewide layer (TDLR TABS, sales tax permits, TABC applications), daily 4 AM MT, ~10 min |
| inbox | `railway/inbox.json` | newsletter Gmail, hourly at :20 (records responses, paid data deliveries) |
| ut-events | `railway/ut-events.json` | North Utah County events (Saratoga, American Fork, Eagle Mountain, Vineyard, Thanksgiving Point) plus the Saratoga RAP sheet, daily 5:30 AM MT |
| health | `railway/health.json` | daily 8 AM MT; `freshness`: fails (and Railway emails) if a source is late, failing or never ran; lists scheduled-but-not-built collectors |

More services are added as each collector is ported (ut-events, ut-permits, in-docs, in-events,
in-sales, match).

## Inbox import (`inbox`)

Reads the newsletter Gmail over IMAP, **read-only** (messages stay unread, nothing is ever sent or
deleted). Rules live in `config/sources.json` under `inbox.config.rules`: each is a Gmail search
plus an allowlist of link patterns to download (for example `secure.utah.gov/datarequest/docs/*.zip`,
which only Railway can reach). For each matching message it saves the message text and every
attachment or allowlisted download (zips are unpacked) into the raw layer: CSV/XLSX rows go to
`raw.filings` (or `raw.permits` when the columns look like permits), other files become documents
with their text. Each row keeps the file name, its sha256 and the Gmail message id. Nothing here is
published; purchased lists stay raw until a person decides how to use them.

To hand-pick a message, put the Gmail label `inbox-import` on it.

Variables (set by the account owner in Railway, never committed): `GMAIL_USER` and
`GMAIL_APP_PASSWORD` (a Google app password; needs 2-Step Verification on the account).

## Database roles

Created by the migrations as group roles; Eric creates the login users with his own passwords
in the Supabase SQL editor (agents never see them):

```sql
create role scraper login password '<from your password manager>' in role pipeline_writer;
create role exporter login password '<from your password manager>' in role site_reader;
```

`pipeline_writer` can write `raw.*` and run logs only; it cannot touch the registry.
