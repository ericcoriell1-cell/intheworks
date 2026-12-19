"""Freshness checks: is each source running on time, and is each published file current?

Two independent checks, both pure functions over plain data so they test without a database:

  runs     catalog schedule vs the last successful ops.scrape_runs row per source
  content  the `updated` stamp (and newest dated item) of each content/ file the site is built from

A source is LATE when its last ok run is older than twice its longest scheduled gap plus a grace
period. Sources the catalog schedules but that have no collector code are reported as NOT_BUILT:
a schedule on paper is not a running collector.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import dataclass, field

GRACE_HOURS = 6
OK, LATE, FAILING, NEVER, NOT_BUILT, BLOCKED, MANUAL, STALE = (
    "ok", "late", "failing", "never_ran", "not_built", "blocked", "manual", "stale")
PROBLEMS = {LATE, FAILING, NEVER, STALE}   # BLOCKED = known and acknowledged in the catalog; a new block fails its run instead


@dataclass
class Finding:
    id: str
    state: str
    detail: str
    age_hours: float | None = None
    extra: dict = field(default_factory=dict)

    def as_dict(self):
        return {"id": self.id, "state": self.state, "detail": self.detail,
                "age_hours": None if self.age_hours is None else round(self.age_hours, 1), **self.extra}


# ---------- cron ----------

def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-"))
        else:
            a = int(part)
            b = hi if step > 1 else a
        out.update(range(a, b + 1, step))
    return out


def cron_max_gap_hours(expr: str) -> float | None:
    """Longest gap between two firings of a 5-field UTC cron expression (None for 'manual')."""
    if not expr or expr == "manual":
        return None
    m, h, dom, mon, dow = expr.split()
    mins, hours = _field(m, 0, 59), _field(h, 0, 23)
    doms, mons = _field(dom, 1, 31), _field(mon, 1, 12)
    dows = {d % 7 for d in _field(dow, 0, 7)}
    start = dt.datetime(2026, 1, 1)
    fires = []
    for day in range(0, 400):
        d = start + dt.timedelta(days=day)
        if d.month not in mons:
            continue
        dom_ok, dow_ok = d.day in doms, (d.isoweekday() % 7) in dows
        # cron: when both day fields are restricted, either may match
        if dom != "*" and dow != "*":
            ok = dom_ok or dow_ok
        else:
            ok = dom_ok and dow_ok
        if not ok:
            continue
        for hh in sorted(hours):
            for mm in sorted(mins):
                fires.append(d.replace(hour=hh, minute=mm))
    if len(fires) < 2:
        return 24.0 * 365
    return max((b - a).total_seconds() for a, b in zip(fires, fires[1:])) / 3600


def allowed_age_hours(schedule: str) -> float | None:
    gap = cron_max_gap_hours(schedule)
    return None if gap is None else 2 * gap + GRACE_HOURS


# ---------- runs ----------

def check_runs(catalog: list[dict], runs: dict[str, dict], built: set[str], now: dt.datetime) -> list[Finding]:
    """catalog: entries of config/sources.json. runs: source_id -> {last_ok, last_status, last_started}."""
    out = []
    for s in catalog:
        sid, sched, status = s["source_id"], s.get("schedule"), s.get("status")
        if s.get("method") in ("records_request",) or sched in (None, "manual") or status == "manual_only":
            if status == "blocked":
                out.append(Finding(sid, BLOCKED, "source is blocked; a person decides what to do"))
            else:
                out.append(Finding(sid, MANUAL, "manual source: freshness is a human task"))
            continue
        if status == "blocked":
            out.append(Finding(sid, BLOCKED, "source is blocked; a person decides what to do"))
            continue
        if sid not in built:
            out.append(Finding(sid, NOT_BUILT, f"scheduled ({sched}) in the catalog but no collector code exists"))
            continue
        r = runs.get(sid)
        limit = allowed_age_hours(sched)
        if not r or not r.get("last_ok"):
            out.append(Finding(sid, NEVER, "collector exists but has never completed a successful run"))
            continue
        age = (now - r["last_ok"]).total_seconds() / 3600
        if age > limit:
            why = f"last ok run {age:.0f}h ago, allowed {limit:.0f}h"
            if r.get("last_status") not in (None, "ok"):
                out.append(Finding(sid, FAILING, f"{why}; latest run was {r['last_status']}", age))
            else:
                out.append(Finding(sid, LATE, why + "; no run since (is the cron service deployed?)", age))
        else:
            out.append(Finding(sid, OK, f"last ok run {age:.0f}h ago (allowed {limit:.0f}h)", age))
    return out


# ---------- content ----------

# file -> (max age of its `updated` stamp in days, list key, item date key or None, look-ahead days
# that must contain at least one dated item). Meetings get 21 days: councils skip the holidays.
CONTENT_RULES = {
    "lehi/meetings.json": (8, "meetings", "date", 21),
    "lehi/events.json": (8, "events", "start", 14),
    "lehi/projects.json": (8, "projects", None, 0),
}


def check_content(content_dir: pathlib.Path, today: dt.date, rules=CONTENT_RULES) -> list[Finding]:
    out = []
    for rel, (max_days, key, date_key, look) in rules.items():
        f = pathlib.Path(content_dir) / rel
        if not f.exists():
            out.append(Finding(rel, STALE, "file is missing"))
            continue
        data = json.loads(f.read_text())
        upd = dt.date.fromisoformat(data["updated"])
        age_days = (today - upd).days
        problems = []
        if age_days > max_days:
            problems.append(f"updated stamp is {age_days} days old (limit {max_days})")
        if date_key:
            ahead = [str(i.get(date_key, ""))[:10] for i in data.get(key, [])]
            ahead = [d for d in ahead if d >= today.isoformat()]
            horizon = (today + dt.timedelta(days=look)).isoformat()
            if not any(d <= horizon for d in ahead):
                problems.append(f"nothing dated in the next {look} days")
        out.append(Finding(rel, STALE if problems else OK,
                           "; ".join(problems) or f"updated {upd.isoformat()} ({age_days} days ago)",
                           age_days * 24.0, {"updated": upd.isoformat()}))
    return out


# ---------- report ----------

def summarize(findings: list[Finding]) -> dict:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.state] = counts.get(f.state, 0) + 1
    return {"problems": sum(counts.get(s, 0) for s in PROBLEMS), "counts": counts}


def to_markdown(title: str, findings: list[Finding]) -> str:
    lines = [f"### {title}", "", "| Source | State | Detail |", "| --- | --- | --- |"]
    order = {s: i for i, s in enumerate([FAILING, LATE, STALE, NEVER, BLOCKED, NOT_BUILT, MANUAL, OK])}
    for f in sorted(findings, key=lambda f: (order.get(f.state, 9), f.id)):
        lines.append(f"| `{f.id}` | {f.state} | {f.detail} |")
    return "\n".join(lines)
