-- In the Works data platform: core schema.
-- Layers: ops (sources, runs, coverage), raw (what each source said), registry (one row per
-- real-world thing, the approved identity design), public pub_* views (what the site reads).
-- Every change to this schema is a new migration file, reviewed in a pull request.

create schema if not exists extensions;   -- already present on Supabase
create extension if not exists postgis with schema extensions;
create extension if not exists pg_trgm with schema extensions;
-- PostGIS may live in 'extensions' (Supabase default) or 'public' (if enabled earlier), so names are
-- left unqualified and resolved through the search path.
set search_path = public, extensions;

create schema if not exists ops;
create schema if not exists raw;
create schema if not exists registry;

-- ---------------------------------------------------------------- ops

create table ops.jurisdictions (
  jurisdiction_id text primary key,              -- e.g. 'ut-lehi', 'ut-utah-county', 'in-jeffersonville'
  name            text not null,
  state           text not null check (state ~ '^[A-Z]{2}$'),
  kind            text not null check (kind in ('city', 'town', 'county', 'district', 'state', 'authority')),
  place_geoid     text,                          -- Census place (7) or county (5) code
  county_geoid    text,
  created_at      timestamptz not null default now()
);

-- Which products include a jurisdiction. Zoned and the map may cover a wider radius than the newsletter.
create table ops.coverage (
  jurisdiction_id text not null references ops.jurisdictions,
  product         text not null check (product in ('newsletter', 'zoned', 'map')),
  corridor        text not null,                 -- 'lehi', 'jeffersonville'
  since           date not null default current_date,
  until           date,
  note            text,
  primary key (jurisdiction_id, product, corridor)
);

