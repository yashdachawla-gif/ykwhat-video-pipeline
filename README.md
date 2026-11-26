# YKWHAT Video Pipeline

Automated 9:16 Reel renderer for the YKWHAT political media system.

## Current production path
1. Apps Script collects, ranks, researches, **auto-approves**, builds script packs, generates TTS voiceovers.
2. Items that reach `APPROVED` + pack `OK` + voice `DONE` become render jobs.
3. This repo turns those jobs into finished 9:16 MP4s.
4. Finished MP4s land in Drive folder `YKWHAT_Rendered`.

**There is no manual approval step.**

## Status (26 Nov 2026)
- Text-card + subtitle renderer: stable baseline
- Auto-approve: locked (VERIFIED / PARTIALLY VERIFIED → APPROVED)
- Drive folders created: `YKWHAT_Render_Queue`, `YKWHAT_Rendered`
- GitHub Action: scheduled + manual trigger ready
- Next: wire Drive job download/upload (Service Account) so the 54+ ready items render without you opening chat

## Local test
```bash
pip install -r requirements.txt
python scripts/render_reel.py --wav path/to/voice.wav --pack path/to/pack.json --out output/reel.mp4
```

## Visual upgrades (planned, not blocking automation)
- Kinetic Hindi text
- Paper-cut / newspaper proof cards
- B-roll / AI clip library
- Denser multi-layer motion

These will be iterated after the full auto path is solid.
