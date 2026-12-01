#!/usr/bin/env python3
"""Pure-GitHub Google Drive -> Repo sync script for dz-weather.
Authenticates read-only using GDRIVE_SERVICE_ACCOUNT_JSON (Google Cloud Service Account).
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import re
import zipfile
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

CONFIG = {
    "mode": "newest_zip",
    "folder_id": "1aLkY0R_cI6cfdvVnqhZFCS5lFLACetZg",
    "pattern": r"^\d{4}-\d{2}-\d{2}_dz_weather_v[\d.]+.*_deploy\.zip$",
    "preserve_paths": [
        ".github/workflows/sync_from_drive.yml",
        ".github/scripts/sync_from_drive.py",
    ],
}


def get_drive_service():
    raw = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise RuntimeError("Missing GDRIVE_SERVICE_ACCOUNT_JSON secret in GitHub repository settings.")
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/drive.readonly"]
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def list_folder_files(service, folder_id: str) -> list[dict]:
    items = []
    page_token = None
    q = f"'{folder_id}' in parents and trashed = false and mimeType != 'application/vnd.google-apps.folder'"
    while True:
        resp = service.files().list(
            q=q,
            fields="nextPageToken, files(id, name, modifiedTime, mimeType)",
            pageSize=100,
            pageToken=page_token,
        ).execute()
        items.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return items


def download_bytes(service, file_id: str) -> bytes:
    req = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def main() -> int:
    repo_root = pathlib.Path(".").resolve()
    service = get_drive_service()
    pat = re.compile(CONFIG["pattern"], re.IGNORECASE)
    files = [
        f for f in list_folder_files(service, CONFIG["folder_id"])
        if pat.match(f["name"]) and not f["mimeType"].startswith("application/vnd.google-apps.")
    ]
    if not files:
        raise RuntimeError("No matching dz_weather deploy zip found in 01 Code.")
    newest = max(files, key=lambda x: x["modifiedTime"])
    print(f"Syncing newest archive: {newest['name']}")

    preserve = set(CONFIG["preserve_paths"])
    raw_zip = download_bytes(service, newest["id"])
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel = member.filename.lstrip("/")
            if rel in preserve:
                continue
            dest = (repo_root / rel).resolve()
            if not str(dest).startswith(str(repo_root)):
                raise RuntimeError(f"Unsafe zip member path: {member.filename}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(member.filename))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
