-- Zoned subscriber portal, step 1 (design approved by Eric 2026-12-16).
--
-- Accounts (one company, one corridor per subscription), people and roles, seats, plans and
-- what each plan unlocks, follows, private calendar feeds, and the Stripe sync.
--
-- Access model: the app schema is NOT exposed through the Supabase API and every table has RLS on
-- with no policies. The portal talks to the database only through the public.portal_* functions
-- below. They run as the owner, check who is calling (auth.uid(), and auth.jwt() 'aal' for
-- two-step login) and what their plan allows, and return only that. So a locked layer stays locked
-- for the web portal, a copied link, or a future phone app alike.
--
-- Sign-in itself is Supabase Auth: a 6-digit emailed code, or Google / Microsoft. Owners and admins
-- must use two-step login (authenticator app) for anything that changes the team or billing.

create schema if not exists app;
revoke all on schema app from public;

-- ---------------------------------------------------------------- plans (prices live in Stripe)

create table app.plans (
  plan            text primary key check (plan in ('brief', 'pro', 'team')),
  seats_included  integer not null,
  seats_max       integer,                       -- null = extra seats can be bought
  features        text[] not null
);

-- The approved tier table (2026-12-16). Feature names are what the portal and the functions check.
insert into app.plans (plan, seats_included, seats_max, features) values
  ('brief', 1, 1, array['issue', 'tracker', 'party_names', 'follow', 'calendar', 'map_projects', 'issue_search']),
  ('pro',   2, null, array['issue', 'tracker', 'party_names', 'follow', 'calendar', 'map_projects', 'issue_search',
                         'search', 'saved_views', 'watch_areas', 'alerts', 'permits', 'transfers', 'downloads',
                         'contacts']),
  ('team',  6, 6, array['issue', 'tracker', 'party_names', 'follow', 'calendar', 'map_projects', 'issue_search',
                         'search', 'saved_views', 'watch_areas', 'alerts', 'permits', 'transfers', 'downloads',
                         'contacts', 'share', 'crm_export', 'deck', 'assign', 'invoice']);

-- ---------------------------------------------------------------- accounts and people

