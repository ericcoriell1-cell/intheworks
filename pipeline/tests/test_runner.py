import pytest
import requests

from collectors.base import Item, Record, Source, SourceBlocked
from collectors.http import Http
from collectors.runner import run
from collectors.store import MemoryStore


class Fake(Source):
    source_id = "fake"

    def __init__(self, config, items, fail=(), block_at=None):
        super().__init__(config)
        self.items, self.fail, self.block_at = items, set(fail), block_at

    def discover(self, ctx):
        for k, v in self.items.items():
            yield Item(k, {"v": v})

    def fetch(self, ctx, item):
        if item.key == self.block_at:
            raise SourceBlocked("403 from test")
        if item.key in self.fail:
            raise ValueError("bad item")
        return item.data["v"]

    def parse(self, ctx, item, raw):
        yield Record("notices", item.key, {"v": raw}, jurisdiction_id="ut-lehi")


def test_new_same_changed():
    st = MemoryStore()
    assert run(Fake({}, {"a": 1, "b": 2}), st) == "ok"
    assert st.runs[1]["items_new"] == 2
    assert run(Fake({}, {"a": 1, "b": 3}), st) == "ok"
    assert st.runs[2]["items_new"] == 0 and st.runs[2]["items_changed"] == 1
    assert len(st.rows) == 2  # re-runs never duplicate


def test_one_bad_item_does_not_stop_the_run():
    st = MemoryStore()
    assert run(Fake({}, {"a": 1, "b": 2, "c": 3}, fail={"b"}), st) == "partial"
    assert set(k for _, _, k in st.rows) == {"a", "c"}
    assert st.errors and st.errors[0][1] == "b"


def test_all_items_failing_is_a_failed_run():
    st = MemoryStore()
    assert run(Fake({}, {"a": 1}, fail={"a"}), st) == "failed"


def test_block_stops_and_marks_source():
    st = MemoryStore()
    assert run(Fake({}, {"a": 1, "b": 2, "c": 3}, block_at="b"), st) == "blocked"
    assert ("fake", "403 from test") in st.blocked
    assert "c" not in {k for _, _, k in st.rows}  # nothing after the block is fetched


def test_blocked_or_manual_sources_are_skipped():
    st = MemoryStore()
    for status in ("blocked", "manual_only", "paused"):
        assert run(Fake({"_status": status}, {"a": 1}), st) == "skipped"
    assert not st.runs


def test_zero_items_is_flagged():
    st = MemoryStore()
    run(Fake({}, {}), st)
    assert st.runs[1]["detail"]["warning"] == "source returned zero items"


class FakeResponse:
    def __init__(self, status, text="", ctype="text/html"):
        self.status_code, self.text, self.headers, self.url = status, text, {"Content-Type": ctype}, "https://x.test/"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class FakeSession:
    def __init__(self, responses):
        self.responses, self.headers, self.calls = list(responses), {}, 0

    def get(self, *a, **k):
        self.calls += 1
        return self.responses.pop(0)

    def request(self, method, url, **k):
        return self.get(url, **k)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_http_never_retries_a_block(status):
    s = FakeSession([FakeResponse(status)] * 3)
    with pytest.raises(SourceBlocked):
        Http(delay=0, session=s, sleep=lambda _: None).get("https://x.test/")
    assert s.calls == 1


def test_http_detects_bot_check_page():
    s = FakeSession([FakeResponse(200, "<title>Attention Required! | Cloudflare</title>")])
    with pytest.raises(SourceBlocked):
        Http(delay=0, session=s, sleep=lambda _: None).get("https://x.test/")


def test_http_retries_server_errors():
    s = FakeSession([FakeResponse(502), FakeResponse(200, "ok")])
    assert Http(delay=0, session=s, sleep=lambda _: None).get("https://x.test/").text == "ok"
