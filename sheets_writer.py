"""Google Sheets writer + shared OAuth credentials for Sheets and Gmail."""

from __future__ import annotations

import logging
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/gmail.send",
]

JOB_FEED_TAB = "Job Feed"
APP_TRACKER_TAB = "Application Tracker"

JOB_FEED_HEADERS = [
    "Date Found", "Title", "Company", "Location", "URL", "Source",
    "Date Posted", "Salary", "Description (Preview)", "Status", "Notes",
    "Contact 1", "Contact 2",
]

APP_TRACKER_HEADERS = [
    "Date Applied", "Title", "Company", "Location", "URL", "Source",
    "Salary / Comp Range", "Status", "Recruiter / Contact",
    "Contact Email / LinkedIn", "Last Action Date", "Next Step",
    "Notes", "Referral?", "Resume Version Used",
]

JOB_FIELD_ORDER = [
    "date_found", "title", "company", "location", "url", "source",
    "date_posted", "salary", "description", "status", "notes",
    "contact_1", "contact_2",
]


def get_credentials() -> Credentials:
    """Load combined Sheets+Gmail credentials, refreshing or running consent flow as needed."""
    token_path = os.getenv("GOOGLE_TOKEN_FILE", "token.json")
    creds_path = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")

    creds: Credentials | None = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_path, "w") as f:
            f.write(creds.to_json())
    return creds


def _sheets_service(creds: Credentials):
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _get_sheet_meta(svc, spreadsheet_id: str) -> dict:
    return svc.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()


def _tab_id(meta: dict, title: str) -> int | None:
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == title:
            return s["properties"]["sheetId"]
    return None


def _add_tab(svc, spreadsheet_id: str, title: str) -> int:
    resp = svc.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": title}}}]},
    ).execute()
    return resp["replies"][0]["addSheet"]["properties"]["sheetId"]


def _write_headers(svc, spreadsheet_id: str, tab: str, headers: list[str]) -> None:
    svc.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"{tab}!A1",
        valueInputOption="RAW",
        body={"values": [headers]},
    ).execute()


def _format_header(svc, spreadsheet_id: str, sheet_id: int, num_cols: int) -> None:
    requests_body = [
        {
            "updateSheetProperties": {
                "properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 1}},
                "fields": "gridProperties.frozenRowCount",
            }
        },
        {
            "repeatCell": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": 0,
                    "endRowIndex": 1,
                    "startColumnIndex": 0,
                    "endColumnIndex": num_cols,
                },
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": {"red": 0.2, "green": 0.2, "blue": 0.2},
                        "textFormat": {
                            "foregroundColor": {"red": 1, "green": 1, "blue": 1},
                            "bold": True,
                        },
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat)",
            }
        },
    ]
    svc.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id, body={"requests": requests_body}
    ).execute()


def ensure_tabs(svc, spreadsheet_id: str) -> None:
    meta = _get_sheet_meta(svc, spreadsheet_id)
    for tab, headers in ((JOB_FEED_TAB, JOB_FEED_HEADERS), (APP_TRACKER_TAB, APP_TRACKER_HEADERS)):
        sheet_id = _tab_id(meta, tab)
        if sheet_id is None:
            sheet_id = _add_tab(svc, spreadsheet_id, tab)
        _write_headers(svc, spreadsheet_id, tab, headers)
        try:
            _format_header(svc, spreadsheet_id, sheet_id, len(headers))
        except HttpError as e:
            log.warning("header formatting failed for %s: %s", tab, e)


def existing_urls(svc, spreadsheet_id: str) -> set[str]:
    try:
        resp = svc.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f"{JOB_FEED_TAB}!E2:E",
        ).execute()
    except HttpError as e:
        log.warning("failed to read existing URLs: %s", e)
        return set()
    rows = resp.get("values", []) or []
    return {row[0].strip() for row in rows if row and row[0].strip()}


def append_jobs(jobs: list[dict], spreadsheet_id: str | None = None) -> int:
    spreadsheet_id = spreadsheet_id or os.getenv("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise RuntimeError("SPREADSHEET_ID not set")

    creds = get_credentials()
    svc = _sheets_service(creds)
    ensure_tabs(svc, spreadsheet_id)

    seen = existing_urls(svc, spreadsheet_id)
    new_rows: list[list[str]] = []
    for j in jobs:
        url = (j.get("url") or "").strip()
        dedup_key = url or f"{j.get('title')}|{j.get('company')}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        new_rows.append([str(j.get(k, "")) for k in JOB_FIELD_ORDER])

    if not new_rows:
        log.info("no new rows to append")
        return 0

    svc.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=f"{JOB_FEED_TAB}!A1",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": new_rows},
    ).execute()
    log.info("appended %d rows", len(new_rows))
    return len(new_rows)
