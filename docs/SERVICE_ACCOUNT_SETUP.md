# One-time Google Service Account setup (Drive access for GitHub Actions)

This lets GitHub download jobs from `YKWHAT_Render_Queue` and upload MP4s to `YKWHAT_Rendered`.

## Steps (about 8 minutes)

### 1. Create a Google Cloud project (or use an existing one)
1. Open https://console.cloud.google.com/
2. Create a project, e.g. `ykwhat-render`

### 2. Enable Drive API
1. APIs & Services → Library
2. Search **Google Drive API** → Enable

### 3. Create a Service Account
1. APIs & Services → Credentials → Create credentials → **Service account**
2. Name: `ykwhat-render-bot`
3. Skip optional permissions → Done
4. Open the service account → Keys → Add key → Create new key → **JSON**
5. Download the JSON file (keep it private)

### 4. Share the two Drive folders with the service account email
The JSON contains a field `client_email` like:
`ykwhat-render-bot@YOUR-PROJECT.iam.gserviceaccount.com`

Share **Editor** access on both folders with that email:

- Queue: https://drive.google.com/drive/folders/1Uw_fkThdvhEcFXujcjourPdy4_6Eyjwu
- Rendered: https://drive.google.com/drive/folders/1QqudiK8_2dAOjzK4wugJ1C364aG_wFaT

Also share **Viewer** (or Editor) on the folder that holds the WAV voiceovers
(or share each WAV — sharing the voice folder is easier).

### 5. Add the JSON as a GitHub secret
1. Open https://github.com/yashdachawla-gif/ykwhat-video-pipeline/settings/secrets/actions
2. New repository secret
3. Name: `GOOGLE_SERVICE_ACCOUNT_JSON`
4. Value: paste the **entire** contents of the downloaded JSON file
5. Save

### 6. Test with 1 job
1. Actions → **Render YKWHAT Reel** → Run workflow
2. Set `max_jobs` to `1`
3. Run
4. Check `YKWHAT_Rendered` for an MP4
5. The processed job folder in the queue will be renamed `_DONE_...`

## Security
- Never commit the JSON key to the repo
- Only this private repo’s Actions can use the secret
- You can rotate the key anytime from Google Cloud Console
