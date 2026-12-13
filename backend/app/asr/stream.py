"""Streaming audio sessions: VAD gating, bounded buffers, backpressure.

This is the heart of Phase 5's "no unbounded memory growth" guarantee:

* The session keeps at most one open speech chunk (<= ``max_chunk_seconds``)
  plus a small pre-roll ring — memory is O(max_chunk) regardless of how
  long playback runs.
* Chunks close on VAD silence hangover or when they hit the duration cap,
  and each closed chunk is transcribed immediately, so memory is released.
* Delivery backpressure uses :class:`BoundedQueue`: a full queue drops the
  oldest item, counts the drop, and lets the caller inform the client —
  a slow consumer can never grow the queue (or the process) without limit.

The always-available VAD is the energy detector (RMS + hangover) from
``mock_engine.energy_vad_segments``; Silero VAD is used automatically
inside faster-whisper when the whisper engine is selected (vad_filter=True).
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import List, Optional, Tuple

import numpy as np

from .audio import PCM_SAMPLE_RATE, rms, to_16k_mono
from .base import AsrEngine, AsrSegment


class BoundedQueue:
    """Asyncio queue with drop-oldest overflow (the backpressure policy).

    ``put_nowait`` never blocks: when full, the oldest item is evicted and
    ``dropped`` is incremented so callers can warn / terminate the client.
    """

    def __init__(self, maxsize: int = 32) -> None:
        self._q: asyncio.Queue = asyncio.Queue(maxsize=max(1, maxsize))
        self.dropped = 0

    def put_nowait(self, item) -> bool:
        """Enqueue ``item``; evict the oldest entry when full.

        Returns False when the queue was full (item accepted, oldest dropped).
        """
        overflow = self._q.full()
        while self._q.full():
            try:
                self._q.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:  # pragma: no cover - race safety
                break
        self._q.put_nowait(item)
        return not overflow

    async def get(self):
        return await self._q.get()

    def get_nowait(self):
        return self._q.get_nowait()

    @property
    def maxsize(self) -> int:
        return self._q.maxsize

    @property
    def qsize(self) -> int:
        return self._q.qsize()


class VADChunker:
    """Splits a live 16 kHz mono stream into closed speech chunks.

    The energy VAD runs per-frame (RMS threshold + hangover). Speech chunks
    open with a pre-roll of recent audio and close on hangover silence or
    the duration cap. Memory: one chunk + the pre-roll ring, never more.
    """

    def __init__(self, max_chunk_seconds: float = 12.0,
                 preroll_seconds: float = 0.2,
                 threshold: float = 0.02,
                 frame_ms: int = 30,
                 hangover_ms: int = 360) -> None:
        self.max_chunk = max(0.5, float(max_chunk_seconds))
        self.preroll = max(0.0, float(preroll_seconds))
        self.threshold = float(threshold)
        self.frame_ms = int(frame_ms)
        self.hangover_ms = int(hangover_ms)

        self._preroll_buf: deque[np.ndarray] = deque()
        self._preroll_samples = 0
        self._chunk_parts: List[np.ndarray] = []
        self._chunk_samples = 0
        self._chunk_start: Optional[float] = None   # absolute seconds
        self._samples_seen = 0                      # total samples fed
        self._last_voice_offset = 0.0                # samples-seen at last voice
        self._frame_acc: List[np.ndarray] = []
        self._frame_samples = 0
        # End offset (in samples) of the last processed frame: unlike
        # _samples_seen this never runs ahead of processed audio, so frame
        # boundaries and hangover timing stay exact even when one feed()
        # call carries several frames.
        self._cursor = 0

    # -- lifecycle helpers ------------------------------------------------ #
    @property
    def has_open_chunk(self) -> bool:
        return self._chunk_start is not None

    def _append_preroll(self, samples: np.ndarray) -> None:
        if self.preroll == 0:
            return
        self._preroll_buf.append(samples)
        self._preroll_samples += len(samples)
        cap = int(self.preroll * PCM_SAMPLE_RATE)
        while self._preroll_samples > cap and self._preroll_buf:
            removed = self._preroll_buf.popleft()
            self._preroll_samples -= len(removed)

    def _time(self, sample_offset: int) -> float:
        return sample_offset / PCM_SAMPLE_RATE

    # -- feeding ---------------------------------------------------------- #
    def feed(self, samples: np.ndarray) -> List[Tuple[np.ndarray, float, float]]:
        """Feed new 16 kHz mono samples.

        Returns zero or more closed chunks as ``(audio, start_s, end_s)``
        where start/end are absolute stream times in seconds.
        """
        out: List[Tuple[np.ndarray, float, float]] = []
        self._samples_seen += len(samples)
        self._frame_acc.append(samples)
        self._frame_samples += len(samples)
        frame_len = int(PCM_SAMPLE_RATE * self.frame_ms / 1000)

        # Process complete frames only; leftover samples stay buffered.
        while self._frame_samples >= frame_len:
            frame = self._concat_frames(frame_len)
            self._process_frame(frame, out)
        return out

    def _concat_frames(self, frame_len: int) -> np.ndarray:
        parts: List[np.ndarray] = []
        remaining = frame_len
        while remaining > 0:
            head = self._frame_acc[0]
            if len(head) <= remaining:
                parts.append(head)
                remaining -= len(head)
                self._frame_acc.pop(0)
            else:
                parts.append(head[:remaining])
                self._frame_acc[0] = head[remaining:]
                remaining = 0
        self._frame_samples -= frame_len
        return np.concatenate(parts) if parts else np.empty(0, np.float32)

    def _process_frame(self, frame: np.ndarray,
                       out: List[Tuple[np.ndarray, float, float]]) -> None:
        voice = rms(frame) > self.threshold
        self._cursor += len(frame)
        frame_end = self._cursor

        if self._chunk_start is None:
            if voice:
                # Speech onset: open a chunk seeded with the pre-roll.
                preroll_audio = self._drain_preroll()
                chunk_len = len(preroll_audio) + len(frame)
                # chunk_start = this frame's end minus the chunk's samples,
                # clamped at 0 (the pre-roll can precede stream start).
                self._chunk_start = max(0.0, self._time(
                    self._cursor - chunk_len))
                self._chunk_parts = [preroll_audio, np.asarray(frame)]
                self._chunk_samples = chunk_len
                self._last_voice_offset = frame_end
            else:
                self._append_preroll(frame)
            return

        # Chunk open.
        self._chunk_parts.append(np.asarray(frame))
        self._chunk_samples += len(frame)
        if voice:
            self._last_voice_offset = frame_end

        silence_run = frame_end - self._last_voice_offset
        silence_limit = self.hangover_ms / 1000.0 * PCM_SAMPLE_RATE
        hit_cap = self._chunk_samples >= self.max_chunk * PCM_SAMPLE_RATE
        if silence_run >= silence_limit or hit_cap:
            end = self._time(self._last_voice_offset)
            audio = np.concatenate(self._chunk_parts)
            out.append((audio, float(self._chunk_start), end))
            self._chunk_start = None
            self._chunk_parts = []
            self._chunk_samples = 0
            self._preroll_buf.clear()
            self._preroll_samples = 0

    def _drain_preroll(self) -> np.ndarray:
        if not self._preroll_buf:
            return np.empty(0, np.float32)
        joined = np.concatenate(list(self._preroll_buf))
        self._preroll_buf.clear()
        self._preroll_samples = 0
        return joined

    def flush(self) -> List[Tuple[np.ndarray, float, float]]:
        """Close any open chunk at the end of the stream."""
        out: List[Tuple[np.ndarray, float, float]] = []
        if self._chunk_start is not None:
            # Include trailing buffered partial frames.
            tail = self._concat_all_pending()
            if len(tail):
                self._chunk_parts.append(tail)
                self._chunk_samples += len(tail)
            audio = np.concatenate(self._chunk_parts) \
                if self._chunk_parts else np.empty(0, np.float32)
            out.append((audio, float(self._chunk_start),
                       self._time(max(self._cursor, self._last_voice_offset))))
            self._chunk_start = None
            self._chunk_parts = []
            self._chunk_samples = 0
        return out

    def _concat_all_pending(self) -> np.ndarray:
        parts = []
        while self._frame_acc:
            parts.append(self._frame_acc.pop(0))
        self._frame_samples = 0
        return np.concatenate(parts) if parts else np.empty(0, np.float32)

    @property
    def buffered_seconds(self) -> float:
        """Seconds of audio currently held in memory (the bound)."""
        return (self._chunk_samples + self._preroll_samples +
                self._frame_samples) / PCM_SAMPLE_RATE


class AsrStreamSession:
    """One client's streaming transcription session (used by /ws/transcribe).

    Feeding, VAD chunking, transcription and translation are decoupled so
    each stage is unit-testable without a socket.
    """

    def __init__(self, engine: AsrEngine,
                 max_chunk_seconds: float = 12.0,
                 buffer_threshold_seconds: float = 15.0) -> None:
        self.engine = engine
        self.chunker = VADChunker(max_chunk_seconds=max_chunk_seconds)
        # Hard cap on in-session buffered audio before we flag the client.
        self.buffer_threshold = max(max_chunk_seconds * 1.2,
                                    float(buffer_threshold_seconds))
        self.total_samples = 0
        self.transcribed_chunks = 0

    def feed_pcm(self, samples: np.ndarray, sample_rate: int,
                 channels: int = 1) -> List[Tuple[np.ndarray, float, float]]:
        """Feed raw PCM (any common rate/channel count); returns closed chunks."""
        normalized = to_16k_mono(np.asarray(samples, dtype=np.float32),
                                  sample_rate, channels)
        self.total_samples += len(normalized)
        return self.chunker.feed(normalized)

    async def transcribe_chunk(self, audio: np.ndarray, start: float,
                               end: float) -> List[AsrSegment]:
        """Run the ASR engine over one closed chunk (in a worker thread)."""
        self.transcribed_chunks += 1
        offset = start  # absolute stream time
        return await asyncio.to_thread(
            self.engine.transcribe, audio.tolist(), PCM_SAMPLE_RATE, offset)

    def flush(self) -> List[Tuple[np.ndarray, float, float]]:
        return self.chunker.flush()

    @property
    def buffered_seconds(self) -> float:
        return self.chunker.buffered_seconds

    @property
    def exceeds_buffer_threshold(self) -> bool:
        return self.buffered_seconds > self.buffer_threshold
