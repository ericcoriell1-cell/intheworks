"""Where records go. PostgresStore writes to Supabase; MemoryStore is for dry runs and tests.

Both implement the same small interface, so collectors never talk to the database directly."""
from __future__ import annotations

import json
import os

from .base import Record

RAW_TABLES = {"notices", "documents", "events", "permits", "sales", "recordings", "filings"}
EXTRA_COLUMNS = {"permits": {"geom"}, "filings": {"geom"}, "recordings": {"parcel_no"}, "sales": {"parcel_no"}}


class MemoryStore:
    """Keeps everything in dicts. `rows[(table, source_id, key)] = (hash, record)`."""

    def __init__(self, sources: dict | None = None):
        self.sources = sources or {}
        self.rows: dict = {}
        self.runs: dict = {}
        self.errors: list = []
        self.blocked: set = set()

    def source(self, source_id):
        return self.sources[source_id]

    def start_run(self, source_id, host):
        run_id = len(self.runs) + 1
        self.runs[run_id] = {"source_id": source_id, "status": "running", "host": host}
        return run_id

    def finish_run(self, run_id, status, counts, detail):
        self.runs[run_id].update(status=status, detail=detail, **counts)

    def log_error(self, run_id, key, error):
        self.errors.append((run_id, key, error))

    def known(self, table, source_id, key):
        return (table, source_id, key) in self.rows

    def upsert(self, source_id, run_id, rec: Record):
        assert rec.table in RAW_TABLES, rec.table
        k = (rec.table, source_id, rec.key)
        h = rec.content_hash()
        prev = self.rows.get(k)
        self.rows[k] = (h, rec)
        if prev is None:
            return "new"
        return "same" if prev[0] == h else "changed"

    def mark_blocked(self, source_id, reason):
        self.blocked.add((source_id, reason))

    def dump_jsonl(self, path):
        with open(path, "w") as fh:
            for (table, source_id, key), (h, rec) in sorted(self.rows.items()):
                fh.write(json.dumps({"table": table, "source_id": source_id, "key": key, "hash": h,
                                     "jurisdiction_id": rec.jurisdiction_id, "occurred_at": rec.occurred_at,
                                     "url": rec.url, "data": rec.data,
                                     "pages": [len(p[0]) for p in rec.pages] if rec.pages else None},
                                    ensure_ascii=False, default=str) + "\n")


class PostgresStore:
    def __init__(self, dsn: str | None = None):
        import psycopg
        self.conn = psycopg.connect(dsn or os.environ["DATABASE_URL"], autocommit=True)
        self.conn.execute("set search_path = public, extensions")  # PostGIS, wherever it is installed

    def source(self, source_id):
        row = self.conn.execute("select config, status from ops.sources where source_id = %s", (source_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown source {source_id}; run sync-sources")
        config, status = row
        return {**config, "_status": status}

    def start_run(self, source_id, host):
        return self.conn.execute("insert into ops.scrape_runs (source_id, host) values (%s, %s) returning run_id",
                                 (source_id, host)).fetchone()[0]

    def finish_run(self, run_id, status, counts, detail):
        from psycopg.types.json import Jsonb
        self.conn.execute(
            """update ops.scrape_runs set finished_at = now(), status = %s, items_seen = %s, items_new = %s,
               items_changed = %s, items_failed = %s, detail = %s where run_id = %s""",
            (status, counts["items_seen"], counts["items_new"], counts["items_changed"], counts["items_failed"],
             Jsonb(detail), run_id))

    def log_error(self, run_id, key, error):
        self.conn.execute("insert into ops.run_errors (run_id, item_key, error) values (%s, %s, %s)",
                          (run_id, key, str(error)[:4000]))

    def known(self, table, source_id, key):
        assert table in RAW_TABLES
        return self.conn.execute(f"select 1 from raw.{table} where source_id = %s and source_key = %s",
                                 (source_id, key)).fetchone() is not None

    def upsert(self, source_id, run_id, rec: Record):
        from psycopg.types.json import Jsonb
        assert rec.table in RAW_TABLES, rec.table
        h = rec.content_hash()
        extras = {k: v for k, v in rec.extra.items() if k in EXTRA_COLUMNS.get(rec.table, set())}
        with self.conn.transaction():
            row = self.conn.execute(
                f"select id, content_hash from raw.{rec.table} where source_id = %s and source_key = %s for update",
                (source_id, rec.key)).fetchone()
            if row and row[1] == h:
                self.conn.execute(f"update raw.{rec.table} set last_seen = now() where id = %s", (row[0],))
                return "same"
            cols = {"jurisdiction_id": rec.jurisdiction_id, "content_hash": h, "data": Jsonb(rec.data),
                    "occurred_at": rec.occurred_at, "url": rec.url, "run_id": run_id}
            cols.update({k: v for k, v in extras.items() if k != "geom"})
            geom_sql = ""
            if "geom" in extras and extras["geom"]:
                lon, lat = extras["geom"]
                geom_sql = f", geom = st_setsrid(st_makepoint({float(lon)}, {float(lat)}), 4326)"
            if row:
                sets = ", ".join(f"{c} = %s" for c in cols)
                self.conn.execute(f"update raw.{rec.table} set {sets}{geom_sql} where id = %s", (*cols.values(), row[0]))
                doc_id, result = row[0], "changed"
            else:
                names = ", ".join(["source_id", "source_key", *cols])
                marks = ", ".join(["%s"] * (len(cols) + 2))
                doc_id = self.conn.execute(f"insert into raw.{rec.table} ({names}) values ({marks}) returning id",
                                           (source_id, rec.key, *cols.values())).fetchone()[0]
                if geom_sql:
                    self.conn.execute(f"update raw.{rec.table} set {geom_sql[2:]} where id = %s", (doc_id,))
                result = "new"
            if rec.table == "documents" and rec.pages is not None:
                self.conn.execute("delete from raw.document_pages where document_id = %s", (doc_id,))
                with self.conn.cursor() as cur:
                    cur.executemany("insert into raw.document_pages (document_id, page_no, text, ocr) values (%s, %s, %s, %s)",
                                    [(doc_id, i + 1, t.replace("\x00", ""), ocr) for i, (t, ocr) in enumerate(rec.pages)])
            return result

    def mark_blocked(self, source_id, reason):
        self.conn.execute("update ops.sources set status = 'blocked', updated_at = now() where source_id = %s",
                          (source_id,))

    def sync_sources(self, catalog: list[dict]):
        from psycopg.types.json import Jsonb
        with self.conn.transaction():
            for s in catalog:
                self.conn.execute(
                    """insert into ops.sources (source_id, name, method, schedule, status, reliability, tier, terms_note, config)
                       values (%(source_id)s, %(name)s, %(method)s, %(schedule)s, %(status)s, %(reliability)s, %(tier)s,
                               %(terms_note)s, %(config)s)
                       on conflict (source_id) do update set name = excluded.name, method = excluded.method,
                         schedule = excluded.schedule, reliability = excluded.reliability, tier = excluded.tier,
                         terms_note = excluded.terms_note, config = excluded.config, updated_at = now(),
                         -- a source the runner marked blocked stays blocked until a person changes the catalog
                         status = case when ops.sources.status = 'blocked' and excluded.status = 'active'
                                       then 'blocked' else excluded.status end""",
                    {**s, "config": Jsonb(s.get("config", {}))})
                self.conn.execute("delete from ops.source_jurisdictions where source_id = %s", (s["source_id"],))
                for j in s.get("jurisdictions", []):
                    self.conn.execute("insert into ops.source_jurisdictions values (%s, %s)", (s["source_id"], j))
