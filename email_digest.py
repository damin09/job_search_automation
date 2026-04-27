"""Build and send the daily HTML job digest via Gmail API."""

from __future__ import annotations

import base64
import logging
import os
from collections import Counter
from datetime import datetime
from email.mime.text import MIMEText
from html import escape

from googleapiclient.discovery import build

from sheets_writer import get_credentials

log = logging.getLogger(__name__)

# Stable color palette per source name (cycles)
SOURCE_COLORS = [
    "#eef6ff", "#fff5e6", "#f0f7ed", "#fdebef", "#f3eefb",
    "#e8f6f3", "#fff8d6", "#ecf0fb", "#fbe9d7", "#e6f3fb",
    "#fae6ee", "#eaf6e0", "#f7e6fb", "#e0f0fa", "#fbe6e6",
    "#e6fbe9",
]


def _color_for(source: str, mapping: dict[str, str]) -> str:
    if source not in mapping:
        mapping[source] = SOURCE_COLORS[len(mapping) % len(SOURCE_COLORS)]
    return mapping[source]


def _build_html(jobs: list[dict], added_count: int, sheet_url: str, today_str: str) -> str:
    by_source = Counter(j.get("source", "Unknown") for j in jobs)

    if jobs:
        rows = "".join(
            f"<tr><td style='padding:6px 12px;border-bottom:1px solid #eee'>{escape(s)}</td>"
            f"<td style='padding:6px 12px;border-bottom:1px solid #eee;text-align:right'><b>{c}</b></td></tr>"
            for s, c in sorted(by_source.items(), key=lambda x: -x[1])
        )
        summary_block = (
            "<h3 style='margin:24px 0 8px;font-family:Arial,sans-serif'>By Source</h3>"
            f"<table style='border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:14px'>{rows}</table>"
        )
    else:
        summary_block = ""

    color_map: dict[str, str] = {}
    if jobs:
        cards = []
        for j in jobs:
            bg = _color_for(j.get("source", "Unknown"), color_map)
            title = escape(j.get("title", "Untitled"))
            url = escape(j.get("url", "") or "#", quote=True)
            company = escape(j.get("company", "") or "")
            location = escape(j.get("location", "") or "")
            source = escape(j.get("source", "") or "")
            salary = escape(j.get("salary", "") or "")
            desc = escape((j.get("description", "") or "")[:240])

            salary_html = f"<div style='margin:4px 0;color:#0a6e3a'><b>{salary}</b></div>" if salary else ""
            desc_html = f"<div style='margin-top:8px;color:#444;font-size:13px;line-height:1.45'>{desc}</div>" if desc else ""

            cards.append(
                f"<div style='background:{bg};border-radius:8px;padding:14px 16px;margin:10px 0;font-family:Arial,sans-serif'>"
                f"<a href='{url}' style='font-size:16px;font-weight:bold;color:#0b3d91;text-decoration:none'>{title}</a>"
                f"<div style='color:#333;margin-top:4px;font-size:14px'>{company}{' · ' + location if location else ''}</div>"
                f"<div style='color:#888;font-size:12px;margin-top:2px'>{source}</div>"
                f"{salary_html}{desc_html}"
                "</div>"
            )
        cards_html = "".join(cards)
    else:
        cards_html = (
            "<div style='padding:24px;text-align:center;color:#666;font-family:Arial,sans-serif'>"
            "No new jobs today — check back tomorrow."
            "</div>"
        )

    cta = (
        f"<div style='text-align:center;margin:28px 0'>"
        f"<a href='{escape(sheet_url, quote=True)}' "
        "style='background:#0b3d91;color:#fff;padding:12px 24px;border-radius:6px;text-decoration:none;font-family:Arial,sans-serif;font-weight:bold'>"
        "Open Full Tracker</a></div>"
    )

    header = (
        "<div style='background:#0b3d91;color:#fff;padding:24px;border-radius:8px 8px 0 0;font-family:Arial,sans-serif'>"
        "<h1 style='margin:0;font-size:22px'>Daily Job Digest</h1>"
        f"<div style='margin-top:6px;opacity:0.85'>{escape(today_str)} &nbsp;·&nbsp; {added_count} new role(s)</div>"
        "</div>"
    )

    footer = (
        f"<div style='color:#888;font-size:12px;text-align:center;margin-top:18px;font-family:Arial,sans-serif'>"
        f"Aggregated across {len(by_source)} source(s)."
        "</div>"
    )

    return (
        "<html><body style='background:#f4f5f7;padding:20px'>"
        "<div style='max-width:680px;margin:0 auto;background:#fff;border-radius:8px;padding:20px 28px 28px'>"
        f"{header}{summary_block}{cards_html}{cta}{footer}"
        "</div></body></html>"
    )


def send_digest(jobs: list[dict], added_count: int) -> None:
    recipient = os.getenv("RECIPIENT_EMAIL")
    if not recipient:
        log.error("RECIPIENT_EMAIL not set, skipping email")
        return

    spreadsheet_id = os.getenv("SPREADSHEET_ID", "")
    sheet_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit" if spreadsheet_id else "#"

    today = datetime.now()
    today_str = today.strftime("%B %-d, %Y") if os.name != "nt" else today.strftime("%B %#d, %Y")
    subject = f"Job Digest — {added_count} new role(s) | {today_str}"

    html = _build_html(jobs, added_count, sheet_url, today_str)

    msg = MIMEText(html, "html")
    msg["To"] = recipient
    msg["From"] = recipient
    msg["Subject"] = subject

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

    try:
        creds = get_credentials()
        svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
        svc.users().messages().send(userId="me", body={"raw": raw}).execute()
        log.info("digest emailed to %s", recipient)
    except Exception as e:
        log.exception("failed to send digest: %s", e)
