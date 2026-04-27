"""
Daily job-search automation orchestrator.

Setup:
    1. pip install -r requirements.txt && playwright install chromium
    2. Copy .env.example to .env and fill in values
    3. Run: python main.py   (opens browser for Google OAuth on first run)
    4. Push to GitHub, add secrets, and the cron handles the rest
"""

from __future__ import annotations

import logging
import os
import sys

from dotenv import load_dotenv


def _setup_logging() -> None:
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("scraper.log", mode="a"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


def _validate_env() -> None:
    missing = [k for k in ("SPREADSHEET_ID", "RECIPIENT_EMAIL") if not os.getenv(k)]
    if missing:
        sys.stderr.write(f"ERROR: missing required env vars: {', '.join(missing)}\n")
        sys.exit(1)


def main() -> None:
    load_dotenv()
    _setup_logging()
    _validate_env()

    log = logging.getLogger("main")
    log.info("=== run starting ===")

    # Imports after logging is set up so module loggers attach correctly
    from job_scraper import scrape_all
    from sheets_writer import append_jobs
    from email_digest import send_digest

    jobs: list[dict] = []
    try:
        jobs = scrape_all()
    except Exception as e:
        log.exception("scrape_all failed: %s", e)

    added = 0
    try:
        added = append_jobs(jobs)
    except Exception as e:
        log.exception("append_jobs failed: %s", e)

    try:
        send_digest(jobs, added)
    except Exception as e:
        log.exception("send_digest failed: %s", e)

    log.info("=== run complete, %d job(s) added ===", added)


if __name__ == "__main__":
    main()
