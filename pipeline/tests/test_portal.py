"""Zoned portal access rules, against a throwaway Postgres + PostGIS database with a Supabase stub.

  TEST_DATABASE_URL="host=/tmp/pg port=5433 dbname=itw_test user=postgres" pytest tests/test_portal.py
"""
import datetime
import json
import os
import pathlib
import uuid

import pytest
from conftest import reset_database

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")
MIGRATIONS = sorted((pathlib.Path(__file__).resolve().parents[2] / "supabase" / "migrations").glob("*.sql"))

OWNER = uuid.UUID(int=1)
MATE = uuid.UUID(int=2)
THIRD = uuid.UUID(int=3)
STRANGER = uuid.UUID(int=9)
USERS = {OWNER: "owner@acme.test", MATE: "mate@acme.test", THIRD: "third@acme.test", STRANGER: "who@else.test"}


@pytest.fixture(scope="module")
def db():
    import psycopg
    conn = psycopg.connect(DSN, autocommit=True)
    reset_database(conn, MIGRATIONS)
    for uid, email in USERS.items():
        conn.execute("insert into auth.users (id, email) values (%s, %s)", (uid, email))
    conn.execute("insert into registry.sites (site_id) values ('S-PORTAL01')")
    for pid, corridor, reviewed in [("P-PORTAL01", "lehi", True), ("P-PORTAL02", "lehi", False),
                                    ("P-PORTAL03", "jeffersonville", True)]:
        conn.execute("insert into registry.projects (project_id, corridor, slug, title, status, cycle_key, reviewed, last_seen) "
                     "values (%s, %s, %s, %s, 'review', %s, %s, current_date)",
                     (pid, corridor, pid.lower(), "Project " + pid, "seen:" + pid, reviewed))
    conn.execute("insert into registry.milestones (project_id, date, kind, label) values "
                 "('P-PORTAL01', current_date + 7, 'hearing', 'Planning commission hearing')")
    conn.execute("insert into registry.organizations (org_id, name, kind) values ('O-PORTAL01', 'Acme Land LLC', 'llc')")
    conn.execute("insert into registry.project_parties (project_id, org_id, role) values ('P-PORTAL01', 'O-PORTAL01', 'applicant')")
    # Business contact points: two reviewed and active, one not yet reviewed, one that was replaced.
    for kind, value, norm, reviewed, status in [("email", "Dev@Acme.test", "dev@acme.test", True, "active"),
                                                ("phone", "(801) 555-0100", "+18015550100", True, "active"),
                                                ("email", "draft@acme.test", "draft@acme.test", False, "active"),
                                                ("email", "old@acme.test", "old@acme.test", True, "superseded")]:
        conn.execute("insert into registry.contact_points (org_id, kind, value, value_norm, scope, source, evidence, reviewed, reviewed_at, status, valid_to) "
                     "values ('O-PORTAL01', %s, %s, %s, 'business', 'test', 'test', %s, case when %s then now() end, %s, case when %s = 'superseded' then current_date end)",
                     (kind, value, norm, reviewed, reviewed, status, status))
    # A deciding body and its meetings: one already past, the next two ahead.
    today = datetime.date.today()
    conn.execute("update registry.projects set decides = 'lehi-council' where project_id = 'P-PORTAL01'")
    conn.execute("insert into registry.corridor_files (corridor, file, data) values ('lehi', 'projects.meta', %s)",
                 (json.dumps({"deciders": {"lehi-council": {"body": "Lehi City Council", "city": "Lehi"}}}),))
    meetings = [{"date": str(today - datetime.timedelta(days=3)), "city": "Lehi", "body": "City Council", "confirmed": True},
                {"date": str(today + datetime.timedelta(days=9)), "city": "Lehi", "body": "City Council", "confirmed": False},
                {"date": str(today + datetime.timedelta(days=4)), "city": "Lehi", "body": "Planning Commission", "confirmed": True},
                {"date": str(today + datetime.timedelta(days=2)), "city": "Saratoga Springs", "body": "City Council", "confirmed": True}]
    conn.execute("insert into registry.corridor_files (corridor, file, data) values ('lehi', 'meetings', %s)", (json.dumps({"meetings": meetings}),))
    yield conn
    conn.close()


def call(db, uid, sql, args=(), aal="aal1", role="authenticated"):
    """Run one statement the way the Supabase API would for this signed-in person."""
    claims = {"sub": str(uid), "email": USERS[uid], "aal": aal, "role": role} if uid else {"role": role}
    with db.transaction():
        db.execute(f"set local role {role}")
        db.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
        row = db.execute(sql, args).fetchone()
        return row[0] if row else None


