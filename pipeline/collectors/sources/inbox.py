"""inbox: records responses and paid data deliveries from the newsletter Gmail.

What it does, each run:
  1. Signs in to Gmail over IMAP, read-only (GMAIL_USER + GMAIL_APP_PASSWORD, set by Eric in Railway).
     It never sends, deletes, moves, labels or marks mail read.
  2. Finds messages with the Gmail searches in the source config ("rules"), within lookback_days.
  3. For each new message: keeps the sender, subject, date and body text, saves the text of every
     attachment, and downloads links in the body ONLY when they match a rule's link pattern
     (e.g. secure.utah.gov data-request zips, which the cloud container can't reach).
  4. Spreadsheet-like files (CSV, TXT with a header row, XLSX, also inside zips) become one row each
     in raw.filings (or the table the rule names), keyed by the file's own ID column when it has one.

Lands in the raw layer only. Nothing here is published; contacts in purchased lists stay raw until a
person decides how they may be used (see the Zoned contact-data rules).

Mail is untrusted input: links are followed only on allowlisted patterns, file sizes and zip
contents are capped, and no instruction in a message is acted on.
"""
from __future__ import annotations

import csv
import email
import email.policy
import email.utils
import hashlib
import imaplib
import io
import os
import pathlib
import re
import zipfile
from html.parser import HTMLParser

from ..base import Item, Record, Source
from ..textextract import extract_any

IMAP_HOST = "imap.gmail.com"
ALL_MAIL = '"[Gmail]/All Mail"'
MAX_FILE_BYTES = 50 << 20        # one attachment or download
MAX_ZIP_MEMBERS = 200
MAX_UNZIPPED_BYTES = 200 << 20
MAX_TEXT_CHARS = 2_000_000       # per file, for document_pages
ID_COLUMN = re.compile(r"^(entity|business|registration|permit|file|record|license|application)[ _]*"
                       r"(number|no\.?|num|id|#)$", re.I)
TABLE_FILES = (".csv", ".txt", ".tsv", ".xlsx")


# ------------------------------------------------------------------ small pure helpers (tested)

def norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_") or "col"


def html_to_text(html: str) -> str:
    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out, self.skip = [], 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip += 1
            if tag in ("br", "p", "div", "tr", "li"):
                self.out.append("\n")
            if tag == "a":
                href = dict(attrs).get("href")
                if href:
                    self.out.append(f" {href} ")

        def handle_endtag(self, tag):
            if tag in ("script", "style") and self.skip:
                self.skip -= 1

        def handle_data(self, d):
            if not self.skip:
                self.out.append(d)
    p = P()
    p.feed(html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.out)).strip()


def message_parts(msg):
    """(body_text, [(filename, bytes)]) from an email.message.EmailMessage."""
    plain, html, files = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if name or part.get_content_disposition() == "attachment":
            files.append((name or "attachment.bin", payload))
        elif part.get_content_type() == "text/plain":
            plain.append(payload.decode(part.get_content_charset() or "utf-8", "replace"))
        elif part.get_content_type() == "text/html":
            html.append(html_to_text(payload.decode(part.get_content_charset() or "utf-8", "replace")))
    return ("\n\n".join(plain) or "\n\n".join(html)).strip(), files


def find_links(text: str, patterns) -> list[str]:
    """Links in the body that match one of the rule's patterns, in order, without repeats."""
    out = []
    for url in re.findall(r"https?://[^\s<>\"')\]]+", text or ""):
        url = url.rstrip(".,;")
        if any(re.match(p, url) for p in patterns) and url not in out:
            out.append(url)
    return out


def unzip(name: str, data: bytes) -> list[tuple[str, bytes]]:
    """Members of a zip, capped. Nested zips are not opened."""
    out, total = [], 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_ZIP_MEMBERS:
            raise ValueError(f"{name}: {len(infos)} files in zip, over the {MAX_ZIP_MEMBERS} cap")
        for i in infos:
            total += i.file_size
            if total > MAX_UNZIPPED_BYTES:
                raise ValueError(f"{name}: unzipped size over cap")
            out.append((f"{name}/{pathlib.PurePosixPath(i.filename).name}", z.read(i)))
    return out


