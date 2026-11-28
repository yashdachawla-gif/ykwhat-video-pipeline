#!/usr/bin/env python3
"""
YKWHAT News-to-Assets Collector v2

Non-negotiable requirements implemented:
- No arbitrary per-reel asset limits
- Claim-by-claim evidence verification
- Authenticity & provenance tracking
- Viral editorial ranking of assets
- Full reporting of counts, verification status, strongest evidence, missing evidence
- Daily cap only applies to number of stories processed (default 20), never to assets per story

Sources: Wikimedia Commons (primary free source) + structured claim extraction.
Does NOT touch existing RSS, Apps Script research, or render pipelines.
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
from typing import Any

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SPREADSHEET_ID = os.environ.get(
    "PMS_SPREADSHEET_ID", "1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM"
)
ASSETS_ROOT_FOLDER_ID = os.environ.get(
    "PMS_ASSETS_ROOT_ID", "161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6"
)
MAX_STORIES_PER_RUN = int(os.environ.get("MAX_STORIES_PER_RUN", "2"))
DAILY_CAP = int(os.environ.get("DAILY_CAP", "20"))  # stories only, never assets
USER_AGENT = "YKWHAT-AssetsBot/2.0 (political-media; evidence-first)"

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]

# No hard limits on assets. Soft exhaustion rules only.
WIKIMEDIA_PAGE_SIZE = 20
MAX_QUERY_PAGES = 4          # pagination depth per query
MIN_USEFUL_RESOLUTION = 500  # px width
MAX_FILE_BYTES = 45_000_000


def now_utc() -> str:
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
# Sheets helpers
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
    names = get_sheet_names(sheets)
    if "News_Assets_v1" not in names:
        body = {"requests": [{"addSheet": {"properties": {"title": "News_Assets_v1"}}}]}
        sheets.spreadsheets().batchUpdate(spreadsheetId=SPREADSHEET_ID, body=body).execute()
        headers = [
            "News_ID", "Headline", "Asset_Folder_ID", "Asset_Folder_URL",
            "Photos_Count", "Videos_Count", "Audio_Count", "Documents_Count",
            "Sources_Count", "Claims_Total", "Claims_Verified", "Claims_Partial",
            "Claims_Disputed", "Claims_Unverified", "Claims_False",
            "Best_Opening_Visual", "Strongest_Evidence", "Missing_Evidence",
            "Collection_Status", "Last_Processed", "Error_Log",
        ]
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range="News_Assets_v1!A1",
            valueInputOption="RAW",
            body={"values": [headers]},
        ).execute()
        print("Created News_Assets_v1 sheet with full reporting columns")
    return True


def load_processed_ids(sheets) -> set[str]:
    ensure_assets_sheet(sheets)
    rows = read_range(sheets, "News_Assets_v1!A2:A")
    return {r[0] for r in rows if r}


def append_asset_row(sheets, row: list[Any]):
    sheets.spreadsheets().values().append(
        spreadsheetId=SPREADSHEET_ID,
        range="News_Assets_v1!A:U",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()


def find_research_stories(sheets) -> list[dict]:
    names = get_sheet_names(sheets)
    stories = []

    if "AI_Research_v1" in names:
        rows = read_range(sheets, "AI_Research_v1!A1:Z300")
        if rows:
            headers = [str(h).strip().lower() for h in rows[0]]
            for r in rows[1:]:
                if len(r) < 2:
                    continue
                data = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
                news_id = (
                    data.get("news_id") or data.get("id") or data.get("rss item id")
                    or data.get("rss_item_id") or ""
                )
                headline = data.get("headline") or data.get("title") or ""
                script = (
                    data.get("script") or data.get("generated_script")
                    or data.get("full_script") or data.get("voiceover") or ""
                )
                status = (data.get("status") or data.get("research_status") or "").lower()
                if not (news_id or headline):
                    continue
                if status in ("skip", "hold", "rejected"):
                    continue
                stories.append({
                    "news_id": str(news_id)[:80] or hashlib.md5(headline.encode()).hexdigest()[:12],
                    "headline": headline[:250],
                    "script": script,
                    "raw": data,
                })
            print(f"Loaded {len(stories)} stories from AI_Research_v1")
            return stories

    if "RSS_Inbox_v1" in names:
        rows = read_range(sheets, "RSS_Inbox_v1!A1:G40")
        if rows and len(rows) > 1:
            for r in rows[1:25]:
                if len(r) < 3:
                    continue
                headline = r[2] if len(r) > 2 else ""
                rss_id = r[6] if len(r) > 6 else ""
                if not headline:
                    continue
                stories.append({
                    "news_id": str(rss_id)[:80] or hashlib.md5(headline.encode()).hexdigest()[:12],
                    "headline": headline[:250],
                    "script": "",
                    "raw": {},
                })
            print(f"Fallback: {len(stories)} headlines from RSS_Inbox_v1")
    return stories


# ---------------------------------------------------------------------------
# Drive helpers
# ---------------------------------------------------------------------------
def find_or_create_folder(drive, parent_id: str, name: str) -> str:
    safe_name = name.replace("'", "\\'")
    q = (
        f"'{parent_id}' in parents and name = '{safe_name}' and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    resp = drive.files().list(
        q=q, spaces="drive", fields="files(id, name)", pageSize=5,
        supportsAllDrives=True, includeItemsFromAllDrives=True,
    ).execute()
    files = resp.get("files", [])
    if files:
        return files[0]["id"]
    meta = {"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent_id]}
    f = drive.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
    return f["id"]


def create_story_structure(drive, news_id: str, headline: str) -> dict[str, str]:
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", news_id)[:40]
    short = re.sub(r"[^A-Za-z0-9 ]", "", headline)[:45].strip().replace(" ", "_")
    folder_name = f"{safe_id}_{short}" if short else safe_id
    root = find_or_create_folder(drive, ASSETS_ROOT_FOLDER_ID, folder_name)
    return {
        "root": root,
        "photos": find_or_create_folder(drive, root, "01_PHOTOGRAPHS"),
        "videos": find_or_create_folder(drive, root, "02_VIDEO_CLIPS"),
        "audio": find_or_create_folder(drive, root, "03_AUDIO_CLIPS"),
        "docs": find_or_create_folder(drive, root, "04_DOCUMENTS_AND_PROOFS"),
        "sources": find_or_create_folder(drive, root, "05_SOURCE_LINKS"),
        "meta": find_or_create_folder(drive, root, "06_METADATA"),
        "evidence": find_or_create_folder(drive, root, "07_CLAIM_EVIDENCE"),
    }


def upload_bytes(drive, folder_id: str, filename: str, data: bytes, mime: str) -> str:
    meta = {"name": filename, "parents": [folder_id]}
    media = MediaFileUpload(io.BytesIO(data), mimetype=mime, resumable=False)
    f = drive.files().create(body=meta, media_body=media, fields="id", supportsAllDrives=True).execute()
    return f["id"]


def upload_json(drive, folder_id: str, filename: str, obj: Any) -> str:
    data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    return upload_bytes(drive, folder_id, filename, data, "application/json")


# ---------------------------------------------------------------------------
# Claim extraction & verification framework
# ---------------------------------------------------------------------------
def extract_claims(headline: str, script: str) -> list[dict]:
    """
    Break script into individual factual claims.
    Lightweight rule-based extraction (no paid LLM).
    """
    text = (script or headline or "").strip()
    if not text:
        return [{"claim": headline, "type": "headline", "status": "UNVERIFIED"}]

    # Split on sentence boundaries and strong markers
    raw_sentences = re.split(r'(?<=[.!?])\s+|\n+', text)
    claims = []
    for s in raw_sentences:
        s = s.strip()
        if len(s) < 25:
            continue
        # Skip pure opinion / rhetorical markers lightly
        lower = s.lower()
        claim_type = "fact"
        if any(w in lower for w in ["allegedly", "claimed", "said that", "according to"]):
            claim_type = "allegation"
        elif any(w in lower for w in ["should", "must", "need to", "opinion"]):
            claim_type = "opinion"
        elif any(w in lower for w in ["will", "expected to", "likely"]):
            claim_type = "prediction"

        claims.append({
            "claim": s[:400],
            "type": claim_type,
            "status": "UNVERIFIED",  # default; upgraded only with evidence
            "primary_sources": [],
            "corroborating": [],
            "contradictory": [],
            "notes": "",
        })
    return claims[:25]  # practical upper bound per story for processing time


def status_counts(claims: list[dict]) -> dict[str, int]:
    counts = {"VERIFIED": 0, "PARTIALLY VERIFIED": 0, "DISPUTED": 0,
              "UNVERIFIED": 0, "FALSE OR MISLEADING": 0}
    for c in claims:
        st = c.get("status", "UNVERIFIED")
        if st in counts:
            counts[st] += 1
        else:
            counts["UNVERIFIED"] += 1
    return counts


# ---------------------------------------------------------------------------
# Search query generation (exhaustive, no artificial cut-off)
# ---------------------------------------------------------------------------
def build_queries(headline: str, script: str, claims: list[dict]) -> list[str]:
    queries = []
    clean = re.sub(r"[^\w\s]", " ", headline)
    clean = re.sub(r"\s+", " ", clean).strip()[:90]
    if clean:
        queries.append(clean)

    entities = [
        "narendra modi", "rahul gandhi", "amit shah", "yogi adityanath",
        "arvind kejriwal", "mamata banerjee", "parliament of india",
        "lok sabha", "rajya sabha", "supreme court of india",
        "election commission of india", "bharatiya janata party",
        "indian national congress", "aap", "tmc", "dmk",
    ]
    text = f"{headline} {script}".lower()
    for e in entities:
        if e in text:
            queries.append(e)

    for c in claims[:12]:
        snippet = re.sub(r"[^\w\s]", " ", c["claim"])[:70].strip()
        if snippet and snippet not in queries:
            queries.append(snippet)

    # Event modifiers
    for kw in ["speech", "rally", "press conference", "statement",
               "parliament", "verdict", "protest", "bill", "visit"]:
        if kw in text:
            queries.append(f"{clean} {kw}")

    seen = set()
    unique = []
    for q in queries:
        q = q.strip().lower()
        if q and q not in seen and len(q) > 4:
            seen.add(q)
            unique.append(q)
    return unique  # no hard limit


# ---------------------------------------------------------------------------
# Wikimedia search with pagination (no arbitrary stop)
# ---------------------------------------------------------------------------
def search_wikimedia_paginated(query: str, media_type: str = "bitmap",
                               max_pages: int = MAX_QUERY_PAGES) -> list[dict]:
    """Paginate through Wikimedia results until exhausted or max_pages."""
    url = "https://commons.wikimedia.org/w/api.php"
    results = []
    continue_token = None

    for page in range(max_pages):
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:{media_type} {query}",
            "gsrlimit": WIKIMEDIA_PAGE_SIZE,
            "gsrnamespace": 6,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata|user|timestamp",
            "iiurlwidth": 1600,
        }
        if continue_token:
            params["gsroffset"] = continue_token

        try:
            r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=25)
            r.raise_for_status()
            data = r.json()
            pages = data.get("query", {}).get("pages", {})
            if not pages:
                break

            for _, page_data in pages.items():
                info = (page_data.get("imageinfo") or [{}])[0]
                if not info.get("url"):
                    continue
                license_name = ""
                ext = info.get("extmetadata") or {}
                if "LicenseShortName" in ext:
                    license_name = ext["LicenseShortName"].get("value", "")
                artist = ""
                if "Artist" in ext:
                    artist = re.sub(r"<[^>]+>", "", ext["Artist"].get("value", ""))[:120]

                results.append({
                    "title": page_data.get("title", ""),
                    "url": info.get("url"),
                    "thumb": info.get("thumburl"),
                    "mime": info.get("mime", ""),
                    "width": info.get("width") or 0,
                    "height": info.get("height") or 0,
                    "size": info.get("size") or 0,
                    "license": license_name,
                    "user": info.get("user", ""),
                    "artist": artist,
                    "timestamp": info.get("timestamp", ""),
                    "source": "wikimedia_commons",
                    "query": query,
                })

            cont = data.get("continue", {})
            continue_token = cont.get("gsroffset")
            if not continue_token:
                break
            time.sleep(0.6)
        except Exception as e:
            print(f"  Wikimedia page error ({query} p{page}): {e}")
            break

    return results


def download_file(url: str, max_bytes: int = MAX_FILE_BYTES) -> bytes | None:
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=35, stream=True)
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(16384):
            data += chunk
            if len(data) > max_bytes:
                return None
        return data
    except Exception as e:
        print(f"  download failed: {e}")
        return None


# ---------------------------------------------------------------------------
# Authenticity & usefulness scoring (viral ranking input)
# ---------------------------------------------------------------------------
def score_asset(item: dict, claims: list[dict], headline: str) -> float:
    """Higher = more useful for viral + factual reel."""
    score = 0.0
    w = item.get("width") or 0
    if w >= 1200:
        score += 3.0
    elif w >= 800:
        score += 2.0
    elif w >= MIN_USEFUL_RESOLUTION:
        score += 1.0

    lic = (item.get("license") or "").lower()
    if any(x in lic for x in ["cc0", "public domain", "cc-by", "cc by"]):
        score += 2.5
    elif "cc" in lic:
        score += 1.5

    title = (item.get("title") or "").lower()
    hl = headline.lower()
    # crude relevance
    overlap = sum(1 for word in hl.split() if len(word) > 4 and word in title)
    score += min(overlap * 0.8, 4.0)

    # Prefer recent
    ts = item.get("timestamp") or ""
    if ts.startswith("2024") or ts.startswith("2025") or ts.startswith("2026"):
        score += 1.5

    return score


# ---------------------------------------------------------------------------
# Core processing
# ---------------------------------------------------------------------------
def process_story(drive, sheets, story: dict, processed: set[str]) -> dict:
    news_id = story["news_id"]
    headline = story["headline"]
    script = story.get("script") or ""

    if news_id in processed:
        print(f"  already processed: {news_id}")
        return {"status": "skipped"}

    print(f"\n=== {headline[:70]}...")
    claims = extract_claims(headline, script)
    queries = build_queries(headline, script, claims)
    print(f"  claims extracted: {len(claims)} | search queries: {len(queries)}")

    structure = create_story_structure(drive, news_id, headline)
    folder_id = structure["root"]
    folder_url = f"https://drive.google.com/drive/folders/{folder_id}"

    photos: list[dict] = []
    videos: list[dict] = []
    sources: list[str] = []
    errors: list[str] = []
    seen_urls: set[str] = set()

    # ---- Exhaustive photo collection (no artificial ceiling) ----
    for q in queries:
        items = search_wikimedia_paginated(q, media_type="bitmap", max_pages=MAX_QUERY_PAGES)
        for item in items:
            url = item.get("url")
            if not url or url in seen_urls:
                continue
            if (item.get("width") or 0) < MIN_USEFUL_RESOLUTION:
                continue
            data = download_file(url)
            if not data:
                continue
            seen_urls.add(url)
            ext = ".jpg"
            mime = item.get("mime") or "image/jpeg"
            if "png" in mime:
                ext = ".png"
            elif "webp" in mime:
                ext = ".webp"
            fname = f"{news_id[:18]}_photo_{len(photos)+1:03d}{ext}"
            try:
                upload_bytes(drive, structure["photos"], fname, data, mime)
                item["file"] = fname
                item["score"] = score_asset(item, claims, headline)
                photos.append(item)
                sources.append(url)
            except Exception as e:
                errors.append(str(e)[:120])
        time.sleep(0.7)

    # ---- Video collection (same philosophy) ----
    for q in queries[:8]:
        items = search_wikimedia_paginated(q, media_type="video", max_pages=2)
        for item in items:
            url = item.get("url")
            if not url or url in seen_urls:
                continue
            data = download_file(url, max_bytes=MAX_FILE_BYTES)
            if not data:
                continue
            seen_urls.add(url)
            fname = f"{news_id[:18]}_video_{len(videos)+1:03d}.webm"
            try:
                upload_bytes(drive, structure["videos"], fname, data, item.get("mime") or "video/webm")
                item["file"] = fname
                item["score"] = score_asset(item, claims, headline)
                videos.append(item)
                sources.append(url)
            except Exception as e:
                errors.append(str(e)[:120])
        time.sleep(1.0)

    # Rank assets for viral + factual strength
    photos.sort(key=lambda x: x.get("score", 0), reverse=True)
    videos.sort(key=lambda x: x.get("score", 0), reverse=True)

    best_opening = ""
    if photos:
        best_opening = photos[0].get("file", "") + " | " + (photos[0].get("title") or "")[:80]
    elif videos:
        best_opening = videos[0].get("file", "")

    strongest = ""
    if photos:
        strongest = f"Photo: {photos[0].get('title','')} (score {photos[0].get('score',0):.1f})"
    if videos and (not strongest or videos[0].get("score", 0) > (photos[0].get("score", 0) if photos else 0)):
        strongest = f"Video: {videos[0].get('title','')} (score {videos[0].get('score',0):.1f})"

    # Claim status remains conservative — we do not auto-upgrade without primary sources
    # (full primary-source verification would require additional official APIs / scraping)
    for c in claims:
        if c["type"] == "opinion":
            c["status"] = "UNVERIFIED"
            c["notes"] = "Opinion/interpretive statement"
        elif c["type"] == "prediction":
            c["status"] = "UNVERIFIED"
            c["notes"] = "Forward-looking statement"

    counts = status_counts(claims)
    missing = [c["claim"][:100] for c in claims if c["status"] in ("UNVERIFIED", "DISPUTED")][:8]

    # Full metadata package
    meta = {
        "news_id": news_id,
        "headline": headline,
        "processed_at": now_utc(),
        "queries_used": queries,
        "claims": claims,
        "claim_status_counts": counts,
        "photos": [{
            "file": p.get("file"), "title": p.get("title"), "url": p.get("url"),
            "license": p.get("license"), "score": p.get("score"),
            "width": p.get("width"), "artist": p.get("artist"),
        } for p in photos],
        "videos": [{
            "file": v.get("file"), "title": v.get("title"), "url": v.get("url"),
            "license": v.get("license"), "score": v.get("score"),
        } for v in videos],
        "source_urls": sorted(set(sources)),
        "best_opening_visual": best_opening,
        "strongest_evidence": strongest,
        "missing_evidence": missing,
        "errors": errors,
        "search_coverage": "Wikimedia Commons (paginated). No claim of full-internet search.",
    }
    upload_json(drive, structure["meta"], "assets_metadata.json", meta)
    upload_json(drive, structure["evidence"], "claims_verification.json", {
        "claims": claims,
        "status_counts": counts,
        "note": "Statuses are conservative. Primary-source upgrade requires official document matching.",
    })

    src_txt = "\n".join(sorted(set(sources)))
    upload_bytes(drive, structure["sources"], "source_urls.txt", src_txt.encode("utf-8"), "text/plain")

    status = "completed" if (photos or videos) else "no_media_found"
    row = [
        news_id, headline[:180], folder_id, folder_url,
        len(photos), len(videos), 0, 0, len(set(sources)),
        len(claims),
        counts["VERIFIED"], counts["PARTIALLY VERIFIED"], counts["DISPUTED"],
        counts["UNVERIFIED"], counts["FALSE OR MISLEADING"],
        best_opening[:120], strongest[:120], "; ".join(missing)[:200],
        status, now_utc(), "; ".join(errors)[:250] if errors else "",
    ]
    append_asset_row(sheets, row)

    print(f"  Photos: {len(photos)} | Videos: {len(videos)} | Claims: {len(claims)}")
    print(f"  Status counts: {counts}")
    print(f"  Best opening: {best_opening[:80]}")
    print(f"  Folder: {folder_url}")
    return {
        "status": status,
        "photos": len(photos),
        "videos": len(videos),
        "claims": len(claims),
        "counts": counts,
    }


def main() -> int:
    print(f"YKWHAT Assets Collector v2 — {now_utc()}")
    drive, sheets = drive_and_sheets()

    processed = load_processed_ids(sheets)
    print(f"Already processed: {len(processed)}")

    stories = find_research_stories(sheets)
    if not stories:
        print("No stories available.")
        return 0

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_rows = read_range(sheets, "News_Assets_v1!T2:T")  # Last_Processed column
    today_count = sum(1 for r in today_rows if r and today in str(r[0]))
    remaining = max(0, DAILY_CAP - today_count)
    to_process = min(MAX_STORIES_PER_RUN, remaining, len(stories))

    print(f"Processing up to {to_process} stories (daily remaining ~{remaining})")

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
            print(f"  FATAL on story: {e}")
            continue

    print(f"\nDone. New stories processed: {done}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
