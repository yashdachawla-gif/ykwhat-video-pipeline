#!/usr/bin/env python3
"""
YKWHAT — process jobs from Drive folder YKWHAT_Render_Queue.

1. Read pack.json + meta.json
2. Download WAV via voice_file_id
3. Render MP4 with render_reel.py
4. Always copy MP4 → output/ (GitHub Action artifact — always works)
5. Try upload to YKWHAT_Rendered
   - Works if folder is on a Shared Drive, or if using user OAuth later
   - Fails on personal My Drive with SA (storageQuotaExceeded) — expected

Auth: GOOGLE_SERVICE_ACCOUNT_JSON
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

QUEUE_FOLDER_ID = os.environ.get("PMS_QUEUE_FOLDER_ID", "1Uw_fkThdvhEcFXujcjourPdy4_6Eyjwu")
RENDERED_FOLDER_ID = os.environ.get("PMS_RENDERED_FOLDER_ID", "1QqudiK8_2dAOjzK4wugJ1C364aG_wFaT")
SCOPES = ["https://www.googleapis.com/auth/drive"]
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)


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


def rename_job(svc, folder_id: str, name: str, prefix: str):
    if name.startswith("_DONE_") or name.startswith("_ARTIFACT_"):
        return
    try:
        svc.files().update(
            fileId=folder_id,
            body={"name": f"{prefix}{name}"},
            supportsAllDrives=True,
        ).execute()
        print(f"  renamed → {prefix}{name[:40]}...")
    except Exception as e:
        print(f"  warn: could not rename job folder: {e}")


def process_one(svc, job: dict, work: Path) -> str:
    """Returns 'uploaded' | 'artifact' | 'skip' | 'fail'."""
    job_id = job["id"]
    job_name = job["name"]
    print(f"\n=== Job: {job_name} ===")

    if job_name.startswith("_DONE_") or job_name.startswith("_ARTIFACT_"):
        print("  skip (already processed)")
        return "skip"

    children = list_children(svc, job_id)
    by_name = {c["name"]: c for c in children}
    if "pack.json" not in by_name or "meta.json" not in by_name:
        print("  missing pack.json or meta.json — skip")
        return "skip"

    pack = download_json(svc, by_name["pack.json"]["id"])
    meta = download_json(svc, by_name["meta.json"]["id"])
    voice_id = meta.get("voice_file_id") or ""
    if not voice_id:
        print("  no voice_file_id in meta — skip")
        return "skip"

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
        return "fail"

    if wav_path.stat().st_size < 1000:
        print("  WAV too small — skip")
        return "fail"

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
        print((r.stdout or "")[-1500:])
        print((r.stderr or "")[-1500:])
        return "fail"

    upload_name = f"{job_name}__reel.mp4"
    # Always keep a copy for GitHub Actions artifacts
    artifact_path = OUTPUT_DIR / upload_name
    shutil.copy2(out_mp4, artifact_path)
    print(f"  saved artifact: {artifact_path} ({artifact_path.stat().st_size} bytes)")

    print(f"  uploading to Drive: {upload_name}...")
    try:
        uploaded = upload_mp4(svc, out_mp4, upload_name)
        print(f"  uploaded id={uploaded.get('id')} link={uploaded.get('webViewLink')}")
        rename_job(svc, job_id, job_name, "_DONE_")
        return "uploaded"
    except HttpError as e:
        msg = str(e)
        if "storageQuotaExceeded" in msg or "Service Accounts do not have storage quota" in msg:
            print(
                "  Drive upload blocked: Service Account has no My Drive quota "
                "(normal on personal Gmail). MP4 is in Action artifacts."
            )
            rename_job(svc, job_id, job_name, "_ARTIFACT_")
            return "artifact"
        print(f"  upload HttpError: {e}")
        rename_job(svc, job_id, job_name, "_ARTIFACT_")
        return "artifact"
    except Exception as e:
        print(f"  upload error: {e}")
        rename_job(svc, job_id, job_name, "_ARTIFACT_")
        return "artifact"


def main():
    max_jobs = int(os.environ.get("MAX_JOBS", "2"))
    svc = drive_service()
    jobs = list_job_folders(svc)
    pending = [
        j
        for j in jobs
        if not j["name"].startswith("_DONE_") and not j["name"].startswith("_ARTIFACT_")
    ]
    print(f"Found {len(jobs)} folders, {len(pending)} pending. Processing up to {max_jobs}.")

    uploaded = artifact = failed = 0
    with tempfile.TemporaryDirectory(prefix="ykwhat_") as td:
        work = Path(td)
        for job in pending:
            if uploaded + artifact >= max_jobs:
                break
            try:
                result = process_one(svc, job, work)
                if result == "uploaded":
                    uploaded += 1
                elif result == "artifact":
                    artifact += 1
                elif result == "fail":
                    failed += 1
            except Exception as e:
                failed += 1
                print(f"  error on {job.get('name')}: {e}")

    print(
        f"\nFinished. uploaded_to_drive={uploaded} artifact_only={artifact} failed={failed}"
    )
    print(f"Artifacts in {OUTPUT_DIR.resolve()}: {[p.name for p in OUTPUT_DIR.glob('*.mp4')]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
