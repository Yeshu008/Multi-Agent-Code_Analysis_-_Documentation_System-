# backend/app/ws_manager.py
from fastapi import WebSocket
from typing import Dict, List
import asyncio


class WebSocketManager:
    def __init__(self):
        # project_id -> list[WebSocket]
        self.connections: Dict[int, List[WebSocket]] = {}
        self.lock = asyncio.Lock()

    async def connect(self, project_id: int, websocket: WebSocket):
        await websocket.accept()
        async with self.lock:
            self.connections.setdefault(project_id, []).append(websocket)

    async def disconnect(self, project_id: int, websocket: WebSocket):
        async with self.lock:
            conns = self.connections.get(project_id, [])
            if websocket in conns:
                conns.remove(websocket)

    async def broadcast(self, project_id: int, message: dict):
        # send message to all connections for project_id
        async with self.lock:
            conns = list(self.connections.get(project_id, []))
        for ws in conns:
            try:
                await ws.send_json(message)
            except Exception:
                await self.disconnect(project_id, ws)


ws_manager = WebSocketManager()
