"""HTTP + WebSocket API routes (all local-only, no cloud calls).

Endpoints
    GET  /api/health                     liveness + engine overview
    GET  /api/models                     engine list with load state
    POST /api/translate                  single text
    POST /api/translate/subtitles        SRT/VTT -> translated SRT/VTT
    POST /api/subtitles/sessions         store cue set -> session id
    GET  /api/subtitles/sessions/{id}    fetch stored cues (extension)
    WS   /ws/subtitles                   progressive translation stream
    POST /api/transcribe                 voice mode (implemented in Phase 5)
"""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, HTTPException, Request, WebSocket
from starlette.websockets import WebSocketDisconnect

from ..core.config import AppConfig
from ..subtitles import (SubtitleParseError, SubtitleTranslationService,
                         detect_format, parse, write)
from .registry import maybe_unload
from .sessions import SessionStore

router = APIRouter()

API_VERSION = "1.0.0"


# --------------------------------------------------------------------------- #
# helpers                                                                      #
# --------------------------------------------------------------------------- #
def _get_engine_or_400(request: Request, name: str | None):
    try:
        return request.app.state.registry.get(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _load_engine_or_503(engine):
    try:
        engine.load()
    except Exception as exc:  # engine errors carry human-readable fix hints
        raise HTTPException(status_code=503,
                            detail=f"Engine load failed: {exc}") from exc


async def _read_subtitle_payload(request: Request):
    """Accept JSON {content, format, engine?} or multipart 'file' upload."""
    cfg: AppConfig = request.app.state.config
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            raise HTTPException(400, "Multipart upload needs a 'file' field.")
        raw = await upload.read()
        if len(raw) > cfg.server.max_body_bytes:
            raise HTTPException(413, "Subtitle file exceeds the size limit.")
        content = raw.decode("utf-8", "replace")
        fmt = str(form.get("format") or "auto")
        engine = form.get("engine") or None
        src = str(form.get("source_lang") or cfg.source_language)
        tgt = str(form.get("target_lang") or cfg.target_language)
        return content, fmt, engine, src, tgt
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Expected JSON {content, format, engine?} "
                                "or a multipart 'file' upload.") from exc
    content = str(body.get("content", ""))
    if len(content.encode("utf-8")) > cfg.server.max_body_bytes:
        raise HTTPException(413, "Subtitle content exceeds the size limit.")
    return (content, str(body.get("format", "auto")),
            body.get("engine") or None,
            str(body.get("source_lang") or cfg.source_language),
            str(body.get("target_lang") or cfg.target_language))


# --------------------------------------------------------------------------- #
# health + models                                                              #
# --------------------------------------------------------------------------- #
@router.get("/api/health")
def health(request: Request):
    cfg: AppConfig = request.app.state.config
    return {
        "status": "ok",
        "version": API_VERSION,
        "default_engine": cfg.default_engine,
        "engines": [e["name"] for e in request.app.state.registry.list_info()],
    }


# Alias without the /api prefix: some health-checkers (curl, Docker
# healthcheck, uptime probes) probe plain /health. Same payload, harmless.
@router.get("/health", include_in_schema=False)
def health_alias(request: Request):
    return health(request)


@router.get("/api/models")
def models(request: Request):
    return {
        "default_engine": request.app.state.config.default_engine,
        "engines": request.app.state.registry.list_info(),
    }


# --------------------------------------------------------------------------- #
# translation                                                                  #
# --------------------------------------------------------------------------- #
@router.post("/api/translate")
async def translate_text(request: Request):
    cfg: AppConfig = request.app.state.config
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Expected JSON "
                                "{text, source_lang?, target_lang?, engine?}."
                                ) from exc
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "'text' must not be empty.")
    engine_name = body.get("engine") or None
    src = str(body.get("source_lang") or cfg.source_language)
    tgt = str(body.get("target_lang") or cfg.target_language)

    engine = _get_engine_or_400(request, engine_name)
    _load_engine_or_503(engine)

    state = request.app.state
    cache_key_text = " ".join(text.split())

    t0 = time.perf_counter()
    cached = (state.service_cache.get(cache_key_text, src, tgt)
              if state.service_cache is not None else None)
    if cached is not None:
        out, was_cached = cached, True
    else:
        out = await asyncio.to_thread(engine.translate, text, src, tgt)
        if state.service_cache is not None:
            state.service_cache.put(cache_key_text, src, tgt, out)
        was_cached = False
    return {"translation": out, "engine": engine.name,
            "cached": was_cached,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}


