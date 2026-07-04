import json
import random
import time
import uuid
from datetime import datetime, timezone
from hashlib import sha256

import httpx

from ATSspy import config
from ATSspy.exceptions import AkamaiBlocked, ScrapeError, WorkdayStaleCoordinates
from ATSspy.log import get_logger
from ATSspy.models import (
    AshbyEntry,
    CompanyEntry,
    GreenhouseEntry,
    JobPosting,
    LeverEntry,
    OracleEntry,
    SmartRecruitersEntry,
    WorkdayEntry,
)

log = get_logger("scrapers")


def fetch_greenhouse(company: GreenhouseEntry) -> list[JobPosting]:
    DATE_FORMAT = "%Y-%m-%dT%H:%M:%S%z"
    HEADERS = {"User-Agent": config.USER_AGENT}
    try:
        res = httpx.get(company.api_endpoint, headers=HEADERS, timeout=config.REQUEST_TIMEOUT)
        res.raise_for_status()
        data = res.json()
    except httpx.HTTPError as e:
        raise ScrapeError(f"greenhouse {company.company}: {e}") from e
    postings = []
    for job in data["jobs"]:
        first_published = job.get("first_published")
        if first_published is not None:
            date = datetime.strptime(first_published, DATE_FORMAT)
        else:
            log.debug(
                "greenhouse %s: job %s missing first_published, falling back to updated_at",
                company.company,
                job.get("id"),
            )
            updated_at = job.get("updated_at")
            date = datetime.strptime(updated_at, DATE_FORMAT) if updated_at else None
        postings.append(
            JobPosting(
                company=company.company,
                title=job["title"],
                url=job["absolute_url"],
                date=date,
                location=job.get("location", {}).get("name", ""),
                id=str(job["id"]),
                raw=job,
            )
        )
    return postings


def fetch_ashby(company: AshbyEntry) -> list[JobPosting]:
    HEADERS = {"User-Agent": config.USER_AGENT}
    try:
        res = httpx.get(company.api_endpoint, headers=HEADERS, timeout=config.REQUEST_TIMEOUT)
        res.raise_for_status()
        data = res.json()
    except httpx.HTTPError as e:
        raise ScrapeError(f"ashby {company.company}: {e}") from e
    postings = []
    for job in data["jobs"]:
        # Skip hidden/unlisted postings — they wouldn't show on the public careers page.
        if not job.get("isListed"):
            continue
        published_at = job.get("publishedAt")
        date = datetime.fromisoformat(published_at) if published_at else None
        postings.append(
            JobPosting(
                company=company.company,
                title=job["title"],
                url=job["jobUrl"],
                date=date,
                location=job.get("location", ""),
                id=job["id"],
                raw=job,
            )
        )
    return postings


def fetch_lever(company: LeverEntry) -> list[JobPosting]:
    HEADERS = {"User-Agent": config.USER_AGENT}
    try:
        res = httpx.get(company.api_endpoint, headers=HEADERS, timeout=config.REQUEST_TIMEOUT)
        res.raise_for_status()
        data = res.json()
    except httpx.HTTPError as e:
        raise ScrapeError(f"lever {company.company}: {e}") from e
    postings = []
    for job in data:
        # Lever gives createdAt as epoch milliseconds; some postings omit it.
        created_at = job.get("createdAt")
        date = datetime.fromtimestamp(created_at / 1000) if created_at is not None else None
        postings.append(
            JobPosting(
                company=company.company,
                title=job["text"],
                url=job["hostedUrl"],
                date=date,
                location=job.get("categories", {}).get("location", ""),
                id=str(job["id"]),
                raw=job,
            )
        )
    return postings


