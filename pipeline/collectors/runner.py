"""The shared runner: the same loop, logging and safety rules for every source."""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import pathlib
import sys
import tempfile
import traceback

from .base import Item, SourceBlocked
from .http import Http


def log(event, **kw):
    print(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "event": event, **kw},
                     default=str), flush=True)


@dataclasses.dataclass
class Context:
    source_id: str
    config: dict
    http: Http
    store: object
    run_id: int
    workdir: pathlib.Path

    def log(self, event, **kw):
        log(event, source=self.source_id, run=self.run_id, **kw)


def run(source, store, *, host="local", limit=None, http=None, dry_run=False):
    """Run one source. Returns the run's status: ok, partial, failed, blocked or dry_run."""
    sid = source.source_id
    if source.config.get("_status") in ("blocked", "manual_only", "paused", "retired"):
        log("skipped", source=sid, status=source.config["_status"])
        return "skipped"
    run_id = store.start_run(sid, host)
    counts = {"items_seen": 0, "items_new": 0, "items_changed": 0, "items_failed": 0}
    detail = {"by_table": {}}
    status = "ok"
    with tempfile.TemporaryDirectory(prefix=f"{sid}-") as td:
        ctx = Context(sid, source.config, http or Http(delay=source.config.get("request_delay_seconds", 1.0)),
                      store, run_id, pathlib.Path(td))
        ctx.log("run_started", host=host, dry_run=dry_run)
        try:
            for item in source.discover(ctx):
                if limit is not None and counts["items_seen"] >= limit:
                    break
                counts["items_seen"] += 1
                if item.skip_if_known and store.known(item.skip_if_known, sid, item.key):
                    continue
                try:
                    raw = source.fetch(ctx, item)
                    for rec in source.parse(ctx, item, raw):
                        result = store.upsert(sid, run_id, rec)
                        t = detail["by_table"].setdefault(rec.table, {"new": 0, "changed": 0, "same": 0})
                        t[result] += 1
                        if result == "new":
                            counts["items_new"] += 1
                        elif result == "changed":
                            counts["items_changed"] += 1
                except SourceBlocked:
                    raise
                except Exception as e:  # one bad item never stops the run, and is never half-written
                    counts["items_failed"] += 1
                    store.log_error(run_id, item.key, f"{e.__class__.__name__}: {e}")
                    ctx.log("item_failed", key=item.key, error=str(e), trace=traceback.format_exc(limit=3))
        except SourceBlocked as e:
            status = "blocked"
            detail["blocked"] = str(e)
            store.mark_blocked(sid, str(e))
            ctx.log("source_blocked", reason=str(e))
        except Exception as e:
            status = "failed"
            detail["error"] = f"{e.__class__.__name__}: {e}"
            ctx.log("run_failed", error=str(e), trace=traceback.format_exc(limit=5))
    if status == "ok":
        if counts["items_failed"] and counts["items_failed"] == counts["items_seen"]:
            status = "failed"
        elif counts["items_failed"]:
            status = "partial"
        if counts["items_seen"] == 0:
            detail["warning"] = "source returned zero items"
    if dry_run and status in ("ok", "partial"):
        status = "dry_run"
    store.finish_run(run_id, status, counts, detail)
    log("run_finished", source=sid, run=run_id, status=status, **counts, detail=detail)
    return status
