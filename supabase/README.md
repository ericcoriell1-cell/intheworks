# Supabase schema

Migrations in `migrations/` are applied in filename order (Supabase CLI or the SQL editor).
Never edit a migration that has been applied; add a new one.

- `ops`: sources, runs, jurisdictions and per-product coverage (Zoned and the map can cover more
  towns than the newsletter).
- `raw`: what each source said, keyed by (source_id, source_key), with every old version kept.
- `registry`: the approved identity design (sites, projects, source refs, aliases, review queue,
  organizations). The unique (site_id, cycle_key, scope) constraint is the identity rule.
- `registry` people and places (2026-12-17): `people` (business or public roles only, readable id
  H-XXXXXXXX), `person_org_roles` (officer, manager, agent ... with dates), `project_people`,
  `contact_points` + `contact_checks` (business contacts only; every verification kept; a changed
  value closes the old row), and one shared geocoded `addresses` table that organizations, people
  and sites link to through `address_links`, tagged with the same Census codes as sites. Parent and
  child companies stay in `org_relationships`. Every link needs a source and evidence and starts
  unreviewed. `attribute_sources` keeps every source's value for each field on a record
  (one marked `chosen`), so any attribute can be traced. None of it is readable with the public key.
- `public.pub_*` views: the only thing the public API key can read; unreviewed projects never appear.

`tools/supabase_sync.py verify` loads the repo's JSON into the database, exports it back and
checks every file is identical. It is the gate before the database becomes the source of truth,
and it runs in CI against a throwaway PostGIS database.
