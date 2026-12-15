-- Security advisor fixes (2026-12-15).
-- The versions trigger runs with a fixed search path.
alter function raw.touch() set search_path = raw, pg_catalog;

-- Supabase's own RLS helper should not be callable through the public API.
do $$ begin
  if exists (select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
             where n.nspname = 'public' and p.proname = 'rls_auto_enable') then
    execute 'revoke execute on function public.rls_auto_enable() from public, anon, authenticated';
  end if;
end $$;