create table app.accounts (
  account_id      uuid primary key default gen_random_uuid(),
  name            text not null,                 -- the company
  corridor        text not null,                 -- one corridor per subscription ('lehi' = North Utah County)
  plan            text not null references app.plans,
  status          text not null default 'none'
                  check (status in ('trialing', 'active', 'past_due', 'unpaid', 'incomplete', 'canceled', 'comp', 'none')),
  extra_seats     integer not null default 0 check (extra_seats >= 0),
  founding        boolean not null default false,
  billing         text not null default 'card' check (billing in ('card', 'invoice')),
  interval        text check (interval in ('month', 'year')),
  stripe_customer_id     text unique,
  stripe_subscription_id text unique,
  trial_ends_at       timestamptz,
  current_period_end  timestamptz,
  canceled_at         timestamptz,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

create table app.members (
  account_id      uuid not null references app.accounts on delete cascade,
  user_id         uuid not null references auth.users on delete cascade,
  role            text not null check (role in ('owner', 'admin', 'member')),
  added_at        timestamptz not null default now(),
  primary key (account_id, user_id)
);
create index on app.members (user_id);

-- A seat is held from the moment someone is invited. The person joins the first time they sign in
-- with that email (code or Google/Microsoft); Stripe checkout creates the owner's invite.
create table app.invites (
  invite_id       uuid primary key default gen_random_uuid(),
  account_id      uuid not null references app.accounts on delete cascade,
  email           text not null check (email = lower(email)),
  role            text not null check (role in ('owner', 'admin', 'member')),
  invited_by      uuid references auth.users on delete set null,
  created_at      timestamptz not null default now(),
  accepted_at     timestamptz,
  accepted_by     uuid references auth.users on delete set null,
  revoked_at      timestamptz
);
create unique index invites_open on app.invites (account_id, email) where accepted_at is null and revoked_at is null;
create index on app.invites (email) where accepted_at is null and revoked_at is null;

create table app.follows (
  user_id         uuid not null references auth.users on delete cascade,
  project_id      text not null references registry.projects,
  created_at      timestamptz not null default now(),
  primary key (user_id, project_id)
);

-- Private calendar feed: the token is the whole secret, so it is long and can be rotated.
create table app.calendar_tokens (
  token           text primary key default (replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', '')),
  user_id         uuid not null references auth.users on delete cascade,
  account_id      uuid not null references app.accounts on delete cascade,
  created_at      timestamptz not null default now(),
  revoked_at      timestamptz
);
create unique index calendar_tokens_live on app.calendar_tokens (user_id, account_id) where revoked_at is null;

-- Every Stripe event once (Stripe retries), kept for support questions.
create table app.stripe_events (
  event_id        text primary key,
  type            text not null,
  account_id      uuid references app.accounts on delete set null,
  received_at     timestamptz not null default now()
);

create table app.audit (
  id              bigint generated always as identity primary key,
  at              timestamptz not null default now(),
  account_id      uuid,
  user_id         uuid,
  action          text not null,
  data            jsonb not null default '{}'::jsonb
);

-- Market names for display; the corridor key stays the short one used everywhere else.
create table app.corridors (
  corridor        text primary key,
  market          text not null,                 -- what buyers call the territory (Eric, 2026-12-16)
  state           text not null
);
insert into app.corridors values
  ('lehi', 'North Utah County', 'UT'),
  ('jeffersonville', 'Southern Indiana', 'IN');

do $$
declare r record;
begin
  for r in select tablename from pg_tables where schemaname = 'app' loop
    execute format('alter table app.%I enable row level security', r.tablename);
  end loop;
end $$;

-- ---------------------------------------------------------------- helpers (not callable from the API)

-- GeoJSON helper. PostGIS lives in "extensions" on Supabase but in "public" on
-- the CI image, so the schema is looked up here once instead of hard-coded.
do $do$
declare s text := (select extnamespace::regnamespace::text from pg_extension where extname = 'postgis');
begin
  execute format($f$
    create function app.geojson(g %1$I.geometry) returns jsonb
    language sql immutable set search_path = '' as
    'select %1$I.st_asgeojson(g)::jsonb'$f$, s);
end
$do$;

create function app.seat_limit(a app.accounts) returns integer
language sql stable set search_path = '' as $$
  select case when p.seats_max is null then p.seats_included + a.extra_seats
              else least(p.seats_max, p.seats_included + a.extra_seats) end
  from app.plans p where p.plan = a.plan
$$;

-- Paying, trialing, comped, or within 7 days of a failed renewal.
create function app.is_live(a app.accounts) returns boolean
language sql stable set search_path = '' as $$
  select a.status in ('trialing', 'active', 'comp')
      or (a.status = 'past_due' and now() < coalesce(a.current_period_end, now()) + interval '7 days')
$$;

create function app.seats_used(p_account uuid) returns integer
language sql stable set search_path = '' as $$
  select (select count(*) from app.members m where m.account_id = p_account)::int
       + (select count(*) from app.invites i where i.account_id = p_account
                 and i.accepted_at is null and i.revoked_at is null)::int
$$;

create function app.my_role(p_account uuid) returns text
language sql stable set search_path = '' as $$
  select m.role from app.members m where m.account_id = p_account and m.user_id = auth.uid()
$$;

create function app.has_feature(p_account uuid, p_feature text) returns boolean
language sql stable set search_path = '' as $$
  select exists (select 1 from app.accounts a join app.plans p using (plan)
                 join app.members m on m.account_id = a.account_id and m.user_id = auth.uid()
                 where a.account_id = p_account and app.is_live(a) and p_feature = any (p.features))
$$;

-- Team and billing changes need an owner or admin who signed in with two-step login.
create function app.require_admin(p_account uuid) returns void
language plpgsql stable set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'not signed in' using errcode = '28000'; end if;
  if coalesce(app.my_role(p_account), '') not in ('owner', 'admin') then
    raise exception 'only the account owner or an admin can do that' using errcode = '42501';
  end if;
  if coalesce(auth.jwt() ->> 'aal', 'aal1') <> 'aal2' then
    raise exception 'two-step login required' using errcode = '42501', hint = 'mfa';
  end if;
end $$;

create function app.require_live(p_account uuid) returns app.accounts
language plpgsql stable set search_path = '' as $$
declare a app.accounts;
begin
  if auth.uid() is null then raise exception 'not signed in' using errcode = '28000'; end if;
  select x.* into a from app.accounts x join app.members m using (account_id)
  where x.account_id = p_account and m.user_id = auth.uid();
  if a.account_id is null then raise exception 'no access to that account' using errcode = '42501'; end if;
  if not app.is_live(a) then raise exception 'subscription is not active' using errcode = '42501', hint = 'billing'; end if;
  return a;
end $$;

-- Join any account that invited this person's email, while seats allow (seats were held at invite time).
create function app.accept_invites() returns void
language plpgsql volatile set search_path = '' as $$
declare v_email text := lower(coalesce(auth.jwt() ->> 'email', ''));
        i record;
begin
  if auth.uid() is null or v_email = '' then return; end if;
  for i in select * from app.invites where email = v_email and accepted_at is null and revoked_at is null for update loop
    insert into app.members (account_id, user_id, role) values (i.account_id, auth.uid(), i.role)
    on conflict (account_id, user_id) do nothing;
    update app.invites set accepted_at = now(), accepted_by = auth.uid() where invite_id = i.invite_id;
    insert into app.audit (account_id, user_id, action, data) values (i.account_id, auth.uid(), 'joined', jsonb_build_object('role', i.role));
  end loop;
end $$;

-- ---------------------------------------------------------------- portal API (signed-in people)

-- Who am I, which accounts, what each plan unlocks. Also accepts pending invites.
create function public.portal_session() returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare out jsonb;
begin
  if auth.uid() is null then raise exception 'not signed in' using errcode = '28000'; end if;
  perform app.accept_invites();
  select jsonb_build_object(
    'user', jsonb_build_object('id', auth.uid(), 'email', auth.jwt() ->> 'email'),
    'aal', coalesce(auth.jwt() ->> 'aal', 'aal1'),
    'accounts', coalesce(jsonb_agg(jsonb_build_object(
        'account_id', a.account_id, 'name', a.name, 'corridor', a.corridor,
        'market', coalesce(c.market, a.corridor), 'plan', a.plan, 'status', a.status,
        'live', app.is_live(a), 'role', m.role, 'founding', a.founding, 'billing', a.billing,
        'interval', a.interval, 'seats_used', app.seats_used(a.account_id), 'seat_limit', app.seat_limit(a),
        'extra_seats_allowed', p.seats_max is null, 'features', to_jsonb(p.features),
        'trial_ends_at', a.trial_ends_at, 'current_period_end', a.current_period_end,
        'has_billing', a.stripe_customer_id is not null)
      order by a.created_at), '[]'::jsonb))
  into out
  from app.members m join app.accounts a using (account_id) join app.plans p using (plan)
  left join app.corridors c using (corridor)
  where m.user_id = auth.uid();
  return out;
end $$;

-- Every reviewed project in the account's corridor, with milestones, sources, the names on the
-- filings, and (Pro and Team) contact details. Only reviewed records, as on the free site.
create function public.portal_projects(p_account uuid, p_project text default null) returns jsonb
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
      'parties', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
                           'role', pp.role, 'name', o.name, 'kind', o.kind,
                           'contact', case when contacts then o.data -> 'contact' end))
                          order by pp.ord)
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

