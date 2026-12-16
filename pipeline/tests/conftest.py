import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


# Just enough of Supabase for the migrations to run on plain Postgres (CI and local tests):
# the API roles and the auth schema with auth.users, auth.uid() and auth.jwt(), which read the
# same request.jwt.claims setting that Supabase's PostgREST sets for each request.
SUPABASE_STUB = """
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key, email text);
create or replace function auth.jwt() returns jsonb language sql stable as
  $f$ select coalesce(nullif(current_setting('request.jwt.claims', true), ''), '{}')::jsonb $f$;
create or replace function auth.uid() returns uuid language sql stable as
  $f$ select nullif(auth.jwt() ->> 'sub', '')::uuid $f$;
grant usage on schema auth to anon, authenticated, service_role;
-- Supabase's default: every new function in public is callable by the API roles.
alter default privileges in schema public grant execute on functions to anon, authenticated, service_role;
"""


def reset_database(conn, migrations):
    """Drop what the migrations create, stub Supabase, apply every migration in order."""
    conn.execute("set search_path = public, extensions")
    conn.execute("drop schema if exists ops, raw, registry, app cascade")
    conn.execute("drop view if exists public.pub_projects, public.pub_coverage")
    conn.execute("""do $$ declare f record; begin
      for f in select p.oid::regprocedure as sig from pg_proc p join pg_namespace n on n.oid = p.pronamespace
               where n.nspname = 'public' and (p.proname like 'portal\\_%' or p.proname in ('stripe_sync', 'zoned_founding_left')) loop
        execute 'drop function ' || f.sig;
      end loop; end $$""")
    conn.execute("drop schema if exists auth cascade")
    conn.execute(SUPABASE_STUB)
    for m in migrations:
        conn.execute(m.read_text())
