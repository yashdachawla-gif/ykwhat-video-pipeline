#!/usr/bin/env python3
"""
YKWHAT News-to-Assets Collector v3.1 (Video Fix)
"""

from __future__ import annotations

import base64
import hashlib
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

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WEB_APP_URL = os.environ.get("WEB_APP_URL")
if not WEB_APP_URL:
    raise ValueError("WEB_APP_URL secret is missing! Add it in GitHub Settings.")

SPREADSHEET_ID = os.environ.get(
    "PMS_SPREADSHEET_ID", "1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM"
)
MAX_STORIES_PER_RUN = int(os.environ.get("MAX_STORIES_PER_RUN", "1"))
DAILY_CAP = int(os.environ.get("DAILY_CAP", "20"))
USER_AGENT = "YKWHAT-AssetsBot/3.0 (political-media; evidence-first)"

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

WIKIMEDIA_PAGE_SIZE = 8
MAX_QUERY_PAGES = 2
MIN_USEFUL_RESOLUTION = 400
MAX_FILE_BYTES = 12_000_000
REQUEST_SLEEP = 1.8
RATE_LIMIT_BACKOFF = 25

def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------
def sheets_service():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise SystemExit("FATAL: GOOGLE_SERVICE_ACCOUNT_JSON secret is missing.")
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds, cache_discovery=False)

def get_sheet_names(sheets) -> list[str]:
    meta = sheets.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    return [s["properties"]["title"] for s in meta.get("sheets", [])]

def read_range(sheets, range_name: str) -> list[list[Any]]:
    result = sheets.spreadsheets().values().get(spreadsheetId=SPREADSHEET_ID, range=range_name).execute()
    return result.get("values", [])

def ensure_assets_sheet(sheets):
    names = get_sheet_names(sheets)
    if "News_Assets_v1" not in names:
        body = {"requests": [{"addSheet": {"properties": {"title": "News_Assets_v1"}}}]}
        sheets.spreadsheets().batchUpdate(spreadsheetId=SPREADSHEET_ID, body=body).execute()
        headers = ["News_ID", "Headline", "Asset_Folder_ID", "Asset_Folder_URL", "Photos_Count", "Videos_Count", "Audio_Count", "Documents_Count", "Sources_Count", "Claims_Total", "Claims_Verified", "Claims_Partial", "Claims_Disputed", "Claims_Unverified", "Claims_False", "Best_Opening_Visual", "Strongest_Evidence", "Missing_Evidence", "Collection_Status", "Last_Processed", "Error_Log"]
        sheets.spreadsheets().values().update(spreadsheetId=SPREADSHEET_ID, range="News_Assets_v1!A1", valueInputOption="RAW", body={"values": [headers]}).execute()

def load_processed_ids(sheets) -> set[str]:
    ensure_assets_sheet(sheets)
    rows = read_range(sheets, "News_Assets_v1!A2:A")
    return {r[0] for r in rows if r}

def append_asset_row(sheets, row: list[Any]):
    sheets.spreadsheets().values().append(spreadsheetId=SPREADSHEET_ID, range="News_Assets_v1!A:U", valueInputOption="RAW", insertDataOption="INSERT_ROWS", body={"values": [row]}).execute()

def find_research_stories(sheets) -> list[dict]:
    names = get_sheet_names(sheets)
    stories = []
    if "AI_Research_v1" in names:
        rows = read_range(sheets, "AI_Research_v1!A1:Z300")
        if rows:
            headers = [str(h).strip().lower() for h in rows[0]]
            for r in rows[1:]:
                if len(r) < 2: continue
                data = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
                news_id = data.get("news_id") or data.get("id") or data.get("rss item id") or data.get("rss_item_id") or ""
                headline = data.get("headline") or data.get("title") or ""
                script = data.get("script") or data.get("generated_script") or data.get("full_script") or data.get("voiceover") or ""
                status = (data.get("status") or data.get("research_status") or "").lower()
                if not (news_id or headline): continue
                if status in ("skip", "hold", "rejected"): continue
                stories.append({"news_id": str(news_id)[:80] or hashlib.md5(headline.encode()).hexdigest()[:12], "headline": headline[:250], "script": script, "raw": data})
            return stories
    return stories