create function public.portal_follow(p_account uuid, p_project text, p_on boolean) returns boolean
language plpgsql volatile security definer set search_path = '' as $$
declare a app.accounts;
begin
  a := app.require_live(p_account);
  if not exists (select 1 from registry.projects where project_id = p_project and corridor = a.corridor and reviewed) then
    raise exception 'project not in this corridor' using errcode = '22023';
  end if;
  if p_on then
    insert into app.follows (user_id, project_id) values (auth.uid(), p_project) on conflict do nothing;
  else
    delete from app.follows where user_id = auth.uid() and project_id = p_project;
  end if;
  return p_on;
end $$;

-- People on the account and open invites. Anyone on the account can see the team.
create function public.portal_team(p_account uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  if app.my_role(p_account) is null then raise exception 'no access to that account' using errcode = '42501'; end if;
  return jsonb_build_object(
    'members', coalesce((select jsonb_agg(jsonb_build_object('user_id', m.user_id, 'email', u.email, 'role', m.role,
                                                             'added_at', m.added_at, 'you', m.user_id = auth.uid())
                                          order by (m.role = 'owner') desc, m.added_at)
                         from app.members m join auth.users u on u.id = m.user_id where m.account_id = p_account), '[]'::jsonb),
    'invites', coalesce((select jsonb_agg(jsonb_build_object('invite_id', i.invite_id, 'email', i.email, 'role', i.role,
                                                             'created_at', i.created_at) order by i.created_at)
                         from app.invites i where i.account_id = p_account and i.accepted_at is null and i.revoked_at is null), '[]'::jsonb));
end $$;

create function public.portal_invite(p_account uuid, p_email text, p_role text default 'member') returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare a app.accounts;
        v_email text := lower(trim(p_email));
        v_id uuid;
begin
  perform app.require_admin(p_account);
  select * into a from app.accounts where account_id = p_account for update;
  if not app.is_live(a) then raise exception 'subscription is not active' using errcode = '42501', hint = 'billing'; end if;
  if p_role not in ('admin', 'member') then raise exception 'role must be admin or member' using errcode = '22023'; end if;
  if v_email !~ '^[^\s@]+@[^\s@]+\.[^\s@]{2,}$' then raise exception 'that email address does not look right' using errcode = '22023'; end if;
  if exists (select 1 from app.members m join auth.users u on u.id = m.user_id where m.account_id = p_account and lower(u.email) = v_email)
     or exists (select 1 from app.invites where account_id = p_account and email = v_email and accepted_at is null and revoked_at is null) then
    raise exception 'that person is already on the account or invited' using errcode = '23505';
  end if;
  if app.seats_used(p_account) >= app.seat_limit(a) then
    raise exception 'all seats are in use' using errcode = '42501', hint = 'seats';
  end if;
  insert into app.invites (account_id, email, role, invited_by) values (p_account, v_email, p_role, auth.uid()) returning invite_id into v_id;
  insert into app.audit (account_id, user_id, action, data) values (p_account, auth.uid(), 'invited', jsonb_build_object('email', v_email, 'role', p_role));
  return jsonb_build_object('invite_id', v_id, 'email', v_email, 'role', p_role);
end $$;

create function public.portal_revoke_invite(p_account uuid, p_invite uuid) returns void
language plpgsql volatile security definer set search_path = '' as $$
begin
  perform app.require_admin(p_account);
  update app.invites set revoked_at = now()
  where invite_id = p_invite and account_id = p_account and accepted_at is null and revoked_at is null and role <> 'owner';
  insert into app.audit (account_id, user_id, action, data) values (p_account, auth.uid(), 'invite_revoked', jsonb_build_object('invite_id', p_invite));
end $$;

-- Removing someone frees their seat at once. The owner can't be removed (transfer is a support task).
create function public.portal_remove_member(p_account uuid, p_user uuid) returns void
language plpgsql volatile security definer set search_path = '' as $$
begin
  perform app.require_admin(p_account);
  if (select role from app.members where account_id = p_account and user_id = p_user) = 'owner' then
    raise exception 'the owner cannot be removed' using errcode = '42501';
  end if;
  delete from app.members where account_id = p_account and user_id = p_user;
  update app.calendar_tokens set revoked_at = now() where account_id = p_account and user_id = p_user and revoked_at is null;
  insert into app.audit (account_id, user_id, action, data) values (p_account, auth.uid(), 'removed', jsonb_build_object('user_id', p_user));
end $$;

create function public.portal_set_role(p_account uuid, p_user uuid, p_role text) returns void
language plpgsql volatile security definer set search_path = '' as $$
begin
  perform app.require_admin(p_account);
  if p_role not in ('admin', 'member') then raise exception 'role must be admin or member' using errcode = '22023'; end if;
  if (select role from app.members where account_id = p_account and user_id = p_user) = 'owner' then
    raise exception 'the owner role cannot be changed here' using errcode = '42501';
  end if;
  update app.members set role = p_role where account_id = p_account and user_id = p_user;
  insert into app.audit (account_id, user_id, action, data) values (p_account, auth.uid(), 'role', jsonb_build_object('user_id', p_user, 'role', p_role));
end $$;

-- The private calendar feed URL. Rotating it cuts off any copy that was shared.
create function public.portal_calendar_token(p_account uuid, p_rotate boolean default false) returns text
language plpgsql volatile security definer set search_path = '' as $$
declare v text;
begin
  perform app.require_live(p_account);
  if not app.has_feature(p_account, 'calendar') then raise exception 'not on this plan' using errcode = '42501'; end if;
  if p_rotate then
    update app.calendar_tokens set revoked_at = now() where user_id = auth.uid() and account_id = p_account and revoked_at is null;
  end if;
  select token into v from app.calendar_tokens where user_id = auth.uid() and account_id = p_account and revoked_at is null;
  if v is null then
    insert into app.calendar_tokens (user_id, account_id) values (auth.uid(), p_account) returning token into v;
  end if;
  return v;
end $$;

-- ---------------------------------------------------------------- calendar feed (the token is the key)

-- Called by the site Worker with the public key. Returns the dated milestones of the projects this
-- person follows, from 60 days back on, while the subscription is live and the token not rotated.
create function public.portal_calendar_feed(p_token text) returns jsonb
language sql stable security definer set search_path = '' as $$
  select jsonb_build_object(
    'market', coalesce(c.market, a.corridor),
    'events', coalesce((
      select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
               'project_id', p.project_id, 'title', p.title, 'city', p.city, 'slug', p.slug,
               'date', ms.date, 'kind', ms.kind, 'label', ms.label, 'body', ms.body))
             order by ms.date)
      from app.follows f
      join registry.projects p on p.project_id = f.project_id and p.reviewed and p.corridor = a.corridor
      join registry.milestones ms on ms.project_id = p.project_id
      where f.user_id = t.user_id and ms.date >= current_date - 60), '[]'::jsonb))
  from app.calendar_tokens t
  join app.accounts a on a.account_id = t.account_id
  join app.members m on m.account_id = t.account_id and m.user_id = t.user_id
  left join app.corridors c on c.corridor = a.corridor
  where t.token = p_token and t.revoked_at is null and app.is_live(a)
    and length(p_token) = 64
