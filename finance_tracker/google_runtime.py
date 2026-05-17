from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from finance_tracker.gmail_client import GmailClient, UnconfiguredGmailClient
from finance_tracker.google_gmail_client import GoogleGmailClient
from finance_tracker.google_sheets_writer import GoogleSheetsWriter
from finance_tracker.sheets import CsvSheetsWriter, SheetsWriter


def _env(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def google_oauth_credentials() -> Any | None:
    client_id = _env("GOOGLE_OAUTH_CLIENT_ID")
    client_secret = _env("GOOGLE_OAUTH_CLIENT_SECRET")
    token_json = _env("GOOGLE_OAUTH_TOKEN") or _env("GOOGLE_OAUTH_TOKEN_JSON")
    if not client_id or not client_secret or not token_json:
        return None

    try:
        token_info = json.loads(token_json)
    except json.JSONDecodeError as exc:
        raise ValueError("GOOGLE_OAUTH_TOKEN must contain valid JSON") from exc

    if not isinstance(token_info, dict):
        raise ValueError("GOOGLE_OAUTH_TOKEN must decode to an object")

    token_info = dict(token_info)
    token_info["client_id"] = client_id
    token_info["client_secret"] = client_secret
    token_info.setdefault("token_uri", "https://oauth2.googleapis.com/token")

    try:
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise RuntimeError('Google OAuth libraries are not installed. Install this package with extras "[google]".') from exc

    return Credentials.from_authorized_user_info(token_info)


def google_oauth_configured() -> bool:
    return google_oauth_credentials() is not None


def live_runtime_enabled(sheet_id: str | None, credentials: Any | None) -> bool:
    return bool(sheet_id and credentials is not None)


def build_gmail_client(credentials: Any | None = None) -> GmailClient:
    creds = google_oauth_credentials() if credentials is None else credentials
    if creds is None:
        return UnconfiguredGmailClient()
    return GoogleGmailClient(credentials=creds)


def build_runtime_clients(sheet_id: str | None, dry_run_out: Path, credentials: Any | None = None) -> tuple[GmailClient, SheetsWriter]:
    creds = google_oauth_credentials() if credentials is None else credentials
    if sheet_id and creds is not None:
        return GoogleGmailClient(credentials=creds), GoogleSheetsWriter(sheet_id, credentials=creds)
    return UnconfiguredGmailClient(), CsvSheetsWriter(dry_run_out)


def build_sheets_writer(sheet_id: str | None, dry_run_out: Path, credentials: Any | None = None) -> SheetsWriter:
    creds = google_oauth_credentials() if credentials is None else credentials
    if sheet_id and creds is not None:
        return GoogleSheetsWriter(sheet_id, credentials=creds)
    return CsvSheetsWriter(dry_run_out)
