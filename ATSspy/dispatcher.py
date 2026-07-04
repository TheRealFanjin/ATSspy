import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Iterator

from ATSspy import config
from ATSspy.log import get_logger
from ATSspy.models import CompanyEntry, JobPosting
from ATSspy.exceptions import AkamaiBlocked, ScrapeError, WorkdayStaleCoordinates
from ATSspy.scrapers import (
    fetch_ashby,
    fetch_greenhouse,
    fetch_lever,
    fetch_oracle,
    fetch_smartrecruiters,
    fetch_workday,
)
from ATSspy.status import ScrapeStatus

log = get_logger("dispatcher")


SCRAPERS = {
    "workday": fetch_workday,
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "smartrecruiters": fetch_smartrecruiters,
    "oracle": fetch_oracle,
}

# Max requests in flight per ATS. An ATS not listed here is unbounded (capped
# only by the pool's max_workers). Only Workday needs throttling today.
ATS_CONCURRENCY = {
    "workday": config.WORKDAY_CONCURRENCY,
}


@dataclass(frozen=True)
class ScrapeResult:
    company: CompanyEntry
    jobs: list[JobPosting] = field(default_factory=list)
    ok: bool = True         # False when the scrape failed (error/block); jobs may still hold partials
    skipped: bool = False   # True if the circuit breaker was already open — never attempted
    stale: bool = False     # True if a Workday tenant's stored coordinates are stale (moved dc/ATS)


class CircuitBreaker:
    """Trips after `threshold` consecutive Akamai blocks.

    Once tripped it stays tripped for the rest of the run, so every remaining
    task for that ATS short-circuits instead of hammering an already-flagged IP.
    Thread-safe: many worker threads touch one breaker at once.
    """

    def __init__(self, threshold: int):
        self._threshold = threshold
        self._consecutive = 0
        self._tripped = False
        self._lock = threading.Lock()

    def record_block(self) -> None:
        with self._lock:
            self._consecutive += 1
            if self._consecutive >= self._threshold:
                if not self._tripped:
                    log.warning(
                        "circuit breaker OPEN after %d consecutive Akamai blocks "
                        "— skipping remaining Workday companies this cycle",
                        self._consecutive,
                    )
                self._tripped = True

    def record_success(self) -> None:
        with self._lock:
            self._consecutive = 0

    @property
    def tripped(self) -> bool:
        with self._lock:
            return self._tripped


def run_scrapes(
    companies: list[CompanyEntry],
    max_workers: int = 20,
    status: ScrapeStatus | None = None,
) -> Iterator[ScrapeResult]:
    """Run scrapers concurrently, yielding a ScrapeResult per company as it finishes.

    Pure concurrency/throttling orchestration: thread pool, per-ATS semaphores,
    and the Akamai circuit breaker. No DB access, no storage, no notification —
    callers get results as they land so a fast ATS never waits behind a slow one.
    """
    # Unthrottled ATSes submitted first so they grab worker threads immediately
    # and never wait behind Workday tasks blocked on the semaphore.
    others = [c for c in companies if c.ats_type != "workday"]
    workday = [c for c in companies if c.ats_type == "workday"]

    # One semaphore per throttled ATS — a counter of permits, NOT one-per-worker.
    # Semaphore(2) lets two threads in at once; the third blocks until a release.
    semaphores = {ats: threading.Semaphore(n) for ats, n in ATS_CONCURRENCY.items()}
    breakers = {"workday": CircuitBreaker(config.WORKDAY_BREAKER_THRESHOLD)}

    def run(company: CompanyEntry) -> ScrapeResult:
        ats = company.ats_type
        breaker = breakers.get(ats)
        sem = semaphores.get(ats)

        # Cheap pre-check: don't even queue behind the semaphore if already tripped.
        if breaker is not None and breaker.tripped:
            log.info("%s (%s): skipped — circuit breaker open", company.company, ats)
            return ScrapeResult(company, skipped=True)

        if sem is not None:
            sem.acquire()
        try:
            # Re-check: the breaker may have tripped while we waited for a permit.
            if breaker is not None and breaker.tripped:
                log.info("%s (%s): skipped — circuit breaker open", company.company, ats)
                return ScrapeResult(company, skipped=True)

            try:
                jobs = SCRAPERS[ats](company)
            except AkamaiBlocked as e:
                # A block is a failure, but keep the pages gathered before it.
                # The scraper already logged the specific 403/429 line; here we
                # only drive the breaker and classify the result.
                if breaker is not None:
                    breaker.record_block()
                return ScrapeResult(company, e.partial, ok=False)
            except WorkdayStaleCoordinates as e:
                # Stored tenant/dc/site has gone stale (moved datacenter/ATS) — a
                # data-quality problem, not an Akamai block, so leave the breaker
                # untouched and track it separately so it stays visible for fixing.
                # The scraper already logged the specific line; just classify here.
                return ScrapeResult(company, e.partial, ok=False, stale=True)
            except ScrapeError as e:
                # Any other scrape failure (HTTP error, timeout, bad response). These
                # scrapers don't log themselves, so this is the sole outcome log;
                # keep whatever partial postings the scraper collected.
                log.warning("%s (%s): %s", company.company, ats, e)
                return ScrapeResult(company, e.partial, ok=False)
            if breaker is not None:
                breaker.record_success()
            return ScrapeResult(company, jobs)
        finally:
            if sem is not None:
                sem.release()

    ordered = others + workday
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_company = {executor.submit(run, c): c for c in ordered}
        for future in as_completed(future_to_company):
            company = future_to_company[future]
            try:
                result = future.result()
            except Exception:
                log.exception("%s (%s): scrape failed", company.company, company.ats_type)
                result = ScrapeResult(company, ok=False)
            if status is not None:
                status.finish(ok=result.ok, stale=result.stale)
            yield result
