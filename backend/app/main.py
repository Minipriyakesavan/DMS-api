from __future__ import annotations
import uuid
import time
import logging

import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import init_db
from app.core.exceptions import DMSException, dms_exception_handler

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.BoundLogger,
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
)

logger = structlog.get_logger()


def create_application() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Enterprise Document Management System with AI-powered RAG",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_exception_handler(DMSException, dms_exception_handler)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.monotonic()
        response = await call_next(request)
        duration_ms = int((time.monotonic() - start) * 1000)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=duration_ms,
            request_id=request_id,
        )
        return response

    # Routers
    from app.api.v1 import auth, users, roles, collections, documents, search, query, audit, admin
    app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
    app.include_router(users.router, prefix="/api/v1/users", tags=["users"])
    app.include_router(roles.router, prefix="/api/v1/roles", tags=["roles"])
    app.include_router(collections.router, prefix="/api/v1/collections", tags=["collections"])
    app.include_router(documents.router, prefix="/api/v1/documents", tags=["documents"])
    app.include_router(search.router, prefix="/api/v1/search", tags=["search"])
    app.include_router(query.router, prefix="/api/v1/query", tags=["query"])
    app.include_router(audit.router, prefix="/api/v1/audit", tags=["audit"])
    app.include_router(admin.router, prefix="/api/v1/admin", tags=["admin"])

    @app.on_event("startup")
    async def on_startup():
        if not settings.is_production:
            await init_db()
        # Pre-warm the reranker model so the first query doesn't pay the 2-5 min load cost
        import asyncio
        from app.api.v1.query import _reranker
        loop = asyncio.get_event_loop()
        loop.run_in_executor(None, _reranker._get_model)
        logger.info("startup", app=settings.app_name, env=settings.app_env)

    @app.get("/health", tags=["system"])
    async def health_check():
        return {"status": "healthy", "version": "1.0.0", "env": settings.app_env}

    @app.exception_handler(404)
    async def not_found_handler(request: Request, exc):
        return JSONResponse(
            status_code=404,
            content={"type": "about:blank", "title": "Not Found", "status": 404,
                     "detail": str(exc.detail) if hasattr(exc, "detail") else "Not Found"},
        )

    @app.exception_handler(500)
    async def server_error_handler(request: Request, exc):
        logger.error("unhandled_error", error=str(exc), path=request.url.path)
        return JSONResponse(
            status_code=500,
            content={"type": "about:blank", "title": "Internal Server Error",
                     "status": 500, "detail": "An unexpected error occurred"},
        )

    return app


app = create_application()