# Job Search Automation — Build Spec

## Overview

Build a Python-based daily job scraping automation for a job seeker targeting senior operations roles. The system scrapes 16 job sources, appends new listings to a Google Sheet, and sends a daily Gmail digest. It runs on a daily schedule via GitHub Actions.

---

## What to Build

Three Python modules + a GitHub Actions scheduler:

1. `job_scraper.py` — scrapes all sources, filters by title, returns list of job dicts
2. `sheets_writer.py` — authenticates with Google, ensures tabs exist, deduplicates by URL, appends new rows
3. `email_digest.py` — sends an HTML Gmail digest summarizing new jobs found
4. `main.py` — orchestrator: calls scrape → write → email in sequence
5. `.github/workflows/daily_scraper.yml` — GitHub Actions cron at 7 AM CT daily
6. `requirements.txt`, `.env.example`, `.gitignore`, `README.md`

---

## Target Job Titles

Filter scraped results to only include jobs whose **title** contains at least one of the following (case-insensitive):

```
chief of staff
head of operations
director of operations
business operations manager
business operations lead
people operations manager
people operations lead
head of people
vp of operations
vp of people
vp of people operations
vp, operations
vp, people
it operations manager
operations manager
head of portfolio operations
fund operations manager
operating partner
manager, operations
manager, people
```

### Exclude if title contains:
```
intern, internship, coordinator, assistant, entry level,
infrastructure engineer, network engineer, devops, sre,
site reliability, junior, associate engineer
```

---

## Target Sectors

Jobs are not filtered by sector at scrape time (sector diversity is a feature). The sectors we care about are:

- Fintech
- B2B SaaS
- AI / ML
- Non-profit
- Financial Services
- Asset Management / Hedge Funds
- Venture Capital / Private Equity

---

## Job Sources

### Group A — RSS / Substack (use `feedparser`, parse inline job links from newsletter body)
| Source | URL |
|--------|-----|
| Ali Rohde Jobs | https://alirohdejobs.substack.com/feed |
| Words of Mouth | https://www.wordsofmouth.org/feed |

For both: iterate recent entries, parse the HTML summary with BeautifulSoup, extract all `<a>` tags, check if link text matches a target title, capture URL + title.

### Group B — Simple HTTP scrape (use `requests` + `BeautifulSoup`)
| Source | URL |
|--------|-----|
| PeopleOps Jobs | https://peopleopsjobs.io/ |
| Work at a Startup (YC) | https://www.workatastartup.com/jobs?role=operations&role=chief-of-staff&role=people |
| Built In NYC | https://www.builtinnyc.com/jobs/operations and /jobs/hr |
| VC Platform Jobs | https://vcplatform.com/jobs |
| HR Chief | https://hrchief.com/jobs/ |
| Fintech Collective | https://fintechcollective.com/jobs |
| Remote Scout 24 | https://remotescout24.com/en/jobs?q=operations (also q=chief+of+staff, q=people+operations) |
| HR Crossing | https://www.hrcrossing.com/chief-of-staff-jobs/ |
| HR Jobs | https://www.hrjobs.com/jobs/search?q=operations |

Use broad CSS selectors that degrade gracefully: `".job, article, [class*='job']"` for cards, `"h2, h3, [class*='title']"` for titles. If a selector returns nothing, skip and log a warning — do not crash.

### Group C — Playwright (JS-heavy sites, use `playwright.sync_api`)
| Source | URL |
|--------|-----|
| Wellfound | https://wellfound.com/jobs?role[]=Operations&role[]=Chief+of+Staff&role[]=People+Operations&remote=true |
| TrueUp | https://www.trueup.io/jobs?category=operations&category=people |
| VC Careers | https://venturecapitalcareers.com/ |
| Welcome to the Jungle | https://www.welcometothejungle.com/en/jobs with ops + HR category filters |

Use `headless=True`, wait 3-4 seconds after page load for JS to render, then query selectors. Fall back to `requests` first for VC Careers before launching Playwright.

### Group D — SerpAPI (Google Jobs — aggregates LinkedIn, Indeed, Greenhouse, Lever)
| Source | Endpoint |
|--------|----------|
| Google Jobs via SerpAPI | https://serpapi.com/search |

Run the following queries, one API call each:
```
"Chief of Staff fintech SaaS AI startup"
"Head of Operations startup Series A Series B"
"Director of Operations fintech SaaS nonprofit"
"Business Operations Manager AI startup"
"People Operations Manager startup"
"Head of People fintech SaaS"
"VP Operations startup early stage"
"Chief of Staff venture capital hedge fund asset management"
"Operations Manager asset management VC financial services"
"IT Operations Manager startup systems administration"
"Fund Operations Manager venture capital"
"Chief of Staff nonprofit financial services"
```

Parameters: `engine=google_jobs`, `chips=date_posted:today`, `hl=en`, `gl=us`. Extract `title`, `company_name`, `location`, `share_link`, `detected_extensions.posted_at`, `detected_extensions.salary`, `description`.

If `SERPAPI_KEY` is not set, skip with a warning log — do not crash.

---

## Job Data Schema

Every job dict must have exactly these keys:

```python
{
    "date_found":   "YYYY-MM-DD",       # UTC date scraper ran
    "title":        str,
    "company":      str,
    "location":     str,                # default "Remote / Not Listed"
    "url":          str,
    "source":       str,                # e.g. "Wellfound", "Google Jobs (SerpAPI)"
    "date_posted":  str,                # if available, else ""
    "salary":       str,                # if available, else ""
    "description":  str,                # first 300 chars of description, else ""
    "status":       "Identified",       # always default to this
    "notes":        "",
    "contact_1":    "",
    "contact_2":    "",
}
```

---

## Deduplication

