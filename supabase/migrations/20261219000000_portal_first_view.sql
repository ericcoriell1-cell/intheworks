-- Zoned portal: first-view map (2026-12-19).
--
-- 1. Contact suppression list. A removal request (privacy@) adds the email, phone or whole domain
--    here; portal_projects never returns a suppressed contact, even if a collector finds it again.
-- 2. Parties carry business contact points (from registry.contact_points, reviewed and active only),
--    instead of the old free-form organizations.data contact blob. Contacts still go to Pro and Team only.
-- 3. Each project carries the next meeting of the body that decides it (from the corridor's meetings
--    file), so the portal can show "next decision meeting" without guessing.
-- 4. Watch areas: a saved map view per person (Pro and Team). Alerts for saved areas come later.
--
-- Access model is unchanged: tables are RLS-on with no policies; only the portal_* functions read them.

-- ---------------------------------------------------------------- 1. suppression list

create table registry.contact_suppressions (
  id              uuid primary key default gen_random_uuid(),
  kind            text not null check (kind in ('email', 'phone', 'domain')),
  value_norm      text not null check (value_norm = lower(value_norm)),   -- same normal form as contact_points.value_norm
  reason          text,
  requested_via   text,                                                   -- e.g. 'privacy@ request 2026-12-20'
  created_at      timestamptz not null default now(),
  unique (kind, value_norm)
);
alter table registry.contact_suppressions enable row level security;
comment on table registry.contact_suppressions is
  'Removal requests. A domain row hides every email at that domain. Checked by portal_projects before any contact is shown.';

-- ---------------------------------------------------------------- 2 + 3. next meeting, parties with contacts

-- The next meeting of the body that decides a project, from the corridor's meetings file.
-- "confirmed" is true only for meetings on an adopted schedule or a posted agenda.
create function app.next_meeting(p_corridor text, p_decides text) returns jsonb
language sql stable set search_path = '' as $$
  select jsonb_strip_nulls(jsonb_build_object(
           'date', mm ->> 'date', 'time', mm ->> 'time', 'body', dd ->> 'body', 'city', mm ->> 'city',
           'confirmed', coalesce((mm ->> 'confirmed')::boolean, false)))
  from (select cf.data::jsonb -> 'deciders' -> p_decides as dd
        from registry.corridor_files cf where cf.corridor = p_corridor and cf.file = 'projects.meta') d,
       registry.corridor_files mf,
       jsonb_array_elements(mf.data::jsonb -> 'meetings') mm
  where p_decides is not null and mf.corridor = p_corridor and mf.file = 'meetings'
    and (mm ->> 'city') || ' ' || (mm ->> 'body') = dd ->> 'body'
    and (mm ->> 'date')::date >= current_date
  order by (mm ->> 'date')::date
  limit 1
$$;
revoke all on function app.next_meeting(text, text) from public;

create or replace function public.portal_projects(p_account uuid, p_project text default null) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare a app.accounts;
        contacts boolean;
begin
  a := app.require_live(p_account);
  contacts := app.has_feature(p_account, 'contacts');
  return coalesce((
    select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
      'id', p.project_id, 'slug', p.slug, 'title', p.title, 'city', p.city, 'type', p.type,
      'status', p.status, 'stage', p.stage, 'summary', p.summary, 'address', p.address,
      'decides', p.decides,
      'decider', (select cf.data::jsonb -> 'deciders' -> p.decides from registry.corridor_files cf
                  where cf.corridor = p.corridor and cf.file = 'projects.meta'),
      'next_meeting', app.next_meeting(p.corridor, p.decides),
      'location_note', p.location_note, 'application_no', p.application_no,
      'first_seen', p.first_seen, 'last_seen', p.last_seen,
      'geometry', app.geojson(coalesce(p.geom, s.geom, s.anchor_pt)),
      'parcels', (select jsonb_agg(sp.parcel_no order by sp.ord) from registry.site_parcels sp where sp.site_id = p.site_id),
      'milestones', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object('date', ms.date, 'kind', ms.kind, 'label', ms.label, 'body', ms.body))
                                      order by ms.date, ms.ord)
                     from registry.milestones ms where ms.project_id = p.project_id),
      'sources', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object('label', r.label, 'url', r.url, 'date', r.last_seen))
                                   order by r.last_seen desc nulls last, r.ord)
                  from registry.source_refs r where r.project_id = p.project_id and r.url is not null),
      -- Names as filed go to every plan. Business contact points (reviewed, active, not suppressed) go to Pro and Team.
      'parties', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
                           'role', pp.role, 'name', o.name, 'kind', o.kind,
                           'contacts', case when contacts then (
                             select jsonb_agg(jsonb_build_object('kind', c.kind, 'value', c.value, 'label', c.label, 'verified', c.verified)
                                              order by c.kind, c.created_at)
                             from registry.contact_points c
                             where c.org_id = o.org_id and c.status = 'active' and c.valid_to is null and c.reviewed
                               and c.kind in ('email', 'phone', 'website')
                               and c.scope in ('business', 'role_account', 'public_listing')
                               and not exists (select 1 from registry.contact_suppressions s
                                               where (s.kind = c.kind and s.value_norm = c.value_norm)
                                                  or (s.kind = 'domain' and c.kind = 'email' and split_part(c.value_norm, '@', 2) = s.value_norm))
                           ) end)) order by pp.ord)
                  from registry.project_parties pp join registry.organizations o using (org_id)
                  where pp.project_id = p.project_id),
      'followed', exists (select 1 from app.follows f where f.user_id = auth.uid() and f.project_id = p.project_id)
    )) order by p.last_seen desc nulls last, p.ord)
    from registry.projects p
    left join registry.sites s using (site_id)
    where p.reviewed and p.corridor = a.corridor
      and (p_project is null or p.project_id = p_project)
  ), '[]'::jsonb);
