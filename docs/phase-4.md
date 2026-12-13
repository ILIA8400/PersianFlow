# Phase 4 report — Chrome extension

Phase 4 delivered the Manifest V3 Chrome extension: it captures English
YouTube captions, translates them through the Phase 3 local backend, and
overlays natural Persian synchronized to `video.currentTime`. No code
was added to the backend — the extension consumes the Phase 3 contract
exactly as specified (REST + `/ws/subtitles` + sessions).

**Verification:** 79 new Node unit tests (total with backend: 156 +
79 = 235), all green, no model required. Backend suite unchanged.

## Pipeline

```
watch page ──► timedtext track (json3) ──► cue list ──► VTT build
   │                                            │
   │                                    /ws/subtitles
   │                                    (progressive, context-aware
   │                                     groups, boundary repair)
   ▼                                            ▼
session cache ◄── session id ◄──────────── translated cues
(videoId+engine, LRU 40)                        │
   │ replay via GET /api/subtitles/sessions/{id}│
   ▼                                             ▼
Overlay (RTL, appearance settings) ◄── SyncController ◄── video.currentTime
   ▲                                                    (rAF loop + events)
   │ strategy B (fallback): DOM caption observer ──► POST /api/translate
```

## Modules

| File | Responsibility |
|---|---|
| `content/vtt.js` | WebVTT serialization matching the backend parser (pure, tested) |
| `content/settings.js` | defaults, validation/sanitizing, `chrome.storage.sync` adapter |
| `content/caption-capture.js` | all YouTube-specific logic: player-response extraction (brace-scanning, string-safe), English track picking (typed > ASR > `en` > `en-*`), json3 parsing, caption text normalization, live-DOM observer with four selector candidates |
| `content/video-sync.js` | `selectActiveCue` (absolute time, start-inclusive/end-exclusive, overlap → latest start) + rAF/event `SyncController` |
| `content/cue-store.js` | `TranslationIndex` (dedupe keys), `VideoSessionCache` (LRU, injected storage), cue list normalization and translated-cue merging with source fallback |
| `content/overlay.js` | RTL overlay inside the player container: bilingual mode, colors, opacity, anchor/offset, responsive font cap, status pill |
| `content/backend-client.js` | REST + WebSocket adapter with injectable `fetch`/`WebSocket`, typed `BackendError` kinds (`down`/`timeout`/`error`/`unknown-session`) |
| `content/main.js` | orchestration: SPA navigation (event + URL-poll fallback), job sequence invalidation, strategy A→B fallthrough, session replay, status reporting |
| `background/service-worker.js` | settings defaults on install, per-tab status relay (`chrome.storage.session`), badge mirroring |
| `popup/` | status (backend/engine/page/progress), engine + overlay-mode selection, re-translate, full appearance controls |

## Acceptance criteria — how each is met

1. **Overlay synchronized through pause/resume/seek/speed/navigation.**
   Cues are selected by absolute `video.currentTime` only. Pause freezes
   the clock, so the active cue simply stays; resume continues; seek
   re-selects on the next tick; playback rate cannot affect absolute
   timestamps; navigation bumps `jobSeq`, which every async step checks
   before applying results. `SyncController` uses a requestAnimationFrame
   loop while the tab is visible and subscribes to `play`, `pause`,
   `seeking`, `seeked`, `ratechange`, `timeupdate` for immediate
   reaction. Verified by 11 unit tests with an injected frame queue and
   a fake `<video>`.

2. **No repeated translation.** Three layers: (a) the full-file path
   translates a video once and stores the backend session id; replay is
   a single REST fetch; (b) live-caption lines go through the
   per-video `TranslationIndex` (normalized text key) plus an
   in-flight guard; (c) the backend's own LRU cache deduplicates
   repeated segments across files. Verified by 12 unit tests.

3. **No single-selector dependency.** The primary caption source is the
   timedtext API — zero player DOM. The DOM fallback queries four
   selector candidates on every mutation batch; the player container
   resolves via `#movie_player` → `.html5-video-player` →
   `closest()` → `video.parentNode`; navigation detection uses
   `yt-navigate-finish` plus an 800 ms URL poll. Verified by 18 unit
   tests including HTML fixtures with nested JSON and strings
   containing braces.

4. **Fullscreen and resize.** The overlay root is appended to the
   player container (the element YouTube fullscreen), so it survives
   fullscreen/theater transitions; a `ResizeObserver` on the player
   plus `fullscreenchange`/`resize` listeners re-fit the box, and the
   font size caps at roughly player width/22.

## Testing

```bat
node --test extension\tests
```

79 tests across 7 files: VTT serialization (10), sync semantics (11),
dedupe/session-cache/merge (12), settings validation (11), YouTube
capture parsing (18), backend client protocol with fake WebSocket/fetch
(12), overlay sizing helpers (5). No npm dependencies — Node's built-in
test runner is enough because every module separates pure logic from
browser/chrome adapters.

The popup additionally renders standalone (file preview with a mock
environment) so the UI can be inspected without installing anything.

## Design notes and limitations

- **Icons are generated, not committed:** Chrome rejects SVG manifest
  icons, and this repository avoids binary files, so
  `tools/make_icons.py` (stdlib-only PNG encoder, deterministic
  output) writes `icons/icon16/48/128.png` locally. Until then Chrome
  shows its default puzzle icon — cosmetic only.
- **Engine switching re-translates:** sessions are keyed by
  `videoId|engine`; picking a different engine drops the old session
  and translates again through the same pipeline.
- **Strategy B needs CC visible:** the DOM fallback reads rendered
  captions, so the user must enable YouTube's CC for videos without a
  usable timedtext track (most live streams).
- **YouTube layout changes:** strategy A is immune (no DOM); strategy B
  lists its selector candidates in one array in `caption-capture.js` —
  new candidates are one-line additions.
- **Session TTL:** the backend expires sessions after 6 h by default;
  after expiry the extension transparently re-runs the translation
  pipeline.
- **Privacy:** the extension requests `storage` plus youtube.com and
  localhost host permissions only; every network byte goes to
  `127.0.0.1`. The backend's CORS accepts exactly the extension
  origin and localhost dev pages.
