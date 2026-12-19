-- Zoned portal: light workspace on top of the map (2026-12-19).
--   "My criteria"  : saved parameters that decide what shows in Top opportunities (Pro, Team). One set per person.
--   Notes          : a private note per project (Pro, Team).
--   Pipeline stage : Watching / Contacted / Bidding / Won / Lost per project. Personal on Pro, one shared stage per project on Team.
-- Favorites already exist (app.follows). Access model unchanged: RLS on, no policies, only portal_* functions touch these tables.

update app.plans set features = features || array['criteria', 'workspace'] where plan in ('pro', 'team') and not 'criteria' = any (features);
update app.plans set features = features || array['team_pipeline'] where plan = 'team' and not 'team_pipeline' = any (features);

create table app.criteria (
  id          uuid primary key default gen_random_uuid(),
  account_id  uuid not null references app.accounts on delete cascade,
  user_id     uuid not null references auth.users on delete cascade,
  towns       text[] not null default '{}',                      -- empty = every town in the market
  types       text[] not null default '{}',                      -- empty = every commercial type
  statuses    text[] not null default '{review,approved}',
  bounds      jsonb,                                             -- optional drawn area [west, south, east, north]
  alerts      boolean not null default false,                    -- wants same-day alerts for new matches (alerts ship later)
  updated_at  timestamptz not null default now(),
  unique (account_id, user_id)
);
alter table app.criteria enable row level security;

create table app.project_notes (
  id          uuid primary key default gen_random_uuid(),
  account_id  uuid not null references app.accounts on delete cascade,
  user_id     uuid not null references auth.users on delete cascade,
  project_id  text not null references registry.projects on delete cascade,
  body        text not null check (length(body) between 1 and 4000),
  updated_at  timestamptz not null default now(),
  unique (account_id, user_id, project_id)
);
create index on app.project_notes (user_id);
alter table app.project_notes enable row level security;

create table app.pipeline (
  id          uuid primary key default gen_random_uuid(),
  account_id  uuid not null references app.accounts on delete cascade,
  owner_id    uuid references auth.users on delete cascade,      -- null = shared by the whole team
  project_id  text not null references registry.projects on delete cascade,
  stage       text not null check (stage in ('watching', 'contacted', 'bidding', 'won', 'lost')),
  updated_by  uuid references auth.users on delete set null,
  updated_at  timestamptz not null default now(),
  unique nulls not distinct (account_id, owner_id, project_id)
);
create index on app.pipeline (account_id);
alter table app.pipeline enable row level security;

create function app.require_project(p_account uuid, p_project text) returns void
language plpgsql stable security definer set search_path = '' as $$
begin
  if not exists (select 1 from registry.projects p join app.accounts a on a.account_id = p_account
                 where p.project_id = p_project and p.reviewed and p.corridor = a.corridor) then
    raise exception 'that project is not in your market' using errcode = '22023';
  end if;
end $$;
revoke all on function app.require_project(uuid, text) from public;

create function public.portal_criteria_get(p_account uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'criteria') then return null; end if;
  return (select jsonb_build_object('towns', c.towns, 'types', c.types, 'statuses', c.statuses, 'bounds', c.bounds,
                                    'alerts', c.alerts, 'updated_at', c.updated_at)
          from app.criteria c where c.account_id = p_account and c.user_id = auth.uid());
end $$;

-- Pass null towns/types/statuses and bounds to clear everything back to the default view.
create function public.portal_criteria_set(p_account uuid, p_towns text[], p_types text[], p_statuses text[], p_bounds jsonb, p_alerts boolean)
returns jsonb language plpgsql volatile security definer set search_path = '' as $$
declare v_towns text[] := coalesce(p_towns, '{}'); v_types text[] := coalesce(p_types, '{}');
        v_status text[] := coalesce(nullif(p_statuses, '{}'), '{review,approved}');
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'criteria') then raise exception 'saved criteria come with Pro' using errcode = '42501', hint = 'plan'; end if;
  if cardinality(v_towns) > 30 or cardinality(v_types) > 30 or exists (select 1 from unnest(v_towns || v_types) t where length(t) > 80) then
    raise exception 'too many choices' using errcode = '22023';
  end if;
  if exists (select 1 from unnest(v_status) s where s not in ('review', 'approved', 'building', 'done')) then
    raise exception 'unknown stage' using errcode = '22023';
  end if;
  if p_bounds is not null and (jsonb_typeof(p_bounds) <> 'array' or jsonb_array_length(p_bounds) <> 4
     or exists (select 1 from jsonb_array_elements(p_bounds) b where jsonb_typeof(b) <> 'number')
     or (p_bounds ->> 0)::float8 >= (p_bounds ->> 2)::float8 or (p_bounds ->> 1)::float8 >= (p_bounds ->> 3)::float8) then
    raise exception 'that map area does not look right' using errcode = '22023';
  end if;
  insert into app.criteria (account_id, user_id, towns, types, statuses, bounds, alerts)
  values (p_account, auth.uid(), v_towns, v_types, v_status, p_bounds, coalesce(p_alerts, false))
  on conflict (account_id, user_id) do update
    set towns = excluded.towns, types = excluded.types, statuses = excluded.statuses, bounds = excluded.bounds,
        alerts = excluded.alerts, updated_at = now();
  return jsonb_build_object('towns', v_towns, 'types', v_types, 'statuses', v_status, 'bounds', p_bounds, 'alerts', coalesce(p_alerts, false));