def sync(db, **kw):
    p = {"event_id": "evt_" + uuid.uuid4().hex, "type": "customer.subscription.updated", "subscription_id": "sub_1",
         "customer_id": "cus_1", "plan": "pro", "status": "trialing", "corridor": "lehi", "interval": "year",
         "email": "Owner@Acme.test", "company": "Acme Builders", **kw}
    return call(db, None, "select public.stripe_sync(%s)", (json.dumps(p),), role="service_role")


def session(db, uid, aal="aal1"):
    return call(db, uid, "select public.portal_session()", aal=aal)


def test_checkout_creates_account_and_owner_joins_on_first_sign_in(db):
    assert sync(db, event_id="evt_early") is None                # updates before checkout completes open nothing
    account = sync(db, event_id="evt_first", create=True)
    assert sync(db, event_id="evt_first") == account          # Stripe retries are ignored
    s = session(db, OWNER)
    [a] = s["accounts"]
    assert a["role"] == "owner" and a["plan"] == "pro" and a["live"] and a["market"] == "North Utah County"
    assert a["seats_used"] == 1 and a["seat_limit"] == 2 and "contacts" in a["features"]
    assert session(db, STRANGER)["accounts"] == []


def account_id(db):
    return session(db, OWNER)["accounts"][0]["account_id"]


def test_projects_are_reviewed_and_in_corridor_only(db):
    ids = [p["id"] for p in call(db, OWNER, "select public.portal_projects(%s)", (account_id(db),))]
    assert ids == ["P-PORTAL01"]


def projects(db):
    return call(db, OWNER, "select public.portal_projects(%s)", (account_id(db),))


def test_contacts_are_pro_and_up_names_are_for_everyone(db):
    [p] = projects(db)
    [party] = p["parties"]
    assert party["name"] == "Acme Land LLC" and party["role"] == "applicant"
    # Only reviewed, active business contacts. The draft and the replaced address stay hidden.
    assert [(c["kind"], c["value"]) for c in party["contacts"]] == [("email", "Dev@Acme.test"), ("phone", "(801) 555-0100")]
    sync(db, plan="brief")
    [p] = projects(db)
    assert p["parties"] == [{"role": "applicant", "name": "Acme Land LLC", "kind": "llc"}]
    sync(db, plan="pro")


def test_suppressed_contacts_never_come_back(db):
    def shown():
        [p] = projects(db)
        return [c["value"] for c in p["parties"][0].get("contacts", [])]
    db.execute("insert into registry.contact_suppressions (kind, value_norm, reason) values ('phone', '+18015550100', 'removal request')")
    assert shown() == ["Dev@Acme.test"]
    db.execute("insert into registry.contact_suppressions (kind, value_norm) values ('domain', 'acme.test')")
    assert shown() == []                                   # the whole domain is hidden
    db.execute("delete from registry.contact_suppressions")
    assert len(shown()) == 2
    # Nobody can read or edit the list through the API.
    with pytest.raises(Exception):
        call(db, OWNER, "select count(*) from registry.contact_suppressions")


def test_each_project_carries_the_next_meeting_of_the_body_that_decides_it(db):
    [p] = projects(db)
    today = datetime.date.today()
    # Lehi City Council: the past one is skipped, the next is nine days out. Other bodies and towns don't count.
    assert p["next_meeting"] == {"date": str(today + datetime.timedelta(days=9)), "body": "Lehi City Council", "city": "Lehi", "confirmed": False}
    db.execute("update registry.projects set decides = null where project_id = 'P-PORTAL01'")
    [p] = projects(db)
    assert "next_meeting" not in p
    db.execute("update registry.projects set decides = 'lehi-council' where project_id = 'P-PORTAL01'")


AREA = '[-111.9, 40.3, -111.8, 40.4]'


