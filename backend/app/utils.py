# backend/app/utils.py
import os
from typing import Tuple
from fastapi import UploadFile
from .config import settings
import uuid


def secure_filename(filename: str) -> str:
    # simple secure
    base = os.path.basename(filename)
    return base.replace(" ", "_")


def make_project_paths(project_id: int, original_filename: str) -> Tuple[str, str]:
    # returns (zip_path, extract_dir)
    safe = secure_filename(original_filename)
    zip_filename = f"project_{project_id}_{uuid.uuid4().hex}_{safe}"
    zip_path = f"{settings.UPLOAD_DIR}/{zip_filename}"
    extract_dir = f"{settings.UPLOAD_DIR}/project_{project_id}_extracted"
    return zip_path, extract_dir
