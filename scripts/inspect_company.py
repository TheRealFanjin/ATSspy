"""Fetch and print normalized jobs for a single company.

Debug one registry entry (or an ad-hoc ATS/slug) without running a full cycle.
Shows every normalized JobPosting and, if filters are loaded, which rules each
one matches — so it doubles as a way to eyeball filter behaviour.

Examples:
    python scripts/inspect_company.py --company Ramp
    python scripts/inspect_company.py --ats ashby --slug ramp
    python scripts/inspect_company.py --company Ramp --raw       # dump raw payload
    python scripts/inspect_company.py --company Ramp --no-filter # skip rule matching
"""

import argparse
import json
import sys
from pathlib import Path

# Running as `python scripts/inspect_company.py` puts scripts/ on sys.path, not
# the project root — add the root so `import ATSspy` resolves.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ATSspy import config
from ATSspy.dispatcher import SCRAPERS
from ATSspy.filtering import load_rules, matches
from ATSspy.log import configure_console, setup_logging
from ATSspy.models import ENTRY_CLASSES
from ATSspy.registry import load_registry

# ATSes whose registry entry is fully determined by a single `slug` field, so an
# ad-hoc entry can be built from --ats/--slug alone. Workday/Oracle need several
# coordinates, so those must come from the registry (--company).
SLUG_ATSES = {"greenhouse", "lever", "ashby", "smartrecruiters"}


def _find_by_name(companies, name):
    """Case-insensitive exact match, falling back to substring match."""
    lowered = name.lower()
    exact = [c for c in companies if c.company.lower() == lowered]
    if exact:
        return exact
    return [c for c in companies if lowered in c.company.lower()]


def _build_ad_hoc(ats, slug):
    if ats not in SLUG_ATSES:
        sys.exit(
            f"--ats {ats} needs more than a slug; add it to "
            f"{config.DEFAULT_COMPANIES_PATH} and use --company instead."
        )
    cls = ENTRY_CLASSES[ats]
    return cls(company=slug, ats_type=ats, last_verified=0, slug=slug)


def _resolve_targets(args):
    if args.company:
        # nargs="+" yields a list of tokens; rejoin so unquoted multi-word names
        # like `--company Capital One` search for "Capital One".
        name = " ".join(args.company)
        companies = load_registry(config.DEFAULT_COMPANIES_PATH)
        matched = _find_by_name(companies, name)
        if not matched:
            sys.exit(f"no company matching {name!r} in {config.DEFAULT_COMPANIES_PATH}")
        return matched
    if args.ats and args.slug:
        return [_build_ad_hoc(args.ats, args.slug)]
    sys.exit("provide either --company NAME, or both --ats TYPE and --slug SLUG")


def _print_job(job, rules, show_raw):
    print(f"\n  • {job.title}")
    print(f"      id       : {job.id}")
    print(f"      location : {job.location or '—'}")
    print(f"      posted   : {job.date or '—'}")
    print(f"      url      : {job.url}")
    if rules is not None:
        hits = [name for name, rule in rules.items() if matches(job, rule)]
        print(f"      matches  : {', '.join(hits) if hits else '(none)'}")
    if show_raw:
        print("      raw      :")
        print(json.dumps(job.raw, indent=8, default=str))


def main():
    parser = argparse.ArgumentParser(description="Inspect normalized jobs for one company.")
    parser.add_argument(
        "--company",
        nargs="+",
        help="Company name to look up in the registry (fuzzy). Multi-word names "
             "don't need quoting, e.g. --company Capital One.",
    )
    parser.add_argument("--ats", choices=sorted(ENTRY_CLASSES), help="ATS type for an ad-hoc entry.")
    parser.add_argument("--slug", help="Slug for an ad-hoc entry (used with --ats).")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max number of jobs to print (default: all). Does not affect the "
             "reported count of jobs returned.",
    )
    parser.add_argument("--raw", action="store_true", help="Dump each posting's raw payload.")
    parser.add_argument("--no-filter", action="store_true", help="Skip rule matching.")
    args = parser.parse_args()

    # Non-live console so scraper warnings/errors are visible and greppable.
    configure_console(live=False)
    setup_logging()

    rules = None if args.no_filter else load_rules(config.DEFAULT_FILTERS_PATH)
    targets = _resolve_targets(args)

    for company in targets:
        print(f"\n=== {company.company} ({company.ats_type}) ===")
        print(f"    api: {company.api_endpoint}")
        try:
            jobs = SCRAPERS[company.ats_type](company)
        except Exception as exc:
            print(f"    scrape failed: {type(exc).__name__}: {exc}")
            continue
        print(f"    {len(jobs)} job(s) returned")
        shown = jobs if args.limit is None else jobs[:args.limit]
        for job in shown:
            _print_job(job, rules, args.raw)
        if len(shown) < len(jobs):
            print(f"\n  … {len(jobs) - len(shown)} more not shown (--limit {args.limit})")


if __name__ == "__main__":
    main()
