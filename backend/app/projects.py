# backend/app/projects.py
import os
import shutil
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, BackgroundTasks
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import status
from urllib.parse import urlparse
from sqlmodel import select
from typing import List
from .schemas import ProjectCreate, UserOut
from .models import Project, ProjectStatus, User, Role
from .db import async_session
from .auth import get_current_user
from .storage import save_upload_file, download_github_zip, safe_extract_zip
from .utils import make_project_paths
from .ws_manager import ws_manager
from datetime import datetime

router = APIRouter(prefix="/api/projects", tags=["projects"])

# Basic code file extensions we treat as "code"
CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".java", ".kt", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
    ".cs", ".php", ".rb", ".swift", ".scala", ".sh", ".sql", ".html", ".jsx", ".tsx"
}


async def create_project_record(session: AsyncSession, owner_id: int, payload: ProjectCreate) -> Project:
    proj = Project(
        owner_id=owner_id,
        project_name=payload.project_name,
        persona_sde=payload.persona_sde,
        persona_pm=payload.persona_pm,
        status=ProjectStatus.CREATED,
        description=f"Created via Milestone1: personas SDE={payload.persona_sde}, PM={payload.persona_pm}"
    )
    session.add(proj)
    await session.commit()
    await session.refresh(proj)
    return proj


def repository_has_code(extract_dir: str) -> bool:
    """
    Walk the extracted repository and look for files with known code extensions.
    Returns True if any such file is found.
    """
    for root, dirs, files in os.walk(extract_dir):
        for f in files:
            _, ext = os.path.splitext(f.lower())
            if ext in CODE_EXTENSIONS:
                return True
    return False


async def process_zip_and_extract(project_id: int, zip_path: str, extract_dir: str):
    # update project status to PROCESSING and send progress via ws_manager
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        proj = res.scalars().first()
        if not proj:
            return
        proj.status = ProjectStatus.PROCESSING
        proj.updated_at = datetime.utcnow()
        session.add(proj)
        await session.commit()
    # send progress
    await ws_manager.broadcast(project_id, {"stage": "processing", "message": "Starting extraction", "progress": 10})

    try:
        safe_extract_zip(zip_path, extract_dir)
    except Exception as e:
        async with async_session() as session:
            q = select(Project).where(Project.id == project_id)
            res = await session.execute(q)
            proj = res.scalars().first()
            proj.status = ProjectStatus.FAILED
            proj.updated_at = datetime.utcnow()
            session.add(proj)
            await session.commit()
        await ws_manager.broadcast(project_id, {"stage": "error", "message": f"Extraction failed: {str(e)}", "progress": 0})
        return

    # After extraction, verify presence of code files
    if not repository_has_code(extract_dir):
        # mark failed with a clear message about non-code or empty repo
        async with async_session() as session:
            q = select(Project).where(Project.id == project_id)
            res = await session.execute(q)
            proj = res.scalars().first()
            proj.status = ProjectStatus.FAILED
            proj.updated_at = datetime.utcnow()
            session.add(proj)
            await session.commit()
        msg = "No recognizable code files found in repository (only docs/binaries or empty)."
        await ws_manager.broadcast(project_id, {"stage": "failed", "message": msg, "progress": 0})
        return

    # dummy processing — list files and mark completed
    file_count = sum(len(files) for _, _, files in os.walk(extract_dir))
    await ws_manager.broadcast(project_id, {"stage": "processing", "message": f"Extracted {file_count} files", "progress": 80})

    # finalize project
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        proj = res.scalars().first()
        proj.status = ProjectStatus.COMPLETED
        proj.upload_path = extract_dir
        proj.updated_at = datetime.utcnow()
        session.add(proj)
        await session.commit()

    await ws_manager.broadcast(project_id, {"stage": "completed", "message": "Processing completed", "progress": 100})


@router.post("/create", status_code=201)
async def create_project(payload: ProjectCreate, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_user)):
    """
    Create a project record. If payload.github_url is provided, the server will download the GitHub zip.
    Otherwise the client should upload a zip file via /api/projects/{project_id}/upload.
    """
    if payload.github_url:
        parsed = urlparse(payload.github_url)
        if not (parsed.scheme in ("http", "https") and parsed.netloc.lower() in ("github.com", "www.github.com")):
            raise HTTPException(status_code=400, detail="Invalid GitHub URL: must start with https://github.com/")
    async with async_session() as session:
        proj = await create_project_record(session, owner_id=current_user.id, payload=payload)
    # if GitHub URL provided, download immediately in background and trigger processing
    if payload.github_url:
        zip_path, extract_dir = make_project_paths(proj.id, "github_repo.zip")
        # use background task
        async def _bg_download_and_process():
            try:
                await download_github_zip(payload.github_url, zip_path)
                await ws_manager.broadcast(proj.id, {"stage": "upload", "message": "Downloaded GitHub archive", "progress": 10})
                await process_zip_and_extract(proj.id, zip_path, extract_dir)
            except HTTPException as e:
                # explicit HTTPExceptions are forwarded with message
                async with async_session() as session:
                    q = select(Project).where(Project.id == proj.id)
                    res = await session.execute(q)
                    p = res.scalars().first()
                    p.status = ProjectStatus.FAILED
                    p.updated_at = datetime.utcnow()
                    session.add(p)
                    await session.commit()
                await ws_manager.broadcast(proj.id, {"stage": "error", "message": str(e.detail if hasattr(e, 'detail') else str(e)), "progress": 0})
            except Exception as e:
                async with async_session() as session:
                    q = select(Project).where(Project.id == proj.id)
                    res = await session.execute(q)
                    p = res.scalars().first()
                    p.status = ProjectStatus.FAILED
                    p.updated_at = datetime.utcnow()
                    session.add(p)
                    await session.commit()
                await ws_manager.broadcast(proj.id, {"stage": "error", "message": str(e), "progress": 0})

        background_tasks.add_task(_bg_download_and_process)

    return {"project_id": proj.id, "status": proj.status, "message": "Project created"}


