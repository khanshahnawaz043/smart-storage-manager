import json
from collections import defaultdict
from io import BytesIO
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

from config import Config
from services.crypto import TokenCipher

LARGE_FILE_BYTES = 100 * 1024 * 1024  # 100 MB
FOLDER_MIME = "application/vnd.google-apps.folder"


def build_oauth_flow(redirect_uri: str, state: str | None = None) -> Flow:
    return Flow.from_client_secrets_file(
        Config.GOOGLE_CLIENT_SECRETS_FILE,
        scopes=Config.SCOPES,
        redirect_uri=redirect_uri,
        state=state,
    )


def credentials_from_encrypted(cipher: TokenCipher, encrypted_token: str) -> tuple[Credentials, bool]:
    """Decrypts and refreshes Google OAuth credentials if expired."""
    raw = cipher.decrypt(encrypted_token)
    info = json.loads(raw)
    creds = Credentials.from_authorized_user_info(info, scopes=Config.SCOPES)
    refreshed = False
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        refreshed = True
    return creds, refreshed


def fetch_account_email(creds: Credentials) -> str:
    oauth = build("oauth2", "v2", credentials=creds, cache_discovery=False)
    profile = oauth.userinfo().get().execute()
    return profile.get("email", "")


def fetch_storage_quota(creds: Credentials) -> tuple[int, int]:
    """Returns (used_bytes, limit_bytes) from Google Drive storageQuota."""
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    about = drive.about().get(fields="storageQuota").execute()
    quota = about.get("storageQuota", {})
    used_bytes = int(quota.get("usage", 0))
    limit_bytes = int(quota.get("limit", 0))
    return used_bytes, limit_bytes


def scan_drive_files(creds: Credentials, max_files: int = 2000) -> dict[str, Any]:
    """
    Scans Google Drive metadata (read-only) to identify:
    - Duplicate files (grouped by MD5 checksum when present, else lowercase name + size)
    - Large files (>= 100 MB)
    """
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    files: list[dict[str, Any]] = []
    page_token: str | None = None

    while len(files) < max_files:
        page_size = min(100, max_files - len(files))
        response = (
            drive.files()
            .list(
                q="trashed = false",
                fields="nextPageToken, files(id, name, mimeType, size, md5Checksum, webViewLink)",
                pageSize=page_size,
                pageToken=page_token,
                supportsAllDrives=False,
            )
            .execute()
        )
        batch = response.get("files", [])
        for f in batch:
            if f.get("mimeType") != FOLDER_MIME:
                files.append(f)
        page_token = response.get("nextPageToken")
        if not page_token:
            break

    total_bytes = 0
    large_files: list[dict[str, Any]] = []
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for f in files:
        size = int(f.get("size") or 0)
        total_bytes += size
        if size >= LARGE_FILE_BYTES:
            large_files.append(
                {
                    "id": f.get("id"),
                    "name": f.get("name", "Untitled"),
                    "size": size,
                    "size_gb": round(size / (1024 ** 3), 2),
                    "size_mb": round(size / (1024 ** 2), 1),
                    "web_link": f.get("webViewLink", ""),
                }
            )
        if size > 0:
            md5 = f.get("md5Checksum")
            key = f"md5:{md5}" if md5 else f"name:{(f.get('name') or '').lower()}:{size}"
            grouped[key].append(f)

    duplicates: list[dict[str, Any]] = []
    reclaimable_bytes = 0
    for key, group in grouped.items():
        if len(group) > 1:
            size = int(group[0].get("size") or 0)
            reclaimable_bytes += size * (len(group) - 1)
            for copy in group:
                duplicates.append(
                    {
                        "id": copy.get("id"),
                        "name": copy.get("name", "Untitled"),
                        "size": size,
                        "size_mb": round(size / (1024 ** 2), 1),
                        "match_type": "MD5" if key.startswith("md5:") else "Name+Size",
                        "copies": len(group),
                        "web_link": copy.get("webViewLink", ""),
                    }
                )

    large_files.sort(key=lambda x: x["size"], reverse=True)
    duplicates.sort(key=lambda x: x["size"], reverse=True)

    return {
        "total_files": len(files),
        "total_size": round(total_bytes / (1024 ** 3), 2),
        "duplicates": duplicates,
        "large_files": large_files,
        "reclaimable_bytes": reclaimable_bytes,
        "reclaimable_mb": round(reclaimable_bytes / (1024 ** 2), 1),
        "truncated": page_token is not None,
    }


def upload_file_to_drive(
    creds: Credentials,
    filename: str,
    mime_type: str,
    stream: BytesIO,
) -> dict[str, Any]:
    """Uploads a file stream to the authenticated Google Drive root."""
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    media = MediaIoBaseUpload(
        stream,
        mimetype=mime_type or "application/octet-stream",
        resumable=True,
    )
    metadata = {"name": filename}
    created = (
        drive.files()
        .create(body=metadata, media_body=media, fields="id, name, size, webViewLink")
        .execute()
    )
    return created
