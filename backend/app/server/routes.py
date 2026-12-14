"""HTTP + WebSocket API routes for local and opt-in cloud translation.

Endpoints
    GET  /api/health                     liveness + engine overview
    GET  /api/models                     engine list with load state
    POST /api/translate                  single text
    POST /api/translate/subtitles        SRT/VTT -> translated SRT/VTT
    POST /api/subtitles/sessions         store cue set -> session id
    GET  /api/subtitles/sessions/{id}    fetch stored cues (extension)
    WS   /ws/subtitles                   progressive translation stream
    GET  /api/asr                        ASR engines with load state
    POST /api/transcribe                 WAV file -> timestamped transcript
    WS   /ws/transcribe                  live PCM stream -> transcript cues
"""
from __future__ import annotations

import asyncio
import json
import time

import numpy as np
from fastapi import APIRouter, HTTPException, Request, WebSocket
from starlette.websockets import WebSocketDisconnect

from ..asr.audio import AudioFormatError, int16_to_float32, wav_bytes_to_16k_mono
from ..asr.base import AsrNotAvailableError, AsrError
from ..asr.stream import AsrStreamSession, BoundedQueue
from ..core.config import AppConfig
from ..subtitles import (SubtitleParseError, SubtitleTranslationService,
                         detect_format, parse, write)
from ..subtitles.cache import engine_cache_namespace
from .registry import maybe_unload
from .cloud import resolve_engine
from .sessions import SessionStore

router = APIRouter()

API_VERSION = "1.1.0"


# --------------------------------------------------------------------------- #
# helpers                                                                      #
# --------------------------------------------------------------------------- #
def _get_engine_or_400(request: Request, name: str | None):
    try:
        return resolve_engine(request, name)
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
    cache_namespace = engine_cache_namespace(engine)
    cached = (state.service_cache.get(cache_key_text, src, tgt,
                                       cache_namespace)
              if state.service_cache is not None else None)
    if cached is not None:
        out, was_cached = cached, True
    else:
        out = await asyncio.to_thread(engine.translate, text, src, tgt)
        if state.service_cache is not None:
            state.service_cache.put(cache_key_text, src, tgt, out,
                                     cache_namespace)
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
        engine = resolve_engine(websocket, msg.get("engine") or None)
        engine.load()
        service = SubtitleTranslationService(
            engine, cache=app_state.service_cache)
        src = str(msg.get("source_lang") or cfg.source_language)
        tgt = str(msg.get("target_lang") or cfg.target_language)

        groups, texts = service.prepare(cues)
        await websocket.send_json(
            {"type": "progress", "done": 0, "total": len(groups)})

        translations = []
        for batch in service.batches(texts):
            translations.extend(await asyncio.to_thread(service.translate_groups,
                                                         batch, src, tgt))
            await websocket.send_json(
                {"type": "progress", "done": len(translations), "total": len(groups)})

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
# audio mode (Phase 5): ASR engines                                            #
# --------------------------------------------------------------------------- #
@router.get("/api/asr")
def asr_engines(request: Request):
    return {"default_engine": request.app.state.config.asr.engine,
            "engines": request.app.state.asr_registry.list_info()}


async def _read_transcribe_payload(request: Request):
    """Accept multipart (file=WAV, asr?, translate?, engine?) or JSON
    {wav_base64, asr?, translate?, engine?}."""
    cfg: AppConfig = request.app.state.config
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            raise HTTPException(400, "Multipart upload needs a 'file' field.")
        raw = await upload.read()
        asr_name = str(form.get("asr") or "") or None
        translate = _parse_bool(form.get("translate"))
        engine_name = str(form.get("engine") or "") or None
        return raw, asr_name, translate, engine_name
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Expected a multipart 'file' upload or JSON "
                                "{wav_base64, asr?, translate?, engine?}."
                                ) from exc
    import base64
    b64 = str(body.get("wav_base64", ""))
    if not b64:
        raise HTTPException(400, "'wav_base64' must not be empty.")
    try:
        raw = base64.b64decode(b64)
    except Exception as exc:
        raise HTTPException(400, "'wav_base64' is not valid base64.") from exc
    asr_name = str(body.get("asr") or "") or None
    translate = _parse_bool(body.get("translate"))
    engine_name = str(body.get("engine") or "") or None
    return raw, asr_name, translate, engine_name


