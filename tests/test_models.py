"""Tests for ATSspy.models — the pure URL-builder properties and JobPosting contract."""

import dataclasses

import pytest

from ATSspy.models import (
    AshbyEntry,
    GreenhouseEntry,
    LeverEntry,
    OracleEntry,
    SmartRecruitersEntry,
    WorkdayEntry,
)
from tests.conftest import make_job


def test_workday_urls_underscore_the_tenant_in_the_api_path():
    # Documented gotcha: the subdomain keeps hyphens ("osv-foo") but the CXS API
    # path segment must be underscored ("osv_foo") or Workday 422s.
    entry = WorkdayEntry(
        company="Foo",
        ats_type="workday",
        last_verified=0,
        tenant="osv-foo",
        dc="wd5",
        domain="myworkdayjobs",
        site="External",
    )
    assert entry.careers_url == "https://osv-foo.wd5.myworkdayjobs.com/External"
    assert entry.api_endpoint == (
        "https://osv-foo.wd5.myworkdayjobs.com/wday/cxs/osv_foo/External/jobs"
    )


def test_greenhouse_urls():
    entry = GreenhouseEntry(company="Acme", ats_type="greenhouse", last_verified=0, slug="acme")
    assert entry.careers_url == "https://job-boards.greenhouse.io/acme"
    assert entry.api_endpoint == "https://boards-api.greenhouse.io/v1/boards/acme/jobs"


def test_lever_urls():
    entry = LeverEntry(company="Acme", ats_type="lever", last_verified=0, slug="acme")
    assert entry.careers_url == "https://jobs.lever.co/acme"
    assert entry.api_endpoint == "https://api.lever.co/v0/postings/acme?mode=json"


def test_ashby_urls():
    entry = AshbyEntry(company="Acme", ats_type="ashby", last_verified=0, slug="acme")
    assert entry.careers_url == "https://jobs.ashbyhq.com/acme"
    assert entry.api_endpoint == "https://api.ashbyhq.com/posting-api/job-board/acme"


def test_smartrecruiters_urls():
    entry = SmartRecruitersEntry(
        company="Acme", ats_type="smartrecruiters", last_verified=0, slug="acme"
    )
    assert entry.careers_url == "https://jobs.smartrecruiters.com/acme"
    assert entry.api_endpoint == "https://api.smartrecruiters.com/v1/companies/acme/postings"


def test_oracle_urls():
    entry = OracleEntry(
        company="Acme",
        ats_type="oracle",
        last_verified=0,
        host="eeho.fa.us2.oraclecloud.com",
        site_number="CX_1",
    )
    assert entry.careers_url == (
        "https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1"
    )
    assert entry.api_endpoint == (
        "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    )


def test_job_posting_is_frozen():
    job = make_job()
    with pytest.raises(dataclasses.FrozenInstanceError):
        job.title = "mutated"  # type: ignore[misc]
