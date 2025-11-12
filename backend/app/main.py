# backend/app/main.py
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .db import init_db
from .auth import oauth2_scheme, get_current_user
from .projects import router as projects_router
from .projects import ws_manager
from .auth import get_user_by_email
from . import models
from .logging_middleware import LoggingMiddleware
import logging
from . import auth
from fastapi import Depends

logger = logging.getLogger("multiagent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

app = FastAPI(title=settings.APP_NAME, version="0.1.0")
app.add_middleware(LoggingMiddleware)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# routers
app.include_router(projects_router)

# auth endpoints - small set
from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel import select
from .schemas import UserCreate, LoginRequest, Token
from .db import async_session
from .auth import get_password_hash, create_access_token, authenticate_user


auth_router = APIRouter(prefix="/api/auth", tags=["auth"])


@auth_router.post("/register", response_model=dict)
async def register(payload: UserCreate):
    async with async_session() as session:
        q = select(models.User).where(models.User.email == payload.email)
        res = await session.execute(q)
        existing = res.scalars().first()
        if existing:
            raise HTTPException(status_code=400, detail="User already exists")
        user = models.User(
            email=payload.email,
            hashed_password=get_password_hash(payload.password),
            full_name=payload.full_name,
            role=payload.role
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return {"id": user.id, "email": user.email}


@auth_router.post("/token", response_model=Token)
async def login_for_access_token(payload: LoginRequest):
    async with async_session() as session:
        user = await authenticate_user(session, payload.email, payload.password)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        access_token = create_access_token({"sub": user.email})
        return {"access_token": access_token, "token_type": "bearer"}


@auth_router.get("/me", response_model=dict)
async def read_users_me(current_user: models.User = Depends(auth.get_current_user)):
    return {"id": current_user.id, "email": current_user.email, "role": current_user.role, "full_name": current_user.full_name}


app.include_router(auth_router)


@app.on_event("startup")
async def on_startup():
    await init_db()
    # ensure upload directory
    import os
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    logger.info("Application startup: DB initialized and upload dir ready")


@app.websocket("/ws/projects/{project_id}")
async def project_ws(websocket: WebSocket, project_id: int):
    """
    WebSocket for project-level progress notifications.
    Connect to ws://.../ws/projects/{project_id}
    """
    await ws_manager.connect(project_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()  # echo or heartbeat
            await websocket.send_text(f"ack: {data}")
    except WebSocketDisconnect:
        await ws_manager.disconnect(project_id, websocket)


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