@router.post("/{project_id}/upload", status_code=202)
async def upload_zip(project_id: int,background_tasks: BackgroundTasks, file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    # validate owner
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        proj = res.scalars().first()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        # NOTE: model Role is an Enum; compare to Role.ADMIN
        if proj.owner_id != current_user.id and (not (hasattr(current_user, "role") and current_user.role == Role.ADMIN)):
            raise HTTPException(status_code=403, detail="Not authorized")

    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip uploads are accepted in Milestone 1")

    zip_path, extract_dir = make_project_paths(project_id, file.filename)
    # save file
    await ws_manager.broadcast(project_id, {"stage": "upload", "message": f"Receiving upload: {file.filename}", "progress": 5})
    try:
        await save_upload_file(file, zip_path)
    except HTTPException as e:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {str(e)}")

    # spawn background processing task
    background_tasks.add_task(process_zip_and_extract, project_id, zip_path, extract_dir)

    return {"project_id": project_id, "message": "Upload received, processing started"}


@router.get("/mine", response_model=List[dict])
async def list_my_projects(current_user: User = Depends(get_current_user)):
    async with async_session() as session:
        q = select(Project).where(Project.owner_id == current_user.id).order_by(Project.created_at.desc())
        res = await session.execute(q)
        projs = res.scalars().all()
        out = []
        for p in projs:
            out.append({
                "id": p.id,
                "project_name": p.project_name,
                "status": p.status,
                "persona_sde": p.persona_sde,
                "persona_pm": p.persona_pm,
                "created_at": p.created_at,
                "updated_at": p.updated_at
            })
        return out


@router.get("/{project_id}/status")
async def project_status(project_id: int, current_user: User = Depends(get_current_user)):
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        p = res.scalars().first()
        if not p:
            raise HTTPException(status_code=404, detail="Project not found")
        if p.owner_id != current_user.id and (not (hasattr(current_user, "role") and current_user.role == Role.ADMIN)):
            raise HTTPException(status_code=403, detail="Not authorized")
        return {
            "id": p.id,
            "status": p.status,
            "project_name": p.project_name,
            "upload_path": p.upload_path,
            "updated_at": p.updated_at
        }


@router.post("/{project_id}/pause")
async def pause_project(project_id: int, current_user: User = Depends(get_current_user)):
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        p = res.scalars().first()
        if not p:
            raise HTTPException(status_code=404, detail="Project not found")
        if p.owner_id != current_user.id and (not (hasattr(current_user, "role") and current_user.role == Role.ADMIN)):
            raise HTTPException(status_code=403, detail="Not authorized")
        p.status = ProjectStatus.PAUSED
        p.updated_at = datetime.utcnow()
        session.add(p)
        await session.commit()
    await ws_manager.broadcast(project_id, {"stage": "paused", "message": "Processing paused by user", "progress": None})
    return {"message": "paused"}


@router.post("/{project_id}/resume")
async def resume_project(project_id: int, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_user)):
    async with async_session() as session:
        q = select(Project).where(Project.id == project_id)
        res = await session.execute(q)
        p = res.scalars().first()
        if not p:
            raise HTTPException(status_code=404, detail="Project not found")
        if p.owner_id != current_user.id and (not (hasattr(current_user, "role") and current_user.role == Role.ADMIN)):
            raise HTTPException(status_code=403, detail="Not authorized")
        # change state and re-trigger a no-op processing for demo
        p.status = ProjectStatus.PROCESSING
        p.updated_at = datetime.utcnow()
        session.add(p)
        await session.commit()

    # send a progress update and mark completed quickly (for demo)
    async def _resume_stub():
        await ws_manager.broadcast(project_id, {"stage": "resumed", "message": "Resumed", "progress": 50})
        await ws_manager.broadcast(project_id, {"stage": "completed", "message": "Processing completed after resume", "progress": 100})
        async with async_session() as session2:
            q2 = select(Project).where(Project.id == project_id)
            res2 = await session2.execute(q2)
            p2 = res2.scalars().first()
            p2.status = ProjectStatus.COMPLETED
            session2.add(p2)
            await session2.commit()

    background_tasks.add_task(_resume_stub)
    return {"message": "resumed"}
