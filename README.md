# YKWHAT Video Pipeline

Automated 9:16 Reel renderer for the YKWHAT political media system.

## Flow
1. Apps Script produces a verified script pack + Gemini TTS WAV (private Drive).
2. You mark the row APPROVED after human review.
3. This GitHub Actions workflow (or a manual trigger) picks up approved packs, builds a vertical video with burned-in subtitles and simple text cards / stock, and writes the MP4 back to Drive.

## Status
- Scaffold only (Nov 2026).
- Full FFmpeg + text-card + subtitle burn-in renderer is next.
- No automatic publishing yet (Instagram / YouTube require separate OAuth).

## Safety
Political content is never auto-published. Human APPROVED gate stays mandatory.
