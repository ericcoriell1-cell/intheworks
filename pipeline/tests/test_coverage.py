from collectors import coverage as cov
from collectors.__main__ import catalog
from collectors.sources import SOURCES


def test_checklist_is_valid_and_complete():
    assert cov.validate(cov.load(), set(catalog()), set(SOURCES)) == []


def test_live_requires_a_collector():
    data = {"categories": {"a": "x"}, "jurisdictions": {"t": {"cells": {"a": {"status": "live", "source": "ut-saratoga-rap"}}}}}
    assert any("no collector code" in e for e in cov.validate(data, set(catalog()), set(SOURCES)))
