-- Supabase advisor cleanup (2026-12-16).
--
-- 1. The two publish views run as the person reading them (security_invoker), not as their owner.
--    Row-level policies now say what the public key may read: reviewed projects, their sites and
--    milestones, and current coverage. Nothing else. The registry and ops schemas are still not
--    exposed through the API, so these grants are only reachable through the views.
-- 2. Every foreign key gets an index, and the three tables without a primary key get one.
--
-- Left as is on purpose (the advisor reports them as INFO / WARN):
-- * "RLS enabled, no policy" on app.* and most registry.* tables: deny-by-default. Nobody reads
--   those tables through the API; the portal reaches them only through the portal_* functions.
-- * "Signed-in users can execute SECURITY DEFINER function" on portal_*: that is how the portal
--   works. Each function checks who is calling (membership, plan, two-step login for admins)
--   before returning anything. portal_calendar_feed is the one anon function: the 64-character
--   private token is the key.

-- ---------------------------------------------------------------- 1. publish views

alter view public.pub_projects set (security_invoker = true);
alter view public.pub_coverage set (security_invoker = true);

do $$
declare readers text := 'site_reader';
        r text;
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then readers := 'anon, site_reader'; end if;

  execute format('grant usage on schema registry, ops to %s', readers);
  execute format('grant usage on schema extensions to %s', readers);
  execute format('grant select on registry.projects, registry.sites, registry.milestones to %s', readers);
  execute format('grant select on ops.coverage, ops.jurisdictions to %s', readers);

  execute format('create policy published on registry.projects for select to %s using (reviewed)', readers);
  execute format($p$create policy published on registry.sites for select to %s
                    using (exists (select 1 from registry.projects p where p.site_id = sites.site_id and p.reviewed))$p$, readers);
  execute format($p$create policy published on registry.milestones for select to %s
                    using (exists (select 1 from registry.projects p where p.project_id = milestones.project_id and p.reviewed))$p$, readers);
  execute format('create policy published on ops.coverage for select to %s using (until is null or until >= current_date)', readers);
  execute format('create policy published on ops.jurisdictions for select to %s using (true)', readers);
end $$;

-- ---------------------------------------------------------------- 2. indexes and primary keys

create index if not exists accounts_plan_idx              on app.accounts (plan);
create index if not exists calendar_tokens_account_idx    on app.calendar_tokens (account_id);
create index if not exists follows_project_idx            on app.follows (project_id);
create index if not exists invites_accepted_by_idx        on app.invites (accepted_by);
create index if not exists invites_invited_by_idx         on app.invites (invited_by);
create index if not exists stripe_events_account_idx      on app.stripe_events (account_id);
create index if not exists run_errors_run_idx             on ops.run_errors (run_id);
create index if not exists source_jurisdictions_jur_idx   on ops.source_jurisdictions (jurisdiction_id);
create index if not exists documents_run_idx              on raw.documents (run_id);
create index if not exists events_run_idx                 on raw.events (run_id);
create index if not exists filings_run_idx                on raw.filings (run_id);
create index if not exists notices_run_idx                on raw.notices (run_id);
create index if not exists permits_run_idx                on raw.permits (run_id);
create index if not exists recordings_run_idx             on raw.recordings (run_id);
create index if not exists sales_run_idx                  on raw.sales (run_id);
create index if not exists org_registrations_org_idx      on registry.org_registrations (org_id);
create index if not exists org_relationships_parent_idx   on registry.org_relationships (parent);
create index if not exists project_aliases_project_idx    on registry.project_aliases (project_id);
create index if not exists project_parties_org_idx        on registry.project_parties (org_id);
create index if not exists project_sites_site_idx         on registry.project_sites (site_id);
create index if not exists projects_jurisdiction_idx      on registry.projects (jurisdiction_id);
create index if not exists projects_phase_of_idx          on registry.projects (phase_of);
create index if not exists radar_leads_jurisdiction_idx   on registry.radar_leads (jurisdiction_id);
create index if not exists radar_leads_verified_idx       on registry.radar_leads (verified_project);
create index if not exists source_refs_project_idx        on registry.source_refs (project_id);

-- New primary keys are UUIDs (Eric's rule, 2026-12-16: every table gets a UUID key from the start).
-- site_parcels keeps its natural unique key (site + county + parcel + first seen) alongside.
alter table ops.run_errors     add column id uuid not null default gen_random_uuid() primary key;
alter table raw.versions       add column id uuid not null default gen_random_uuid() primary key;
alter table registry.site_parcels add column id uuid not null default gen_random_uuid() primary key;
