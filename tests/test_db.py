"""Tests for ATSspy.db.sq_db — deduplication and persistence (in-memory SQLite)."""

from datetime import datetime

from ATSspy.db.sq_db import _coerce_date, job_key
from tests.conftest import make_job


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------

def test_job_key_is_company_and_id():
    assert job_key(make_job(company="Acme", id="42")) == "Acme:42"


def test_coerce_date_datetime_to_iso():
    assert _coerce_date(datetime(2027, 1, 15, 12, 0, 0)) == "2027-01-15T12:00:00"


def test_coerce_date_passthrough_string():
    # Workday stores a relative string like "Posted Today" rather than a datetime.
    assert _coerce_date("Posted Today") == "Posted Today"


def test_coerce_date_none():
    assert _coerce_date(None) is None


# ---------------------------------------------------------------------------
# seen / mark_seen
# ---------------------------------------------------------------------------

def test_seen_false_before_insert_true_after(db):
    job = make_job(id="100")
    assert db.seen(job) is False
    db.mark_seen(job)
    assert db.seen(job) is True


def test_mark_seen_upsert_does_not_duplicate_rows(db):
    job = make_job(id="200")
    db.mark_seen(job)
    db.mark_seen(job)
    assert db.total_seen() == 1


def test_dedupe_collapses_same_company_and_id(db):
    # Same company+id => same job_key, even if title/url differ across scrapes.
    first = make_job(company="Acme", id="7", title="Old Title", url="https://a/1")
    second = make_job(company="Acme", id="7", title="New Title", url="https://a/2")
    db.mark_seen(first)
    db.mark_seen(second)
    assert db.total_seen() == 1


# ---------------------------------------------------------------------------
# alerted flag semantics
# ---------------------------------------------------------------------------

def test_alerted_flag_recorded(db):
    job = make_job(id="300")
    db.mark_seen(job, alerted=True)
    assert db.was_alerted(job) is True
    assert db.total_alerted() == 1


def test_alerted_defaults_to_false(db):
    job = make_job(id="301")
    db.mark_seen(job)
    assert db.was_alerted(job) is False
    assert db.total_alerted() == 0


def test_alerted_is_monotonic_on_upsert(db):
    # Once alerted, a later re-mark with alerted=False must NOT clear the flag
    # (the upsert uses MAX(old, new)) — otherwise a job could be alerted twice.
    job = make_job(id="400")
    db.mark_seen(job, alerted=True)
    db.mark_seen(job, alerted=False)
    assert db.was_alerted(job) is True
    assert db.total_alerted() == 1


# ---------------------------------------------------------------------------
# touch
# ---------------------------------------------------------------------------

def test_touch_bumps_last_seen_without_touching_alerted_or_first_seen(db, monkeypatch):
    monkeypatch.setattr("ATSspy.db.sq_db.time.time", lambda: 1000)
    job = make_job(id="500")
    db.mark_seen(job, alerted=True)

    monkeypatch.setattr("ATSspy.db.sq_db.time.time", lambda: 2000)
    db.touch(job)

    row = db.conn.execute(
        "SELECT first_seen, last_seen, alerted FROM seen_jobs WHERE job_key = ?",
        (job_key(job),),
    ).fetchone()
    first_seen, last_seen, alerted = row
    assert first_seen == 1000       # unchanged
    assert last_seen == 2000        # bumped
    assert alerted == 1             # preserved


# ---------------------------------------------------------------------------
# kv cursor
# ---------------------------------------------------------------------------

def test_get_cursor_defaults_to_zero(db):
    assert db.get_cursor("workday") == 0


def test_set_then_get_cursor_round_trips(db):
    db.set_cursor("workday", 37)
    assert db.get_cursor("workday") == 37
    # Overwrite (ON CONFLICT UPDATE), not append.
    db.set_cursor("workday", 5)
    assert db.get_cursor("workday") == 5


def test_total_counts_across_multiple_jobs(db):
    db.mark_seen(make_job(id="1"), alerted=True)
    db.mark_seen(make_job(id="2"), alerted=False)
    db.mark_seen(make_job(id="3"), alerted=True)
    assert db.total_seen() == 3
    assert db.total_alerted() == 2
