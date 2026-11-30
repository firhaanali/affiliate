from __future__ import annotations

from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from config.settings import settings

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
ROOT_FOLDER = "Affiliate siap unggah"
FOLDER_MIME = "application/vnd.google-apps.folder"


def enabled() -> bool:
    return bool(settings.drive_refresh_token)


def _service() -> Any:
    creds = Credentials(
        token=None,
        refresh_token=settings.drive_refresh_token,
        client_id=settings.youtube_client_id,
        client_secret=settings.youtube_client_secret,
        token_uri=TOKEN_URI,
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _find(service: Any, name: str, parent: str, folder: bool) -> str | None:
    escaped = name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name = '{escaped}' and '{parent}' in parents and trashed = false"
    q += f" and mimeType {'=' if folder else '!='} '{FOLDER_MIME}'"
    found = service.files().list(q=q, spaces="drive", fields="files(id)", pageSize=1).execute()
    files = found.get("files", [])
    return files[0]["id"] if files else None


def _folder(service: Any, name: str, parent: str) -> str:
    existing = _find(service, name, parent, folder=True)
    if existing:
        return existing
    body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent]}
    return service.files().create(body=body, fields="id").execute()["id"]


def upload_pack(platform: str, folder_name: str, files: list[Path]) -> str:
    service = _service()
    folder = "root"
    for name in (ROOT_FOLDER, platform, folder_name):
        folder = _folder(service, name, folder)
    for path in files:
        if _find(service, path.name, folder, folder=False):
            continue
        media = MediaFileUpload(str(path), resumable=True)
        service.files().create(body={"name": path.name, "parents": [folder]}, media_body=media, fields="id").execute()
    return f"https://drive.google.com/drive/folders/{folder}"
