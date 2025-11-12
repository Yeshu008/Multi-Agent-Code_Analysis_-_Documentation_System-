# backend/app/storage.py
import os
import aiofiles
import zipfile
from pathlib import Path
from fastapi import UploadFile, HTTPException
from .config import settings
import shutil
import httpx
import tempfile
from typing import Tuple
from urllib.parse import urlparse

async def ensure_upload_dir():
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)


async def save_upload_file(upload_file: UploadFile, dest_path: str) -> int:
    await ensure_upload_dir()
    size = 0
    async with aiofiles.open(dest_path, "wb") as out_file:
        while True:
            chunk = await upload_file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise HTTPException(status_code=413, detail=f"Upload exceeds maximum of {settings.MAX_UPLOAD_MB} MB")
            await out_file.write(chunk)
    return size


async def download_github_zip(github_url: str, dest_path: str) -> int:
    """
    Accepts typical GitHub repo URLs and tries to download a branch zip archive.
    Supports:
    - https://github.com/{owner}/{repo}
    - https://github.com/{owner}/{repo}/tree/{branch}
    - https://github.com/{owner}/{repo}/tree or other variants (best-effort)
    Raises HTTPException with clear messages for malformed/private repos.
    """
    await ensure_upload_dir()
    parsed = urlparse(github_url)
    if parsed.netloc.lower() not in ("github.com", "www.github.com"):
        raise HTTPException(status_code=400, detail="Only public GitHub URLs are supported in Milestone 1")

    # path parts after github.com
    path_parts = [p for p in parsed.path.split("/") if p]
    if len(path_parts) < 2:
        raise HTTPException(status_code=400, detail="Malformed GitHub URL; expected format: https://github.com/{owner}/{repo}")

    owner = path_parts[0]
    repo = path_parts[1]

    # determine branch if provided in URL (e.g., /tree/<branch>)
    branch = None
    if len(path_parts) >= 4 and path_parts[2] == "tree":
        branch = path_parts[3]

    # possible archive URLs to try (best-effort ordered)
    candidates = []
    if branch:
        candidates.append(f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip")
    candidates.append(f"https://github.com/{owner}/{repo}/archive/refs/heads/main.zip")
    candidates.append(f"https://github.com/{owner}/{repo}/archive/refs/heads/master.zip")

    timeout = settings.GITHUB_ARCHIVE_TIMEOUT
    async with httpx.AsyncClient(timeout=timeout) as client:
        last_exc = None
        for archive_url in candidates:
            try:
                resp = await client.get(archive_url)
            except Exception as e:
                last_exc = e
                continue
            if resp.status_code == 200:
                content = resp.content
                size = len(content)
                if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(status_code=413, detail=f"Repository archive exceeds {settings.MAX_UPLOAD_MB} MB")
                # write to file
                async with aiofiles.open(dest_path, "wb") as f:
                    await f.write(content)
                return size
            else:
                last_exc = resp

    # if we get here, none of the candidates succeeded
    detail_msg = "Could not download GitHub archive; check URL, visibility (repo must be public), and branch. Tried: " + ", ".join(candidates)
    raise HTTPException(status_code=400, detail=detail_msg)


def safe_extract_zip(zip_path: str, extract_to: str):
    """
    Safely extract zip avoiding path traversal and validate zip integrity.
    """
    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            # test the zip first (will raise BadZipFile or LargeZipFile)
            bad = zf.testzip()
            if bad:
                raise HTTPException(status_code=400, detail=f"Zip contains a corrupted file: {bad}")
            for member in zf.infolist():
                member_path = os.path.realpath(os.path.join(extract_to, member.filename))
                if not member_path.startswith(os.path.realpath(extract_to)):
                    raise HTTPException(status_code=400, detail="Zip file contains illegal path entries")
            os.makedirs(extract_to, exist_ok=True)
            zf.extractall(extract_to)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid ZIP archive or is corrupted")
    except zipfile.LargeZipFile:
        raise HTTPException(status_code=400, detail="ZIP archive is too large or uses ZIP64 unsupported by extractor")