def test_watch_areas_are_personal_and_pro_only(db):
    acct = account_id(db)
    saved = call(db, OWNER, "select public.portal_save_watch_area(%s, %s, %s::jsonb, %s::jsonb)",
                 (acct, "  Lehi commercial ", AREA, json.dumps({"view": "top"})))
    assert saved["name"] == "Lehi commercial" and saved["bounds"] == [-111.9, 40.3, -111.8, 40.4]
    assert [w["name"] for w in call(db, OWNER, "select public.portal_watch_areas(%s)", (acct,))] == ["Lehi commercial"]
    # Someone not on the account sees and changes nothing.
    import psycopg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, STRANGER, "select public.portal_watch_areas(%s)", (acct,))
    for bad in ('[1, 2, 3]', '[-111.8, 40.3, -111.9, 40.4]', '[-200, 40.3, -111.9, 40.4]', '["a", 2, 3, 4]'):
        with pytest.raises(psycopg.errors.Error):
            call(db, OWNER, "select public.portal_save_watch_area(%s, 'x', %s::jsonb)", (acct, bad))
    call(db, OWNER, "select public.portal_delete_watch_area(%s, %s)", (acct, saved["id"]))
    assert call(db, OWNER, "select public.portal_watch_areas(%s)", (acct,)) == []
    # Brief has no watch areas.
    sync(db, plan="brief")
    with pytest.raises(psycopg.errors.InsufficientPrivilege) as e:
        call(db, OWNER, "select public.portal_save_watch_area(%s, 'x', %s::jsonb)", (acct, AREA))
    assert e.value.diag.message_hint == "plan"
    sync(db, plan="pro")


def test_criteria_notes_and_pipeline(db):
    import psycopg
    acct = account_id(db)
    assert call(db, OWNER, "select public.portal_criteria_get(%s)", (acct,)) is None
    c = call(db, OWNER, "select public.portal_criteria_set(%s, %s, %s, %s, %s::jsonb, true)",
             (acct, ["Lehi"], ["Retail"], [], AREA))
    assert c["towns"] == ["Lehi"] and c["statuses"] == ["review", "approved"] and c["alerts"] is True
    c = call(db, OWNER, "select public.portal_criteria_set(%s, %s, %s, %s, null, false)", (acct, [], [], ["review", "building"]))
    assert c["statuses"] == ["review", "building"] and c["bounds"] is None
    assert call(db, OWNER, "select public.portal_criteria_get(%s)", (acct,))["alerts"] is False
    for bad in ('["nope"]', '["review", "gone"]'):
        with pytest.raises(psycopg.errors.Error):
            call(db, OWNER, "select public.portal_criteria_set(%s, '{}', '{}', %s::text[], null, false)", (acct, "{" + bad.strip("[]").replace('"', "") + "}"))
    call(db, OWNER, "select public.portal_criteria_clear(%s)", (acct,))
    assert call(db, OWNER, "select public.portal_criteria_get(%s)", (acct,)) is None
    # Notes are private; empty text removes; only projects in this market.
    call(db, OWNER, "select public.portal_note_set(%s, 'P-PORTAL01', %s)", (acct, " call the engineer "))
    ws = call(db, OWNER, "select public.portal_workspace(%s)", (acct,))
    assert ws["notes"] == {"P-PORTAL01": "call the engineer"} and ws["shared"] is False
    for pid in ("P-PORTAL02", "P-PORTAL03", "P-NOPE"):   # not reviewed, other market, missing
        with pytest.raises(psycopg.errors.Error):
            call(db, OWNER, "select public.portal_note_set(%s, %s, 'x')", (acct, pid))
    # Pro: the stage is the caller's own.
    call(db, OWNER, "select public.portal_stage_set(%s, 'P-PORTAL01', 'bidding')", (acct,))
    assert call(db, OWNER, "select public.portal_workspace(%s)", (acct,))["stages"]["P-PORTAL01"]["stage"] == "bidding"
    with pytest.raises(psycopg.errors.Error):
        call(db, OWNER, "select public.portal_stage_set(%s, 'P-PORTAL01', 'maybe')", (acct,))
    # Team: one shared stage per project, with who set it.
    sync(db, plan="team")
    assert call(db, OWNER, "select public.portal_workspace(%s)", (acct,))["stages"] == {}
    call(db, OWNER, "select public.portal_stage_set(%s, 'P-PORTAL01', 'won')", (acct,))
    st = call(db, OWNER, "select public.portal_workspace(%s)", (acct,))
    assert st["shared"] is True and st["stages"]["P-PORTAL01"]["stage"] == "won" and st["stages"]["P-PORTAL01"]["by"] == "owner"
    call(db, OWNER, "select public.portal_stage_set(%s, 'P-PORTAL01', null)", (acct,))
    assert call(db, OWNER, "select public.portal_workspace(%s)", (acct,))["stages"] == {}
    # Brief gets none of it, and strangers never get in.
    sync(db, plan="brief")
    assert call(db, OWNER, "select public.portal_criteria_get(%s)", (acct,)) is None
    for sql in ("select public.portal_note_set(%s, 'P-PORTAL01', 'x')", "select public.portal_stage_set(%s, 'P-PORTAL01', 'won')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as e:
            call(db, OWNER, sql, (acct,))
        assert e.value.diag.message_hint == "plan"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, STRANGER, "select public.portal_workspace(%s)", (acct,))
    sync(db, plan="pro")


