# PersianFlow extension (Phase 4)

Manifest V3 Chrome extension that overlays locally machine-translated
Persian subtitles on English YouTube videos. All translation traffic goes
to `http://127.0.0.1:8000` (the Phase 3 FastAPI backend) — nothing leaves
the machine.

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

## Files

```
extension/
├── manifest.json              # MV3 manifest (permissions: storage only)
├── background/service-worker.js  # defaults seeding, badge, status relay
├── content/
│   ├── vtt.js                 # WebVTT serialization (pure, tested)
│   ├── settings.js            # settings defaults/validation (pure, tested)
│   ├── caption-capture.js     # ALL YouTube-specific logic (pure + observer)
│   ├── video-sync.js          # active-cue lookup + rAF controller (tested)
│   ├── cue-store.js           # dedupe index + session LRU cache (tested)
│   ├── overlay.js             # RTL overlay rendering
│   ├── backend-client.js     # REST + WebSocket adapter for the backend
│   └── main.js                # orchestration: navigation, pipeline, status
├── popup/                     # popup UI (status + controls + appearance)
├── tests/                     # node --test unit tests (no dependencies)
├── tools/make_icons.py        # stdlib-only icon generator
└── icons/                     # generated PNGs (git-ignored)
```

## Tests

Node.js 18+ (uses the built-in `node:test` runner), no npm packages:

```bat
node --test extension\tests
```

Covers: VTT serialization, cue selection and sync semantics (pause /
seek / overlap), duplicate suppression, session cache eviction, settings
validation, timedtext parsing and English-track picking, and
`ytInitialPlayerResponse` extraction from HTML fixtures.

## Permissions rationale

| Permission | Why |
|---|---|
| `storage` | settings (sync) + per-video session cache (local) |
| `https://www.youtube.com/*` | content script; fetch caption track (same-origin) |
| `http://127.0.0.1/*`, `http://localhost/*` | talk to the local backend |

No tabs, history, downloads, or remote hosts — the backend's CORS only
accepts extension and localhost origins anyway.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Popup shows `Backend — Offline` | Start the backend: `python scripts\run_server.py` (from `backend/`). |
| `Live caption capture — enable CC` pill | The video exposes no timedtext track (often live streams). Enable YouTube CC; strategy B captures each line live. |
| No overlay although status is Ready | Check the popup master toggle; the anchor offset may push the box out of view (Appearance → Distance from edge). |
| Overlay lags behind audio | First playback of a not-yet-loaded engine is slow; wait for the Ready state, or prefer the NLLB engine on low-RAM machines. |
| Re-translating a video | Popup → *Re-translate this video* (drops the cached session for the current engine). |
| YouTube layout change breaks strategy B | Strategy A does not depend on player DOM at all; report the selector that stopped matching so it can be added to the fallback list. |