# ---------------------------------------------------------------------------
# Web App Upload
# ---------------------------------------------------------------------------
def upload_via_webapp(filename: str, data: bytes, mime: str, news_id: str = "", subfolder: str = "") -> dict:
    payload = {"filename": filename, "file": base64.b64encode(data).decode("ascii"), "mimeType": mime, "news_id": news_id, "folderName": subfolder}
    try:
        r = requests.post(WEB_APP_URL, json=payload, timeout=90)
        r.raise_for_status()
        try: return r.json()
        except Exception: return {"ok": True, "raw": r.text[:200]}
    except Exception as e:
        print(f"  WebApp upload failed ({filename}): {e}")
        return {"ok": False, "error": str(e)}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def extract_claims(headline: str, script: str) -> list[dict]:
    text = (script or headline or "").strip()
    if not text: return [{"claim": headline, "type": "headline", "status": "UNVERIFIED"}]
    raw = re.split(r'(?<=[.!?])\s+|\n+', text)
    claims = []
    for s in raw:
        s = s.strip()
        if len(s) < 25: continue
        lower = s.lower()
        claim_type = "fact"
        if any(w in lower for w in ["allegedly", "claimed", "said that", "according to"]): claim_type = "allegation"
        elif any(w in lower for w in ["should", "must", "need to", "opinion"]): claim_type = "opinion"
        elif any(w in lower for w in ["will", "expected to", "likely"]): claim_type = "prediction"
        claims.append({"claim": s[:400], "type": claim_type, "status": "UNVERIFIED", "primary_sources": [], "corroborating": [], "contradictory": [], "notes": ""})
    return claims[:15]

def status_counts(claims: list[dict]) -> dict[str, int]:
    counts = {"VERIFIED": 0, "PARTIALLY VERIFIED": 0, "DISPUTED": 0, "UNVERIFIED": 0, "FALSE OR MISLEADING": 0}
    for c in claims: counts[c.get("status", "UNVERIFIED")] += 1
    return counts

def build_queries(headline: str, script: str, claims: list[dict]) -> list[str]:
    queries = []
    clean = re.sub(r"[^\w\s]", " ", headline)
    clean = re.sub(r"\s+", " ", clean).strip()[:70]
    if clean: queries.append(clean)
    entities = ["narendra modi", "rahul gandhi", "amit shah", "yogi adityanath", "arvind kejriwal", "mamata banerjee", "parliament of india", "lok sabha", "bharatiya janata party", "indian national congress"]
    text = f"{headline} {script}".lower()
    for e in entities:
        if e in text: queries.append(e)
    seen, unique = set(), []
    for q in queries:
        q = q.strip().lower()
        if q and q not in seen and len(q) > 4: seen.add(q); unique.append(q)
    return unique[:5]

