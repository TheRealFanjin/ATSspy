# ATSspy

ATSspy is a job aggregator that polls Applicant Tracking System (ATS) APIs
to get you alerts of new job postings from 2,000+ companies ASAP, so you can increase your chances of getting an offer 
by  being the first to apply! This script normalizes every posting into a
common shape, saves into a local database for deduplication, filters for the roles you
care about (currently 2027 SWE internships), and fires an alert the moment a
new match appears.

It runs as a long-lived daemon: one cycle every hour across ~2,000 companies,
then sleeps and repeats.

This project currently only has filters for 2027 Software Engineering roles, but feel free to [add your own filters](#filtering)!

---

## Why poll ATS APIs directly?

Most companies host their careers page on one of a handful of ATS vendors, and
each vendor exposes a public JSON endpoint behind the pretty careers UI. Hitting
those endpoints could potentially be faster and more reliable than relying on a third-party 
job board that lags behind the source. 

Supported ATS providers (see [`ATSspy/models.py`](ATSspy/models.py) and
[`ATSspy/scrapers.py`](ATSspy/scrapers.py)):

| ATS                 | Endpoint shape                                              | Postings returned          |
|---------------------|-------------------------------------------------------------|----------------------------|
| **Greenhouse**      | `boards-api.greenhouse.io/v1/boards/{slug}/jobs`            | Full board each cycle      |
| **Lever**           | `api.lever.co/v0/postings/{slug}?mode=json`                 | Full board each cycle      |
| **Ashby**           | `api.ashbyhq.com/posting-api/job-board/{slug}`              | Full board each cycle      |
| **SmartRecruiters** | `api.smartrecruiters.com/v1/companies/{slug}/postings`   | Postings in 48 hour window |
| **Oracle**          | `{host}/hcmRestApi/.../recruitingCEJobRequisitions`   | Postings in 48 hour window |
| **Workday**         | `{tenant}.{dc}.myworkdayjobs.com/wday/cxs/.../jobs`         | Postings in 48 hour window |

---

## How a cycle works

Each cycle ([`run_cycle`](main.py) in `main.py`) does:

1. **Load the registry** — `data/companies.json` lists every company with its
   `ats_type` and the coordinates needed to build its API URL. The registry is
   deserialized into typed `CompanyEntry` subclasses, each of which knows how to
   construct its own `careers_url` and `api_endpoint`.
2. **Load filter rules** — `data/filters.json` defines named rules; each rule is
   a list of clauses over posting fields.
3. **Scrape concurrently** — a thread pool ([`dispatcher.py`](ATSspy/dispatcher.py))
   fans out across all companies, yielding results as they land so a fast ATS
   never waits behind a slow one. Each scraper returns normalized `JobPosting`s.
4. **Deduplicate** — every posting is keyed `company:id` and checked against the
   SQLite store. Already-seen postings are skipped (or just have `last_seen`
   bumped).
5. **Filter & alert** — new postings are run against every rule. A match sends a
   Discord embed and is recorded so it never alerts twice.
6. **Write a health report** — companies whose scrape failed or went stale are
   recorded to `data/health_report.json`, with a consecutive-failure streak that
   carries across cycles.

The daemon then sleeps `DEFAULT_INTERVAL` (1 hour) and starts the next cycle.
`SIGINT`/`SIGTERM` trigger a graceful shutdown after the current cycle finishes.

---

## Filtering

Filters live in `data/filters.json`. The file is a set of **named rules**, and each rule is
a list of **clauses** that a posting must satisfy to match. Every new posting is
tested against every rule; a match fires an alert tagged with the rule's name.

### How AND and OR combine

- **Clauses within a rule are ANDed** — a posting matches a rule only if it
  passes *every* clause.
- **Terms within a clause are ORed** — an `include_any` / `exclude_any` clause
  passes if *any* one of its terms matches.

So a rule reads as `clause AND clause AND …`, where each clause is
`term OR term OR …`.

### Clause shape

Each clause has three keys:

| Key     | Meaning |
|---------|---------|
| `op`    | `include_any` (at least one term must be present) or `exclude_any` (none may be present) |
| `field` | which `JobPosting` field to test — e.g. `title`, `location`, `company` |
| `terms` | the list of terms to look for |

Terms are matched case-insensitively on **word boundaries**, so a short term
like `it` matches the word "it" but not the "it" inside "Disability".

### The default rule

`data/filters.json` ships with a single rule, `swe_internships_2027`:

```json
{
  "swe_internships_2027": {
    "clauses": [
      {"op": "include_any", "field": "title", "terms": ["intern", "internship"]},
      {"op": "include_any", "field": "title", "terms": ["software engineer", "swe", "backend", "frontend", "full stack", "platform"]},
      {"op": "include_any", "field": "title", "terms": ["2027", "summer"]},
      {"op": "exclude_any", "field": "title", "terms": ["senior", "staff", "principal", "manager", "new grad"]}
    ]
  }
}
```

In words, a title matches only if it contains
(`intern` OR `internship`) **AND** (`software engineer` OR `swe` OR …) **AND**
(`2027` OR `summer`) **AND** **none** of (`senior`, `staff`, `manager`, …).

### Adding your own filter

Add another named rule to the same file — for example, 2027 data-science
internships:

```json
{
  "swe_internships_2027": { "...": "..." },
  "ds_internships_2027": {
    "clauses": [
      {"op": "include_any", "field": "title", "terms": ["intern", "internship"]},
      {"op": "include_any", "field": "title", "terms": ["data science", "machine learning", "ml", "data scientist"]},
      {"op": "include_any", "field": "title", "terms": ["2027", "summer"]},
      {"op": "exclude_any", "field": "title", "terms": ["senior", "staff", "manager"]}
    ]
  }
}
```

Rules are independent: a posting can match more than one, and each match alerts
separately (tagged with that rule's name). Only the two ops above exist today;
adding a new one (e.g. a regex or date comparison) is a matter of registering a
function in [`ATSspy/filtering.py`](ATSspy/filtering.py) — `matches()` itself
never changes.

Use `scripts/inspect_company.py` to see which rules a company's postings match
before committing to a filter (see [Debugging a single company](#debugging-a-single-company)).

---

## Setup & running

Requires Python 3.11+.

```bash
# 1. Install dependencies (httpx, rich, python-dotenv, pytest)
pip install -r requirements.txt

# 2. Configure the Discord webhook
echo 'DISCORD_WEBHOOK=https://discord.com/api/webhooks/...' > .env

# 3. Run the script
python main.py

# ...or in static mode — log lines + summary only, clean to redirect to a file
python main.py --static > run.log
```

Without a `DISCORD_WEBHOOK` the daemon still runs and dedups; it just logs a
warning instead of alerting.

### Debugging a single company

```bash
python scripts/inspect_company.py --company Ramp          # from the registry
python scripts/inspect_company.py --ats ashby --slug ramp # ad-hoc
python scripts/inspect_company.py --company Ramp --raw     # dump raw payload
```

### Tests

```bash
python -m pytest
```

`pyproject.toml` sets `pythonpath = ["."]` so the `ATSspy` package imports
without an install.

---

## Configuration

Tuning knobs live in [`ATSspy/config.py`](ATSspy/config.py):

- `DEFAULT_WORKERS` (20) — thread pool size
- `DEFAULT_INTERVAL` (3600s) — sleep between cycles
- `WORKDAY_CONCURRENCY` / `WORKDAY_BREAKER_THRESHOLD` — Akamai throttling
- `*_WINDOW` — recency-sweep windows for the paginated ATSes
- `REQUEST_TIMEOUT` / `DISCORD_TIMEOUT`

Secrets (`DISCORD_WEBHOOK`) come from `.env`.

---

## What's next

### First-party ATS support

The current registry only covers companies on the six third-party ATS vendors above.
But many of the largest employers run their **own** careers systems with bespoke
(non-standard) job APIs, so they can't be added as a simple registry entry — each
needs its own `fetch_*` scraper in [`ATSspy/scrapers.py`](ATSspy/scrapers.py),
its own `CompanyEntry` subclass in [`ATSspy/models.py`](ATSspy/models.py), and a
registration in the `SCRAPERS` map. Pending targets:

- **Amazon** — `amazon.jobs` (custom search API)
- **Meta** — `metacareers.com`
- **Google** — `careers.google.com`
- **Apple** — `jobs.apple.com`
- **Microsoft** — `careers.microsoft.com` (Phenom-based)
- **Netflix** — `explore.jobs.netflix.net` (Eightfold)
- **Tesla** — `tesla.com/careers`
- **Uber** — `uber.com/careers`
- **Bloomberg** — `careers.bloomberg.com`
- **IBM** — `ibm.com/careers`

(These are the recurring "why isn't _X_ here?" big fish; the list will grow as
more are identified.)

### More notification methods

Alerting is currently Discord-only ([`ATSspy/notify/discord.py`](ATSspy/notify/discord.py)).
The plan is to generalize `notify/` into pluggable senders selectable per rule,
adding:

- **Email** (SMTP)
- **SMS / push** (e.g. Twilio, Pushover, ntfy)
- **Generic webhook** for wiring into anything else
