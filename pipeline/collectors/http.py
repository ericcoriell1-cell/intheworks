"""Polite HTTP client shared by all collectors: per-host delay, retries with backoff,
an identifying user agent, and a hard stop (SourceBlocked) on 401/403/429 or a bot check."""
from __future__ import annotations

import pathlib
import time
import urllib.parse

import requests

from .base import SourceBlocked

USER_AGENT = "InTheWorksNews-collector/1.0 (local civic newsletter; +https://intheworksnews.com)"
BLOCK_STATUS = {401, 403, 429}
DEFAULT_BLOCK_MARKERS = ("cf-chl-bypass", "challenge-platform", "Attention Required! | Cloudflare",
                         "Please verify you are a human")


class Http:
    def __init__(self, delay: float = 1.0, retries: int = 3, timeout: int = 30, block_markers=DEFAULT_BLOCK_MARKERS,
                 session: requests.Session | None = None, sleep=time.sleep):
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self.block_markers = block_markers
        self._last: dict[str, float] = {}
        self._sleep = sleep

    def _wait(self, url):
        host = urllib.parse.urlsplit(url).netloc
        wait = self.delay - (time.time() - self._last.get(host, 0))
        if wait > 0:
            self._sleep(wait)
        self._last[host] = time.time()

    def _check(self, r):
        if r.status_code in BLOCK_STATUS:
            raise SourceBlocked(f"{r.status_code} from {r.url}")
        ctype = r.headers.get("Content-Type", "")
        if "html" in ctype and any(m in r.text[:20000] for m in self.block_markers):
            raise SourceBlocked(f"bot check on {r.url}")

    def get(self, url, **params) -> requests.Response:
        return self._request("GET", url, params=params or None)

    def post(self, url, data: dict) -> requests.Response:
        """Form POST, for search endpoints that only answer POST (e.g. TDLR TABS DataTables)."""
        return self._request("POST", url, data=data)

    def _request(self, method, url, **kw) -> requests.Response:
        for attempt in range(self.retries):
            self._wait(url)
            try:
                r = self.s.request(method, url, timeout=self.timeout, **kw)
            except requests.RequestException:
                if attempt == self.retries - 1:
                    raise
                self._sleep(2 ** attempt * 2)
                continue
            self._check(r)
            if r.status_code < 500:
                r.raise_for_status()
                return r
            if attempt == self.retries - 1:
                r.raise_for_status()
            self._sleep(2 ** attempt * 2)
        raise RuntimeError("unreachable")

    def download(self, url, dest: pathlib.Path) -> pathlib.Path:
        """Stream a file to disk (packets can be over 100 MB)."""
        tmp = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(self.retries):
            self._wait(url)
            try:
                with self.s.get(url, stream=True, timeout=self.timeout * 4) as r:
                    if r.status_code in BLOCK_STATUS:
                        raise SourceBlocked(f"{r.status_code} from {url}")
                    r.raise_for_status()
                    with open(tmp, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            fh.write(chunk)
                tmp.rename(dest)
                return dest
            except requests.RequestException:
                if attempt == self.retries - 1:
                    raise
                self._sleep(2 ** attempt * 2)
        raise RuntimeError("unreachable")