create table ops.sources (
  source_id       text primary key,              -- 'ut-pmn', 'ut-events-eagle-mountain', 'in-sdf'
  name            text not null,
  method          text not null check (method in ('scraper', 'feed', 'api', 'file', 'manual', 'records_request')),
  schedule        text,                          -- cron (UTC) or 'manual'
  status          text not null default 'active' check (status in ('active', 'paused', 'blocked', 'manual_only', 'retired')),
  terms_note      text,                          -- what the source's terms allow; required before building
  reliability     text check (reliability in ('high', 'medium_high', 'medium', 'low')),
  tier            text,                          -- roadmap tier from the source plan
  config          jsonb not null default '{}'::jsonb,
  owner           text not null default 'claude',
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

create table ops.source_jurisdictions (
  source_id       text not null references ops.sources,
  jurisdiction_id text not null references ops.jurisdictions,
  primary key (source_id, jurisdiction_id)
);

create table ops.scrape_runs (
  run_id          bigint generated always as identity primary key,
  source_id       text not null references ops.sources,
  started_at      timestamptz not null default now(),
  finished_at     timestamptz,
  status          text not null default 'running' check (status in ('running', 'ok', 'partial', 'failed', 'blocked', 'dry_run')),
  items_seen      integer not null default 0,
  items_new       integer not null default 0,
  items_changed   integer not null default 0,
  items_failed    integer not null default 0,
  detail          jsonb not null default '{}'::jsonb,
  host            text                           -- 'railway', 'local'
);
create index on ops.scrape_runs (source_id, started_at desc);

create table ops.run_errors (
  run_id          bigint not null references ops.scrape_runs on delete cascade,
  at              timestamptz not null default now(),
  item_key        text,
  error           text not null
);

-- ---------------------------------------------------------------- raw
-- One table per kind of record. Rows are keyed by (source_id, source_key) so re-runs never
-- duplicate; content_hash detects edits, and every version is kept in raw.versions.

create or replace function raw.touch() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE' and new.content_hash is distinct from old.content_hash then
    new.last_changed := now();
    insert into raw.versions (tbl, source_id, source_key, content_hash, data, run_id)
      values (tg_table_name, old.source_id, old.source_key, old.content_hash, old.data, old.run_id);
  end if;
  new.last_seen := now();
  return new;
end $$;

create table raw.versions (
  tbl             text not null,
  source_id       text not null,
  source_key      text not null,
  content_hash    text not null,
  data            jsonb not null,
  run_id          bigint,
  superseded_at   timestamptz not null default now()
);
create index on raw.versions (tbl, source_id, source_key);

do $$
declare t text;
begin
  foreach t in array array['notices', 'documents', 'events', 'permits', 'sales', 'recordings', 'filings'] loop
    execute format($f$
      create table raw.%1$I (
        id              bigint generated always as identity primary key,
        source_id       text not null references ops.sources,
        source_key      text not null,
        jurisdiction_id text references ops.jurisdictions,
        content_hash    text not null,
        data            jsonb not null,
        occurred_at     timestamptz,           -- meeting time, event start, permit issue, sale/recording date
        url             text,
        first_seen      timestamptz not null default now(),
        last_seen       timestamptz not null default now(),
        last_changed    timestamptz not null default now(),
        run_id          bigint references ops.scrape_runs,
        unique (source_id, source_key)
      )$f$, t);
    execute format('create index on raw.%I (jurisdiction_id, occurred_at)', t);
    execute format('create trigger touch before update on raw.%I for each row execute function raw.touch()', t);
  end loop;
end $$;

alter table raw.permits add column geom geometry(Point, 4326);
alter table raw.filings add column geom geometry(Point, 4326);    -- NOIs, FAA, air permits
alter table raw.recordings add column parcel_no text;
alter table raw.sales add column parcel_no text;

-- Extracted text, one row per page. PDFs themselves are not kept.
create table raw.document_pages (
  document_id     bigint not null references raw.documents on delete cascade,
  page_no         integer not null,
  text            text not null,
  ocr             boolean not null default false,
  tsv             tsvector generated always as (to_tsvector('english', text)) stored,
  primary key (document_id, page_no)
);
create index on raw.document_pages using gin (tsv);

-- ---------------------------------------------------------------- registry (approved identity design)

create table registry.geographies (
  geo_key         text primary key,              -- 'type:geoid'
  type            text not null,
  geoid           text not null,
  name            text,
  data            json not null
);

create table registry.sites (
  site_id         text primary key check (site_id ~ '^S-[0-9A-Z]{8}$'),
  state           text,
  county          text,
  precision       text,
  anchor_pt       geometry(Point, 4326),
  geom            geometry(MultiPolygon, 4326),
  note            text,
  geo             json,                          -- census codes (json keeps key order for exact export): state, county, cousub, place, cbsa, csa, zcta, tract
  place_geoid     text generated always as (geo->>'place') stored,
  county_geoid    text generated always as (geo->>'county') stored,
  cbsa_geoid      text generated always as (geo->>'cbsa') stored,
  ord             integer,                       -- position in the exported file
  created_at      timestamptz not null default now()
);
create index on registry.sites using gist (anchor_pt);
create index on registry.sites using gist (geom);
create index on registry.sites (cbsa_geoid, county_geoid, place_geoid);

create table registry.site_parcels (
  site_id         text not null references registry.sites,
  county          text not null default '',
  parcel_no       text not null,
  first_seen      date not null,
  last_seen       date,
  derived_from    text,
  partial         boolean,                       -- the site covers only part of this parcel
  ord             integer,
  unique (site_id, county, parcel_no, first_seen)
);
create index on registry.site_parcels (parcel_no);

create table registry.projects (
  project_id      text primary key check (project_id ~ '^P-[0-9A-Z]{8}$'),
  corridor        text not null,
  slug            text not null,
  title           text not null,
  city            text,
  jurisdiction_id text references ops.jurisdictions,
  type            text,
  status          text not null check (status in ('review', 'approved', 'building', 'done')),
  stage           text,
  summary         text,
  address         text,
  decides         text,
  location_note   text,
  first_issue     integer,
  site_id         text references registry.sites,
  cycle_key       text not null,                 -- 'app:<jurisdiction>:<number>' or 'seen:<date>'
  application_no  text,
  scope           text not null default '',
  geom            geometry(Geometry, 4326),   -- own shape for roads and linear projects only
  first_seen      date,
  last_seen       date,
  reviewed        boolean not null default false,
  closed_on       date,
  phase_of        text references registry.projects,
  extra           jsonb not null default '{}'::jsonb,    -- fields the site uses that have no column yet
  ord             integer,                               -- order in the corridor file (the front page uses it)
  updated_at      timestamptz not null default now(),
  unique (site_id, cycle_key, scope),            -- the composite identity rule, enforced by the database
  unique (corridor, slug)
);

create table registry.project_sites (
  project_id      text not null references registry.projects,
  site_id         text not null references registry.sites,
  primary key (project_id, site_id)
);

create table registry.milestones (
  project_id      text not null references registry.projects,
  date            date not null,
  kind            text not null,
  label           text not null,
  body            text,
  extra           jsonb not null default '{}'::jsonb,
  ord             integer,
  primary key (project_id, date, kind, label)
);

-- One document can support several projects (a council packet), so the key includes the project.
create table registry.source_refs (
  source_system   text not null,
  source_key      text not null,
  project_id      text not null references registry.projects,
  level           text,
  url             text,
  label           text,
  first_seen      date,
  last_seen       date,
  ord             integer,
  primary key (source_system, source_key, project_id)
);

create table registry.project_aliases (
  ord             integer,
  alias           text not null,
  kind            text not null check (kind in ('id', 'slug')),
  corridor        text not null default '',
  project_id      text not null references registry.projects,
  created         date,
  note            text,
  primary key (kind, corridor, alias)
);

create table registry.project_changes (
  id              bigint generated always as identity primary key,
  at              timestamptz not null default now(),
  action          text not null,
  project_id      text,
  data            json not null                  -- the log line as written
);

create table registry.review_queue (
  ord             integer,
  review_id       text primary key,
  created         date not null default current_date,
  status          text not null default 'open' check (status in ('open', 'resolved', 'dismissed')),
  kind            text not null,
  data            jsonb not null default '{}'::jsonb,
  resolved_at     timestamptz,
  resolution      jsonb
);

create table registry.organizations (
  ord             integer,
  org_id          text primary key check (org_id ~ '^O-[0-9A-Z]{8}$'),
  name            text not null,
  kind            text not null default 'unknown' check (kind in ('llc', 'corporation', 'partnership', 'trust', 'government', 'nonprofit', 'individual_dba', 'unknown')),
  data            jsonb not null default '{}'::jsonb
);

create table registry.org_registrations (
  registry        text not null,                 -- 'UT-DOC', 'IN-SOS'
  number          text not null,
  org_id          text not null references registry.organizations,
  primary key (registry, number)                 -- one registration number belongs to one organization
);

create table registry.project_parties (
  ord             integer,
  project_id      text not null references registry.projects,
  org_id          text not null references registry.organizations,
  role            text not null check (role in ('applicant', 'owner', 'developer', 'general_contractor', 'architect', 'engineer', 'tenant', 'lender', 'broker')),
  evidence        text,
  data            jsonb not null default '{}'::jsonb,
  primary key (project_id, org_id, role)
);

create table registry.org_relationships (
  ord             integer,
  child           text not null references registry.organizations,
  parent          text not null references registry.organizations,
  kind            text not null,
  evidence        text not null,
  confidence      numeric not null check (confidence between 0 and 1),
  reviewed        boolean not null default false,
  data            jsonb not null default '{}'::jsonb,
  primary key (child, parent, kind)
);

-- Noisy tips (Tier 4). Never published; used only to find an official record.
create table registry.radar_leads (
  lead_id         bigint generated always as identity primary key,
  created_at      timestamptz not null default now(),
  source          text not null,                 -- 'reader-tip', 'legal-notice', 'press', ...
  url             text,
  summary         text not null,
  jurisdiction_id text references ops.jurisdictions,
  status          text not null default 'new' check (status in ('new', 'checking', 'verified', 'dismissed')),
  verified_project text references registry.projects,
  note            text
);

-- Hand-edited corridor content that is not a project (map settings, deciders, meetings, sponsors),
-- kept whole so the site files round-trip exactly.
create table registry.corridor_files (
  corridor        text not null,
  file            text not null,                 -- 'projects.meta', 'meetings', 'sponsors'
  data            json not null,                 -- json, not jsonb: keeps the file's key order
  raw_text        text,                          -- the file exactly as hand-formatted; used while it still matches data
  updated_at      timestamptz not null default now(),
  primary key (corridor, file)
);

-- ---------------------------------------------------------------- publish views (public, read-only)

create view public.pub_projects with (security_invoker = false) as
select p.corridor,
       jsonb_strip_nulls(jsonb_build_object(
         'id', p.project_id, 'slug', p.slug, 'title', p.title, 'city', p.city, 'type', p.type,
         'status', p.status, 'stage', p.stage, 'summary', p.summary, 'address', p.address,
         'decides', p.decides, 'location_note', p.location_note, 'first_issue', p.first_issue,
         'site', p.site_id, 'cycle_key', p.cycle_key, 'application_no', p.application_no,
         'scope', p.scope, 'first_seen', p.first_seen, 'last_seen', p.last_seen, 'reviewed', p.reviewed,
         'geometry', st_asgeojson(coalesce(p.geom, s.geom, s.anchor_pt))::jsonb,
         'milestones', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object('date', m.date, 'kind', m.kind, 'label', m.label, 'body', m.body)) || m.extra
                                         order by m.ord, m.date)
                        from registry.milestones m where m.project_id = p.project_id)
       )) || p.extra as project
