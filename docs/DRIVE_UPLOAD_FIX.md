# Why Drive upload failed + how to fix it permanently

## What happened
Rendering **works**. The Service Account can **read** your queue + WAVs.

Upload failed with:
```
Service Accounts do not have storage quota.
```

On a **personal Gmail** account, a Service Account cannot create new files in My Drive folders (even if shared as Editor). Storage is not charged to you for SA creates.

## What works right now
1. Re-run the workflow with `max_jobs = 2`
2. Open the run → **Artifacts** → download `ykwhat-render-debug` zip
3. Inside you get the MP4s

Jobs that rendered but could not upload are renamed `_ARTIFACT_...` in the queue so they are not re-rendered forever.

## Permanent fix (pick one)

### Option A — Google Shared Drive (best if you have Google Workspace)
1. Create a Shared Drive
2. Move `YKWHAT_Render_Queue` and `YKWHAT_Rendered` into it (or create new folders there)
3. Add the Service Account email as **Content manager**
4. Update folder IDs in the workflow / Apps Script if paths change
5. SA uploads will then succeed

### Option B — Keep using Action artifacts (no extra setup)
- Schedule processes 1–2 jobs per run
- Download MP4s from Actions → Artifacts
- Good enough until you need fully hands-off Drive delivery

### Option C — User OAuth (personal Gmail, fully automatic to Drive)
More setup (OAuth client + refresh token as secret). We can add this next if you want MP4s always landing in `YKWHAT_Rendered` without Shared Drive.
