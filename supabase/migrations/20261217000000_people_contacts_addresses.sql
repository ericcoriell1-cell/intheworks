-- People, contact points and shared addresses (2026-12-17).
--
-- How the pieces fit:
--   organizations --< org_relationships >-- organizations      (parent / child companies, existing)
--   organizations --< person_org_roles >-- people              (officer, manager, agent ... over time)
--   projects      --< project_parties  >-- organizations       (existing)
--   projects      --< project_people   >-- people              (the person named on an application)
--   organizations / people --< contact_points --< contact_checks   (email, phone, website; history kept)
--   organizations / people / sites --< address_links >-- addresses  (one geocoded address, shared)
--
-- Location: a project's place is its site (geometry + Census codes). Organizations and people get
-- places through addresses, which carry the same Census codes, and an address can point at the site
-- it describes. So "everything at this parcel" and "everything in this county" use the same keys.
--
-- Rules built into the tables:
-- * Every new table has a UUID primary key. People also get a readable id (H-XXXXXXXX).
-- * Every link (role, project person, address link, contact point) needs evidence and a source and
--   starts unreviewed. Marking one reviewed needs a reviewed_at time.
-- * History is kept, never overwritten: a changed role, address or contact gets a new row and the old
--   one is closed (valid_to / status 'superseded'). Verification checks are their own rows.
-- * Only people acting in a business or public role are stored, and only business contact points:
--   there is no "personal" scope or "home" address role to put one in. Purchased lists stay in raw.*
--   until a person reviews them.
-- * Nothing here is published. RLS is on with no policies and no grants to the public key or the
--   pipeline role; these tables are reached only by admin (and later by portal_* functions).
-- * Foreign keys to the round-tripped tables (organizations, sites, projects) are DEFERRABLE INITIALLY
--   DEFERRED, so tools/supabase_sync.py can still delete and reload those tables in one transaction;
--   the check runs at commit, and fails if a linked row did not come back.

-- ---------------------------------------------------------------- addresses

create table registry.addresses (
  address_id      uuid primary key default gen_random_uuid(),
  line1           text not null,
  line2           text,
  city            text,
  state           text,
  postal_code     text,
  country         text not null default 'US',
  norm_key        text not null unique,            -- normalized full address, the match key
  kind            text not null default 'street' check (kind in ('street', 'po_box', 'virtual_mailbox', 'registered_agent_office', 'unknown')),
  point           geometry(Point, 4326),
  geocode_source  text,                            -- 'census-geocoder', 'ugrc', 'parcel-centroid', 'manual'
  geocode_precision text check (geocode_precision in ('rooftop', 'parcel', 'interpolated', 'zip', 'city')),
  geo             json,                            -- same Census codes as registry.sites.geo
  place_geoid     text generated always as (geo->>'place') stored,
  county_geoid    text generated always as (geo->>'county') stored,
  cbsa_geoid      text generated always as (geo->>'cbsa') stored,
  site_id         text references registry.sites deferrable initially deferred,   -- the site this address describes, if any
  first_seen      date,
  last_seen       date,
  created_at      timestamptz not null default now()
);
create index on registry.addresses using gist (point);
create index on registry.addresses (cbsa_geoid, county_geoid, place_geoid);
create index on registry.addresses (site_id);

-- ---------------------------------------------------------------- people

create table registry.people (
  person_uuid     uuid primary key default gen_random_uuid(),
  person_id       text not null unique check (person_id ~ '^H-[0-9A-Z]{8}$'),
  full_name       text not null,
  given_name      text,
  family_name     text,
  name_key        text not null,                   -- lowercased, punctuation stripped, for matching
  capacity        text not null check (capacity in ('business', 'public_official', 'professional', 'registered_agent')),
  reviewed        boolean not null default false,
  reviewed_at     timestamptz,
  note            text,
  data            jsonb not null default '{}'::jsonb,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  check (not reviewed or reviewed_at is not null)
);
create index on registry.people (name_key);

