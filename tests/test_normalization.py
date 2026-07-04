"""Tests for ATSspy.scrapers — each ATS response is normalized into JobPosting(s).

HTTP is mocked with respx (which patches the httpx transport, so both module-level
``httpx.get`` and ``httpx.Client`` requests are intercepted). No real network is hit;
respx raises if any un-mocked request is made.
"""

from datetime import datetime, timedelta, timezone
from hashlib import sha256

import httpx
import pytest
import respx

from ATSspy.exceptions import AkamaiBlocked, ScrapeError, WorkdayStaleCoordinates
from ATSspy.models import (
    AshbyEntry,
    GreenhouseEntry,
    LeverEntry,
    OracleEntry,
    SmartRecruitersEntry,
    WorkdayEntry,
)
from ATSspy.scrapers import (
    fetch_ashby,
    fetch_greenhouse,
    fetch_lever,
    fetch_oracle,
    fetch_smartrecruiters,
    fetch_workday,
)
from tests.conftest import load_fixture

GH_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


# ---------------------------------------------------------------------------
# entry factories
# ---------------------------------------------------------------------------

def greenhouse_entry():
    return GreenhouseEntry(company="Acme", ats_type="greenhouse", last_verified=0, slug="acme")


def ashby_entry():
    return AshbyEntry(company="Acme", ats_type="ashby", last_verified=0, slug="acme")


def lever_entry():
    return LeverEntry(company="Acme", ats_type="lever", last_verified=0, slug="acme")


def smartrecruiters_entry():
    return SmartRecruitersEntry(
        company="Acme", ats_type="smartrecruiters", last_verified=0, slug="acme"
    )


def oracle_entry():
    return OracleEntry(
        company="Acme",
        ats_type="oracle",
        last_verified=0,
        host="eeho.fa.us2.oraclecloud.com",
        site_number="CX_1",
    )


def workday_entry():
    return WorkdayEntry(
        company="Acme",
        ats_type="workday",
        last_verified=0,
        tenant="acme",
        dc="wd5",
        domain="myworkdayjobs",
        site="External",
    )


# ---------------------------------------------------------------------------
# greenhouse
# ---------------------------------------------------------------------------

@respx.mock
def test_greenhouse_normalizes_and_falls_back_to_updated_at():
    entry = greenhouse_entry()
    respx.get(entry.api_endpoint).mock(
        return_value=httpx.Response(200, json=load_fixture("greenhouse.json"))
    )

    jobs = fetch_greenhouse(entry)

    assert len(jobs) == 2
    first, second = jobs
    assert first.company == "Acme"
    assert first.title == "Software Engineer Intern, Summer 2027"
    assert first.url == "https://boards.greenhouse.io/acme/jobs/1234567"
    assert first.location == "San Francisco, CA"
    assert first.id == "1234567"  # int id stringified
    assert first.date == datetime.strptime("2027-01-15T12:00:00+00:00", GH_FORMAT)
    # Missing first_published => fall back to updated_at.
    assert second.date == datetime.strptime("2027-03-10T08:30:00+00:00", GH_FORMAT)


@respx.mock
def test_greenhouse_http_error_raises_scrape_error():
    entry = greenhouse_entry()
    respx.get(entry.api_endpoint).mock(return_value=httpx.Response(500))
    with pytest.raises(ScrapeError):
        fetch_greenhouse(entry)


# ---------------------------------------------------------------------------
# ashby
# ---------------------------------------------------------------------------

@respx.mock
def test_ashby_skips_unlisted_and_parses_published_at():
    entry = ashby_entry()
    respx.get(entry.api_endpoint).mock(
        return_value=httpx.Response(200, json=load_fixture("ashby.json"))
    )

    jobs = fetch_ashby(entry)

    assert len(jobs) == 1  # the isListed=false posting is dropped
    job = jobs[0]
    assert job.id == "abc-123"
    assert job.title == "Backend Engineering Intern"
    assert job.url == "https://jobs.ashbyhq.com/acme/abc-123"
    assert job.location == "New York, NY"
    assert job.date == datetime.fromisoformat("2027-01-20T09:00:00+00:00")


# ---------------------------------------------------------------------------
# lever
# ---------------------------------------------------------------------------

@respx.mock
def test_lever_maps_text_to_title_and_handles_missing_created_at():
    entry = lever_entry()
    respx.get(entry.api_endpoint).mock(
        return_value=httpx.Response(200, json=load_fixture("lever.json"))
    )

    jobs = fetch_lever(entry)

    assert len(jobs) == 2
    first, second = jobs
    assert first.id == "lever-1"
    assert first.title == "Software Engineering Intern"  # from the "text" field
    assert first.url == "https://jobs.lever.co/acme/lever-1"
    assert first.location == "Toronto, Canada"
    assert isinstance(first.date, datetime)  # epoch-ms → datetime (local tz; value not asserted)
    # No createdAt and empty categories.
    assert second.date is None
    assert second.location == ""


# ---------------------------------------------------------------------------
# smartrecruiters — recency-window early stop
# ---------------------------------------------------------------------------