def fetch_smartrecruiters(company: SmartRecruitersEntry) -> list[JobPosting]:
    """Paginate newest-first, keeping postings released within the recency window
    and stopping at the first one older than it.

    SmartRecruiters sorts strictly by `releasedDate` (a millisecond timestamp), so
    a freshly-posted job always sorts above anything already stored — once we cross
    the window cutoff the rest of the board is older, and already seen. This mirrors
    the Workday recent-window sweep (`SMARTRECRUITERS_MAX_PAGES` guards runaway
    pagination); already-seen jobs inside the window are returned too and deduped by
    the caller.
    """
    HEADERS = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
    limit = config.SMARTRECRUITERS_PAGE_LIMIT
    cutoff = datetime.now(timezone.utc) - config.SMARTRECRUITERS_WINDOW
    postings: list[JobPosting] = []
    with httpx.Client(timeout=config.REQUEST_TIMEOUT) as client:
        done = False
        for page in range(config.SMARTRECRUITERS_MAX_PAGES):
            try:
                res = client.get(
                    company.api_endpoint,
                    params={"limit": limit, "offset": page * limit},
                    headers=HEADERS,
                )
                res.raise_for_status()
                data = res.json()
            except httpx.HTTPError as e:
                raise ScrapeError(f"smartrecruiters {company.company}: {e}", postings) from e
            content = data.get("content", [])
            for job in content:
                released = job.get("releasedDate")
                date = datetime.fromisoformat(released) if released else None
                # Newest-first: the first posting older than the window means the
                # rest of the board is older (and already seen) too.
                if date is not None and date < cutoff:
                    done = True
                    break
                postings.append(
                    JobPosting(
                        company=company.company,
                        title=job["name"],
                        url=f"{company.careers_url}/{job['id']}",
                        date=date,
                        location=job.get("location", {}).get("fullLocation", ""),
                        id=str(job["id"]),
                        raw=job,
                    )
                )
            if done or len(content) < limit:
                break
    return postings