def test_meetings_feed_the_week_calendar(db):
    import psycopg
    acct = account_id(db)
    meetings = call(db, OWNER, "select public.portal_meetings(%s)", (acct,))
    assert len(meetings) == 4 and {m["city"] for m in meetings} == {"Lehi", "Saratoga Springs"}
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, STRANGER, "select public.portal_meetings(%s)", (acct,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, None, "select public.portal_meetings(%s)", (acct,), role="anon")


def test_strangers_and_the_public_key_get_nothing(db):
    import psycopg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, STRANGER, "select public.portal_projects(%s)", (account_id(db),))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, None, "select public.portal_projects(%s)", (account_id(db),), role="anon")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OWNER, "select count(*) from app.accounts")


def test_team_changes_need_two_step_login_and_free_seats(db):
    import psycopg
    acc = account_id(db)
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="two-step"):
        call(db, OWNER, "select public.portal_invite(%s, %s)", (acc, "mate@acme.test"))
    call(db, OWNER, "select public.portal_invite(%s, %s)", (acc, "MATE@acme.test"), aal="aal2")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="seats"):
        call(db, OWNER, "select public.portal_invite(%s, %s)", (acc, "third@acme.test"), aal="aal2")
    assert session(db, MATE)["accounts"][0]["role"] == "member"
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="owner or an admin"):
        call(db, MATE, "select public.portal_invite(%s, %s)", (acc, "third@acme.test"), aal="aal2")
    sync(db, extra_seats=1)                                      # bought a $49 seat
    call(db, OWNER, "select public.portal_invite(%s, %s)", (acc, "third@acme.test"), aal="aal2")
    team = call(db, OWNER, "select public.portal_team(%s)", (acc,))
    assert [m["email"] for m in team["members"]] == ["owner@acme.test", "mate@acme.test"]
    assert [i["email"] for i in team["invites"]] == ["third@acme.test"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="owner cannot"):
        call(db, OWNER, "select public.portal_remove_member(%s, %s)", (acc, OWNER), aal="aal2")
    call(db, OWNER, "select public.portal_remove_member(%s, %s)", (acc, MATE), aal="aal2")
    assert session(db, MATE)["accounts"] == []


def test_brief_is_one_seat(db):
    import psycopg
    sync(db, subscription_id="sub_2", customer_id="cus_2", plan="brief", email="who@else.test", event_id="evt_b", create=True)
    acc = session(db, STRANGER)["accounts"][0]
    assert acc["seat_limit"] == 1 and "contacts" not in acc["features"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="seats"):
        call(db, STRANGER, "select public.portal_invite(%s, %s)", (acc["account_id"], "x@else.test"), aal="aal2")


def test_follow_and_private_calendar_feed(db):
    acc = account_id(db)
    call(db, OWNER, "select public.portal_follow(%s, 'P-PORTAL01', true)", (acc,))
    token = call(db, OWNER, "select public.portal_calendar_token(%s)", (acc,))
    assert len(token) == 64
    feed = call(db, None, "select public.portal_calendar_feed(%s)", (token,), role="anon")
    assert [e["label"] for e in feed["events"]] == ["Planning commission hearing"]
    new = call(db, OWNER, "select public.portal_calendar_token(%s, true)", (acc,))
    assert new != token
    assert call(db, None, "select public.portal_calendar_feed(%s)", (token,), role="anon") is None


def test_lapsed_subscription_locks_the_data(db):
    import psycopg
    acc = account_id(db)
    sync(db, status="canceled")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="not active"):
        call(db, OWNER, "select public.portal_projects(%s)", (acc,))
    assert session(db, OWNER)["accounts"][0]["live"] is False
    sync(db, status="active")


def test_founding_spots(db):
    assert call(db, None, "select public.zoned_founding_left()", role="service_role") == 20
    sync(db, founding=True)
    assert call(db, None, "select public.zoned_founding_left()", role="service_role") == 19


def test_api_roles_can_call_only_what_they_need(db):
    rows = db.execute("""select r.rolname, p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
                         cross join (values ('anon'), ('authenticated')) r(rolname)
                         where n.nspname = 'public' and (p.proname like 'portal\\_%' or p.proname in ('stripe_sync', 'zoned_founding_left'))
                           and has_function_privilege(r.rolname, p.oid, 'execute')""").fetchall()
    anon = {f for r, f in rows if r == "anon"}
    authed = {f for r, f in rows if r == "authenticated"}
    assert anon == {"portal_calendar_feed"}
    assert "stripe_sync" not in authed and "zoned_founding_left" not in authed and "portal_session" in authed
