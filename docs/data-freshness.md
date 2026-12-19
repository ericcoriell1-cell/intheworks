# Keeping data fresh, and finding what we are missing

Stale or missing data costs trust faster than anything else. Three layers watch for it, and one list
shows what we have not looked at yet.

## 1. Is each collector running on time? (Railway `health` service, daily 8 AM MT)

`python -m collectors freshness --no-content` reads the source catalog (`pipeline/config/sources.json`)
and `ops.scrape_runs`. A source is **late** when its last successful run is older than twice its
longest scheduled gap plus 6 hours (daily source: 54 h; weekly: 342 h). States:

| State | Meaning | Fails the check |
| --- | --- | --- |
| ok | ran on time | no |
| late | no run since the allowed age (is the cron service deployed?) | yes |
| failing | last runs failed or were blocked | yes |
| never_ran | collector code exists, no successful run | yes |
| not_built | the catalog has a schedule but there is **no collector code** | no, but listed every day |
| blocked / manual | known and acknowledged in the catalog | no |

A schedule in the catalog is not a running collector. `not_built` is the list of promises we have
not kept yet. A failing health service emails the account owner through Railway.

## 2. Are the published files current? (GitHub Action `data-freshness`, daily 7:15 AM MT)

Checks `content/lehi/{meetings,events,projects}.json`: the `updated` stamp is at most 8 days old, and
meetings and events contain dated items in the next 21 and 14 days. When something is late it opens
one issue labeled `stale-data` (and comments on it each day); it closes itself when the check passes.
Run it by hand: `cd pipeline && python -m collectors freshness --no-db --content ../content`.

## 3. Readers can see it

Every town page footer says when map, meetings and calendar data were last refreshed, and each page
keeps its own "Updated" stamp. `/data/<corridor>/freshness.json` carries the same dates for the app.
The stamps come from each file's `updated` field, so a refresh must set it (the importers do).

## 4. What are we not looking at? (`pipeline/config/coverage_checklist.json`)

One row per jurisdiction, one column per kind of data (agendas, project list, permits, GIS, events,
library, schools, roads and transit, business, property). `python -m collectors coverage --md
docs/coverage-checklist.md` validates it and rewrites [coverage-checklist.md](coverage-checklist.md)
with the matrix and a gap list. A cell nobody has looked at says `unchecked`; a `live` cell must name
a source with collector code (tests enforce it). Every corridor audit and every new corridor starts
by filling in that corridor's rows.

## Finding new sources (`source-candidate` issues)

Anyone, including Gemini, can add a source by opening an issue from the **Source candidate**
template (label `source-candidate`): town, URL, category, fields, update cadence, format, access
notes. One source per issue; nothing behind a login, CAPTCHA or bot check. Claude then:

1. checks it is public, allowed to automate and not blocked;
2. adds it to `config/sources.json` (or marks it `manual_only`) and updates the checklist cell;
3. builds the collector and its Railway schedule, and closes the issue with a link.

## Known gaps this system makes visible (2026-12-19)

- Catalog sources scheduled but with no collector code: `ut-saratoga-rap`, `in-docs`, `in-events`, `in-sdf`.
- Events (`ut-events-*`) now have collectors on Railway; they reach the site through the `data refresh`
  workflow, which needs the repo secret `EXPORT_DATABASE_URL` (read-only database login).
- Meetings: the schedule in `content/lehi/meetings.json` is still edited by hand; posted agendas are
  overlaid from `raw.notices` by `tools/export_content.py`. Extending the schedule into new months is editorial.
- No `ops`-side alert reaches a person other than Railway's failure email.
