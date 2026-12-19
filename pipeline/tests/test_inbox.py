import email.message
import io
import json
import pathlib
import zipfile

import pytest

from collectors.base import Item
from collectors.runner import run
from collectors.sources.inbox import (InboxImport, find_links, message_parts, norm_header, row_key, row_keys, table_rows,
                                      unzip)
from collectors.store import MemoryStore

CATALOG = {s["source_id"]: s for s in json.loads(
    (pathlib.Path(__file__).resolve().parent.parent / "config" / "sources.json").read_text())["sources"]}
RULES = CATALOG["inbox"]["config"]["rules"]
UT = next(r for r in RULES if r["name"] == "utah-data-request")
ZIP_URL = "https://secure.utah.gov/datarequest/docs/2026/12/16/list_test.zip"
CSV = b"Entity Number,Entity Name,Status,Principal City\n1234567-0160,Example Builders LLC,Active,Lehi\n" \
      b"7654321-0160,Sample Holdings LLC,Active,Orem\n"


def zipped(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


def make_msg(body, attachments=(), sender="support@helpdesk.utah.gov", subject="Utah Data Request"):
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, "eric@intheworksnews.com", subject
    m["Date"] = "Wed, 16 Dec 2026 17:16:09 -0700"
    m.set_content(body)
    for name, data in attachments:
        m.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return m


def test_helpers():
    assert norm_header(" Entity Number ") == "entity_number"
    assert find_links(f"Click Here to download list: {ZIP_URL} * Receipt", UT["links"]) == [ZIP_URL]
    # links on other hosts, or other paths, are never followed
    assert find_links("https://evil.example/datarequest/docs/x.zip https://secure.utah.gov/other/x.zip",
                      UT["links"]) == []
    rows = table_rows("list.csv", CSV)
    assert rows[0]["entity_number"] == "1234567-0160" and len(rows) == 2
    assert row_key("p", rows[0]) == "p:entity_number:1234567-0160"
    assert row_key("p", {"a": "1", "b": "2"}).startswith("p:row:")
    # several rows can share one ID (principals of one entity): none may overwrite another
    many = [{"entity_number": "1", "name": "A"}, {"entity_number": "1", "name": "B"}, {"entity_number": "1", "name": "B"}]
    keys = row_keys("p", many)
    assert len(set(keys)) == 3 and all(":row:" in k for k in keys)
    assert row_keys("p", rows) == [row_key("p", r) for r in rows]
    assert table_rows("letter.pdf", b"%PDF") is None
    assert unzip("x.zip", zipped("list.csv", CSV)) == [("x.zip/list.csv", CSV)]


def test_message_parts_reads_body_and_attachments():
    body, files = message_parts(make_msg("Hello", [("a.csv", CSV)]))
    assert body == "Hello" and files == [("a.csv", CSV)]


class FakeHttp:
    def __init__(self, files):
        self.files, self.calls = files, []

    def download(self, url, dest):
        self.calls.append(url)
        dest.write_bytes(self.files[url])
        return dest


class FakeImap:
    """Just the read-only IMAP calls the collector makes."""

    def __init__(self, msgs):
        self.msgs = msgs   # uid -> (gm_msgid, EmailMessage)
        self.flags_changed = False

    def uid(self, cmd, *args):
        if cmd == "search":
            return "OK", [b" ".join(self.msgs)]
        uid, what = args
        gm, m = self.msgs[uid if isinstance(uid, bytes) else uid.encode()]
        if what == "(X-GM-MSGID)":
            return "OK", [f"1 (X-GM-MSGID {gm} UID {uid})".encode()]
        assert what == "(BODY.PEEK[])", "must never mark mail read"
        return "OK", [(b"1 (BODY[] {1}", m.as_bytes()), b")"]


def test_run_imports_zip_download_rows_once(monkeypatch):
    msg = make_msg(f"Your payment of $5.05 was successful. Click Here to download list: {ZIP_URL}")
    imap = FakeImap({b"7": ("1884780312802238024", msg)})
    cfg = {**CATALOG["inbox"]["config"], "rules": [UT], "_status": "active"}
    src = InboxImport(cfg)
    monkeypatch.setattr(src, "_imap", lambda: imap)
    store = MemoryStore()
    http = FakeHttp({ZIP_URL: zipped("businesses.csv", CSV)})
    assert run(src, store, http=http) == "ok"
    tables = sorted({k[0] for k in store.rows})
    assert tables == ["documents", "filings"]
    filings = [r for (t, _, _), (_, r) in store.rows.items() if t == "filings"]
    assert {r.data["entity_name"] for r in filings} == {"Example Builders LLC", "Sample Holdings LLC"}
    assert all(r.url == ZIP_URL for r in filings)
    msg_doc = store.rows[("documents", "inbox", "gmail:1884780312802238024")][1]
    assert msg_doc.data["files"][0]["rows"] == 2 and msg_doc.data["subject"] == "Utah Data Request"
    # second run: the message is known, nothing is downloaded again
    assert run(src, store, http=http) == "ok" and http.calls == [ZIP_URL]


def test_missing_credentials_fail_clearly(monkeypatch):
    monkeypatch.delenv("GMAIL_USER", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="GMAIL_APP_PASSWORD"):
        InboxImport({})._imap()