from registry.projects p
left join registry.sites s using (site_id)
where p.reviewed;                                 -- unreviewed records never reach the site

create view public.pub_coverage as
select c.corridor, c.product, j.jurisdiction_id, j.name, j.state, j.kind, c.since
from ops.coverage c join ops.jurisdictions j using (jurisdiction_id)
where c.until is null or c.until >= current_date;

-- ---------------------------------------------------------------- roles and access
-- Login users are created by Eric in the Supabase SQL editor with his own passwords:
--   create role scraper login password '...' in role pipeline_writer;
--   create role exporter login password '...' in role site_reader;

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'pipeline_writer') then create role pipeline_writer nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'site_reader') then create role site_reader nologin; end if;
end $$;

grant usage on schema ops, raw, extensions to pipeline_writer;
grant select on ops.sources, ops.jurisdictions, ops.coverage, ops.source_jurisdictions to pipeline_writer;
grant select, insert, update on ops.scrape_runs to pipeline_writer;
grant insert on ops.run_errors to pipeline_writer;
grant update (status, updated_at) on ops.sources to pipeline_writer;   -- to mark a source 'blocked'
grant select, insert, update on all tables in schema raw to pipeline_writer;
grant delete on raw.document_pages to pipeline_writer;              -- pages are replaced when a document changes
grant usage on all sequences in schema raw, ops to pipeline_writer;

grant usage on schema public to site_reader;
grant select on public.pub_projects, public.pub_coverage to site_reader;

-- Supabase API roles: the public key reads only the publish views; nothing else is exposed.
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'grant select on public.pub_projects, public.pub_coverage to anon';
  end if;
end $$;

-- Row-level security on every base table (no policies = no access through the API).
do $$
declare r record;
begin
  for r in select schemaname, tablename from pg_tables where schemaname in ('ops', 'raw', 'registry') loop
    execute format('alter table %I.%I enable row level security', r.schemaname, r.tablename);
  end loop;
end $$;

-- The pipeline role writes through RLS with explicit policies.
do $$
declare r record;
begin
  for r in select schemaname, tablename from pg_tables
           where schemaname = 'raw' or (schemaname = 'ops' and tablename in ('scrape_runs', 'run_errors', 'sources', 'jurisdictions', 'coverage', 'source_jurisdictions')) loop
    execute format('create policy pipeline_all on %I.%I to pipeline_writer using (true) with check (true)', r.schemaname, r.tablename);
  end loop;
end $$;
