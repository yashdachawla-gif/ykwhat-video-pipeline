# YKWHAT Render Job Contract

## Goal
When a story reaches:
- Editorial approval = APPROVED
- Script pack status = OK
- Voice status = DONE

it becomes a render job. No human approval is required.

## Drive folders
- Queue: `YKWHAT_Render_Queue` (folder id: 1Uw_fkThdvhEcFXujcjourPdy4_6Eyjwu)
- Output: `YKWHAT_Rendered` (folder id: 1QqudiK8_2dAOjzK4wugJ1C364aG_wFaT)

## Job file naming
Each job is a small folder or a pair of files:

```
{rss_item_id_safe}/
  pack.json
  voice.wav
  meta.json          # optional
```

or flat:

```
{rss_item_id_safe}__pack.json
{rss_item_id_safe}__voice.wav
```

`rss_item_id_safe` = RSS item ID with characters unsafe for filenames replaced by `_`.

## pack.json minimum shape
```json
{
  "rss_item_id": "...",
  "headline": "...",
  "hook": "First spoken / on-screen line",
  "voiceover": "Full Hinglish/Hindi script used for TTS",
  "scenes": [
    {
      "n": 1,
      "seconds": 4,
      "voiceover": "...",
      "on_screen_text": "...",
      "visual_type": "text_card"
    }
  ],
  "cta": "Follow for clear political updates",
  "caption": "...",
  "hashtags": ["#YKWHAT", "#IndianPolitics"]
}
```

## Auto-approve policy (locked)
- VERIFIED → APPROVED
- PARTIALLY VERIFIED → APPROVED
- NEEDS PRIMARY SOURCE / NOT VERIFIED / off-topic → HOLD or skip
- No manual approval step in the production path

## Output
Rendered file lands in `YKWHAT_Rendered` as:
```
{rss_item_id_safe}__reel.mp4
```

## Visual roadmap (later, not blocking automation)
1. Kinetic Hindi text
2. Paper-cut / newspaper proof cards
3. B-roll / stock / AI clip library
4. Denser multi-layer editing
