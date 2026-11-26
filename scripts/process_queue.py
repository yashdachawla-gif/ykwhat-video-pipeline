#!/usr/bin/env python3
"""
YKWHAT — process jobs from Drive folder YKWHAT_Render_Queue.

For each job folder:
  1. Read pack.json + meta.json
  2. Download WAV via voice_file_id
  3. Render MP4 with render_reel.py
  4. Upload MP4 to YKWHAT_Rendered
  5. Optionally move/rename job folder to mark done

Auth: GOOGLE_SERVICE_ACCOUNT_JSON env (full JSON string of the SA key).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

QUEUE_FOLDER_ID = os.environ.get("PMS_QUEUE_FOLDER_ID", "1Uw_fkThdvhEcFXujcjourPdy4_6Eyjwu")
RENDERED_FOLDER_ID = os.environ.get("PMS_RENDERED_FOLDER_ID", "1QqudiK8_2dAOjzK4wugJ1C364aG_wFaT")
SCOPES = ["https://www.googleapis.com/auth/drive"]


def drive_service():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise SystemExit("Missing env GOOGLE_SERVICE_ACCOUNT_JSON")
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def list_job_folders(svc):
    q = (
        f"'{QUEUE_FOLDER_ID}' in parents and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    out = []
    page = None
    while True:
        resp = (
            svc.files()
            .list(
                q=q,
                spaces="drive",
                fields="nextPageToken, files(id, name)",
                pageToken=page,
                pageSize=100,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        out.extend(resp.get("files", []))
        page = resp.get("nextPageToken")
        if not page:
            break
    return out


def list_children(svc, folder_id):
    q = f"'{folder_id}' in parents and trashed = false"
    resp = (
        svc.files()
        .list(
            q=q,
            spaces="drive",
            fields="files(id, name, mimeType)",
            pageSize=50,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    return resp.get("files", [])


def download_file(svc, file_id, dest: Path):
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest


def download_json(svc, file_id) -> dict:
    buf = io.BytesIO()
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)
    return json.loads(buf.read().decode("utf-8"))


def upload_mp4(svc, local_path: Path, name: str):
    meta = {"name": name, "parents": [RENDERED_FOLDER_ID]}
    media = MediaFileUpload(str(local_path), mimetype="video/mp4", resumable=True)
    f = (
        svc.files()
        .create(body=meta, media_body=media, fields="id, name, webViewLink", supportsAllDrives=True)
        .execute()
    )
    return f


def mark_job_done(svc, folder_id: str, name: str):
    """Rename folder so it is not picked again."""
    if name.startswith("_DONE_"):
        return
    try:
        svc.files().update(
            fileId=folder_id,
            body={"name": f"_DONE_{name}"},
            supportsAllDrives=True,
        ).execute()
    except Exception as e:
        print(f"  warn: could not rename job folder: {e}")


def process_one(svc, job: dict, work: Path) -> bool:
    job_id = job["id"]
    job_name = job["name"]
    print(f"\n=== Job: {job_name} ===")

    if job_name.startswith("_DONE_"):
        print("  skip (already done)")
        return False

    children = list_children(svc, job_id)
    by_name = {c["name"]: c for c in children}
    if "pack.json" not in by_name or "meta.json" not in by_name:
        print("  missing pack.json or meta.json — skip")
        return False

    pack = download_json(svc, by_name["pack.json"]["id"])
    meta = download_json(svc, by_name["meta.json"]["id"])
    voice_id = meta.get("voice_file_id") or ""
    if not voice_id:
        print("  no voice_file_id in meta — skip")
        return False

    job_dir = work / job_name
    job_dir.mkdir(parents=True, exist_ok=True)
    pack_path = job_dir / "pack.json"
    pack_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")

    wav_path = job_dir / "voice.wav"
    print(f"  downloading WAV {voice_id}...")
    try:
        download_file(svc, voice_id, wav_path)
    except Exception as e:
        print(f"  WAV download failed: {e}")
        return False

    if wav_path.stat().st_size < 1000:
        print("  WAV too small — skip")
        return False

    out_mp4 = job_dir / "reel.mp4"
    render_script = Path(__file__).resolve().parent / "render_reel.py"
    cmd = [
        sys.executable,
        str(render_script),
        "--wav",
        str(wav_path),
        "--pack",
        str(pack_path),
        "--out",
        str(out_mp4),
        "--work",
        str(job_dir / "work"),
    ]
    print("  rendering...")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out_mp4.exists():
        print("  render failed:")
        print(r.stdout[-1500:] if r.stdout else "")
        print(r.stderr[-1500:] if r.stderr else "")
        return False

    upload_name = f"{job_name}__reel.mp4"
    print(f"  uploading {upload_name}...")
    uploaded = upload_mp4(svc, out_mp4, upload_name)
    print(f"  uploaded id={uploaded.get('id')} link={uploaded.get('webViewLink')}")

    mark_job_done(svc, job_id, job_name)
    return True


def main():
    max_jobs = int(os.environ.get("MAX_JOBS", "3"))
    svc = drive_service()
    jobs = list_job_folders(svc)
    pending = [j for j in jobs if not j["name"].startswith("_DONE_")]
    print(f"Found {len(jobs)} folders, {len(pending)} pending. Processing up to {max_jobs}.")

    done = 0
    with tempfile.TemporaryDirectory(prefix="ykwhat_") as td:
        work = Path(td)
        for job in pending:
            if done >= max_jobs:
                break
            try:
                if process_one(svc, job, work):
                    done += 1
            except Exception as e:
                print(f"  error on {job.get('name')}: {e}")

    print(f"\nFinished. Rendered this run: {done}")
    return 0 if done >= 0 else 1


if __name__ == "__main__":
    sys.exit(main())
