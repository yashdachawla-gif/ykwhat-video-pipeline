#!/usr/bin/env python3
"""
YKWHAT News-to-Assets Collector v2.3 — OAuth support

- Prefer user OAuth (uses your personal Drive storage quota)
- Fall back to Service Account only if OAuth secrets are missing
- Fixes previous storageQuotaExceeded on personal accounts
- MediaFileUpload uses real temp file
- Wikimedia rate-limit handling with backoff
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

import requests
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SPREADSHEET_ID = os.environ.get(
    "PMS_SPREADSHEET_ID", "1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM"
)
ASSETS_ROOT_FOLDER_ID = os.environ.get(
    "PMS_ASSETS_ROOT_ID", "161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6"
)
MAX_STORIES_PER_RUN = int(os.environ.get("MAX_STORIES_PER_RUN", "1"))
DAILY_CAP = int(os.environ.get("DAILY_CAP", "20"))
USER_AGENT = "YKWHAT-AssetsBot/2.3 (political-media; contact: yashdachawla@gmail.com)"

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]

WIKIMEDIA_PAGE_SIZE = 8
MAX_QUERY_PAGES = 2
MIN_USEFUL_RESOLUTION = 400
MAX_FILE_BYTES = 12_000_000
REQUEST_SLEEP = 1.8          # polite base delay
RATE_LIMIT_BACKOFF = 25      # seconds when we hit 429


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def drive_and_sheets():
    """Prefer OAuth (user quota). Fall back to Service Account."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()

    print(f"Spreadsheet ID: {SPREADSHEET_ID}")
    print(f"Assets root folder: {ASSETS_ROOT_FOLDER_ID}")

    if client_id and client_secret and refresh_token:
        print("Auth mode: OAuth (user account — uses your Drive storage quota)")
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )
        # Force refresh so we fail fast if token is invalid
        creds.refresh(Request())
        print("✓ OAuth token refreshed successfully")
    else:
        print("Auth mode: Service Account (fallback)")
        raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        if not raw:
            print("FATAL: Neither OAuth secrets nor GOOGLE_SERVICE_ACCOUNT_JSON are set.")
            print("For OAuth set: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN")
            raise SystemExit(1)
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as e:
            print(f"FATAL: Invalid JSON in service account secret: {e}")
            raise SystemExit(1)
        print(f"Service account email: {info.get('client_email')}")
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)

    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    return drive, sheets
