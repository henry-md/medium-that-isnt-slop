import logging
import os
import time
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from psycopg.errors import ForeignKeyViolation
from starlette.datastructures import Headers

from .api import router
from .auth import trusted
from .chat import CALLBACK_PATHS, chat_scope, logger, principal, validation_detail
from .chat import router as chat_router
from .codex_rpc import shutdown
from .config import secret
from .db import database, db
from .eval_support import router as eval_router
from .fast_chat import router as fast_chat_router
from .google_signin import router as google_router
from .tools import mcp

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
access = logging.getLogger("app.access")
access.setLevel(logging.INFO)
mcp_app = mcp.streamable_http_app()


class AccountAccessLog:
    """Log response headers without reading chat streams or recording raw URLs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(("/api/auth/", "/api/chat/")):
            return await self.app(scope, receive, send)
        started = time.monotonic()
        status = None

        def record(code):
            route = getattr(scope.get("route"), "path", None)
            method = scope["method"]
            access.info(
                "Request method=%s route=%s status=%d ms=%d",
                method
                if method in {"GET", "POST", "OPTIONS", "DELETE", "PUT", "PATCH", "HEAD"}
                else "other",
                route or "unmatched",
                code,
                (time.monotonic() - started) * 1000,
            )

        async def log_start(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                record(status)
            await send(message)

        try:
            await self.app(scope, receive, log_start)
        except Exception:
            if status is None:
                record(500)
            raise


async def _warm_embeddings():
    if os.getenv("EMBED_FAKE") == "1":
        return
    try:
        from .embeddings import load_model

        await anyio.to_thread.run_sync(load_model)
    except Exception:
        logging.exception("embedding warmup failed")


@asynccontextmanager
async def lifespan(app):
    secret()
    context = database()
    await anyio.to_thread.run_sync(context.__enter__)
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_warm_embeddings)
            async with mcp.session_manager.run():
                yield
    finally:
        await shutdown()
        await anyio.to_thread.run_sync(context.__exit__, None, None, None)


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["capacitor://localhost", "ionic://localhost", "http://localhost"],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Outermost: compress article JSON (~20KB → ~0.6KB) for mobile networks.
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(AccountAccessLog)
app.include_router(router)
app.include_router(google_router)
app.include_router(chat_router)
app.include_router(fast_chat_router)
app.include_router(eval_router)


@app.get("/healthz")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return {"ok": True}


@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    if request.url.path == "/api/auth/google":
        return JSONResponse({"detail": "Invalid sign-in request."}, 422)
    if request.url.path not in CALLBACK_PATHS:
        return await request_validation_exception_handler(request, exc)
    detail = validation_detail(exc.errors())
    logger.warning("Chat callback rejected path=%s status=422 reason=%s", request.url.path, detail)
    return JSONResponse({"detail": detail}, 422)


@app.exception_handler(ForeignKeyViolation)
@app.exception_handler(LookupError)
async def missing(request, exc):
    return JSONResponse({"detail": "Record not found"}, 404)


async def protected(scope, receive, send):
    auth = Headers(scope=scope).get("authorization")
    grant = None
    if not trusted(auth):
        grant = await anyio.to_thread.run_sync(principal, auth)
        if not grant:
            response = JSONResponse(
                {"detail": "Unauthorized"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
            return await response(scope, receive, send)
    context = chat_scope.set(grant)
    try:
        await mcp_app(scope, receive, send)
    finally:
        chat_scope.reset(context)


app.mount("/", protected)
