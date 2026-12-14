# PersianFlow extension (Phases 4 + 5)

Manifest V3 Chrome extension that overlays machine-translated
Persian subtitles on English YouTube videos — from the video's captions
(Phase 4) or directly from its audio when captions are missing (Phase 5
audio mode). The extension reads the YouTube page/caption track and sends
captured caption or audio content to the local FastAPI backend at
`http://127.0.0.1:8000`. Transcription stays local. If you select **Cloud API**
and click **Save & use**, the backend sends text to OpenAI or OpenRouter.
See the [Lite setup guide](../README.md#lite-setup-for-cloud-api).

## Install (developer mode)

1. Generate the toolbar icons once (Python 3.9+, standard library only):

   ```bat
   python extension\tools\make_icons.py
   ```

   This writes `extension\icons\icon16.png`, `icon48.png` and
   `icon128.png` (git-ignored build artifacts). Until they exist Chrome
   shows the default puzzle icon — the extension still works.

2. Start the local backend (from the `backend` directory):

   ```bat
   python scripts\run_server.py
   ```

3. Load the extension:
   - open `chrome://extensions`
   - enable **Developer mode** (top right)
   - **Load unpacked** → select the `extension/` folder

4. Open any YouTube video that has English captions. A Persian overlay
   appears once translation finishes (first load of an engine can take
   tens of seconds on CPU). The popup (toolbar icon) shows live status.

## What the extension does

- **Caption acquisition, strategy A (preferred):** fetches the watch
  page, extracts `ytInitialPlayerResponse`, downloads the English
  timedtext track in `json3` format and gets the complete cue list with
  exact timestamps before playback continues.
- **Caption acquisition, strategy B (fallback):** if the timedtext list
  is unavailable (live streams, blocked formats), a MutationObserver
  watches several known caption DOM selectors and translates each new
  visible line once.
- **Progressive translation:** cues are sent to `/ws/subtitles` as a
  WebVTT document; the backend translates context-aware cue groups with
  boundary repair while the popup shows live progress, then stores the
  result as a session. Revisiting the same video replays the session —
  no re-translation (until the server session expires, default 6 h).
- **Synchronization:** the overlay follows `video.currentTime` — pause,
  resume, seek, playback speed and SPA navigation all stay in sync by
  construction; overlapping cues resolve to the most recent one.
- **Fullscreen and resize:** the overlay lives inside the player
  container (the element YouTube sends fullscreen), and a
  ResizeObserver re-fits it when the player resizes.
- **Appearance settings** (popup): Persian-only or English + Persian
  (bilingual), font preset, font size, text/background color, background
  opacity, anchor (bottom/top) and distance from the edge. Settings sync
  via `chrome.storage.sync` and apply live.
- **Audio mode (Phase 5), for videos with no captions:** the popup toggle
  captures the tab's audio through an offscreen document
  (`chrome.tabCapture` stream id → `getUserMedia`), resamples it to 16 kHz
  mono PCM, and streams it to the backend's `/ws/transcribe` WebSocket.
  The backend runs faster-whisper (`base.en`, INT8, CPU) — or the offline
  mock ASR for demos — behind a VAD that only keeps speech, with bounded
  buffers and backpressure so memory stays flat no matter how long the
  video runs. Recognized segments come back translated and render in a
  live RTL cue box (`content/audio-cues.js`) with the same appearance
  settings; the popup shows On / connecting / backend-busy states.

## Files

```
extension/
├── manifest.json              # MV3 manifest (storage, tabCapture, offscreen)
├── background/
│   ├── service-worker.js      # defaults seeding, badge, status relay
│   └── audio-relay.js         # Phase 5: offscreen + tabCapture orchestration
├── offscreen/                 # Phase 5: the offscreen document that owns
│                              # the AudioContext + WS to /ws/transcribe
├── content/
│   ├── vtt.js                 # WebVTT serialization (pure, tested)
│   ├── settings.js            # settings defaults/validation (pure, tested)
│   ├── caption-capture.js     # ALL YouTube-specific logic (pure + observer)
│   ├── video-sync.js          # active-cue lookup + rAF controller (tested)
│   ├── cue-store.js           # dedupe index + session LRU cache (tested)
│   ├── overlay.js             # RTL overlay rendering
│   ├── backend-client.js     # REST + WebSocket adapter for the backend
│   ├── audio-cues.js          # Phase 5: live audio-mode cue box (tested)
│   └── main.js                # orchestration: navigation, pipeline, status
├── popup/                     # popup UI (status + audio toggle + controls)
├── tests/                     # node --test unit tests (no dependencies)
├── tools/make_icons.py        # stdlib-only icon generator
└── icons/                     # generated PNGs (git-ignored)
```

## Tests

Node.js 18+ (uses the built-in `node:test` runner), no npm packages:

```bat
node --test extension\tests\*.test.js
```

111 tests cover: VTT serialization, cue selection and sync semantics
(pause / seek / overlap), duplicate suppression, session cache eviction,
settings validation, timedtext parsing and English-track picking,
`ytInitialPlayerResponse` extraction from HTML fixtures, the WebSocket /
REST client protocol against fakes, and — for Phase 5 — the tab-audio
capturer (PCM conversion, socket protocol, lifecycle), the audio relay
(offscreen orchestration, per-tab state) and the live cue box (timers,
bilingual mode, bounds).

A browser-simulation harness (vm sandboxes, no Chrome needed) additionally
boots all content scripts in a browser-like world, delivers a
`pf-audio-cue` and asserts the Persian text lands in the player DOM, and
boots the service worker with mocked chrome APIs to toggle audio mode
end-to-end.

## Permissions rationale

| Permission | Why |
|---|---|
| `storage` | settings (sync) + per-video session cache (local) + audio-mode state (session) |
| `tabCapture` | Phase 5: capture the current tab's audio for local transcription |
| `offscreen` | Phase 5: the offscreen document that hosts the audio graph (Chrome's documented MV3 pattern) |
| `https://www.youtube.com/*` | content script; fetch caption track (same-origin) |
| `http://127.0.0.1/*`, `http://localhost/*` | talk to the local backend |

The extension does not request the tabs, history, or downloads permissions. It
does contact YouTube to retrieve the watch page and timedtext captions
(strategy A); the video itself is also streamed by YouTube. Captured subtitle
and audio content is sent to the local backend only, where translation and
transcription run. The backend's CORS policy accepts Chrome-extension and
localhost origins.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Popup shows `Backend — Offline` | Start the backend: `python scripts\run_server.py` (from `backend/`). |
| Audio mode toggle does nothing | The backend needs faster-whisper: `pip install -r requirements.txt` (or set `asr.engine: "mock"` in `backend/config.json` for an offline demo). Check the popup's audio status line. |
| Audio mode: `On — backend busy, may lag` | The backend transcribes slower than real time; frames are dropped on purpose to keep memory flat. Prefer shorter content or the `mock` ASR for demos. |
| Audio mode on, but nothing appears | Play the video with sound — silence is filtered by the VAD by design. First transcription can also lag several seconds on CPU. |
| `Live caption capture — enable CC` pill | The video exposes no timedtext track (often live streams). Enable YouTube CC; strategy B captures each line live. |
| No overlay although status is Ready | Check the popup master toggle; the anchor offset may push the box out of view (Appearance → Distance from edge). |
| Overlay lags behind audio | First playback of a not-yet-loaded engine is slow; wait for the Ready state, or prefer the NLLB engine on low-RAM machines. |
| Re-translating a video | Popup → *Re-translate this video* (drops the cached session for the current engine). |
| YouTube layout change breaks strategy B | Strategy A does not depend on player DOM at all; report the selector that stopped matching so it can be added to the fallback list. |