-- A person's role at an organization, over time. A new term or title is a new row.
create table registry.person_org_roles (
  id              uuid primary key default gen_random_uuid(),
  person_uuid     uuid not null references registry.people,
  org_id          text not null references registry.organizations deferrable initially deferred,
  role            text not null check (role in ('officer', 'director', 'manager', 'member', 'registered_agent', 'principal', 'employee', 'contact')),
  title           text,
  valid_from      date,
  valid_to        date,
  source          text not null,                   -- 'UT-DOC', 'TX-SOS', 'application', 'website', ...
  source_ref      text,                            -- url or raw.<table>:<source_key>
  evidence        text not null,
  confidence      numeric not null default 1 check (confidence between 0 and 1),
  reviewed        boolean not null default false,
  reviewed_at     timestamptz,
  first_seen      date not null default current_date,
  last_seen       date,
  check (not reviewed or reviewed_at is not null),
  check (valid_to is null or valid_from is null or valid_to >= valid_from),
  unique nulls not distinct (person_uuid, org_id, role, valid_from)
);
create index on registry.person_org_roles (org_id);

-- The person named on a project, and which organization they were acting for.
create table registry.project_people (
  id              uuid primary key default gen_random_uuid(),
  project_id      text not null references registry.projects deferrable initially deferred,
  person_uuid     uuid not null references registry.people,
  on_behalf_of    text references registry.organizations deferrable initially deferred,
  role            text not null check (role in ('applicant', 'owner', 'developer', 'general_contractor', 'architect', 'engineer', 'tenant', 'lender', 'broker', 'agent')),
  source          text not null,
  source_ref      text,
  evidence        text not null,
  reviewed        boolean not null default false,
  reviewed_at     timestamptz,
  first_seen      date not null default current_date,
  last_seen       date,
  check (not reviewed or reviewed_at is not null),
  unique (project_id, person_uuid, role)
);
create index on registry.project_people (person_uuid);
create index on registry.project_people (on_behalf_of);

-- ---------------------------------------------------------------- contact points

create table registry.contact_points (
  id              uuid primary key default gen_random_uuid(),
  org_id          text references registry.organizations deferrable initially deferred,
  person_uuid     uuid references registry.people,
  kind            text not null check (kind in ('email', 'phone', 'website', 'fax')),
  value           text not null,                   -- as found
  value_norm      text not null,                   -- lowercased email, E.164 phone, bare host for websites
  label           text,                            -- 'main office', 'permits desk'
  scope           text not null check (scope in ('business', 'role_account', 'public_listing')),
  source          text not null,
  source_ref      text,
  evidence        text not null,
  status          text not null default 'active' check (status in ('active', 'bounced', 'disconnected', 'superseded')),
  verified        boolean not null default false,  -- copied from the latest contact_checks row
  last_checked    date,                            -- copied from the latest contact_checks row
  valid_from      date not null default current_date,
  valid_to        date,
  reviewed        boolean not null default false,
  reviewed_at     timestamptz,
  created_at      timestamptz not null default now(),
  check (num_nonnulls(org_id, person_uuid) = 1),
  check (not reviewed or reviewed_at is not null),
  check (status <> 'superseded' or valid_to is not null)
);
create index on registry.contact_points (org_id);
create index on registry.contact_points (person_uuid);
create index on registry.contact_points (kind, value_norm);
-- One open row per owner and value; a re-found contact updates last_seen elsewhere, not a duplicate.
create unique index contact_points_one_open on registry.contact_points
  (coalesce(org_id, ''), coalesce(person_uuid::text, ''), kind, value_norm) where valid_to is null;

-- Every verification attempt, kept. The latest one sets contact_points.verified / last_checked.
create table registry.contact_checks (
  id              uuid primary key default gen_random_uuid(),
  contact_id      uuid not null references registry.contact_points on delete cascade,
  checked_at      timestamptz not null default now(),
  method          text not null,                   -- 'hunter-verify', 'call', 'bounce', 'manual'
  result          text not null check (result in ('valid', 'invalid', 'risky', 'unknown')),
  detail          jsonb not null default '{}'::jsonb
);
create index on registry.contact_checks (contact_id, checked_at desc);