# ---------------------------------------------------------------------------
# Wikimedia
# ---------------------------------------------------------------------------
def search_wikimedia_paginated(query: str, media_type: str = "bitmap", max_pages: int = MAX_QUERY_PAGES) -> list[dict]:
    url = "https://commons.wikimedia.org/w/api.php"
    results = []
    continue_token = None

    for page in range(max_pages):
        params = {"action": "query", "format": "json", "generator": "search", "gsrsearch": f"filetype:{media_type} {query}", "gsrlimit": WIKIMEDIA_PAGE_SIZE, "gsrnamespace": 6, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata|user|timestamp"}
        # Remove iiurlwidth for videos to ensure we get the raw file, not a thumbnail
        if media_type == "bitmap": params["iiurlwidth"] = 1024
        
        if continue_token: params["gsroffset"] = continue_token

        try:
            r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=20)
            if r.status_code == 429: time.sleep(RATE_LIMIT_BACKOFF); continue
            r.raise_for_status()
            data = r.json()
            pages = data.get("query", {}).get("pages", {})
            if not pages: break

            for _, page_data in pages.items():
                info = (page_data.get("imageinfo") or [{}])[0]
                # For videos, ONLY use info.get("url"). For photos, prefer thumburl.
                if media_type == "bitmap":
                    download_url = info.get("thumburl") or info.get("url")
                else:
                    download_url = info.get("url")
                
                if not download_url: continue
                
                mime = info.get("mime", "")
                # Safety check: skip if it's a video query but returned an image
                if media_type == "video" and "video" not in mime and "webm" not in mime and "mp4" not in mime and "ogg" not in mime:
                    continue

                license_name = ""
                ext = info.get("extmetadata") or {}
                if "LicenseShortName" in ext: license_name = ext["LicenseShortName"].get("value", "")
                
                results.append({"title": page_data.get("title", ""), "url": download_url, "original_url": info.get("url"), "mime": mime, "width": info.get("width") or 0, "height": info.get("height") or 0, "size": info.get("size") or 0, "license": license_name, "user": info.get("user", ""), "timestamp": info.get("timestamp", ""), "source": "wikimedia_commons", "query": query})

            cont = data.get("continue", {})
            continue_token = cont.get("gsroffset")
            if not continue_token: break
            time.sleep(REQUEST_SLEEP)
        except Exception as e:
            time.sleep(REQUEST_SLEEP); break
    return results

def download_file(url: str, max_bytes: int = MAX_FILE_BYTES) -> bytes | None:
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30, stream=True)
        if r.status_code == 429: time.sleep(RATE_LIMIT_BACKOFF); return None
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(16384):
            data += chunk
            if len(data) > max_bytes: return None
        return data
    except Exception: return None

def score_asset(item: dict, headline: str) -> float:
    score = 0.0
    w = item.get("width") or 0
    if w >= 1000: score += 3.0
    elif w >= 600: score += 2.0
    elif w >= MIN_USEFUL_RESOLUTION: score += 1.0
    lic = (item.get("license") or "").lower()
    if any(x in lic for x in ["cc0", "public domain", "cc-by"]): score += 2.0
    title = (item.get("title") or "").lower()
    overlap = sum(1 for word in headline.lower().split() if len(word) > 4 and word in title)
    score += min(overlap * 0.7, 3.0)
    return score

# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------
def process_story(sheets, story: dict, processed: set[str]) -> dict:
    news_id, headline, script = story["news_id"], story["headline"], story.get("script") or ""
    if news_id in processed: return {"status": "skipped"}

    claims = extract_claims(headline, script)
    queries = build_queries(headline, script, claims)
    photos, videos, sources, errors, seen = [], [], [], [], set()

    # ---- Photographs ----
    for q in queries:
        for item in search_wikimedia_paginated(q, "bitmap"):
            url = item.get("url")
            if not url or url in seen or (item.get("width") or 0) < MIN_USEFUL_RESOLUTION: continue
            data = download_file(url)
            if not data: continue
            seen.add(url)
            ext = ".png" if "png" in item.get("mime", "") else ".jpg"
            fname = f"{news_id[:16]}_photo_{len(photos)+1:02d}{ext}"
            if upload_via_webapp(fname, data, item.get("mime") or "image/jpeg", news_id=news_id, subfolder="01_PHOTOGRAPHS").get("ok") is False: continue
            item["file"] = fname; item["score"] = score_asset(item, headline)
            photos.append(item); sources.append(url)
            time.sleep(REQUEST_SLEEP)
            if len(photos) >= 12: break
        if len(photos) >= 12: break
        time.sleep(REQUEST_SLEEP)

    # ---- Videos ----
    for q in queries[:2]:
        for item in search_wikimedia_paginated(q, "video", max_pages=1):
            url = item.get("url")
            if not url or url in seen: continue
            data = download_file(url, max_bytes=25_000_000)
            if not data or len(data) < 100000: continue # Skip files smaller than 100KB (thumbnails/errors)
            seen.add(url)
            
            ext = ".webm"
            if "mp4" in item.get("mime", ""): ext = ".mp4"
            elif "ogg" in item.get("mime", ""): ext = ".ogv"
            
            fname = f"{news_id[:16]}_video_{len(videos)+1:02d}{ext}"
            if upload_via_webapp(fname, data, item.get("mime") or "video/webm", news_id=news_id, subfolder="02_VIDEO_CLIPS").get("ok") is False: continue
            item["file"] = fname; item["score"] = score_asset(item, headline)
            videos.append(item); sources.append(url)
            time.sleep(REQUEST_SLEEP)
            if len(videos) >= 3: break
        time.sleep(REQUEST_SLEEP)

    photos.sort(key=lambda x: x.get("score", 0), reverse=True)
    videos.sort(key=lambda x: x.get("score", 0), reverse=True)

    best_opening = (photos[0].get("file", "") + " | " + (photos[0].get("title") or "")[:60]) if photos else ""
    strongest = f"Photo: {photos[0].get('title','')}" if photos else ""
    counts = status_counts(claims)
    missing = [c["claim"][:80] for c in claims if c["status"] == "UNVERIFIED"][:5]

    meta = {"news_id": news_id, "headline": headline, "processed_at": now_utc(), "queries_used": queries, "claims": claims, "claim_status_counts": counts, "photos": [{"file": p.get("file"), "title": p.get("title"), "url": p.get("url"), "license": p.get("license"), "score": p.get("score")} for p in photos], "videos": [{"file": v.get("file"), "title": v.get("title"), "url": v.get("url")} for v in videos], "source_urls": sorted(set(sources)), "best_opening_visual": best_opening, "strongest_evidence": strongest, "missing_evidence": missing, "errors": errors}
    upload_via_webapp(f"{news_id[:16]}_assets_metadata.json", json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", news_id=news_id, subfolder="06_METADATA")
    upload_via_webapp(f"{news_id[:16]}_claims_verification.json", json.dumps({"claims": claims, "status_counts": counts}, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", news_id=news_id, subfolder="07_CLAIM_EVIDENCE")
    upload_via_webapp(f"{news_id[:16]}_source_urls.txt", "\n".join(sorted(set(sources))).encode("utf-8"), "text/plain", news_id=news_id, subfolder="05_SOURCE_LINKS")

    status = "completed" if (photos or videos) else "no_media_found"
    row = [news_id, headline[:180], "", "", len(photos), len(videos), 0, 0, len(set(sources)), len(claims), counts["VERIFIED"], counts["PARTIALLY VERIFIED"], counts["DISPUTED"], counts["UNVERIFIED"], counts["FALSE OR MISLEADING"], best_opening[:120], strongest[:120], "; ".join(missing)[:180], status, now_utc(), "; ".join(errors)[:200] if errors else ""]
    append_asset_row(sheets, row)
    return {"status": status, "photos": len(photos), "videos": len(videos)}

def main() -> int:
    sheets = sheets_service()
    processed = load_processed_ids(sheets)
    stories = find_research_stories(sheets)
    if not stories: return 0

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_count = sum(1 for r in read_range(sheets, "News_Assets_v1!T2:T") if r and today in str(r[0]))
    to_process = min(MAX_STORIES_PER_RUN, max(0, DAILY_CAP - today_count), len(stories))

    done = 0
    for story in stories:
        if done >= to_process: break
        if story["news_id"] in processed: continue
        try:
            result = process_story(sheets, story, processed)
            if result.get("status") != "skipped": done += 1; processed.add(story["news_id"])
        except Exception as e: pass
    return 0

if __name__ == "__main__":
    sys.exit(main())
