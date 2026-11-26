# YKWHAT Video Pipeline

Automated 9:16 Reel renderer for the YKWHAT political media system.

## Production path (live)
1. Apps Script: collect → rank → research → **auto-approve** → script pack → TTS voiceover
2. Apps Script: `runPmsEnqueueRenderJobsNow` writes jobs into Drive `YKWHAT_Render_Queue`
3. GitHub Actions: downloads job + WAV → renders MP4 → uploads to `YKWHAT_Rendered`

**No manual approval.** Visual quality upgrades (paper-cut, B-roll, kinetic) come after this path is solid.

## Status (27 Nov 2026)
- 54 jobs already in `YKWHAT_Render_Queue`
- Queue writer: Apps Script v2.5
- Renderer: text cards + subtitles baseline
- **You need one setup:** Service Account secret (see `docs/SERVICE_ACCOUNT_SETUP.md`)

## First test after SA setup
Actions → Render YKWHAT Reel → Run workflow → `max_jobs = 1`

## Local test
```bash
pip install -r requirements.txt
python scripts/render_reel.py --wav path/to/voice.wav --pack path/to/pack.json --out output/reel.mp4
```
