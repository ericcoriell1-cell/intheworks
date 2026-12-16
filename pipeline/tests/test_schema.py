"""Schema checks against a throwaway Postgres + PostGIS database.

Runs only when TEST_DATABASE_URL points at an empty database (it applies every migration):
  TEST_DATABASE_URL="host=/tmp/pg port=5433 dbname=itw_test user=postgres" pytest tests/test_schema.py
"""
import os
import pathlib

import pytest
from conftest import reset_database

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")
MIGRATIONS = sorted((pathlib.Path(__file__).resolve().parents[2] / "supabase" / "migrations").glob("*.sql"))


@pytest.fixture(scope="module")
def db():
    import psycopg
    conn = psycopg.connect(DSN, autocommit=True)
    reset_database(conn, MIGRATIONS)
    conn.execute("insert into ops.sources (source_id, name, method, terms_note) values ('t', 't', 'scraper', 'test')")
    yield conn
    conn.close()


def test_identity_rule_is_enforced(db):
    import psycopg
    db.execute("insert into registry.sites (site_id) values ('S-AAAAAAAA')")
    row = "insert into registry.projects (project_id, corridor, slug, title, status, site_id, cycle_key, scope) values (%s, 'lehi', %s, 'x', 'review', 'S-AAAAAAAA', 'seen:2026-12-10', '')"
    db.execute(row, ("P-AAAAAAAA", "a"))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(row, ("P-BBBBBBBB", "b"))  # same site + cycle + scope = same project


def test_raw_upsert_keeps_old_versions(db):
    db.execute("insert into raw.notices (source_id, source_key, content_hash, data) values ('t', '1', 'h1', '{\"v\": 1}')")
    db.execute("update raw.notices set content_hash = 'h2', data = '{\"v\": 2}' where source_key = '1'")
    old = db.execute("select content_hash, data from raw.versions where source_key = '1'").fetchall()
    assert old == [("h1", {"v": 1})]


def test_only_reviewed_projects_are_published(db):
    db.execute("insert into registry.projects (project_id, corridor, slug, title, status, cycle_key, reviewed) values ('P-CCCCCCCC', 'lehi', 'c', 'c', 'review', 'seen:2026-12-11', true)")
    ids = {r[0]["id"] for r in db.execute("select project from public.pub_projects").fetchall()}
    assert "P-CCCCCCCC" in ids and "P-AAAAAAAA" not in ids


def test_public_key_reads_only_published_rows(db):
    """The publish views run as the reader; row policies decide what the public key sees."""
    import psycopg
    db.execute("insert into registry.sites (site_id, anchor_pt) values ('S-DDDDDDDD', 'SRID=4326;POINT(-111.85 40.39)') on conflict do nothing")
    db.execute("insert into registry.projects (project_id, corridor, slug, title, status, site_id, cycle_key, reviewed) values ('P-DDDDDDDD', 'lehi', 'd', 'd', 'review', 'S-DDDDDDDD', 'seen:2026-12-12', true) on conflict do nothing")
    db.execute("insert into registry.milestones (project_id, date, kind, label, ord) values ('P-AAAAAAAA', '2026-12-20', 'meeting', 'hidden', 1)")
    with db.transaction():
        db.execute("set local role anon")
        rows = {r[0]["id"]: r[0] for r in db.execute("select project from public.pub_projects").fetchall()}
        assert "P-DDDDDDDD" in rows and "P-AAAAAAAA" not in rows
        assert rows["P-DDDDDDDD"]["geometry"]["type"] == "Point"
        assert db.execute("select count(*) from public.pub_coverage").fetchone()[0] > 0
        # Straight at the tables, only reviewed rows show; unreviewed milestones and sites stay hidden.
        assert db.execute("select count(*) from registry.projects where not reviewed").fetchone()[0] == 0
        assert db.execute("select count(*) from registry.milestones where project_id = 'P-AAAAAAAA'").fetchone()[0] == 0
        assert db.execute("select count(*) from registry.sites where site_id = 'S-AAAAAAAA'").fetchone()[0] == 0
        db.execute("savepoint s")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("select * from registry.organizations")
        db.execute("rollback to savepoint s")


def test_every_table_has_a_primary_key(db):
    missing = db.execute("""select n.nspname, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
                            where c.relkind = 'r' and n.nspname in ('ops', 'raw', 'registry', 'app')
                              and not exists (select 1 from pg_constraint k where k.conrelid = c.oid and k.contype = 'p')""").fetchall()
    assert missing == []


def test_american_fork_and_vineyard_are_zoned_and_map_only(db):
    rows = set(db.execute("select jurisdiction_id, product from ops.coverage where jurisdiction_id in ('ut-american-fork', 'ut-vineyard')").fetchall())
    assert rows == {("ut-american-fork", "zoned"), ("ut-american-fork", "map"), ("ut-vineyard", "zoned"), ("ut-vineyard", "map")}


def test_rls_is_on_everywhere(db):
    off = db.execute("select schemaname, tablename from pg_tables where schemaname in ('ops', 'raw', 'registry') and not rowsecurity").fetchall()
    assert off == []


def test_registry_round_trips_byte_for_byte(db, tmp_path):
    """The migration gate: repo JSON -> database -> JSON gives the same files."""
    import subprocess
    import sys
    root = pathlib.Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": DSN}
    r = subprocess.run([sys.executable, str(root / "tools" / "supabase_sync.py"), "verify"], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    subprocess.run([sys.executable, str(root / "tools" / "supabase_sync.py"), "export", "--out", str(tmp_path)],
                   env=env, check=True)
    for rel in ["registry/sites.json", "registry/source_refs.json", "registry/changes.jsonl", "lehi/projects.json",
                "lehi/meetings.json"]:
        assert (tmp_path / rel).read_bytes() == (root / "content" / rel).read_bytes(), rel
