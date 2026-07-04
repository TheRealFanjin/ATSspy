"""Tests for ATSspy.notify.discord.send_discord — webhook payload and status handling.

The webhook URL is always passed explicitly, so these tests never depend on the
real DISCORD_WEBHOOK from .env. HTTP is mocked with respx.
"""

import json
from datetime import datetime

import httpx
import respx

from ATSspy.notify.discord import send_discord
from tests.conftest import make_job

WEBHOOK = "https://discord.test/api/webhooks/123/abc"


@respx.mock
def test_send_returns_true_and_posts_expected_payload():
    route = respx.post(WEBHOOK).mock(return_value=httpx.Response(204))
    job = make_job(
        company="Acme",
        title="SWE Intern",
        url="https://jobs/1",
        location="",  # exercise the "Location not listed" fallback
        date=datetime(2027, 6, 1),
    )

    assert send_discord(job, webhook_url=WEBHOOK) is True

    body = json.loads(route.calls.last.request.content)
    embed = body["embeds"][0]
    assert embed["title"] == "SWE Intern"
    assert embed["url"] == "https://jobs/1"
    assert "Acme" in embed["description"]
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert fields["Location"] == "Location not listed"
    assert fields["Posted"] == "June 01"


@respx.mock
def test_send_posted_field_is_na_when_date_missing():
    route = respx.post(WEBHOOK).mock(return_value=httpx.Response(204))
    send_discord(make_job(date=None), webhook_url=WEBHOOK)
    embed = json.loads(route.calls.last.request.content)["embeds"][0]
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert fields["Posted"] == "N/A"


@respx.mock
def test_send_returns_false_on_rate_limit():
    respx.post(WEBHOOK).mock(return_value=httpx.Response(429, json={"retry_after": 2.0}))
    assert send_discord(make_job(), webhook_url=WEBHOOK) is False


@respx.mock
def test_send_returns_false_on_http_error():
    respx.post(WEBHOOK).mock(return_value=httpx.Response(500))
    assert send_discord(make_job(), webhook_url=WEBHOOK) is False


@respx.mock
def test_send_returns_false_and_makes_no_request_without_webhook():
    # No route registered: respx would raise if any request were attempted.
    assert send_discord(make_job(), webhook_url=None) is False


@respx.mock
def test_send_passes_through_workday_string_date():
    # Workday postings carry a relative date string ("Posted Today") rather than a
    # datetime; send_discord passes it through verbatim (it isinstance-checks the type).
    route = respx.post(WEBHOOK).mock(return_value=httpx.Response(204))
    job = make_job(date="Posted Today")
    assert send_discord(job, webhook_url=WEBHOOK) is True
    embed = json.loads(route.calls.last.request.content)["embeds"][0]
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert fields["Posted"] == "Posted Today"
