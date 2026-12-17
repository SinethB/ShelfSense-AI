"""ShelfSense AI - FastAPI application (modular monolith)."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text

from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, get_logger, request_id_var

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)
log = get_logger("shelfsense")


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("startup", env=settings.app_env, auth_mode=settings.auth_mode, llm=settings.llm_enabled)
    yield
    get_engine().dispose()


app = FastAPI(
    title="ShelfSense AI API",
    version="1.0.0",
    description="Inventory decision intelligence for small and medium retailers.",
    lifespan=lifespan,
    docs_url="/docs" if settings.app_env != "production" else None,
    openapi_url="/openapi.json" if settings.app_env != "production" else None,
    redoc_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Business-Id", "X-Request-Id"],
    max_age=600,
)
register_error_handlers(app)


@app.middleware("http")
async def request_context(request: Request, call_next) -> Response:
    rid = request.headers.get("X-Request-Id")
    rid = rid if rid and len(rid) <= 64 and rid.replace("-", "").isalnum() else uuid.uuid4().hex
    token = request_id_var.set(rid)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(token)
    elapsed = (time.perf_counter() - start) * 1000
    response.headers["X-Request-Id"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = response.headers.get("Cache-Control", "no-store")
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    if request.url.path != "/health":
        log.info("request", method=request.method, path=request.url.path, status=response.status_code, ms=round(elapsed, 1), request_id=rid)
    return response


@app.get("/health", tags=["ops"])
def health() -> dict:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


app.include_router(api_router)
