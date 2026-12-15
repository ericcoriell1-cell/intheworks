"""The standard collector interface.

Every source is a subclass of Source with three steps. The shared runner does the rest:
idempotent upserts on (source_id, source_key), change detection by content hash, retries,
the run log, and a hard stop when a site blocks us.

    discover(ctx)           -> iterable of Item   what the source has now
    fetch(ctx, item)        -> anything           download one item, politely
    parse(ctx, item, raw)   -> iterable of Record turn it into records with stable keys
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any, Iterable


class SourceBlocked(Exception):
    """The site refused us (403, 429, CAPTCHA, bot check). Never retried or worked around."""


@dataclasses.dataclass
class Item:
    key: str                         # stable id at the source (notice id, file id, feed uid)
    data: dict = dataclasses.field(default_factory=dict)
    skip_if_known: str | None = None # raw table name: skip fetch when this key is already stored


@dataclasses.dataclass
class Record:
    table: str                       # raw table: notices, documents, events, permits, sales, recordings, filings
    key: str                         # source_key, stable across runs
    data: dict
    jurisdiction_id: str | None = None
    occurred_at: str | None = None   # ISO timestamp
    url: str | None = None
    pages: list[tuple[str, bool]] | None = None   # documents only: (text, ocr) per page
    extra: dict = dataclasses.field(default_factory=dict)  # typed columns, e.g. {"parcel_no": ...}

    def content_hash(self) -> str:
        blob = json.dumps([self.data, self.pages and [p[0] for p in self.pages]], sort_keys=True,
                          ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()


class Source:
    source_id: str = ""
    # Fields that change on every fetch without meaning a real change (e.g. a 'fetched at').
    volatile_fields: tuple[str, ...] = ()

    def __init__(self, config: dict):
        self.config = config

    def discover(self, ctx) -> Iterable[Item]:
        raise NotImplementedError

    def fetch(self, ctx, item: Item) -> Any:
        raise NotImplementedError

    def parse(self, ctx, item: Item, raw: Any) -> Iterable[Record]:
        raise NotImplementedError