@respx.mock
def test_smartrecruiters_stops_at_first_job_outside_window():
    entry = smartrecruiters_entry()
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(hours=100)).isoformat()  # older than the 48h window
    payload = {
        "content": [
            {
                "id": "sr-1",
                "name": "Software Engineer Intern",
                "releasedDate": recent,
                "location": {"fullLocation": "Austin, TX"},
            },
            {
                "id": "sr-old",
                "name": "Stale Posting",
                "releasedDate": old,
                "location": {"fullLocation": "Nowhere"},
            },
        ]
    }
    respx.get(entry.api_endpoint).mock(return_value=httpx.Response(200, json=payload))

    jobs = fetch_smartrecruiters(entry)

    assert len(jobs) == 1  # stops as soon as it crosses the window
    job = jobs[0]
    assert job.id == "sr-1"
    assert job.url == "https://jobs.smartrecruiters.com/acme/sr-1"
    assert job.location == "Austin, TX"
    assert job.date == datetime.fromisoformat(recent)


# ---------------------------------------------------------------------------
# oracle — nested unwrap, day-granular date, malformed shape
# ---------------------------------------------------------------------------

@respx.mock
def test_oracle_unwraps_requisition_list_and_stops_outside_window():
    entry = oracle_entry()
    now = datetime.now(timezone.utc)
    recent = now.strftime("%Y-%m-%d")
    old = (now - timedelta(days=5)).strftime("%Y-%m-%d")
    payload = {
        "items": [
            {
                "requisitionList": [
                    {
                        "Id": "req-1",
                        "Title": "Software Engineer Intern",
                        "PostedDate": recent,
                        "PrimaryLocation": "Seattle, WA",
                    },
                    {
                        "Id": "req-old",
                        "Title": "Stale Requisition",
                        "PostedDate": old,
                        "PrimaryLocation": "Nowhere",
                    },
                ]
            }
        ]
    }
    respx.get(entry.api_endpoint).mock(return_value=httpx.Response(200, json=payload))

    jobs = fetch_oracle(entry)

    assert len(jobs) == 1
    job = jobs[0]
    assert job.id == "req-1"
    assert job.url == (
        "https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/req-1"
    )
    assert job.location == "Seattle, WA"
    assert job.date == datetime.strptime(recent, "%Y-%m-%d").replace(tzinfo=timezone.utc)


@respx.mock
def test_oracle_unexpected_shape_raises_scrape_error_with_empty_partial():
    entry = oracle_entry()
    respx.get(entry.api_endpoint).mock(return_value=httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(ScrapeError) as exc:
        fetch_oracle(entry)
    assert exc.value.partial == []


# ---------------------------------------------------------------------------
# workday — string date kept as-is, hashed id, recency stop, Akamai/stale paths
# ---------------------------------------------------------------------------

@respx.mock
def test_workday_normalizes_and_keeps_relative_date_string(monkeypatch):
    monkeypatch.setattr("ATSspy.scrapers.time.sleep", lambda *a, **k: None)
    entry = workday_entry()
    respx.post(entry.api_endpoint).mock(
        return_value=httpx.Response(200, json=load_fixture("workday.json"))
    )

    jobs = fetch_workday(entry)

    assert len(jobs) == 2  # "Posted 3 Days Ago" stops the sweep
    first = jobs[0]
    external_path = "/job/San-Francisco/Software-Engineer-Intern_R-1001"
    assert first.title == "Software Engineer Intern"
    assert first.url == f"{entry.careers_url}{external_path}"
    assert first.location == "San Francisco, CA"
    # Workday's date stays a string, unlike every other ATS (no datetime parsing).
    assert first.date == "Posted Today"
    assert jobs[1].date == "Posted Yesterday"
    # id is a stable SHA256 of the external path, not an API-provided id.
    assert first.id == sha256(external_path.encode()).hexdigest()


@respx.mock
@pytest.mark.parametrize("status", [403, 429])
def test_workday_akamai_block_raises(monkeypatch, status):
    monkeypatch.setattr("ATSspy.scrapers.time.sleep", lambda *a, **k: None)
    entry = workday_entry()
    respx.post(entry.api_endpoint).mock(return_value=httpx.Response(status))
    with pytest.raises(AkamaiBlocked) as exc:
        fetch_workday(entry)
    assert exc.value.partial == []


@respx.mock
def test_workday_422_with_maintenance_page_is_stale_coordinates(monkeypatch):
    monkeypatch.setattr("ATSspy.scrapers.time.sleep", lambda *a, **k: None)
    entry = workday_entry()
    respx.post(entry.api_endpoint).mock(return_value=httpx.Response(422))
    # The stale-check GETs the careers page; Workday serves a maintenance-page for
    # any tenant not at these coordinates.
    respx.get(entry.careers_url).mock(
        return_value=httpx.Response(200, text="<html>community.workday.com/maintenance-page</html>")
    )
    with pytest.raises(WorkdayStaleCoordinates):
        fetch_workday(entry)
