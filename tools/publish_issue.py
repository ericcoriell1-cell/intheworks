#!/usr/bin/env python3
"""Add a sent issue to the on-site archive.

    python3 tools/publish_issue.py lehi path/to/issue.html \
        --number 1 --date 2026-12-17 \
        --headline "A new shopping district at Pony Express and Redwood" \
        --summary "West Lake Market, 2300 West widening, data centers in Eagle Mountain."
    python3 tools/build.py

Takes the approved email HTML (the same file that went to beehiiv), keeps the
issue body, drops the email-only footer (unsubscribe, mailing address), scopes
its CSS so it can't affect the site, and records it in content/<slug>/issues.json.
Only publish an issue after it has been sent.
"""
import argparse
from paths import site_path  # noqa: E402
import datetime as dt
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Rules from the email's own stylesheet that would fight the site layout.
DROP_SELECTORS = {"body", "a", "a:hover", ".wrap", ".card"}


def scope_css(css, scope=".nl"):
    """Prefix every selector with the scope class. Handles one level of @media."""
    out = []
    i = 0
    while i < len(css):
        brace = css.find("{", i)
        if brace == -1:
            break
        head = css[i:brace].strip()
        if head.startswith("@media"):
            depth, j = 1, brace + 1
            while depth and j < len(css):
                depth += {"{": 1, "}": -1}.get(css[j], 0)
                j += 1
            out.append(f"{head}{{{scope_css(css[brace + 1:j - 1], scope)}}}")
            i = j
            continue
        end = css.find("}", brace)
        body = css[brace + 1:end]
        sels = [s.strip() for s in head.split(",") if s.strip() and s.strip() not in DROP_SELECTORS]
        if sels:
            out.append(",".join(f"{scope} {s}" for s in sels) + "{" + body + "}")
        i = end + 1
    return "".join(out)


def extract(issue_html):
    style = "".join(re.findall(r"<style>(.*?)</style>", issue_html, re.S))
    start = issue_html.index('<div class="card">') + len('<div class="card">')
    body = issue_html[start:]
    cut = body.find("<!-- Footer -->")
    if cut == -1:
        raise SystemExit("Couldn't find the <!-- Footer --> marker; check the issue HTML.")
    body = body[:cut]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    if "[" in re.sub(r"<[^>]+>", "", body) and re.search(r"\[[A-Z ]{4,}\]", body):
        raise SystemExit("Issue still has a [PLACEHOLDER]; publish the final sent version.")
    return scope_css(style), f'<div class="nl">{body.strip()}</div>'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("issue_html", type=Path)
    ap.add_argument("--number", type=int, required=True)
    ap.add_argument("--date", required=True, help="send date, YYYY-MM-DD")
    ap.add_argument("--headline", required=True)
    ap.add_argument("--summary", required=True)
    a = ap.parse_args()

    day = dt.date.fromisoformat(a.date)
    css, frag = extract(a.issue_html.read_text(encoding="utf-8"))
    path = site_path(a.slug)
    frag = frag.replace("https://intheworksnews.com/#zoned", f"/{path}/#zoned")
    if path != a.slug:  # the email may still link the old path; the archive uses the current one
        frag = frag.replace(f"intheworksnews.com/{a.slug}/", f"intheworksnews.com/{path}/").replace(f'"/{a.slug}/', f'"/{path}/')

    folder = ROOT / "content" / a.slug
    (folder / "issues").mkdir(parents=True, exist_ok=True)
    (folder / "issues" / f"{a.date}.html").write_text(frag + "\n", encoding="utf-8")

    index = folder / "issues.json"
    issues = json.loads(index.read_text()) if index.exists() else []
    issues = [i for i in issues if i["date"] != a.date]
    issues.append({
        "date": a.date,
        "display_date": day.strftime("%b %-d, %Y"),
        "number": a.number,
        "headline": a.headline,
        "summary": a.summary,
        "css": css,
    })
    issues.sort(key=lambda i: i["date"])
    index.write_text(json.dumps(issues, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Added issue {a.number} ({a.date}). Now run: python3 tools/build.py")


if __name__ == "__main__":
    main()
