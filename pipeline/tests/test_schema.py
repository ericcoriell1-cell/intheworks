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


# ---------------------------------------------------------------- people, contacts, addresses

def _person(db, pid="H-AAAAAAAA", name="Pat Example"):
    return db.execute("""insert into registry.people (person_id, full_name, name_key, capacity)
                         values (%s, %s, lower(%s), 'business') returning person_uuid""", (pid, name, name)).fetchone()[0]


def test_people_layer_links_need_evidence_and_review_time(db):
    import psycopg
    db.execute("insert into registry.organizations (org_id, name, kind) values ('O-AAAAAAAA', 'Example Holdings LLC', 'llc') on conflict do nothing")
    db.execute("insert into registry.organizations (org_id, name, kind) values ('O-BBBBBBBB', 'Example Parent Inc', 'corporation') on conflict do nothing")
    db.execute("""insert into registry.org_relationships (child, parent, kind, evidence, confidence)
                  values ('O-AAAAAAAA', 'O-BBBBBBBB', 'subsidiary', 'UT-DOC filing lists parent as manager', 0.9)""")
    p = _person(db)
    db.execute("""insert into registry.person_org_roles (person_uuid, org_id, role, source, evidence, valid_from)
                  values (%s, 'O-AAAAAAAA', 'manager', 'UT-DOC', 'annual report 2026', '2024-01-01')""", (p,))
    # A later term is a new row, the old one is kept.
    db.execute("""insert into registry.person_org_roles (person_uuid, org_id, role, source, evidence, valid_from)
                  values (%s, 'O-AAAAAAAA', 'manager', 'UT-DOC', 'annual report 2027', '2027-01-01')""", (p,))
    assert db.execute("select count(*) from registry.person_org_roles where person_uuid = %s", (p,)).fetchone()[0] == 2
    for bad in ["insert into registry.person_org_roles (person_uuid, org_id, role, source) values (%s, 'O-AAAAAAAA', 'officer', 'x')",
                "insert into registry.person_org_roles (person_uuid, org_id, role, source, evidence, reviewed) values (%s, 'O-AAAAAAAA', 'officer', 'x', 'y', true)"]:
        with pytest.raises(psycopg.errors.IntegrityError):
            with db.transaction():
                db.execute(bad, (p,))


def test_no_private_people_or_contacts(db):
    import psycopg
    p = _person(db, "H-BBBBBBBB", "Sam Sample")
    bad = [
        ("insert into registry.people (person_id, full_name, name_key, capacity) values ('H-CCCCCCCC', 'x', 'x', 'private')", ()),
        ("insert into registry.contact_points (person_uuid, kind, value, value_norm, scope, source, evidence) values (%s, 'email', 'a@gmail.com', 'a@gmail.com', 'personal', 's', 'e')", (p,)),
        # exactly one owner
        ("insert into registry.contact_points (org_id, person_uuid, kind, value, value_norm, scope, source, evidence) values ('O-AAAAAAAA', %s, 'phone', '1', '+18015550100', 'business', 's', 'e')", (p,)),
    ]
    for sql, args in bad:
        with pytest.raises(psycopg.errors.IntegrityError):
            with db.transaction():
                db.execute(sql, args)


def test_contact_history_and_checks(db):
    import psycopg
    cid = db.execute("""insert into registry.contact_points (org_id, kind, value, value_norm, scope, source, evidence)
                        values ('O-AAAAAAAA', 'email', 'Permits@Example.com', 'permits@example.com', 'role_account', 'website', 'contact page')
                        returning id""").fetchone()[0]
    # Same open contact twice is refused.
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction():
            db.execute("""insert into registry.contact_points (org_id, kind, value, value_norm, scope, source, evidence)
                          values ('O-AAAAAAAA', 'email', 'permits@example.com', 'permits@example.com', 'business', 'filing', 'x')""")
    db.execute("insert into registry.contact_checks (contact_id, checked_at, method, result) values (%s, '2026-12-10', 'hunter-verify', 'valid')", (cid,))
    assert db.execute("select verified, last_checked::text, status from registry.contact_points where id = %s", (cid,)).fetchone() == (True, "2026-12-10", "active")
    db.execute("insert into registry.contact_checks (contact_id, checked_at, method, result) values (%s, '2026-12-17', 'bounce', 'invalid')", (cid,))
    assert db.execute("select verified, status from registry.contact_points where id = %s", (cid,)).fetchone() == (False, "bounced")
    # An older check arriving late does not overwrite the newer result; both stay in history.
    db.execute("insert into registry.contact_checks (contact_id, checked_at, method, result) values (%s, '2026-12-01', 'manual', 'valid')", (cid,))
    assert db.execute("select verified from registry.contact_points where id = %s", (cid,)).fetchone() == (False,)
    assert db.execute("select count(*) from registry.contact_checks where contact_id = %s", (cid,)).fetchone()[0] == 3
    # Replacing it: close the old row, then the new value can open.
    db.execute("update registry.contact_points set status = 'superseded', valid_to = '2026-12-17' where id = %s", (cid,))
    db.execute("""insert into registry.contact_points (org_id, kind, value, value_norm, scope, source, evidence)
                  values ('O-AAAAAAAA', 'email', 'permits@example.com', 'permits@example.com', 'role_account', 'website', 'contact page, rechecked')""")


