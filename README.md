# YKWHAT Video Pipeline

Automated 9:16 Reel renderer for the YKWHAT political media system.

## What it does
1. Takes an approved script pack + Gemini TTS WAV
2. Generates clean dark text cards (hook + key facts)
3. Burns subtitles from the voiceover
4. Assembles a 9:16 MP4 ready for Instagram Reels / YouTube Shorts

## Current status (Nov 2026)
- Text-card + subtitle renderer is implemented
- Works with local files for testing
- Google Drive integration via Service Account (one-time setup)

## How to use (first test)
1. Put a WAV + a simple `pack.json` in the `input/` folder (or pass paths)
2. Run the GitHub Action manually, or run locally:
   ```bash
   python scripts/render_reel.py --wav path/to/voice.wav --pack path/to/pack.json --out output/reel.mp4
   ```

## Safety
Political content is **never** auto-published. Human review remains mandatory before upload.