create function registry.contact_checks_apply() returns trigger
language plpgsql set search_path = registry, pg_catalog as $$
begin
  update registry.contact_points c
     set verified = (new.result = 'valid'),
         last_checked = new.checked_at::date,
         status = case when new.result = 'invalid' and c.kind = 'email' then 'bounced'
                       when new.result = 'invalid' and c.kind = 'phone' then 'disconnected'
                       else c.status end
   where c.id = new.contact_id
     and (c.last_checked is null or c.last_checked <= new.checked_at::date);
  return new;
end $$;
create trigger contact_checks_apply after insert on registry.contact_checks
  for each row execute function registry.contact_checks_apply();

-- ---------------------------------------------------------------- address links

create table registry.address_links (
  id              uuid primary key default gen_random_uuid(),
  address_id      uuid not null references registry.addresses,
  org_id          text references registry.organizations deferrable initially deferred,
  person_uuid     uuid references registry.people,
  site_id         text references registry.sites deferrable initially deferred,
  role            text not null check (role in ('principal_office', 'mailing', 'registered_office', 'business_location', 'situs')),
  source          text not null,
  source_ref      text,
  evidence        text not null,
  valid_from      date not null default current_date,
  valid_to        date,
  reviewed        boolean not null default false,
  reviewed_at     timestamptz,
  check (num_nonnulls(org_id, person_uuid, site_id) = 1),
  check (not reviewed or reviewed_at is not null),
  check (role <> 'situs' or site_id is not null)
);
create index on registry.address_links (address_id);
create index on registry.address_links (org_id);
create index on registry.address_links (person_uuid);
create index on registry.address_links (site_id);
create unique index address_links_one_open on registry.address_links
  (address_id, coalesce(org_id, ''), coalesce(person_uuid::text, ''), coalesce(site_id, ''), role) where valid_to is null;

-- ---------------------------------------------------------------- lock down

do $$
declare t text;
begin
  foreach t in array array['addresses', 'people', 'person_org_roles', 'project_people', 'contact_points', 'contact_checks', 'address_links'] loop
    execute format('alter table registry.%I enable row level security', t);
    execute format('revoke all on registry.%I from public', t);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on registry.%I from anon, authenticated', t);
    end if;
  end loop;
end $$;
revoke execute on function registry.contact_checks_apply() from public;

-- ---------------------------------------------------------------- where each value came from

-- One row per (record, field, source) observation, append-only. The value shown on the record is the
-- chosen one; this table keeps every source that reported a value for that field and when, so any
-- attribute (a name, an address line, an org's kind, a geocode) can be traced and disagreements seen.
-- Links and contact points carry their own source columns; this covers the fields on the records.
create table registry.attribute_sources (
  id              uuid primary key default gen_random_uuid(),
  entity          text not null check (entity in ('organization', 'person', 'address', 'site', 'project')),
  entity_key      text not null,                   -- org_id / person_id / address_id / site_id / project_id
  field           text not null,
  value           jsonb not null,
  source          text not null,                   -- 'UT-DOC', 'application', 'census-geocoder', 'manual', ...
  source_ref      text,                            -- url or raw.<table>:<source_key>
  observed_on     date not null default current_date,
  chosen          boolean not null default false,  -- this observation is the value the record shows now
  recorded_at     timestamptz not null default now()
);
create index on registry.attribute_sources (entity, entity_key, field);
create unique index attribute_sources_one_chosen on registry.attribute_sources (entity, entity_key, field) where chosen;
alter table registry.attribute_sources enable row level security;
revoke all on registry.attribute_sources from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on registry.attribute_sources from anon, authenticated;
  end if;
end $$;
