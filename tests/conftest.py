"""Shared pytest fixtures and helpers for the ATSspy suite.

Nothing here touches the network or the production ``data/jobs.sqlite3``:
- HTTP is mocked with respx in the individual tests.
- The ``db`` fixture uses an in-memory SQLite database.
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from ATSspy.db.sq_db import SQLite
from ATSspy.models import JobPosting

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def make_job(**overrides) -> JobPosting:
    """Build a JobPosting with sensible defaults; override any field by keyword."""
    defaults = dict(
        company="Acme",
        title="Software Engineer Internship - Summer 2027",
        url="https://example.com/jobs/1",
        date=datetime(2027, 1, 15, 12, 0, 0),
        location="San Francisco, CA",
        id="1",
        raw={},
    )
    defaults.update(overrides)
    return JobPosting(**defaults)


def load_fixture(name: str) -> dict | list:
    """Load a JSON fixture from tests/fixtures/ by file name (e.g. 'greenhouse.json')."""
    with open(FIXTURES_DIR / name, "r") as f:
        return json.load(f)


@pytest.fixture
def make_job_factory():
    """Expose make_job as a fixture for tests that prefer injection."""
    return make_job


@pytest.fixture
def db():
    """In-memory SQLite store — never writes to disk, isolated per test."""
    store = SQLite(":memory:")
    try:
        yield store
    finally:
        store.close()