def table_rows(name: str, data: bytes) -> list[dict] | None:
    """Rows of a CSV/TSV/TXT/XLSX file as dicts with normalized headers, or None if it isn't a table."""
    low = name.lower()
    if low.endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = []
        for ws in wb.worksheets:
            it = ws.iter_rows(values_only=True)
            head = next(it, None)
            if not head:
                continue
            keys = [norm_header(str(h or "")) for h in head]
            for r in it:
                if r and any(v not in (None, "") for v in r):
                    rows.append({k: ("" if v is None else str(v)) for k, v in zip(keys, r)})
        return rows or None
    if not low.endswith((".csv", ".tsv", ".txt")):
        return None
    text = data.decode("utf-8-sig", "replace")
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",\t|")
    except csv.Error:
        return None
    reader = csv.reader(io.StringIO(text), dialect)
    head = next(reader, None)
    if not head or len(head) < 2:
        return None
    keys, seen = [], {}
    for h in head:                                    # duplicate headers get _2, _3
        k = norm_header(h)
        seen[k] = seen.get(k, 0) + 1
        keys.append(k if seen[k] == 1 else f"{k}_{seen[k]}")
    return [dict(zip(keys, (c.strip() for c in r))) for r in reader if any(c.strip() for c in r)]


def row_key(prefix: str, row: dict) -> str:
    """The file's own ID column when it has one, else a hash of the whole row."""
    for k, v in row.items():
        if v and ID_COLUMN.match(k.replace("_", " ")):
            return f"{prefix}:{k}:{v}"
    blob = "\x1f".join(f"{k}={row[k]}" for k in sorted(row))
    return f"{prefix}:row:{hashlib.sha256(blob.encode()).hexdigest()[:24]}"


def row_keys(prefix: str, rows: list[dict]) -> list[str]:
    """One key per row. The file's ID column is used only when it is unique in the file (a business
    list has one row per entity; a principals list has several per entity), otherwise the whole row is hashed."""
    keys = [row_key(prefix, r) for r in rows]
    if len(set(keys)) == len(keys):
        return keys
    hashed = []
    for r in rows:
        blob = "\x1f".join(f"{k}={r[k]}" for k in sorted(r))
        hashed.append(f"{prefix}:row:{hashlib.sha256(blob.encode()).hexdigest()[:24]}")
    # identical rows in one file stay distinct by position
    seen: dict[str, int] = {}
    out = []
    for h in hashed:
        seen[h] = seen.get(h, 0) + 1
        out.append(h if seen[h] == 1 else f"{h}#{seen[h]}")
    return out


def rows_table(rule: dict, row: dict) -> str:
    if rule.get("rows_table"):
        return rule["rows_table"]
    return "permits" if any(k.startswith("permit") for k in row) else "filings"


# ------------------------------------------------------------------ the source