def _parse_bool(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


async def _load_asr_or_503(request: Request, asr_name):
    try:
        engine = request.app.state.asr_registry.get(asr_name)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    try:
        await asyncio.to_thread(engine.load)
    except Exception as exc:  # human-readable fix hints ride on AsrError
        raise HTTPException(503, detail=f"ASR load failed: {exc}") from exc
    return engine


@router.post("/api/transcribe")
async def transcribe(request: Request):
    """Transcribe a WAV file (any rate/channels) with correct timestamps.

    With ``translate`` set, each segment also carries a Persian translation
    produced by the selected (or default) translation engine.
    """
    raw, asr_name, translate, engine_name = await _read_transcribe_payload(request)
    cfg: AppConfig = request.app.state.config
    cap = cfg.asr.max_audio_mb * 1024 * 1024
    if len(raw) > cap:
        raise HTTPException(413, f"Audio upload exceeds the {cfg.asr.max_audio_mb} MB limit.")
    try:
        samples = wav_bytes_to_16k_mono(raw)
    except AudioFormatError as exc:
        raise HTTPException(422, f"Audio error: {exc}") from exc

    asr_engine = await _load_asr_or_503(request, asr_name)
    segments = await asyncio.to_thread(
        asr_engine.transcribe, samples.tolist(), 16_000, 0.0)

    translation_engine = None
    if translate:
        translation_engine = _get_engine_or_400(request, engine_name)
        _load_engine_or_503(translation_engine)

    out = []
    for seg in segments:
        item = seg.as_dict()
        if translate and seg.text.strip():
            cached = (request.app.state.service_cache
                      .get(seg.text, cfg.source_language, cfg.target_language,
                           engine_cache_namespace(translation_engine))
                      if request.app.state.service_cache is not None else None)
            if cached is not None:
                item["translation"] = cached
            else:
                tr = await asyncio.to_thread(
                    translation_engine.translate, seg.text,
                    cfg.source_language, cfg.target_language)
                if request.app.state.service_cache is not None:
                    request.app.state.service_cache.put(
                        seg.text, cfg.source_language, cfg.target_language, tr,
                        engine_cache_namespace(translation_engine))
                item["translation"] = tr
        out.append(item)

    duration = len(samples) / 16_000.0
    return {"engine": asr_engine.name, "duration": round(duration, 3),
            "count": len(out), "segments": out,
            "translate": bool(translate)}


@router.websocket("/ws/transcribe")
async def ws_transcribe(websocket: WebSocket):
    """Live audio streaming: PCM frames in, timestamped cues out.

    Protocol
        C->S text   {"type":"start", "asr"?, "sample_rate"?, "channels"?,
                     "translate"?, "engine"?, "source_lang"?, "target_lang"?}
        C->S binary int16 little-endian interleaved PCM at the declared rate
        S->C text   {"type":"started", ...} then
                    {"type":"segment", start, end, text[, translation]} per
                    recognized speech run, and
                    {"type":"backpressure", "dropped": N} whenever input
                    frames were dropped to keep memory bounded.
        C->S text   {"type":"stop"} (or disconnect) ->
                    {"type":"done", segments, chunks, audio_seconds}
    """
    await websocket.accept()
    app_state = websocket.app.state
    cfg: AppConfig = app_state.config

    try:
        hello = json.loads(await websocket.receive_text())
    except WebSocketDisconnect:
        return
    except Exception as exc:
        await _ws_send(websocket, {"type": "error", "detail": str(exc)})
        await _ws_close(websocket)
        return
    if hello.get("type") != "start":
        await _ws_send(websocket, {"type": "error",
                                   "detail": "First message must be "
                                             "{\"type\":\"start\"}."})
        await _ws_close(websocket)
        return

    try:
        asr_engine = app_state.asr_registry.get(str(hello.get("asr") or ""))
    except ValueError as exc:
        await _ws_send(websocket, {"type": "error", "detail": str(exc)})
        await _ws_close(websocket)
        return
    try:
        await asyncio.to_thread(asr_engine.load)
    except Exception as exc:
        await _ws_send(websocket, {"type": "error",
                                   "detail": f"ASR load failed: {exc}"})
        await _ws_close(websocket)
        return

    sample_rate = int(hello.get("sample_rate") or 16_000)
    channels = int(hello.get("channels") or 1)
    if sample_rate < 4_000 or sample_rate > 384_000 or channels not in (1, 2):
        await _ws_send(websocket,
                       {"type": "error",
                        "detail": f"unsupported sample_rate/channels "
                                  f"({sample_rate}/{channels})."})
        await _ws_close(websocket)
        return

    translate = bool(hello.get("translate"))
    engine_name = hello.get("engine") or None
    translation_engine = None
    if translate:
        try:
            translation_engine = resolve_engine(websocket, engine_name)
            await asyncio.to_thread(translation_engine.load)
        except Exception as exc:
            await _ws_send(websocket, {"type": "error",
                                       "detail": f"Translation engine "
                                                 f"unavailable: {exc}"})
            await _ws_close(websocket)
            return

    session = AsrStreamSession(asr_engine,
                               max_chunk_seconds=cfg.asr.max_chunk_seconds)
    frames = BoundedQueue(maxsize=cfg.asr.queue_frames)

    await _ws_send(websocket, {
        "type": "started",
        "asr": asr_engine.name,
        "translate": translate,
        "sample_rate": sample_rate,
        "channels": channels,
        "queue_frames": frames.maxsize,
    })

    src = str(hello.get("source_lang") or cfg.source_language)
    tgt = str(hello.get("target_lang") or cfg.target_language)

    async def _emit_segment(seg) -> None:
        item = seg.as_dict()
        if translate and seg.text.strip():
            cache = app_state.service_cache
            namespace = engine_cache_namespace(translation_engine)
            cached = (cache.get(seg.text, src, tgt, namespace)
                     if cache is not None else None)
            if cached is not None:
                item["translation"] = cached
            else:
                tr = await asyncio.to_thread(
                    translation_engine.translate, seg.text, src, tgt)
                if cache is not None:
                    cache.put(seg.text, src, tgt, tr, namespace)
                item["translation"] = tr
        await _ws_send(websocket, {"type": "segment", **item})

    async def _process_closed_chunks(chunks) -> int:
        emitted = 0
        for audio, start, end in chunks:
            segments = await session.transcribe_chunk(audio, start, end)
            for seg in segments:
                await _emit_segment(seg)
                emitted += 1
        return emitted

    emitted_total = 0
    dropped_total = 0

    async def receiver() -> None:
        """Read frames off the socket into the bounded queue; never blocks
        on transcription, so a slow ASR backend can never stall intake."""
        nonlocal dropped_total
        try:
            while True:
                message = await websocket.receive()
                mtype = message.get("type")
                if mtype == "websocket.disconnect":
                    break
                text = message.get("text")
                if text is not None:
                    try:
                        control = json.loads(text)
                    except json.JSONDecodeError:
                        continue  # tolerate malformed control frames
                    if control.get("type") == "stop":
                        break
                    continue
                raw = message.get("bytes")
                if raw is None:
                    continue
                if len(raw) < 2 or len(raw) % 2:
                    continue  # odd/partial PCM frames: ignored, not fatal
                accepted = frames.put_nowait(
                    ("pcm", np.frombuffer(raw, dtype=np.int16)))
                if not accepted:
                    dropped_total = frames.dropped
                    frames.put_nowait(("bp", dropped_total))
        except WebSocketDisconnect:
            pass
        finally:
            frames.put_nowait(("stop", None))

    async def processor() -> None:
        """Drain the bounded queue: VAD-chunk, transcribe, emit. Single
        writer to the socket keeps messages ordered."""
        nonlocal emitted_total, dropped_total
        while True:
            kind, payload = await frames.get()
            if kind == "stop":
                break
            if kind == "bp":
                dropped_total = payload
                await _ws_send(websocket, {"type": "backpressure",
                                           "dropped": payload})
                continue
            chunks = session.feed_pcm(int16_to_float32(payload), sample_rate, channels)
            emitted_total += await _process_closed_chunks(chunks)

        # Final flush: close the open chunk (if any), transcribe the tail.
        try:
            tail_chunks = session.flush()
            emitted_total += await _process_closed_chunks(tail_chunks)
        except Exception as exc:
            await _ws_send(websocket, {"type": "error", "detail": str(exc)})

        await _ws_send(websocket, {
            "type": "done",
            "segments": emitted_total,
            "chunks": session.transcribed_chunks,
            "audio_seconds": round(session.total_samples / 16_000.0, 3),
            "dropped_frames": dropped_total,
        })

    try:
        await asyncio.gather(receiver(), processor())
    except Exception as exc:  # never leak a raw traceback to the client
        await _ws_send(websocket, {"type": "error", "detail": str(exc)})
    await _ws_close(websocket)


async def _ws_send(websocket: WebSocket, payload: dict) -> None:
    try:
        await websocket.send_json(payload)
    except Exception:
        pass


async def _ws_close(websocket: WebSocket) -> None:
    try:
        await websocket.close()
    except Exception:
        pass
