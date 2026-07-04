import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).parent.parent  # ATSspy/config.py → project root
load_dotenv(_PROJECT_ROOT / ".env")

DISCORD_WEBHOOK: str | None = os.getenv("DISCORD_WEBHOOK")

DB_PATH = str(_PROJECT_ROOT / "data" / "jobs.sqlite3")
DEFAULT_COMPANIES_PATH = str(_PROJECT_ROOT / "data" / "companies.json")
DEFAULT_FILTERS_PATH = str(_PROJECT_ROOT / "data" / "filters.json")
# Per-cycle health report: the companies whose scrape came back unhealthy
# (failed/stale), overwritten each cycle. A durable record of what's broken.
HEALTH_REPORT_PATH = str(_PROJECT_ROOT / "data" / "health_report.json")
DEFAULT_WORKERS = 20
DEFAULT_INTERVAL = 3600

REQUEST_TIMEOUT = 15
DISCORD_TIMEOUT = 10

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"

WORKDAY_PAGE_LIMIT = 20
# Safety cap on the recent-window sweep (today+yesterday). Even the highest-volume
# tenants stay well under this (~13 pages); it only guards against runaway pagination.
WORKDAY_MAX_PAGES = 100

# Max Workday requests in flight at once. Workday sits behind Akamai, which
# flags an IP for *bursts* from one source, so we keep this low while the
# unthrottled ATSes (greenhouse, …) run wide.
WORKDAY_CONCURRENCY = 8
# Consecutive Akamai blocks before we stop hitting Workday for the rest of the
# cycle (the IP flag is global across tenants — retrying just deepens it).
WORKDAY_BREAKER_THRESHOLD = 3

SMARTRECRUITERS_PAGE_LIMIT = 100   # API hard cap — larger requests are silently clamped
SMARTRECRUITERS_MAX_PAGES = 100    # safety cap on runaway pagination (~10k postings)
# Recency sweep: stop paginating once postings fall outside this window. Sized well
# above the cycle interval so a few missed cycles never skip a posting; jobs older
# than this are re-scraped only if the daemon was down longer than the window.
SMARTRECRUITERS_WINDOW = timedelta(hours=48)

ORACLE_PAGE_LIMIT = 200   # honored by the CE finder; keeps the recency sweep to one request
ORACLE_MAX_PAGES = 100    # safety cap on runaway pagination
# Recency sweep, same rationale as SmartRecruiters. Oracle's PostedDate is
# day-granular, so this rounds up to "today + yesterday-ish" — jobs re-scraped
# inside the window are deduped by stable requisition Id in the caller.
ORACLE_WINDOW = timedelta(hours=48)