def test_shared_address_ties_org_person_and_site(db):
    import psycopg
    db.execute("insert into registry.sites (site_id, anchor_pt, geo) values ('S-EEEEEEEE', 'SRID=4326;POINT(-111.85 40.39)', '{\"county\": \"49049\", \"place\": \"4944320\"}') on conflict do nothing")
    a = db.execute("""insert into registry.addresses (line1, city, state, postal_code, norm_key, point, geo, site_id)
                      values ('100 N Main St', 'Lehi', 'UT', '84043', '100 n main st lehi ut 84043', 'SRID=4326;POINT(-111.85 40.39)',
                              '{"county": "49049", "place": "4944320"}', 'S-EEEEEEEE') returning address_id""").fetchone()[0]
    p = db.execute("select person_uuid from registry.people where person_id = 'H-AAAAAAAA'").fetchone()[0]
    for owner, role in [("org_id", "principal_office"), ("person_uuid", "business_location"), ("site_id", "situs")]:
        val = {"org_id": "O-AAAAAAAA", "person_uuid": p, "site_id": "S-EEEEEEEE"}[owner]
        db.execute(f"insert into registry.address_links (address_id, {owner}, role, source, evidence) values (%s, %s, %s, 'UT-DOC', 'filing')", (a, val, role))
    assert db.execute("select county_geoid, place_geoid from registry.addresses where address_id = %s", (a,)).fetchone() == ("49049", "4944320")
    with pytest.raises(psycopg.errors.IntegrityError):    # no "home" address role
        with db.transaction():
            db.execute("insert into registry.address_links (address_id, person_uuid, role, source, evidence) values (%s, %s, 'home', 's', 'e')", (a, p))


def test_public_key_cannot_read_people_or_contacts(db):
    import psycopg
    for t in ["people", "person_org_roles", "project_people", "contact_points", "contact_checks", "addresses", "address_links"]:
        for role in ["anon", "site_reader", "pipeline_writer"]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with db.transaction():
                    db.execute(f"set local role {role}")
                    db.execute(f"select * from registry.{t}")


def test_registry_reload_keeps_people_links(db):
    """supabase_sync load deletes and reloads projects/sites/orgs in one transaction. Links to rows
    that come back survive; a link to a row that would vanish makes the whole load fail (nothing lost)."""
    import subprocess
    import sys
    root = pathlib.Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": DSN}
    sync = [sys.executable, str(root / "tools" / "supabase_sync.py"), "load"]
    for t in ["address_links", "addresses", "contact_checks", "contact_points", "project_people", "person_org_roles"]:
        db.execute(f"delete from registry.{t}")
    pid = db.execute("select project_id from registry.projects where corridor = 'lehi' order by ord limit 1").fetchone()[0]
    p = db.execute("select person_uuid from registry.people where person_id = 'H-AAAAAAAA'").fetchone()[0]
    db.execute("insert into registry.project_people (project_id, person_uuid, role, source, evidence) values (%s, %s, 'applicant', 'agenda', 'staff report')", (pid, p))
    r = subprocess.run(sync, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert db.execute("select count(*) from registry.project_people where project_id = %s", (pid,)).fetchone()[0] == 1
    # The test organizations are not in the repo files, so a load would orphan this role: it must refuse.
    db.execute("insert into registry.organizations (org_id, name) values ('O-CCCCCCCC', 'Gone LLC')")
    db.execute("insert into registry.person_org_roles (person_uuid, org_id, role, source, evidence) values (%s, 'O-CCCCCCCC', 'manager', 'UT-DOC', 'x')", (p,))
    r = subprocess.run(sync, env=env, capture_output=True, text=True)
    assert r.returncode != 0
    assert db.execute("select count(*) from registry.organizations where org_id = 'O-CCCCCCCC'").fetchone()[0] == 1


def test_attribute_sources_keep_every_observation(db):
    import psycopg
    ins = "insert into registry.attribute_sources (entity, entity_key, field, value, source, observed_on, chosen) values ('person', 'H-AAAAAAAA', 'full_name', %s, %s, %s, %s)"
    db.execute(ins, ('"Pat Example"', "application", "2026-12-01", False))
    db.execute(ins, ('"Patricia Example"', "UT-DOC", "2026-12-10", True))
    assert db.execute("select count(*) from registry.attribute_sources where entity_key = 'H-AAAAAAAA'").fetchone()[0] == 2
    with pytest.raises(psycopg.errors.UniqueViolation):     # only one chosen value per field
        with db.transaction():
            db.execute(ins, ('"P. Example"', "website", "2026-12-12", True))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute("set local role anon")
            db.execute("select * from registry.attribute_sources")


def test_whole_catalog_syncs_into_ops_sources(db):
    """Every row in config/sources.json must pass the ops.sources constraints (method, status, ...)."""
    import json
    from collectors.store import PostgresStore
    root = pathlib.Path(__file__).resolve().parents[2]
    catalog = json.loads((root / "pipeline" / "config" / "sources.json").read_text())["sources"]
    PostgresStore(DSN).sync_sources(catalog)
    ids = {r[0] for r in db.execute("select source_id from ops.sources").fetchall()}
    assert {s["source_id"] for s in catalog} <= ids
