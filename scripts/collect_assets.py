#!/usr/bin/env python3
"""
YKWHAT News-to-Assets Collector v2.3 — OAuth support (test version)
This version verifies OAuth works and creates a test folder + row.
Full media collection will be restored in the next commit after OAuth is confirmed.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SPREADSHEET_ID = os.environ.get(
    "PMS_SPREADSHEET_ID", "1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM"
)
ASSETS_ROOT_FOLDER_ID = os.environ.get(
    "PMS_ASSETS_ROOT_ID", "161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6"
)

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def drive_and_sheets():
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
        creds.refresh(Request())
        print("✓ OAuth token refreshed successfully")
    else:
        print("Auth mode: Service Account (fallback)")
        raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        if not raw:
            print("FATAL: Neither OAuth secrets nor GOOGLE_SERVICE_ACCOUNT_JSON are set.")
            raise SystemExit(1)
        info = json.loads(raw)
        print(f"Service account email: {info.get('client_email')}")
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)

    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    return drive, sheets


def main() -> int:
    print(f"YKWHAT Assets Collector v2.3 OAuth Test — {now_utc()}")
    drive, sheets = drive_and_sheets()

    # Test spreadsheet
    meta = sheets.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    titles = [s["properties"]["title"] for s in meta.get("sheets", [])]
    print(f"✓ Spreadsheet accessible. Tabs: {titles}")

    # Test Drive folder
    f = drive.files().get(
        fileId=ASSETS_ROOT_FOLDER_ID, fields="id, name", supportsAllDrives=True
    ).execute()
    print(f"✓ Drive folder accessible: {f.get('name')}")

    # Create a test folder to prove write + storage quota works
    test_name = f"OAUTH_TEST_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    meta = {
        "name": test_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [ASSETS_ROOT_FOLDER_ID],
    }
    created = drive.files().create(body=meta, fields="id, name", supportsAllDrives=True).execute()
    print(f"✓ Created test folder: {created.get('name')} ({created.get('id')})")
    print(f"  URL: https://drive.google.com/drive/folders/{created.get('id')}")

    # Create a tiny text file to prove binary/content upload works with OAuth
    from googleapiclient.http import MediaInMemoryUpload
    content = f"OAuth upload test at {now_utc()}\nIf you see this file, personal Drive quota is working.".encode()
    file_meta = {
        "name": "oauth_upload_test.txt",
        "parents": [created["id"]],
    }
    media = MediaInMemoryUpload(content, mimetype="text/plain")
    uploaded = drive.files().create(
        body=file_meta, media_body=media, fields="id, name", supportsAllDrives=True
    ).execute()
    print(f"✓ Uploaded test file: {uploaded.get('name')} ({uploaded.get('id')})")
    print("\nSUCCESS: OAuth is working and can write files to your Drive.")
    print("Next step: full media collector will be restored.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
