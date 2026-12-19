"""Per-town source checklist (config/coverage_checklist.json): validation, gap list, markdown matrix.

The point is that "we cover town X" is a claim with a row per kind of data, and a cell nobody has
looked at says `unchecked` instead of being silently missing.
"""
from __future__ import annotations

import json
import pathlib

PATH = pathlib.Path(__file__).resolve().parent.parent / "config" / "coverage_checklist.json"
STATUSES = ["live", "scheduled_not_built", "file", "requested", "manual", "blocked", "stale_source",
            "none_found", "checked_nothing", "unchecked", "n/a"]
GAPS = {"unchecked", "scheduled_not_built", "file", "stale_source", "blocked"}   # need work or a decision
SYMBOL = {"live": "✅", "scheduled_not_built": "🟠", "file": "🟡", "requested": "📨", "manual": "✋",
          "blocked": "⛔", "stale_source": "🕸", "none_found": "∅", "checked_nothing": "∅", "unchecked": "❓", "n/a": "–"}


def load(path=PATH):
    return json.loads(pathlib.Path(path).read_text())


def validate(data, catalog_ids, built_ids):
    errs = []
    cats = set(data["categories"])
    for j, jd in data["jurisdictions"].items():
        for cat, cell in jd["cells"].items():
            where = f"{j}/{cat}"
            if cat not in cats:
                errs.append(f"{where}: unknown category")
            if cell["status"] not in STATUSES:
                errs.append(f"{where}: bad status {cell['status']!r}")
            src = cell.get("source")
            if src and src not in catalog_ids:
                errs.append(f"{where}: source {src!r} not in the catalog")
            if cell["status"] == "live" and src not in built_ids:
                errs.append(f"{where}: marked live but no collector code for {src!r}")
        for cat in cats - set(jd["cells"]):
            errs.append(f"{j}/{cat}: missing cell (use unchecked)")
    return errs


def gaps(data):
    return [(j, cat, cell) for j, jd in data["jurisdictions"].items() for cat, cell in jd["cells"].items()
            if cell["status"] in GAPS]


def to_markdown(data):
    cats = list(data["categories"])
    out = [f"# Source coverage checklist", "",
           f"Generated from `pipeline/config/coverage_checklist.json` (checked {data['checked_on']}). Do not edit by hand.", "",
           "Legend: " + " · ".join(f"{SYMBOL[s]} {s}" for s in STATUSES), "",
           "| Town | " + " | ".join(cats) + " |", "|" + " --- |" * (len(cats) + 1)]
    for j, jd in data["jurisdictions"].items():
        out.append(f"| `{j}` | " + " | ".join(SYMBOL[jd["cells"].get(c, {"status": "unchecked"})["status"]] for c in cats) + " |")
    g = gaps(data)
    out += ["", f"## Gaps ({len(g)} cells need work or a decision)", ""]
    for j, cat, cell in g:
        out.append(f"- **{j} / {cat}**: {cell['status']}" + (f". {cell['note']}" if cell.get("note") else ""))
    return "\n".join(out) + "\n"