def fetch_oracle(company: OracleEntry) -> list[JobPosting]:
    """Paginate newest-first, keeping postings within the recency window and
    stopping at the first one older than it.

    Oracle's CE `recruitingCEJobRequisitions` endpoint sorts strictly by
    `PostedDate` descending (verified monotonic across page boundaries), so once
    a posting falls outside the window the rest of the board is older and already
    seen. Mirrors the SmartRecruiters/Workday recent-window sweep; already-seen
    jobs inside the window are returned too and deduped by the caller.

    Two Oracle quirks: the `expand=requisitionList` param is mandatory (without it
    the response carries only facet metadata and no jobs), and pagination args
    (`limit`/`offset`) live *inside* the `finder` string, not as query params —
    the query-string forms are silently ignored and always return 25 rows.
    """
    HEADERS = {
        "User-Agent": config.USER_AGENT,
        "Accept": "application/json",
        "ora-irc-language": "en",
        "ora-irc-cx-userid": str(uuid.uuid4()),
    }
    limit = config.ORACLE_PAGE_LIMIT
    cutoff = datetime.now(timezone.utc) - config.ORACLE_WINDOW
    postings: list[JobPosting] = []
    with httpx.Client(timeout=config.REQUEST_TIMEOUT) as client:
        done = False
        for page in range(config.ORACLE_MAX_PAGES):
            offset = page * limit
            finder = (
                f"findReqs;siteNumber={company.site_number},"
                f"sortBy=POSTING_DATES_DESC,limit={limit},offset={offset}"
            )
            try:
                res = client.get(
                    company.api_endpoint,
                    params={"onlyData": "true", "expand": "requisitionList", "finder": finder},
                    headers=HEADERS,
                )
                res.raise_for_status()
                data = res.json()
            except httpx.HTTPError as e:
                raise ScrapeError(f"oracle {company.company}: {e}", postings) from e
            try:
                content = data["items"][0]["requisitionList"]
            except (KeyError, IndexError) as e:
                raise ScrapeError(f"oracle {company.company}: unexpected response shape ({e})", postings) from e
            for job in content:
                # PostedDate is day-granular (YYYY-MM-DD, no time/zone); anchor it
                # to midnight UTC for the window comparison.
                posted = job.get("PostedDate")
                date = (
                    datetime.strptime(posted, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    if posted
                    else None
                )
                # Newest-first: the first posting older than the window means the
                # rest of the board is older (and already seen) too.
                if date is not None and date < cutoff:
                    done = True
                    break
                req_id = str(job["Id"])
                postings.append(
                    JobPosting(
                        company=company.company,
                        title=job["Title"],
                        url=f"{company.careers_url}/job/{req_id}",
                        date=date,
                        location=job.get("PrimaryLocation", ""),
                        id=req_id,
                        raw=job,
                    )
                )
            if done or len(content) < limit:
                break
    return postings


def _workday_coords_stale(client: httpx.Client, company: WorkdayEntry) -> bool:
    """Confirm a CXS 422 means the tenant isn't at these coordinates anymore.

    A stale tenant/dc/site redirects the careers page to Workday's maintenance
    page (Workday serves it for any tenant not found at the given coordinates),
    whereas a genuine bad request on a live tenant does not. One cheap GET — only
    on the rare 422 path, reusing the already-open connection — tells them apart.
    """
    try:
        res = client.get(company.careers_url, headers={"User-Agent": config.USER_AGENT})
    except httpx.RequestError:
        return False
    return "maintenance-page" in res.text


def fetch_workday(company: WorkdayEntry) -> list[JobPosting]:
    """
    Paginates newest-first, keeping only jobs posted today or yesterday and
    stopping at the first older posting. Workday orders its day-blocks the same
    on every backend replica (only the order *within* a day varies by replica),
    so this recent-window sweep captures every fresh posting regardless of which
    replica answers. Already-seen jobs are returned too and deduped by the caller.
    """
    time.sleep(random.uniform(.1, .5))

    headers = {
        "User-Agent": config.USER_AGENT,
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Content-Type": "application/json",
        "Origin": company.careers_url,
        "Referer": f"{company.careers_url}/",
    }
    offset = 0
    limit = config.WORKDAY_PAGE_LIMIT
    MAX_PAGES = config.WORKDAY_MAX_PAGES
    postings = []

    with httpx.Client(http2=True, timeout=config.REQUEST_TIMEOUT) as client:
        for _ in range(MAX_PAGES):
            try:
                res = client.post(
                    company.api_endpoint,
                    json={"limit": limit, "offset": offset, "searchText": ""},
                    headers=headers,
                )
                res.raise_for_status()
                data = res.json()
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                is_akamai = "akamai-grn" in e.response.headers
                tag = " (Akamai)" if is_akamai else ""
                if status == 403:
                    log.warning("workday %s: blocked%s — 403 Forbidden", company.company, tag)
                    raise AkamaiBlocked(postings) from e
                elif status == 429:
                    log.warning("workday %s: rate limited%s — 429 Too Many Requests", company.company, tag)
                    raise AkamaiBlocked(postings) from e
                elif status == 422 and _workday_coords_stale(client, company):
                    log.warning(
                        "workday %s: stale coordinates — tenant not at %s.%s (moved datacenter/ATS?); fix companies.json",
                        company.company, company.tenant, company.dc,
                    )
                    raise WorkdayStaleCoordinates(postings) from e
                else:
                    log.debug("workday %s: unexpected-status body[:500]=%r", company.company, e.response.text[:500])
                    raise ScrapeError(f"workday {company.company}: unexpected status {status}", postings) from e
            except json.JSONDecodeError as e:
                # Akamai can return 200 OK with an HTML JS challenge instead of JSON
                body = res.text.lower()
                if "akamai-grn" in res.headers or "pardon our interruption" in body or "_abck" in body:
                    log.debug("workday %s: non-JSON body[:500]=%r", company.company, res.text[:500])
                    raise AkamaiBlocked(postings) from e
                log.debug("workday %s: non-JSON body[:500]=%r", company.company, res.text[:500])
                raise ScrapeError(f"workday {company.company}: non-JSON response (status {res.status_code})", postings) from e
            except httpx.TimeoutException as e:
                raise ScrapeError(f"workday {company.company}: request timed out", postings) from e
            except httpx.RequestError as e:
                raise ScrapeError(f"workday {company.company}: connection error: {e}", postings) from e

            job_postings = data["jobPostings"]
            if not job_postings:
                break
            done = False
            for job in job_postings:
                try:
                    # Day-blocks are ordered newest-first; once we hit a posting
                    # older than yesterday, everything after it is older too.
                    posted_on = (job.get("postedOn") or "").strip()
                    if posted_on not in ("Posted Today", "Posted Yesterday"):
                        done = True
                        break
                    external_path = job["externalPath"]
                    postings.append(
                        JobPosting(
                            company=company.company,
                            title=job["title"],
                            url=f"{company.careers_url}{external_path}",
                            date=posted_on,
                            location=job.get("locationsText", ""),
                            id=sha256(external_path.encode()).hexdigest(),
                            raw=job,
                        )
                    )
                except KeyError as e:
                    log.warning("workday %s: skipping malformed job (missing %s)", company.company, e)
                    log.debug("workday %s: malformed job=%r", company.company, job)
            if done or len(job_postings) < limit:
                break
            offset += limit
    return postings
