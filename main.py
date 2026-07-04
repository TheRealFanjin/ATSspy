import argparse
import contextlib
import json
import signal
import time
from collections import defaultdict
from rich.live import Live
from ATSspy import config, log
from ATSspy.db.sq_db import SQLite
from ATSspy.dispatcher import run_scrapes
from ATSspy.filtering import load_rules, matches
from ATSspy.log import configure_console, setup_logging
from ATSspy.notify.discord import send_discord
from ATSspy.registry import load_registry
from ATSspy.status import ScrapeStatus

_running = True


def _handle_signal(sig, frame):
    global _running
    print("\n[main] shutdown requested — finishing current cycle …")
    _running = False


def run_cycle(companies_path: str, filters_path: str, workers: int, live: bool = True) -> None:
    t0 = time.time()

    print(f"[registry] loading {companies_path}")
    companies = load_registry(companies_path)
    rules = load_rules(filters_path)
    ats_counts: dict[str, int] = {}
    for c in companies:
        ats_counts[c.ats_type] = ats_counts.get(c.ats_type, 0) + 1
    for ats, n in sorted(ats_counts.items()):
        print(f"  {ats}: {n}")
    print(f"  total: {len(companies)}")

    others = [c for c in companies if c.ats_type != "workday"]
    workday = [c for c in companies if c.ats_type == "workday"]

    stats = {"seen": 0, "new": 0, "matched": 0, "alerted": 0}
    per_ats: dict[str, dict[str, int]] = defaultdict(lambda: {"new": 0, "seen": 0})
    failed = 0
    stale = 0  # workday tenants whose stored coordinates have gone stale (moved dc/ATS)
    served_workday = 0  # workday companies actually attempted (excludes breaker-skipped)
    # Health check: record which companies came back unhealthy so the failures are
    # inspectable after the run instead of only surviving as scrollback log lines.
    unhealthy: list[dict[str, str]] = []

    print(f"\n[scrape] dispatching {len(companies)} companies with {workers} workers...")
    status = ScrapeStatus(total=len(companies))
    with SQLite(config.DB_PATH) as db:
        # Workday is rotated by a persisted cursor so that if the IP gets flagged
        # partway through, next cycle resumes where we left off instead of
        # re-scraping the same prefix and never reaching the tail.
        cursor = db.get_cursor("workday") % len(workday) if workday else 0
        workday = workday[cursor:] + workday[:cursor]

        # In static mode there's no in-place status bar — the scraper log lines
        # and the end-of-cycle summary are the only output, so a redirect to a
        # file stays clean and linear. Live() is swapped for a no-op context.
        progress = (
            Live(get_renderable=status.render, console=log.console, refresh_per_second=4)
            if live
            else contextlib.nullcontext()
        )
        with progress:
            for result in run_scrapes(
                others + workday,
                max_workers=workers,
                status=status,
            ):
                if result.stale:
                    stale += 1
                    unhealthy.append({
                        "company": result.company.company,
                        "ats_type": result.company.ats_type,
                        "status": "stale",
                        "api_endpoint": result.company.api_endpoint,
                    })
                elif not result.ok:
                    failed += 1
                    unhealthy.append({
                        "company": result.company.company,
                        "ats_type": result.company.ats_type,
                        "status": "failed",
                        "api_endpoint": result.company.api_endpoint,
                    })
                # Failed scrapes may still carry partial postings (e.g. a Workday
                # block/timeout mid-pagination), so fall through and store them.
                if result.company.ats_type == "workday" and not result.skipped:
                    served_workday += 1

                for job in result.jobs:
                    is_new = not db.seen(job)
                    stats["new" if is_new else "seen"] += 1
                    per_ats[result.company.ats_type]["new" if is_new else "seen"] += 1
                    if not is_new and db.was_alerted(job):
                        db.touch(job)
                        continue

                    # Fan out across every rule in filters.json. A job matching
                    # multiple rules alerts once per matching channel; it counts
                    # as alerted if any channel accepted it.
                    alerted = False
                    for rule_name, rule in rules.items():
                        if matches(job, rule):
                            stats["matched"] += 1
                            if send_discord(job, rule_name):
                                alerted = True
                                stats["alerted"] += 1
                    db.mark_seen(job, alerted=alerted)

        # Advance the cursor past the companies we attempted, so next cycle starts
        # at the first one we didn't reach. Wraps around the list.
        if workday:
            db.set_cursor("workday", (cursor + served_workday) % len(workday))

        # Cumulative totals, captured before the connection closes.
        total_in_db = db.total_seen()
        total_alerted_all = db.total_alerted()

    successful = len(companies) - failed - stale
    duration = time.time() - t0

    # Health report: rewrite each cycle with the currently-unhealthy companies.
    # A company still erroring carries forward its consecutive-failure streak
    # (incremented); one that has recovered is simply absent from the new list.
    prev_streaks: dict[tuple[str, str], int] = {}
    try:
        with open(config.HEALTH_REPORT_PATH) as f:
            for u in json.load(f).get("unhealthy", []):
                prev_streaks[(u["company"], u["ats_type"])] = u.get("consecutive_failures", 1)
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        pass  # no prior report (or it's unreadable) — everyone starts at 1

    for u in unhealthy:
        u["consecutive_failures"] = prev_streaks.get((u["company"], u["ats_type"]), 0) + 1

    unhealthy.sort(key=lambda u: (u["status"], u["ats_type"], u["company"]))
    with open(config.HEALTH_REPORT_PATH, "w") as f:
        json.dump({
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total": len(companies),
            "ok": successful,
            "failed": failed,
            "stale": stale,
            "unhealthy": unhealthy,
        }, f, indent=2)

    print("\n── Run summary ──────────────────────────────")
    print("Companies:")
    print(f"  total        : {len(companies)}")
    print(f"  OK           : {successful}")
    print(f"  failed       : {failed}")
    print(f"  stale workday: {stale}")
    print("Jobs:")
    print(f"  new                : {stats['new']}")
    print(f"  re-seen this cycle : {stats['seen']}")
    print(f"  matched filter     : {stats['matched']}")
    print(f"  discord alerts sent: {stats['alerted']}")
    print(f"  total stored in db : {total_in_db}")
    print(f"  total alerted      : {total_alerted_all}")
    # Per-ATS breakdown: early-stop ATSes (workday, smartrecruiters) report only
    # their recency window, so their "re-seen" counts stay small — this makes the
    # aggregate "re-seen this cycle" legible instead of looking inconsistent.
    print("\n  Breakdown by ATS:")
    for ats in sorted(per_ats):
        counts = per_ats[ats]
        print(f"    {ats:<15}: {counts['new']:>5} new / {counts['seen']:>6} re-seen")
    print("─────────────────────────────────────────────")
    print(f"  duration: {duration:.1f}s")
    if unhealthy:
        print(f"  health   : {len(unhealthy)} unhealthy → {config.HEALTH_REPORT_PATH}")



def main() -> None:
    parser = argparse.ArgumentParser(description="ATSspy internship job aggregator.")
    parser.add_argument(
        "--static",
        "--no-live",
        "--log-only",
        dest="static",
        action="store_true",
        help="Disable the live progress bar; emit only log lines and the run "
             "summary. ANSI/color is dropped when output is redirected, so the "
             "result is clean to save to a file.",
    )
    args = parser.parse_args()
    live = not args.static

    configure_console(live)
    setup_logging()
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    cycle = 0
    while _running:
        cycle += 1
        print(f"\n{'='*45}")
        print(f"  Cycle #{cycle}  {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'='*45}")
        try:
            run_cycle(config.DEFAULT_COMPANIES_PATH, config.DEFAULT_FILTERS_PATH,
                      config.DEFAULT_WORKERS, live=live)
        except Exception as exc:
            print(f"[main] cycle #{cycle} failed: {exc}")

        if _running:
            print(f"\n[main] sleeping {config.DEFAULT_INTERVAL}s until next cycle …")
            deadline = time.time() + config.DEFAULT_INTERVAL
            while _running and time.time() < deadline:
                time.sleep(min(1.0, deadline - time.time()))

    print("[main] exited cleanly.")


if __name__ == "__main__":
    main()
