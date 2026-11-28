# YKWHAT News-to-Assets Module

Automatic collection of photographs, video clips and source links for researched political news stories.

## What it does

1. Reads stories from the existing **YKWHAT - News Monitor** spreadsheet (`AI_Research_v1` preferred, falls back to recent RSS).
2. Creates a clean folder structure under **NEWS_ASSETS_LIBRARY** for every story.
3. Searches Wikimedia Commons (free, no API key) for relevant photos and videos.
4. Downloads only openly licensed media.
5. Uploads files into organised sub-folders.
6. Writes a tracking row into a new sheet tab: **News_Assets_v1**.
7. Runs every hour via GitHub Actions (offset from the render workflow).

## Drive structure created

```
NEWS_ASSETS_LIBRARY/          (folder id: 161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6)
├── {NewsID}_{ShortHeadline}/
│   ├── 01_PHOTOGRAPHS/
│   ├── 02_VIDEO_CLIPS/
│   ├── 03_AUDIO_CLIPS/
│   ├── 04_DOCUMENTS_AND_PROOFS/
│   ├── 05_SOURCE_LINKS/
│   └── 06_METADATA/
│       └── assets_metadata.json
```

## One-time setup required

### 1. Share the spreadsheet with the Service Account

The same Service Account already used for rendering must also be able to read/write the News Monitor spreadsheet.

1. Open the Service Account JSON and copy the `client_email`.
2. Open https://docs.google.com/spreadsheets/d/1L5CBNjtvqcCx1RzFfzs2aUlHNq9D0CzWDISFAwOjQuM
3. Share → add the service account email as **Editor**.

### 2. Share the new assets root folder

1. Open https://drive.google.com/drive/folders/161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6
2. Share the folder with the same service account email as **Editor**.

### 3. (Already done) Secret

`GOOGLE_SERVICE_ACCOUNT_JSON` must already exist in the repository secrets (used by the render workflow).

## Manual test

1. Go to Actions → **Collect News Assets** → Run workflow
2. Set `max_stories` to `1`
3. Run
4. Check the new sheet tab `News_Assets_v1` and the Drive folder.

## Limits (free tier safe)

- Max 2–3 stories per hourly run (configurable)
- Hard daily cap of 20 stories
- Wikimedia Commons only (no paid APIs)
- Polite rate limiting between requests

## Existing systems untouched

- RSS monitoring
- AI research / script generation (Apps Script)
- Render queue & reel renderer
- Instagram / YouTube publishing

This module only **reads** research data and **writes** a new tracking sheet + media folders.