$$;

-- ---------------------------------------------------------------- Stripe sync (server only)

-- Called by the stripe-webhook Edge Function with the service key after it has checked Stripe's
-- signature and read the subscription. A completed checkout ("create": true) opens the account and
-- the owner's invite (the checkout email); later events keep plan, seats and status in step.
-- Idempotent per event.
create function public.stripe_sync(p jsonb) returns uuid
language plpgsql volatile security definer set search_path = '' as $$
declare v_id uuid;
        v_owner text := lower(nullif(trim(p ->> 'email'), ''));
begin
  if exists (select 1 from app.stripe_events where event_id = p ->> 'event_id') then
    return (select account_id from app.stripe_events where event_id = p ->> 'event_id');
  end if;
  if (p ->> 'plan') not in ('brief', 'pro', 'team') then raise exception 'unknown plan %', p ->> 'plan'; end if;

  select account_id into v_id from app.accounts where stripe_subscription_id = p ->> 'subscription_id' for update;
  if v_id is null and not coalesce((p ->> 'create')::boolean, false) then
    return null;                                 -- only a completed checkout opens an account
  end if;
  if v_id is null then
    insert into app.accounts (name, corridor, plan, status, extra_seats, founding, billing, interval,
                              stripe_customer_id, stripe_subscription_id, trial_ends_at, current_period_end)
    values (coalesce(nullif(trim(p ->> 'company'), ''), v_owner, 'New account'), coalesce(p ->> 'corridor', 'lehi'),
            p ->> 'plan', p ->> 'status', coalesce((p ->> 'extra_seats')::int, 0), coalesce((p ->> 'founding')::boolean, false),
            coalesce(p ->> 'billing', 'card'), p ->> 'interval', p ->> 'customer_id', p ->> 'subscription_id',
            (p ->> 'trial_end')::timestamptz, (p ->> 'current_period_end')::timestamptz)
    returning account_id into v_id;
    if v_owner is not null then
      insert into app.invites (account_id, email, role) values (v_id, v_owner, 'owner');
    end if;
    insert into app.audit (account_id, action, data) values (v_id, 'created', p - 'event_id' - 'create');
  else
    update app.accounts set
      plan = p ->> 'plan', status = p ->> 'status', extra_seats = coalesce((p ->> 'extra_seats')::int, 0),
      founding = coalesce((p ->> 'founding')::boolean, founding), interval = coalesce(p ->> 'interval', interval),
      billing = coalesce(p ->> 'billing', billing),
      trial_ends_at = (p ->> 'trial_end')::timestamptz, current_period_end = (p ->> 'current_period_end')::timestamptz,
      canceled_at = (p ->> 'canceled_at')::timestamptz, updated_at = now()
    where account_id = v_id;
    insert into app.audit (account_id, action, data) values (v_id, 'billing', p - 'event_id' - 'create');
  end if;
  insert into app.stripe_events (event_id, type, account_id) values (p ->> 'event_id', coalesce(p ->> 'type', ''), v_id);
  return v_id;