class InboxImport(Source):
    source_id = "inbox"

    def _imap(self):
        user, pw = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
        if not user or not pw:
            raise RuntimeError("GMAIL_USER and GMAIL_APP_PASSWORD are not set on this service")
        m = imaplib.IMAP4_SSL(IMAP_HOST)
        m.login(user, pw.replace(" ", ""))
        typ, _ = m.select(ALL_MAIL, readonly=True)
        if typ != "OK":
            raise RuntimeError("could not open All Mail read-only")
        return m

    def discover(self, ctx):
        days = int(self.config.get("lookback_days", 30))
        self._conn = self._imap()
        seen = set()
        for rule in self.config.get("rules", []):
            q = f'{rule["query"]} newer_than:{days}d'.replace("\\", "\\\\").replace('"', '\\"')
            typ, data = self._conn.uid("search", None, "X-GM-RAW", f'"{q}"')
            if typ != "OK":
                ctx.log("search_failed", rule=rule["name"])
                continue
            for uid in (data[0] or b"").split():
                typ, meta = self._conn.uid("fetch", uid, "(X-GM-MSGID)")
                m = re.search(rb"X-GM-MSGID (\d+)", meta[0] if meta and meta[0] else b"")
                if not m or m.group(1) in seen:
                    continue
                seen.add(m.group(1))
                yield Item(key=f"gmail:{m.group(1).decode()}", data={"uid": uid.decode(), "rule": rule},
                           skip_if_known="documents")

    def fetch(self, ctx, item):
        typ, data = self._conn.uid("fetch", item.data["uid"], "(BODY.PEEK[])")   # PEEK: stays unread
        raw = next((d[1] for d in data if isinstance(d, tuple)), None)
        if typ != "OK" or raw is None:
            raise RuntimeError("could not fetch message")
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        body, files = message_parts(msg)
        for url in find_links(body, item.data["rule"].get("links", [])):
            dest = ctx.workdir / hashlib.sha256(url.encode()).hexdigest()[:16]
            ctx.http.download(url, dest)
            if dest.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(f"download over {MAX_FILE_BYTES >> 20} MB: {url}")
            files.append((pathlib.PurePosixPath(url.split("?")[0]).name or "download.bin", dest.read_bytes(), url))
        return msg, body, files

    def parse(self, ctx, item, raw):
        msg, body, files = raw
        rule = item.data["rule"]
        sent = email.utils.parsedate_to_datetime(msg["date"]).isoformat() if msg["date"] else None
        expanded = []
        for f in files:
            name, data, url = (f + (None,))[:3]
            if len(data) > MAX_FILE_BYTES:
                ctx.log("file_skipped", name=name, reason="too large")
                continue
            if name.lower().endswith(".zip"):
                expanded += [(n, d, url) for n, d in unzip(name, data)]
            else:
                expanded.append((name, data, url))
        listing = []
        for name, data, url in expanded:
            sha = hashlib.sha256(data).hexdigest()
            entry = {"name": name, "bytes": len(data), "sha256": sha, "url": url}
            rows = table_rows(name, data)
            if rows:
                entry["rows"] = len(rows)
                prefix = f"{rule['name']}:{sha[:12]}"
                for r, key in zip(rows, row_keys(prefix, rows)):
                    yield Record(table=rows_table(rule, r), key=key,
                                 data={**r, "_file": name, "_file_sha256": sha, "_message": item.key},
                                 occurred_at=sent, url=url)
            text = self._file_text(ctx, name, data, rows)
            if text:
                yield Record(table="documents", key=f"file:{sha}", occurred_at=sent, url=url,
                             data={"kind": "inbox_file", "name": name, "bytes": len(data), "message": item.key,
                                   "rule": rule["name"], "rows": entry.get("rows")},
                             pages=[(text[:MAX_TEXT_CHARS], False)])
            listing.append(entry)
        # The message itself goes last: it is what discover() checks, so a run that fails partway
        # through a message picks it up again next time.
        yield Record(table="documents", key=item.key, occurred_at=sent,
                     data={"kind": "inbox_message", "rule": rule["name"], "from": str(msg["from"] or ""),
                           "subject": str(msg["subject"] or ""), "date": sent, "files": listing},
                     pages=[(body[:MAX_TEXT_CHARS], False)] if body else None)

    def _file_text(self, ctx, name, data, rows):
        low = name.lower()
        if rows is not None or low.endswith(TABLE_FILES):
            return None if rows else data.decode("utf-8", "replace")
        if low.endswith((".pdf", ".docx")):
            path = ctx.workdir / f"{hashlib.sha256(data).hexdigest()[:16]}{pathlib.Path(low).suffix}"
            path.write_bytes(data)
            text, info = extract_any(path, self.config)
            if info.get("error"):
                ctx.log("text_error", name=name, error=info["error"])
            return text
        return None