- After scraping all sources, deduplicate by `url` within the same run
- When writing to Sheets, fetch all existing URLs from column E of the Job Feed tab first, then only append rows whose URL is not already present
- Fallback dedup key if URL is empty: `f"{title}|{company}"`

---

## Google Sheets

### Authentication
Use OAuth2 via `google-auth-oauthlib`. On first run, open a local browser for consent. Save token to `token.json`. On subsequent runs, load and refresh token silently.

Required scopes:
- `https://www.googleapis.com/auth/spreadsheets`
- `https://www.googleapis.com/auth/gmail.send`

Use a **single combined token** for both Sheets and Gmail — request both scopes together at auth time.

### Tab 1: "Job Feed" (auto-populated)

Column order:
```
Date Found | Title | Company | Location | URL | Source | Date Posted | Salary | Description (Preview) | Status | Notes | Contact 1 | Contact 2
```

- Row 1 is a bold, dark-background header row (frozen)
- Append new jobs below existing rows using `INSERT_ROWS`
- Always write headers to row 1 on startup (safe to overwrite)

### Tab 2: "Application Tracker" (manually managed)

Column order:
```
Date Applied | Title | Company | Location | URL | Source | Salary / Comp Range | Status | Recruiter / Contact | Contact Email / LinkedIn | Last Action Date | Next Step | Notes | Referral? | Resume Version Used
```

Create this tab with headers only — the user populates it manually by copying rows from Job Feed.

### Formatting
After appending, apply:
- Freeze row 1
- Bold header row with dark background (#333) and white text

---

## Gmail Digest

Send one email per daily run to `darshanamin96@gmail.com` (from env var `RECIPIENT_EMAIL`).

**Send the email even if 0 new jobs were found** — so the user knows the automation ran.

### Subject line format:
```
Job Digest — {N} new role(s) | April 27, 2026
```

### HTML email structure:
1. Dark blue header bar with title + date + count
2. "By Source" summary table (source name, count of jobs from that source)
3. Job cards — one per job, with colored background by source, title as hyperlink, company + location + source, salary if available, description preview
4. "Open Full Tracker" CTA button linking to the Google Sheet
5. Footer with source count

If 0 new jobs: skip job cards, show a "No new jobs today — check back tomorrow" message.

---

## GitHub Actions Scheduler

File: `.github/workflows/daily_scraper.yml`

- Trigger: cron `0 13 * * *` (7 AM CT daily) + `workflow_dispatch` for manual runs
- Runner: `ubuntu-latest`, Python 3.11
- Steps:
  1. Checkout repo
  2. Install Python deps (`pip install -r requirements.txt`)
  3. Install Playwright + Chromium (`playwright install chromium && playwright install-deps chromium`)
  4. Write `credentials.json` from GitHub secret `GOOGLE_CREDENTIALS_JSON`
  5. Write `token.json` from GitHub secret `GOOGLE_TOKEN_JSON`
  6. Run `python main.py` with env vars from GitHub secrets
  7. Upload `scraper.log` as artifact (retain 7 days)

### Required GitHub Secrets:
```
SERPAPI_KEY
SPREADSHEET_ID
RECIPIENT_EMAIL
GOOGLE_CREDENTIALS_JSON    (full contents of credentials.json)
GOOGLE_TOKEN_JSON          (full contents of token.json)
```

---

## main.py Behavior

```
1. Load .env
2. Validate required env vars (SPREADSHEET_ID, RECIPIENT_EMAIL) — exit with clear error if missing
3. Log "run starting"
4. scrape_all() → list of job dicts
5. append_jobs(jobs) → int (count of rows added)
6. send_digest(jobs, added_count)
7. Log "run complete, N jobs added"
```

All steps wrapped in try/except — a failure in one step should not prevent the others from running. Log all errors clearly.

Write logs to both stdout and `scraper.log` (append mode).

---

## Error Handling Philosophy

- **Per-scraper**: each scraper is called inside a try/except in `scrape_all()`. If one crashes, log the error and continue to the next.
- **CSS selectors**: if a selector returns no results, log a warning and return `[]` — never crash on missing elements.
- **Playwright**: wrap all Playwright calls in try/except. If browser launch fails, return `[]`.
- **Sheets write**: if append fails, log error but still attempt to send email.
- **Email**: if email fails, log error. Do not re-raise.

---

## Environment Variables

```bash
SERPAPI_KEY=                    # from serpapi.com (free tier: 100 searches/month)
SPREADSHEET_ID=                 # from Google Sheets URL
RECIPIENT_EMAIL=darshanamin96@gmail.com
GOOGLE_CREDENTIALS_FILE=credentials.json
GOOGLE_TOKEN_FILE=token.json
```

---

## File Structure to Create

```
job-automation/
├── main.py
├── job_scraper.py
├── sheets_writer.py
├── email_digest.py
├── requirements.txt
├── .env.example
├── .gitignore                  # ignore: .env, credentials.json, token.json, scraper.log
└── .github/
    └── workflows/
        └── daily_scraper.yml
```

Do NOT generate a README — the user will write their own.

---

## Dependencies

```
requests>=2.31.0
feedparser>=6.0.11
beautifulsoup4>=4.12.0
lxml>=5.1.0
playwright>=1.44.0
python-dotenv>=1.0.1
google-auth>=2.29.0
google-auth-oauthlib>=1.2.0
google-auth-httplib2>=0.2.0
google-api-python-client>=2.127.0
```

---

## Setup Instructions for User (include in a brief comment at top of main.py)

```
1. pip install -r requirements.txt && playwright install chromium
2. Copy .env.example to .env and fill in values
3. Run: python main.py   (opens browser for Google OAuth on first run)
4. Push to GitHub, add secrets, and the cron handles the rest
```
