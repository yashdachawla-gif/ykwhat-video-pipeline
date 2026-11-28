# YKWHAT Video Pipeline

Automated 9:16 Reel renderer + News-to-Assets collector for the YKWHAT political media system.

## Production path (live)

### A. Research → Script → Voice → Render (existing)
1. Apps Script: collect → rank → research → **auto-approve** → script pack → TTS voiceover
2. Apps Script: `runPmsEnqueueRenderJobsNow` writes jobs into Drive `YKWHAT_Render_Queue`
3. GitHub Actions (`render-reel.yml`): downloads job + WAV → renders MP4 → uploads to `YKWHAT_Rendered`

### B. News-to-Assets (new)
1. GitHub Actions (`collect-assets.yml`) runs every hour
2. Reads researched stories from the News Monitor spreadsheet
3. Creates a folder per story under `NEWS_ASSETS_LIBRARY`
4. Searches Wikimedia Commons for relevant photos & videos
5. Downloads openly licensed media and organises it
6. Writes tracking rows into sheet tab `News_Assets_v1`

**Existing research / render / publishing pipelines are left completely untouched.**

## Status (29 Nov 2026)
- Render pipeline: text-card baseline (live)
- Assets collector: deployed, needs one-time Service Account share (see below)

## One-time setup still required for Assets

1. Share the **YKWHAT - News Monitor** spreadsheet with the Service Account email as **Editor**
2. Share the folder [NEWS_ASSETS_LIBRARY](https://drive.google.com/drive/folders/161dULcBaVOJIlf-xTM-Qzy0MQR2p_5O6) with the same Service Account email as **Editor**

Full instructions: `docs/NEWS_ASSETS_SETUP.md` and `docs/SERVICE_ACCOUNT_SETUP.md`

## Manual test (Assets)
Actions → **Collect News Assets** → Run workflow → set `max_stories = 1`

## Manual test (Render)
Actions → **Render YKWHAT Reel** → Run workflow → `max_jobs = 1`

## Local test (Render)
```bash
pip install -r requirements.txt
python scripts/render_reel.py --wav path/to/voice.wav --pack path/to/pack.json --out output/reel.mp4
```
