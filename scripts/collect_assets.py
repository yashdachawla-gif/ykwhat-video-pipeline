#!/usr/bin/env python3
"""
YKWHAT News-to-Assets Collector

Reads researched stories from Google Sheets (AI_Research_v1 or fallback),
analyses the script for visual needs, searches free licensed media
(Wikimedia Commons primary), downloads, organises into Drive folders,
and updates a tracking sheet.

Designed to run hourly via GitHub Actions alongside the existing render pipeline.
Does NOT touch existing RSS, research, or render workflows.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

# ---------------------------------------------------------------------------
# Configuration (env + defaults)
# ---------------------------------------------------------------------------
SPREADSHEET_ID = os.environ.get(
    "PMS_SPREADSHEET_ID", "1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM"
)
ASSETS_ROOT_FOLDER_ID = os.environ.get(
    "PMS_ASSETS_ROOT_ID", "161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6"
)
MAX_STORIES_PER_RUN = int(os.environ.get("MAX_STORIES_PER_RUN", "3"))
DAILY_CAP = int(os.environ.get("DAILY_CAP", "20"))
USER_AGENT = "YKWHAT-AssetsBot/1.0 (political-media; contact: yashdachawla)"

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]


def now_ist() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def drive_and_sheets():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise SystemExit("Missing GOOGLE_SERVICE_ACCOUNT_JSON")
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    return drive, sheets


# ---------------------------------------------------------------------------
# Google Sheets helpers
# ---------------------------------------------------------------------------
def get_sheet_names(sheets) -> list[str]:
    meta = sheets.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    return [s["properties"]["title"] for s in meta.get("sheets", [])]


def read_range(sheets, range_name: str) -> list[list[Any]]:
    result = (
        sheets.spreadsheets()
        .values()
        .get(spreadsheetId=SPREADSHEET_ID, range=range_name)
        .execute()
    )
    return result.get("values", [])


def ensure_assets_sheet(sheets):
    """Create News_Assets_v1 tab if missing and return its header map."""
    names = get_sheet_names(sheets)
    if "News_Assets_v1" not in names:
        body = {
            "requests": [
                {
                    "addSheet": {
                        "properties": {"title": "News_Assets_v1"}
                    }
                }
            ]
        }
        sheets.spreadsheets().batchUpdate(
            spreadsheetId=SPREADSHEET_ID, body=body
        ).execute()
        headers = [
            "News_ID",
            "Headline",
            "Asset_Folder_ID",
            "Asset_Folder_URL",
            "Photos_Count",
            "Videos_Count",
            "Audio_Count",
            "Documents_Count",
            "Sources_Count",
            "Collection_Status",
            "Last_Processed",
            "Error_Log",
        ]
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range="News_Assets_v1!A1",
            valueInputOption="RAW",
            body={"values": [headers]},
        ).execute()
        print("Created News_Assets_v1 sheet")
    return True


def load_processed_ids(sheets) -> set[str]:
    ensure_assets_sheet(sheets)
    rows = read_range(sheets, "News_Assets_v1!A2:A")
    return {r[0] for r in rows if r}


def append_asset_row(sheets, row: list[Any]):
    sheets.spreadsheets().values().append(
        spreadsheetId=SPREADSHEET_ID,
        range="News_Assets_v1!A:L",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()


def find_research_stories(sheets) -> list[dict]:
    """
    Try AI_Research_v1 first. Fall back to a minimal structure from RSS if needed.
    Returns list of dicts with at least: news_id, headline, script (or empty).
    """
    names = get_sheet_names(sheets)
    stories = []

    if "AI_Research_v1" in names:
        rows = read_range(sheets, "AI_Research_v1!A1:Z200")
        if not rows:
            return []
        headers = [h.strip().lower() for h in rows[0]]
        for r in rows[1:]:
            if len(r) < 2:
                continue
            data = {headers[i]: r[i] if i < len(r) else "" for i in range(len(headers))}
            # Flexible column matching
            news_id = (
                data.get("news_id")
                or data.get("id")
                or data.get("rss item id")
                or data.get("rss_item_id")
                or ""
            )
            headline = data.get("headline") or data.get("title") or ""
            script = (
                data.get("script")
                or data.get("generated_script")
                or data.get("full_script")
                or data.get("voiceover")
                or ""
            )
            status = (data.get("status") or data.get("research_status") or "").lower()
            if not news_id and not headline:
                continue
            if status in ("skip", "hold", "rejected"):
                continue
            stories.append(
                {
                    "news_id": str(news_id)[:80] or hashlib.md5(headline.encode()).hexdigest()[:12],
                    "headline": headline[:200],
                    "script": script,
                    "raw": data,
                }
            )
        print(f"Loaded {len(stories)} stories from AI_Research_v1")
        return stories

    # Fallback: use recent RSS items as seed (no full script)
    if "RSS_Inbox_v1" in names:
        rows = read_range(sheets, "RSS_Inbox_v1!A1:G50")
        if rows and len(rows) > 1:
            for r in rows[1:21]:
                if len(r) < 7:
                    continue
                headline = r[2] if len(r) > 2 else ""
                rss_id = r[6] if len(r) > 6 else ""
                if not headline:
                    continue
                stories.append(
                    {
                        "news_id": str(rss_id)[:80] or hashlib.md5(headline.encode()).hexdigest()[:12],
                        "headline": headline[:200],
                        "script": "",
                        "raw": {},
                    }
                )
            print(f"Fallback: loaded {len(stories)} headlines from RSS_Inbox_v1")
    return stories


# ---------------------------------------------------------------------------
# Drive helpers
# ---------------------------------------------------------------------------
def find_or_create_folder(drive, parent_id: str, name: str) -> str:
    q = (
        f"'{parent_id}' in parents and name = '{name}' and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    resp = (
        drive.files()
        .list(
            q=q,
            spaces="drive",
            fields="files(id, name)",
            pageSize=5,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = resp.get("files", [])
    if files:
        return files[0]["id"]
    meta = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    f = (
        drive.files()
        .create(body=meta, fields="id", supportsAllDrives=True)
        .execute()
    )
    return f["id"]


def create_story_structure(drive, news_id: str, headline: str) -> dict[str, str]:
    """Create Nxxx_ShortTitle + subfolders. Returns map of role -> folder_id."""
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", news_id)[:40]
    short = re.sub(r"[^A-Za-z0-9 ]", "", headline)[:40].strip().replace(" ", "_")
    folder_name = f"{safe_id}_{short}" if short else safe_id

    root = find_or_create_folder(drive, ASSETS_ROOT_FOLDER_ID, folder_name)
    structure = {
        "root": root,
        "photos": find_or_create_folder(drive, root, "01_PHOTOGRAPHS"),
        "videos": find_or_create_folder(drive, root, "02_VIDEO_CLIPS"),
        "audio": find_or_create_folder(drive, root, "03_AUDIO_CLIPS"),
        "docs": find_or_create_folder(drive, root, "04_DOCUMENTS_AND_PROOFS"),
        "sources": find_or_create_folder(drive, root, "05_SOURCE_LINKS"),
        "meta": find_or_create_folder(drive, root, "06_METADATA"),
    }
    return structure


def upload_bytes(drive, folder_id: str, filename: str, data: bytes, mime: str) -> str:
    meta = {"name": filename, "parents": [folder_id]}
    media = MediaFileUpload(io.BytesIO(data), mimetype=mime, resumable=False)
    f = (
        drive.files()
        .create(body=meta, media_body=media, fields="id", supportsAllDrives=True)
        .execute()
    )
    return f["id"]


def upload_json(drive, folder_id: str, filename: str, obj: Any) -> str:
    data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    return upload_bytes(drive, folder_id, filename, data, "application/json")


# ---------------------------------------------------------------------------
# Script analysis (lightweight, no paid LLM)
# ---------------------------------------------------------------------------
def extract_search_queries(headline: str, script: str) -> list[str]:
    """Generate targeted search queries from headline + script."""
    text = f"{headline}\n{script}".lower()
    queries = []

    # Always include cleaned headline
    clean = re.sub(r"[^\w\s]", " ", headline)
    clean = re.sub(r"\s+", " ", clean).strip()[:80]
    if clean:
        queries.append(clean)

    # Common political entities (expandable)
    entities = [
        "narendra modi", "rahul gandhi", "amit shah", "yogi adityanath",
        "arvind kejriwal", "mamata banerjee", "parliament", "lok sabha",
        "rajya sabha", "supreme court", "election commission", "bjp",
        "congress", "aap", "tmc", "dmk", "shiv sena",
    ]
    for e in entities:
        if e in text:
            queries.append(e)

    # Event / action keywords
    for kw in ["speech", "rally", "press conference", "statement", "parliament",
               "bill", "verdict", "protest", "meeting", "visit"]:
        if kw in text:
            queries.append(f"{clean} {kw}")

    # Deduplicate while preserving order
    seen = set()
    unique = []
    for q in queries:
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            unique.append(q)
    return unique[:8]


# ---------------------------------------------------------------------------
# Media collection — Wikimedia Commons (free, no key)
# ---------------------------------------------------------------------------
def search_wikimedia(query: str, media_type: str = "bitmap", limit: int = 8) -> list[dict]:
    """
    Search Wikimedia Commons via MediaWiki API.
    media_type: bitmap | video | audio | drawing
    """
    url = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:{media_type} {query}",
        "gsrlimit": limit,
        "gsrnamespace": 6,  # File namespace
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata|user",
        "iiurlwidth": 1280,
    }
    try:
        r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=20)
        r.raise_for_status()
        data = r.json()
        pages = data.get("query", {}).get("pages", {})
        results = []
        for pid, page in pages.items():
            info = (page.get("imageinfo") or [{}])[0]
            if not info.get("url"):
                continue
            license_name = ""
            ext = info.get("extmetadata") or {}
            if "LicenseShortName" in ext:
                license_name = ext["LicenseShortName"].get("value", "")
            results.append(
                {
                    "title": page.get("title", ""),
                    "url": info.get("url"),
                    "thumb": info.get("thumburl"),
                    "mime": info.get("mime", ""),
                    "width": info.get("width"),
                    "height": info.get("height"),
                    "size": info.get("size"),
                    "license": license_name,
                    "user": info.get("user", ""),
                    "source": "wikimedia_commons",
                }
            )
        return results
    except Exception as e:
        print(f"  Wikimedia search error ({query}): {e}")
        return []


def download_file(url: str, max_bytes: int = 15_000_000) -> bytes | None:
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30, stream=True)
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(8192):
            data += chunk
            if len(data) > max_bytes:
                return None
        return data
    except Exception as e:
        print(f"  download failed: {e}")
        return None


# ---------------------------------------------------------------------------
# Main processing
# ---------------------------------------------------------------------------
def process_story(drive, sheets, story: dict, processed: set[str]) -> dict:
    news_id = story["news_id"]
    headline = story["headline"]
    script = story.get("script") or ""

    if news_id in processed:
        print(f"  skip already processed: {news_id}")
        return {"status": "skipped"}

    print(f"\n=== Processing: {headline[:60]}...")
    queries = extract_search_queries(headline, script)
    print(f"  queries: {queries[:4]}...")

    structure = create_story_structure(drive, news_id, headline)
    folder_id = structure["root"]
    folder_url = f"https://drive.google.com/drive/folders/{folder_id}"

    photos = []
    videos = []
    sources = []
    errors = []

    # Collect photographs
    for q in queries[:5]:
        results = search_wikimedia(q, media_type="bitmap", limit=6)
        for item in results:
            if len(photos) >= 12:
                break
            # Prefer reasonable resolution
            w = item.get("width") or 0
            if w and w < 400:
                continue
            data = download_file(item["url"])
            if not data:
                continue
            ext = ".jpg"
            if "png" in (item.get("mime") or ""):
                ext = ".png"
            elif "webp" in (item.get("mime") or ""):
                ext = ".webp"
            fname = f"{news_id[:20]}_photo_{len(photos)+1:02d}{ext}"
            try:
                upload_bytes(drive, structure["photos"], fname, data, item.get("mime") or "image/jpeg")
                photos.append({"file": fname, **item})
                sources.append(item.get("url"))
            except Exception as e:
                errors.append(str(e))
        if len(photos) >= 12:
            break
        time.sleep(0.8)  # polite

    # Collect a few video files if available
    for q in queries[:3]:
        results = search_wikimedia(q, media_type="video", limit=4)
        for item in results:
            if len(videos) >= 5:
                break
            data = download_file(item["url"], max_bytes=40_000_000)
            if not data:
                continue
            fname = f"{news_id[:20]}_video_{len(videos)+1:02d}.webm"
            try:
                upload_bytes(drive, structure["videos"], fname, data, item.get("mime") or "video/webm")
                videos.append({"file": fname, **item})
                sources.append(item.get("url"))
            except Exception as e:
                errors.append(str(e))
        time.sleep(1.0)

    # Write metadata JSON
    meta = {
        "news_id": news_id,
        "headline": headline,
        "processed_at": now_ist(),
        "queries_used": queries,
        "photos": photos,
        "videos": videos,
        "source_urls": list(set(sources)),
        "errors": errors,
    }
    upload_json(drive, structure["meta"], "assets_metadata.json", meta)

    # Also drop a simple sources text file
    src_txt = "\n".join(sorted(set(sources)))
    upload_bytes(
        drive,
        structure["sources"],
        "source_urls.txt",
        src_txt.encode("utf-8"),
        "text/plain",
    )

    status = "completed" if (photos or videos) else "no_media_found"
    row = [
        news_id,
        headline[:150],
        folder_id,
        folder_url,
        len(photos),
        len(videos),
        0,
        0,
        len(set(sources)),
        status,
        now_ist(),
        "; ".join(errors)[:300] if errors else "",
    ]
    append_asset_row(sheets, row)

    print(f"  → {len(photos)} photos, {len(videos)} videos → {folder_url}")
    return {"status": status, "photos": len(photos), "videos": len(videos)}


def main() -> int:
    print(f"YKWHAT Assets Collector — {now_ist()}")
    drive, sheets = drive_and_sheets()

    processed = load_processed_ids(sheets)
    print(f"Already processed: {len(processed)} stories")

    stories = find_research_stories(sheets)
    if not stories:
        print("No stories found to process.")
        return 0

    # Respect daily cap roughly (count today's rows)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_rows = read_range(sheets, "News_Assets_v1!K2:K")
    today_count = sum(1 for r in today_rows if r and today in str(r[0]))
    remaining = max(0, DAILY_CAP - today_count)
    to_process = min(MAX_STORIES_PER_RUN, remaining, len(stories))

    print(f"Will process up to {to_process} stories (daily remaining ~{remaining})")

    done = 0
    for story in stories:
        if done >= to_process:
            break
        if story["news_id"] in processed:
            continue
        try:
            result = process_story(drive, sheets, story, processed)
            if result.get("status") != "skipped":
                done += 1
                processed.add(story["news_id"])
        except Exception as e:
            print(f"  ERROR on story: {e}")
            continue

    print(f"\nFinished. Processed {done} new stories.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