end $$;

create function public.portal_criteria_clear(p_account uuid) returns void
language plpgsql volatile security definer set search_path = '' as $$
begin
  perform app.require_live(p_account);
  delete from app.criteria where account_id = p_account and user_id = auth.uid();
end $$;

-- Notes are the caller's own. Stages: Pro = the caller's own; Team = one shared stage per project (with who set it).
create function public.portal_workspace(p_account uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare shared boolean;
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'workspace') then return jsonb_build_object('notes', '{}'::jsonb, 'stages', '{}'::jsonb); end if;
  shared := app.has_feature(p_account, 'team_pipeline');
  return jsonb_build_object(
    'shared', shared,
    'notes', coalesce((select jsonb_object_agg(n.project_id, n.body) from app.project_notes n
                       where n.account_id = p_account and n.user_id = auth.uid()), '{}'::jsonb),
    'stages', coalesce((select jsonb_object_agg(s.project_id, jsonb_build_object('stage', s.stage, 'updated_at', s.updated_at,
                          'by', (select split_part(u.email, '@', 1) from auth.users u where u.id = s.updated_by)))
                        from app.pipeline s where s.account_id = p_account
                          and ((shared and s.owner_id is null) or (not shared and s.owner_id = auth.uid()))), '{}'::jsonb));
end $$;

-- Empty text removes the note.
create function public.portal_note_set(p_account uuid, p_project text, p_body text) returns void
language plpgsql volatile security definer set search_path = '' as $$
declare v text := trim(coalesce(p_body, ''));
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'workspace') then raise exception 'notes come with Pro' using errcode = '42501', hint = 'plan'; end if;
  perform app.require_project(p_account, p_project);
  if length(v) > 4000 then raise exception 'notes are limited to 4,000 characters' using errcode = '22023'; end if;
  if v = '' then
    delete from app.project_notes where account_id = p_account and user_id = auth.uid() and project_id = p_project;
  else
    insert into app.project_notes (account_id, user_id, project_id, body) values (p_account, auth.uid(), p_project, v)
    on conflict (account_id, user_id, project_id) do update set body = excluded.body, updated_at = now();
  end if;
end $$;

-- Null stage removes it.
create function public.portal_stage_set(p_account uuid, p_project text, p_stage text) returns void
language plpgsql volatile security definer set search_path = '' as $$
declare v_owner uuid;
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'workspace') then raise exception 'the pipeline comes with Pro' using errcode = '42501', hint = 'plan'; end if;
  perform app.require_project(p_account, p_project);
  v_owner := case when app.has_feature(p_account, 'team_pipeline') then null else auth.uid() end;
  if p_stage is null then
    delete from app.pipeline where account_id = p_account and project_id = p_project and owner_id is not distinct from v_owner;
  else
    if p_stage not in ('watching', 'contacted', 'bidding', 'won', 'lost') then raise exception 'unknown stage' using errcode = '22023'; end if;
    insert into app.pipeline (account_id, owner_id, project_id, stage, updated_by) values (p_account, v_owner, p_project, p_stage, auth.uid())
    on conflict (account_id, owner_id, project_id) do update set stage = excluded.stage, updated_by = excluded.updated_by, updated_at = now();
  end if;
end $$;

do $$
declare f text;
begin
  foreach f in array array['portal_criteria_get(uuid)', 'portal_criteria_set(uuid, text[], text[], text[], jsonb, boolean)',
                           'portal_criteria_clear(uuid)', 'portal_workspace(uuid)', 'portal_note_set(uuid, text, text)',
                           'portal_stage_set(uuid, text, text)'] loop
    execute format('revoke all on function public.%s from public', f);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on function public.%s from anon, authenticated, service_role', f);
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format('grant execute on function public.%s to authenticated', f);
    end if;
  end loop;
end $$;

-- The corridor's meetings file (city council and commission meetings, with agenda links and the projects on each agenda),
-- for the "This week" calendar. Every plan can read it. Same file the free site publishes at /data/<corridor>/meetings.json.
create function public.portal_meetings(p_account uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare a app.accounts;
begin
  a := app.require_live(p_account);
  return coalesce((select cf.data::jsonb -> 'meetings' from registry.corridor_files cf where cf.corridor = a.corridor and cf.file = 'meetings'), '[]'::jsonb);
end $$;
revoke all on function public.portal_meetings(uuid) from public;
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then revoke all on function public.portal_meetings(uuid) from anon, authenticated, service_role; end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then grant execute on function public.portal_meetings(uuid) to authenticated; end if;
end $$;
