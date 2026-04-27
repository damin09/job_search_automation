"""Scrape 16 job sources for senior operations roles."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Iterable

import feedparser
import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = 20

INCLUDE_TITLES = [
    "chief of staff",
    "head of operations",
    "director of operations",
    "business operations manager",
    "business operations lead",
    "people operations manager",
    "people operations lead",
    "head of people",
    "vp of operations",
    "vp of people",
    "vp of people operations",
    "vp, operations",
    "vp, people",
    "it operations manager",
    "operations manager",
    "head of portfolio operations",
    "fund operations manager",
    "operating partner",
    "manager, operations",
    "manager, people",
]

EXCLUDE_TITLES = [
    "intern", "internship", "coordinator", "assistant", "entry level",
    "infrastructure engineer", "network engineer", "devops", "sre",
    "site reliability", "junior", "associate engineer",
]

SERPAPI_QUERIES = [
    "Chief of Staff fintech SaaS AI startup",
    "Head of Operations startup Series A Series B",
    "Director of Operations fintech SaaS nonprofit",
    "Business Operations Manager AI startup",
    "People Operations Manager startup",
    "Head of People fintech SaaS",
    "VP Operations startup early stage",
    "Chief of Staff venture capital hedge fund asset management",
    "Operations Manager asset management VC financial services",
    "IT Operations Manager startup systems administration",
    "Fund Operations Manager venture capital",
    "Chief of Staff nonprofit financial services",
]


# ---------- helpers ----------

def _matches_target_title(title: str) -> bool:
    if not title:
        return False
    t = title.lower()
    if any(bad in t for bad in EXCLUDE_TITLES):
        return False
    return any(good in t for good in INCLUDE_TITLES)


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _normalize(
    *,
    title: str,
    company: str = "",
    location: str = "",
    url: str = "",
    source: str = "",
    date_posted: str = "",
    salary: str = "",
    description: str = "",
) -> dict:
    return {
        "date_found": _today(),
        "title": (title or "").strip(),
        "company": (company or "").strip(),
        "location": (location or "").strip() or "Remote / Not Listed",
        "url": (url or "").strip(),
        "source": source,
        "date_posted": (date_posted or "").strip(),
        "salary": (salary or "").strip(),
        "description": (description or "").strip()[:300],
        "status": "Identified",
        "notes": "",
        "contact_1": "",
        "contact_2": "",
    }


def _get(url: str, **kw) -> requests.Response | None:
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
        r.raise_for_status()
        return r
    except Exception as e:
        log.warning("GET failed for %s: %s", url, e)
        return None


# ---------- Group A: RSS / Substack ----------

def _scrape_rss(name: str, url: str) -> list[dict]:
    out: list[dict] = []
    try:
        feed = feedparser.parse(url)
    except Exception as e:
        log.warning("[%s] feedparser failed: %s", name, e)
        return out
    for entry in feed.entries[:30]:
        summary = entry.get("summary", "") or entry.get("description", "")
        if not summary:
            continue
        soup = BeautifulSoup(summary, "lxml")
        for a in soup.find_all("a"):
            text = (a.get_text() or "").strip()
            href = (a.get("href") or "").strip()
            if not text or not href:
                continue
            if not _matches_target_title(text):
                continue
            out.append(_normalize(
                title=text,
                url=href,
                source=name,
                date_posted=entry.get("published", ""),
                description=BeautifulSoup(summary, "lxml").get_text(" ", strip=True),
            ))
    log.info("[%s] %d jobs", name, len(out))
    return out


# ---------- Group B: simple HTTP scrape ----------

def _scrape_html(name: str, url: str) -> list[dict]:
    out: list[dict] = []
    r = _get(url)
    if not r:
        return out
    soup = BeautifulSoup(r.text, "lxml")

    cards = soup.select(".job, article, [class*='job'], li[class*='posting']")
    if not cards:
        log.warning("[%s] no cards matched broad selector", name)
        return out

    for card in cards:
        title_el = card.select_one("h2, h3, [class*='title']")
        if not title_el:
            continue
        title = title_el.get_text(" ", strip=True)
        if not _matches_target_title(title):
            continue

        link_el = card.select_one("a[href]")
        href = link_el["href"] if link_el else ""
        if href and href.startswith("/"):
            from urllib.parse import urljoin
            href = urljoin(url, href)

        company_el = card.select_one("[class*='company'], [class*='org']")
        loc_el = card.select_one("[class*='location'], [class*='loc']")

        out.append(_normalize(
            title=title,
            company=company_el.get_text(" ", strip=True) if company_el else "",
            location=loc_el.get_text(" ", strip=True) if loc_el else "",
            url=href,
            source=name,
            description=card.get_text(" ", strip=True),
        ))
    log.info("[%s] %d jobs", name, len(out))
    return out


# ---------- Group C: Playwright ----------

def _scrape_playwright(name: str, url: str) -> list[dict]:
    out: list[dict] = []
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        log.warning("[%s] playwright import failed: %s", name, e)
        return out

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=UA)
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            page.wait_for_timeout(4000)
            html = page.content()
            browser.close()
    except Exception as e:
        log.warning("[%s] playwright run failed: %s", name, e)
        return out

    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(".job, article, [class*='job'], [class*='Job'], [data-test*='job']")
    if not cards:
        log.warning("[%s] no cards matched after JS render", name)
        return out

    for card in cards:
        title_el = card.select_one("h2, h3, [class*='title'], [class*='Title']")
        if not title_el:
            continue
        title = title_el.get_text(" ", strip=True)
        if not _matches_target_title(title):
            continue
        link_el = card.select_one("a[href]")
        href = link_el["href"] if link_el else ""
        if href and href.startswith("/"):
            from urllib.parse import urljoin
            href = urljoin(url, href)
        company_el = card.select_one("[class*='company'], [class*='Company']")
        loc_el = card.select_one("[class*='location'], [class*='Location']")
        out.append(_normalize(
            title=title,
            company=company_el.get_text(" ", strip=True) if company_el else "",
            location=loc_el.get_text(" ", strip=True) if loc_el else "",
            url=href,
            source=name,
            description=card.get_text(" ", strip=True),
        ))
    log.info("[%s] %d jobs", name, len(out))
    return out


# ---------- Group D: Aggregator APIs (replaces SerpAPI) ----------

def _scrape_jsearch(queries: Iterable[str]) -> list[dict]:
    key = os.getenv("JSEARCH_API_KEY")
    if not key:
        log.info("JSEARCH_API_KEY not set, skipping")
        return []
    out: list[dict] = []
    for q in queries:
        try:
            r = requests.get(
                "https://jsearch.p.rapidapi.com/search",
                headers={
                    "X-RapidAPI-Key": key,
                    "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
                },
                params={"query": q, "page": "1", "num_pages": "1", "date_posted": "today"},
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            for j in r.json().get("data", []) or []:
                title = j.get("job_title", "")
                if not _matches_target_title(title):
                    continue
                out.append(_normalize(
                    title=title,
                    company=j.get("employer_name", ""),
                    location=", ".join(filter(None, [j.get("job_city"), j.get("job_state"), j.get("job_country")])),
                    url=j.get("job_apply_link") or j.get("job_google_link", ""),
                    source="JSearch",
                    date_posted=j.get("job_posted_at_datetime_utc", ""),
                    salary=j.get("job_salary") or "",
                    description=j.get("job_description", "") or "",
                ))
        except Exception as e:
            log.warning("[JSearch] query %r failed: %s", q, e)
    log.info("[JSearch] %d jobs", len(out))
    return out


def _scrape_adzuna(queries: Iterable[str]) -> list[dict]:
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        log.info("Adzuna credentials not set, skipping")
        return []
    out: list[dict] = []
    for q in queries:
        try:
            r = requests.get(
                "https://api.adzuna.com/v1/api/jobs/us/search/1",
                params={
                    "app_id": app_id,
                    "app_key": app_key,
                    "what": q,
                    "results_per_page": 25,
                    "max_days_old": 3,
                    "content-type": "application/json",
                },
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            for j in r.json().get("results", []) or []:
                title = j.get("title", "")
                if not _matches_target_title(title):
                    continue
                salary = ""
                if j.get("salary_min") and j.get("salary_max"):
                    salary = f"${int(j['salary_min']):,} - ${int(j['salary_max']):,}"
                out.append(_normalize(
                    title=title,
                    company=(j.get("company") or {}).get("display_name", ""),
                    location=(j.get("location") or {}).get("display_name", ""),
                    url=j.get("redirect_url", ""),
                    source="Adzuna",
                    date_posted=j.get("created", ""),
                    salary=salary,
                    description=j.get("description", "") or "",
                ))
        except Exception as e:
            log.warning("[Adzuna] query %r failed: %s", q, e)
    log.info("[Adzuna] %d jobs", len(out))
    return out


def _scrape_jooble(queries: Iterable[str]) -> list[dict]:
    key = os.getenv("JOOBLE_API_KEY")
    if not key:
        log.info("JOOBLE_API_KEY not set, skipping")
        return []
    out: list[dict] = []
    for q in queries:
        try:
            r = requests.post(
                f"https://jooble.org/api/{key}",
                json={"keywords": q, "location": "United States"},
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            for j in r.json().get("jobs", []) or []:
                title = j.get("title", "")
                if not _matches_target_title(title):
                    continue
                out.append(_normalize(
                    title=title,
                    company=j.get("company", ""),
                    location=j.get("location", ""),
                    url=j.get("link", ""),
                    source="Jooble",
                    date_posted=j.get("updated", ""),
                    salary=j.get("salary", "") or "",
                    description=j.get("snippet", "") or "",
                ))
        except Exception as e:
            log.warning("[Jooble] query %r failed: %s", q, e)
    log.info("[Jooble] %d jobs", len(out))
    return out


# ---------- orchestration ----------

SOURCES_RSS = [
    ("Ali Rohde Jobs", "https://alirohdejobs.substack.com/feed"),
    ("Words of Mouth", "https://www.wordsofmouth.org/feed"),
]

SOURCES_HTML = [
    ("PeopleOps Jobs", "https://peopleopsjobs.io/"),
    ("Work at a Startup (YC)", "https://www.workatastartup.com/jobs?role=operations&role=chief-of-staff&role=people"),
    ("Built In NYC - Operations", "https://www.builtinnyc.com/jobs/operations"),
    ("Built In NYC - HR", "https://www.builtinnyc.com/jobs/hr"),
    ("VC Platform Jobs", "https://vcplatform.com/jobs"),
    ("HR Chief", "https://hrchief.com/jobs/"),
    ("Fintech Collective", "https://fintechcollective.com/jobs"),
    ("Remote Scout 24 - Operations", "https://remotescout24.com/en/jobs?q=operations"),
    ("Remote Scout 24 - Chief of Staff", "https://remotescout24.com/en/jobs?q=chief+of+staff"),
    ("Remote Scout 24 - People Operations", "https://remotescout24.com/en/jobs?q=people+operations"),
    ("HR Crossing", "https://www.hrcrossing.com/chief-of-staff-jobs/"),
    ("HR Jobs", "https://www.hrjobs.com/jobs/search?q=operations"),
]

SOURCES_PLAYWRIGHT = [
    ("Wellfound", "https://wellfound.com/jobs?role[]=Operations&role[]=Chief+of+Staff&role[]=People+Operations&remote=true"),
    ("TrueUp", "https://www.trueup.io/jobs?category=operations&category=people"),
    ("VC Careers", "https://venturecapitalcareers.com/"),
    ("Welcome to the Jungle", "https://www.welcometothejungle.com/en/jobs?refinementList%5Bcontract_type%5D%5B%5D=full_time"),
]


def _safe(fn, *args, **kwargs) -> list[dict]:
    try:
        return fn(*args, **kwargs) or []
    except Exception as e:
        log.exception("scraper crashed: %s", e)
        return []


def _dedup(jobs: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for j in jobs:
        key = j.get("url") or f"{j.get('title')}|{j.get('company')}"
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(j)
    return out


def scrape_all() -> list[dict]:
    all_jobs: list[dict] = []

    for name, url in SOURCES_RSS:
        all_jobs += _safe(_scrape_rss, name, url)

    for name, url in SOURCES_HTML:
        # VC Careers handled in playwright group; nothing else needs special pre-treatment
        all_jobs += _safe(_scrape_html, name, url)

    for name, url in SOURCES_PLAYWRIGHT:
        # Try requests first for VC Careers (per spec), fall back to playwright
        if name == "VC Careers":
            r = _get(url)
            if r and "<title" in r.text.lower():
                got = _safe(_scrape_html, name, url)
                if got:
                    all_jobs += got
                    continue
        all_jobs += _safe(_scrape_playwright, name, url)

    all_jobs += _safe(_scrape_jsearch, SERPAPI_QUERIES)
    all_jobs += _safe(_scrape_adzuna, SERPAPI_QUERIES)
    all_jobs += _safe(_scrape_jooble, SERPAPI_QUERIES)

    deduped = _dedup(all_jobs)
    log.info("scrape_all: %d raw -> %d after dedup", len(all_jobs), len(deduped))
    return deduped