end $$;

-- What the billing Edge Function needs to open Stripe's billing page for this account.
create function public.portal_billing_customer(p_account uuid) returns text
language plpgsql stable security definer set search_path = '' as $$
begin
  perform app.require_admin(p_account);
  return (select stripe_customer_id from app.accounts where account_id = p_account);
end $$;

-- Founding spots left (first 20 Pro accounts). Read by the checkout function.
create function public.zoned_founding_left() returns integer
language sql stable security definer set search_path = '' as $$
  select greatest(0, 20 - (select count(*) from app.accounts where founding and status <> 'incomplete'))::int
$$;

-- ---------------------------------------------------------------- who can call what

revoke all on all functions in schema app from public;
do $$
declare f text;
begin
  foreach f in array array[
    'portal_session()', 'portal_projects(uuid, text)', 'portal_follow(uuid, text, boolean)', 'portal_team(uuid)',
    'portal_invite(uuid, text, text)', 'portal_revoke_invite(uuid, uuid)', 'portal_remove_member(uuid, uuid)',
    'portal_set_role(uuid, uuid, text)', 'portal_calendar_token(uuid, boolean)', 'portal_billing_customer(uuid)',
    'portal_calendar_feed(text)', 'stripe_sync(jsonb)', 'zoned_founding_left()'] loop
    execute format('revoke all on function public.%s from public', f);
    -- Supabase grants every new public function to its API roles by default; take that back too.
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on function public.%s from anon, authenticated, service_role', f);
    end if;
  end loop;
end $$;

do $$ begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    grant execute on function public.portal_session(), public.portal_projects(uuid, text),
      public.portal_follow(uuid, text, boolean), public.portal_team(uuid), public.portal_invite(uuid, text, text),
      public.portal_revoke_invite(uuid, uuid), public.portal_remove_member(uuid, uuid),
      public.portal_set_role(uuid, uuid, text), public.portal_calendar_token(uuid, boolean),
      public.portal_billing_customer(uuid) to authenticated;
  end if;
  if exists (select 1 from pg_roles where rolname = 'anon') then
    grant execute on function public.portal_calendar_feed(text) to anon;
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    grant execute on function public.stripe_sync(jsonb), public.zoned_founding_left() to service_role;
  end if;
end $$;
