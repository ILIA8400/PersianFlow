"""FastAPI application factory (local-only server, Phase 3)."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..core.config import AppConfig, load_config
from ..subtitles import TranslationCache
from .registry import EngineRegistry
from .routes import API_VERSION, router
from .sessions import SessionStore

# CORS: only Chrome extensions and local dev pages may call this server.
_CORS_ORIGIN_REGEX = (
    r"^(chrome-extension://[a-zA-Z0-9]{32}"
    r"|https?://(localhost|127\.0\.0\.1)(:\d+)?)$"
)


def create_app(config: AppConfig | None = None) -> FastAPI:
    config = config or load_config()

    app = FastAPI(
        title="PersianFlow",
        version=API_VERSION,
        summary="Local English->Persian subtitle translation server",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.config = config
    app.state.registry = EngineRegistry(config)
    app.state.sessions = SessionStore(
        max_sessions=config.server.max_sessions,
        ttl_s=config.server.session_ttl_seconds,
    )
    app.state.service_cache = TranslationCache(max_entries=8192)

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_CORS_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def limit_request_body(request: Request, call_next):
        """Reject oversized requests early (upload safety)."""
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > config.server.max_body_bytes:
                    return JSONResponse(
                        {"detail": "Request body too large."},
                        status_code=413)
            except ValueError:
                pass
        return await call_next(request)

    app.include_router(router)
    return app


# Module-level app so `uvicorn app.server.main:app` works out of the box.
app = create_app()
