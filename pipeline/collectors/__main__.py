"""Command line: python -m collectors <command>

  run <source_id> [--dry-run] [--limit N] [--out file.jsonl]   run one source
  sync-sources                                                 write config/sources.json to ops.sources
  list                                                         show the catalog
  health [--days 8]                                            recent runs per source (exit 1 if any failed)
  coverage [--md FILE]                                         validate the per-town source checklist; print or write the matrix + gaps
  freshness [--content DIR] [--no-db] [--no-content] [--json FILE] [--md FILE]  late/failing/not-built sources + stale content files (exit 1 on problems)

DATABASE_URL selects the database. --dry-run never touches it: records go to a JSONL file.
"""
import argparse
import json
import os
import pathlib
import sys

from .runner import run
from .sources import SOURCES
from .store import MemoryStore, PostgresStore

CATALOG = pathlib.Path(__file__).resolve().parent.parent / "config" / "sources.json"


def catalog():
    return {s["source_id"]: s for s in json.loads(CATALOG.read_text())["sources"]}


def freshness_cmd(a):
    import datetime as dt
    from . import freshness as fr
    now = dt.datetime.now(dt.timezone.utc)
    findings = []
    if not a.no_db:
        conn = PostgresStore().conn
        runs = {}
        for sid, last_ok, last_started, last_status in conn.execute(
                """select s.source_id,
                          (select max(started_at) from ops.scrape_runs r where r.source_id = s.source_id and r.status = 'ok'),
                          (select max(started_at) from ops.scrape_runs r where r.source_id = s.source_id),
                          (select status from ops.scrape_runs r where r.source_id = s.source_id order by started_at desc limit 1)
                   from ops.sources s""").fetchall():
            runs[sid] = {"last_ok": last_ok, "last_started": last_started, "last_status": last_status}
        findings += fr.check_runs(list(catalog().values()), runs, set(SOURCES), now)
    n_runs = len(findings)
    if not a.no_content:
        findings += fr.check_content(pathlib.Path(a.content), now.date())
    summary = fr.summarize(findings)
    for f in findings:
        print(f"{f.state:10} {f.id:36} {f.detail}")
    print(f"\n{summary['problems']} problem(s): {summary['counts']}")
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps({"checked_at": now.isoformat(), **summary,
                                                    "findings": [f.as_dict() for f in findings]}, indent=1))
    if a.md:
        parts = []
        if n_runs:
            parts.append(fr.to_markdown("Collector runs", findings[:n_runs]))
        parts.append(fr.to_markdown("Published files", findings[n_runs:]))
        pathlib.Path(a.md).write_text("\n\n".join(parts) + "\n")
    return 1 if summary["problems"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="collectors", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("source_id")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--limit", type=int)
    r.add_argument("--out", default="dry-run.jsonl")
    sub.add_parser("sync-sources")
    sub.add_parser("list")
    h = sub.add_parser("health")
    h.add_argument("--days", type=int, default=8)
    cv = sub.add_parser("coverage")
    cv.add_argument("--md")
    fr = sub.add_parser("freshness")
    fr.add_argument("--content", default=str(CATALOG.parent.parent.parent / "content"))
    fr.add_argument("--no-db", action="store_true", help="check content files only (no DATABASE_URL needed)")
    fr.add_argument("--no-content", action="store_true", help="skip the content/ file checks (the Railway image has no content/)")
    fr.add_argument("--json")
    fr.add_argument("--md")
    a = ap.parse_args(argv)
    host = "railway" if os.environ.get("RAILWAY_ENVIRONMENT") else "local"

    if a.cmd == "list":
        for s in catalog().values():
            print(f"{s['source_id']:32} {s['status']:12} {s['schedule'] or '':14} {s['name']}")
        return 0
    if a.cmd == "sync-sources":
        PostgresStore().sync_sources(list(catalog().values()))
        print(f"synced {len(catalog())} sources")
        return 0
    if a.cmd == "coverage":
        from . import coverage as cov
        data = cov.load()
        errs = cov.validate(data, set(catalog()), set(SOURCES))
        print("\n".join(errs) or "checklist valid")
        md = cov.to_markdown(data)
        if a.md:
            pathlib.Path(a.md).write_text(md)
        else:
            print(md)
        return 1 if errs else 0
    if a.cmd == "freshness":
        return freshness_cmd(a)
    if a.cmd == "health":
        conn = PostgresStore().conn
        rows = conn.execute(
            """select s.source_id, s.status, r.status, r.started_at, r.items_seen, r.items_failed
               from ops.sources s left join lateral (select * from ops.scrape_runs r where r.source_id = s.source_id
                 and r.started_at > now() - make_interval(days => %s) order by started_at desc limit 1) r on true
               where s.method in ('scraper', 'feed', 'api', 'file') and s.schedule <> 'manual'
               order by 1""", (a.days,)).fetchall()
        bad = 0
        for sid, sstatus, rstatus, at, seen, failed in rows:
            if sid not in SOURCES:   # in the catalog, collector not built yet: listed, not counted
                print(f"{sid:32} source={sstatus:8} not built yet")
                continue
            flag = "" if rstatus in ("ok",) else "  <-- check"
            bad += bool(flag)
            print(f"{sid:32} source={sstatus:8} last_run={rstatus or 'none':8} {at or '':32} seen={seen} failed={failed}{flag}")
        return 1 if bad else 0

    cls = SOURCES.get(a.source_id)
    if cls is None:
        print(f"no collector for {a.source_id}; built: {', '.join(SOURCES)}", file=sys.stderr)
        return 2
    if a.dry_run:
        entry = catalog()[a.source_id]
        store = MemoryStore({a.source_id: entry["config"]})
        status = run(cls(entry["config"]), store, host=host, limit=a.limit, dry_run=True)
        store.dump_jsonl(a.out)
        print(f"{len(store.rows)} records written to {a.out}", file=sys.stderr)
    else:
        store = PostgresStore()
        status = run(cls(store.source(a.source_id)), store, host=host, limit=a.limit)
    return {"ok": 0, "dry_run": 0, "skipped": 0, "partial": 1, "failed": 1, "blocked": 3}[status]


if __name__ == "__main__":
    sys.exit(main())
