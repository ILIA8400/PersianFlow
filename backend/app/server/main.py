"""FastAPI application factory (local-only server, Phase 3)."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..core.config import AppConfig, load_config
from ..asr.registry import AsrEngineRegistry
from ..subtitles import CacheStack, TranslationCache, build_cache_stack
from .registry import EngineRegistry
from .routes import API_VERSION, router
from .sessions import SessionStore
from .cloud import router as cloud_router
from ..core.errors import EngineError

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
    app.state.asr_registry = AsrEngineRegistry(config)
    app.state.sessions = SessionStore(
        max_sessions=config.server.max_sessions,
        ttl_s=config.server.session_ttl_seconds,
    )
    # Phase 6: optionally back the in-memory LRU with a persistent SQLite
    # store (config.cache.enabled). Without it this stays the Phase 3 LRU,
    # so default behavior is unchanged. Routes only ever touch
    # service_cache, so the stack is installed in its place.
    memory_cache, persistent_cache = build_cache_stack(
        sqlite_path=(config.cache.sqlite_path if config.cache.enabled else None),
        max_entries=config.cache.max_entries,
        memory_entries=8192,
    )
    app.state.service_cache = (CacheStack(memory_cache, persistent_cache)
                               if persistent_cache is not None
                               else memory_cache)
    app.state.persistent_cache = persistent_cache

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_CORS_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def limit_request_body(request: Request, call_next):
        """Reject oversized requests early (upload safety).

        The global cap covers the largest legitimate body (Phase 5 WAV
        uploads); the text/subtitle routes still enforce their own smaller
        2 MB caps after the request is read.
        """
        audio_cap = config.asr.max_audio_mb * 1024 * 1024
        hard_cap = max(config.server.max_body_bytes, audio_cap)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > hard_cap:
                    return JSONResponse(
                        {"detail": "Request body too large."},
                        status_code=413)
            except ValueError:
                pass
        return await call_next(request)

    @app.exception_handler(EngineError)
    async def engine_error(request, exc):
        return JSONResponse({'detail': str(exc)}, status_code=502)

    app.include_router(cloud_router)
    app.include_router(router)
    return app


# Module-level app so `uvicorn app.server.main:app` works out of the box.
app = create_app()
