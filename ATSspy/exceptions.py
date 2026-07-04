"""Scrape-failure exceptions, all rooted at ScrapeError.

Kept separate from the scrapers so the failure taxonomy lives in one place: the
scrapers raise these and the dispatcher classifies on them. Each subclass marks a
distinct, externally-caused condition the dispatcher handles differently (block,
maintenance, …) rather than a generic failure.
"""

from ATSspy.models import JobPosting


class ScrapeError(Exception):
    """Raised when a scrape fails (HTTP error, bad response, timeout, …).

    Carries any postings gathered before the failure so a mid-pagination error
    doesn't throw away the pages we already collected. Scrapers raise this
    instead of swallowing errors into an empty list, so the dispatcher can tell
    a genuine failure apart from a company that legitimately has no postings.
    """

    def __init__(self, message: str, partial: list[JobPosting] | None = None):
        super().__init__(message)
        self.partial = partial or []


class AkamaiBlocked(ScrapeError):
    """Raised when Workday's Akamai layer rejects us (403 / 429 / JS challenge)."""

    def __init__(self, partial: list[JobPosting] | None = None):
        super().__init__("blocked by Akamai", partial)


class WorkdayStaleCoordinates(ScrapeError):
    """Raised when a Workday tenant is no longer at its recorded coordinates.

    The CXS jobs API answers 422 and the careers page redirects to
    community.workday.com/maintenance-page — which Workday serves for ANY tenant
    that isn't at those coordinates, not just one under maintenance. In practice
    it means the stored tenant/dc/site has gone stale: the tenant migrated to a
    different datacenter (e.g. wd5 → wd504), the site was renamed, or the company
    left Workday entirely. This is a data-quality problem to fix in
    companies.json, not a transient outage — the dispatcher tracks it separately
    so it stays visible instead of being silently counted as a failure.
    """

    def __init__(self, partial: list[JobPosting] | None = None):
        super().__init__("stale coordinates (tenant not at recorded location)", partial)
