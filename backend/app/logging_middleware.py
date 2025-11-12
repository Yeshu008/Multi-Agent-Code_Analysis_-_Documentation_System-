# backend/app/logging_middleware.py
import logging
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("multiagent")


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        logger.info(f"Incoming: {request.method} {request.url}")
        response = await call_next(request)
        logger.info(f"Response: {request.method} {request.url} -> {response.status_code}")
        return response