@router.post("/api/translate/subtitles")
async def translate_subtitles(request: Request):
    cfg: AppConfig = request.app.state.config
    content, fmt, engine_name, src, tgt = await _read_subtitle_payload(request)
    if not content.strip():
        raise HTTPException(400, "No subtitle content received.")

    try:
        cues = parse(content, fmt)
    except SubtitleParseError as exc:
        raise HTTPException(422, f"Subtitle parse error: {exc}") from exc

    engine = _get_engine_or_400(request, engine_name)
    _load_engine_or_503(engine)

    service = SubtitleTranslationService(engine,
                                        cache=request.app.state.service_cache)
    cues, stats = await asyncio.to_thread(service.translate_cues, cues,
                                          src, tgt)
    maybe_unload(engine, cfg)

    out_fmt = fmt if fmt in ("srt", "vtt") else detect_format(content)
    return {
        "format": out_fmt,
        "content": write(cues, out_fmt),
        "cues": [c.as_dict() for c in cues],
        "stats": stats,
        "engine": engine.name,
    }


# --------------------------------------------------------------------------- #
# sessions (extension fetches cues by id)                                      #
# --------------------------------------------------------------------------- #
@router.post("/api/subtitles/sessions")
async def create_session(request: Request):
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Expected JSON {content, format}.") from exc
    content = str(body.get("content", ""))
    fmt = str(body.get("format", "auto"))
    if not content.strip():
        raise HTTPException(400, "'content' must not be empty.")
    try:
        cues = parse(content, fmt)
    except SubtitleParseError as exc:
        raise HTTPException(422, f"Subtitle parse error: {exc}") from exc
    store: SessionStore = request.app.state.sessions
    session_id = await asyncio.to_thread(store.add, cues)
    return {"session_id": session_id, "count": len(cues), "format": fmt}


@router.get("/api/subtitles/sessions/{session_id}")
def get_session(request: Request, session_id: str):
    store: SessionStore = request.app.state.sessions
    cues = store.get(session_id)
    if cues is None:
        raise HTTPException(404, "Unknown or expired subtitle session.")
    return {"session_id": session_id, "count": len(cues),
            "cues": [c.as_dict() for c in cues]}


# --------------------------------------------------------------------------- #
# WebSocket: progressive subtitle translation                                   #
# --------------------------------------------------------------------------- #
@router.websocket("/ws/subtitles")
async def ws_subtitles(websocket: WebSocket):
    await websocket.accept()
    try:
        msg = json.loads(await websocket.receive_text())
    except WebSocketDisconnect:
        return
    except Exception as exc:
        await websocket.send_json({"type": "error", "detail": str(exc)})
        await websocket.close()
        return

    app_state = websocket.app.state
    cfg: AppConfig = app_state.config

    try:
        # Path 1: replay an existing session (no translation needed)
        if "session_id" in msg:
            cues = app_state.sessions.get(str(msg["session_id"]))
            if cues is None:
                await websocket.send_json(
                    {"type": "error",
                     "detail": "Unknown or expired subtitle session."})
                await websocket.close()
                return
            await websocket.send_json(
                {"type": "cues", "cues": [c.as_dict() for c in cues]})
            await websocket.send_json({"type": "done", "count": len(cues)})
            return

        # Path 2: translate subtitle content with live progress
        content = str(msg.get("content", ""))
        fmt = str(msg.get("format", "auto"))
        if not content.strip():
            await websocket.send_json(
                {"type": "error", "detail": "No subtitle content received."})
            await websocket.close()
            return
        cues = parse(content, fmt)
        engine = app_state.registry.get(msg.get("engine") or None)
        engine.load()
        service = SubtitleTranslationService(
            engine, cache=app_state.service_cache)
        src = str(msg.get("source_lang") or cfg.source_language)
        tgt = str(msg.get("target_lang") or cfg.target_language)

        groups, texts = service.prepare(cues)
        await websocket.send_json(
            {"type": "progress", "done": 0, "total": len(groups)})

        translations = []
        for k, group_text in enumerate(texts):
            tr = await asyncio.to_thread(service.translate_one, group_text,
                                         src, tgt)
            translations.append(tr)
            await websocket.send_json(
                {"type": "progress", "done": k + 1, "total": len(groups)})

        out = service.assemble(cues, groups, translations)
        session_id = app_state.sessions.add(out)
        await websocket.send_json(
            {"type": "cues", "cues": [c.as_dict() for c in out]})
        await websocket.send_json({"type": "done", "count": len(out),
                                   "session_id": session_id})
        maybe_unload(engine, cfg)
    except ValueError as exc:
        await websocket.send_json({"type": "error", "detail": str(exc)})
    except SubtitleParseError as exc:
        await websocket.send_json({"type": "error", "detail": str(exc)})
    except WebSocketDisconnect:
        return
    except Exception as exc:  # never leak a raw traceback to the client
        await websocket.send_json({"type": "error", "detail": str(exc)})
    try:
        await websocket.close()
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# voice mode (real implementation lands in Phase 5)                             #
# --------------------------------------------------------------------------- #
@router.post("/api/transcribe")
async def transcribe(request: Request):
    raise HTTPException(501, "Voice mode is not active in this build; "
                             "it arrives in Phase 5.")
