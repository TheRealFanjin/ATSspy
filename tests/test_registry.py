"""Tests for ATSspy.registry.load_registry — JSON entries → typed CompanyEntry objects."""

import json

import pytest

from ATSspy.models import GreenhouseEntry, LeverEntry, WorkdayEntry
from ATSspy.registry import load_registry


def _write(tmp_path, entries):
    path = tmp_path / "companies.json"
    path.write_text(json.dumps(entries))
    return str(path)


def test_load_registry_builds_typed_entries(tmp_path):
    path = _write(
        tmp_path,
        [
            {"company": "GH Co", "ats_type": "greenhouse", "slug": "ghco", "last_verified": 0},
            {"company": "Lever Co", "ats_type": "lever", "slug": "leverco", "last_verified": 0},
            {
                "company": "WD Co",
                "ats_type": "workday",
                "tenant": "wdco",
                "dc": "wd5",
                "domain": "myworkdayjobs",
                "site": "careers",
                "last_verified": 0,
            },
        ],
    )
    entries = load_registry(path)

    assert len(entries) == 3
    by_company = {e.company: e for e in entries}
    assert isinstance(by_company["GH Co"], GreenhouseEntry)
    assert isinstance(by_company["Lever Co"], LeverEntry)
    assert isinstance(by_company["WD Co"], WorkdayEntry)
    # Fields flow through and drive the derived URL.
    assert by_company["GH Co"].slug == "ghco"
    assert by_company["WD Co"].api_endpoint == (
        "https://wdco.wd5.myworkdayjobs.com/wday/cxs/wdco/careers/jobs"
    )


def test_load_registry_raises_on_unknown_ats_type(tmp_path):
    # All ATS types are implemented, so an unknown ats_type means a data problem in
    # companies.json. load_registry deliberately fails fast (KeyError) rather than
    # silently skipping the entry, so the bad data can't slip through unnoticed.
    path = _write(
        tmp_path,
        [
            {"company": "Known", "ats_type": "greenhouse", "slug": "known", "last_verified": 0},
            {"company": "Mystery", "ats_type": "bamboohr", "slug": "mystery", "last_verified": 0},
        ],
    )
    with pytest.raises(KeyError):
        load_registry(path)