end $$;

-- ---------------------------------------------------------------- 4. watch areas

create table app.watch_areas (
  id              uuid primary key default gen_random_uuid(),
  account_id      uuid not null references app.accounts on delete cascade,
  user_id         uuid not null references auth.users on delete cascade,
  name            text not null check (length(name) between 1 and 80),
  bounds          jsonb not null,                       -- [west, south, east, north]
  filters         jsonb not null default '{}'::jsonb,   -- what was filtered when it was saved (view, towns, statuses)
  created_at      timestamptz not null default now()
);
create index on app.watch_areas (user_id);
create index on app.watch_areas (account_id);
alter table app.watch_areas enable row level security;

create function public.portal_watch_areas(p_account uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'watch_areas') then return '[]'::jsonb; end if;
  return coalesce((select jsonb_agg(jsonb_build_object('id', w.id, 'name', w.name, 'bounds', w.bounds, 'filters', w.filters,
                                                       'created_at', w.created_at) order by w.created_at)
                   from app.watch_areas w where w.account_id = p_account and w.user_id = auth.uid()), '[]'::jsonb);
end $$;

create function public.portal_save_watch_area(p_account uuid, p_name text, p_bounds jsonb, p_filters jsonb default '{}'::jsonb) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare v_id uuid;
        v_name text := trim(coalesce(p_name, ''));
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'watch_areas') then raise exception 'watch areas come with Pro' using errcode = '42501', hint = 'plan'; end if;
  if length(v_name) not between 1 and 80 then raise exception 'give the watch area a short name' using errcode = '22023'; end if;
  if jsonb_typeof(p_bounds) <> 'array' or jsonb_array_length(p_bounds) <> 4
     or exists (select 1 from jsonb_array_elements(p_bounds) b where jsonb_typeof(b) <> 'number') then
    raise exception 'bounds must be [west, south, east, north]' using errcode = '22023';
  end if;
  if (p_bounds ->> 0)::float8 not between -180 and 180 or (p_bounds ->> 2)::float8 not between -180 and 180
     or (p_bounds ->> 1)::float8 not between -90 and 90 or (p_bounds ->> 3)::float8 not between -90 and 90
     or (p_bounds ->> 0)::float8 >= (p_bounds ->> 2)::float8 or (p_bounds ->> 1)::float8 >= (p_bounds ->> 3)::float8 then
    raise exception 'that map area does not look right' using errcode = '22023';
  end if;
  if (select count(*) from app.watch_areas where user_id = auth.uid() and account_id = p_account) >= 20 then
    raise exception 'you can save up to 20 watch areas' using errcode = '42501';
  end if;
  insert into app.watch_areas (account_id, user_id, name, bounds, filters)
  values (p_account, auth.uid(), v_name, p_bounds, coalesce(p_filters, '{}'::jsonb)) returning id into v_id;
  insert into app.audit (account_id, user_id, action, data) values (p_account, auth.uid(), 'watch_area_saved', jsonb_build_object('id', v_id));
  return jsonb_build_object('id', v_id, 'name', v_name, 'bounds', p_bounds, 'filters', coalesce(p_filters, '{}'::jsonb));
end $$;

create function public.portal_delete_watch_area(p_account uuid, p_id uuid) returns void
language plpgsql volatile security definer set search_path = '' as $$
begin
  perform app.require_live(p_account);
  delete from app.watch_areas where id = p_id and account_id = p_account and user_id = auth.uid();
end $$;

-- ---------------------------------------------------------------- who can call what

do $$
declare f text;
begin
  foreach f in array array['portal_watch_areas(uuid)', 'portal_save_watch_area(uuid, text, jsonb, jsonb)', 'portal_delete_watch_area(uuid, uuid)'] loop
    execute format('revoke all on function public.%s from public', f);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on function public.%s from anon, authenticated, service_role', f);
    end if;
  end loop;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    grant execute on function public.portal_watch_areas(uuid), public.portal_save_watch_area(uuid, text, jsonb, jsonb),
      public.portal_delete_watch_area(uuid, uuid) to authenticated;
  end if;
end $$;
