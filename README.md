# PersianFlow | Persian subtitles for YouTube

**English** · [فارسی — راهنمای نصب و استفاده](README.fa.md)

Watch English YouTube videos with Persian or bilingual subtitles, or turn local audio and video files into Persian subtitles. PersianFlow **0.7.0** translates on your computer by default. Local translation runs on the CPU without an API key or a dedicated GPU.

**For YouTube**, install the Windows app and the browser extension. The app translates and the extension displays subtitles on the video. **For local files**, you only need the Windows app.

[Install](#install) · [Choose models](#models) · [Browser extension](#extension) · [First video](#youtube) · [Local files](#files) · [Cloud API](#cloud) · [Troubleshooting](#help) · [Developers](#dev)

<a id="install"></a>
## 1. Set up the Windows app

Use 64-bit Windows 10 or 11. For YouTube, Chrome 116 or later is recommended. Once you have the models, local file translation works offline. YouTube and cloud translation require internet access.

Look under **Assets** on the [Releases page](https://github.com/ILIA8400/PersianFlow/releases). If no installers are listed, [run from source](#source). GitHub’s **Code → Download ZIP** contains the source files and requires that setup step.

### Use a packaged build

Choose one package. Each includes Python and the browser extension.

| Package | Approx. size | How to start |
|---|---:|---|
| `PersianFlow-Offline.exe` | 917 MB | Run the installer. It includes both NLLB and Whisper. |
| `PersianFlow-Setup.exe` | 121 MB | Run the installer, then download the models you need under **Models**. |
| `PersianFlow-Portable.zip` | 145 MB | Extract the entire archive to a writable folder, run `PersianFlow.exe`, then download models. Move the whole folder to keep your data. |

`PersianFlow-Extension.zip` is available as a separate build for users who already have the app or server. To create a portable copy with both models, run the offline installer from PowerShell with `/PORTABLE=1` and choose a new writable folder.

The interface starts in Persian. To switch the desktop app to English, open **تنظیمات** (Settings), select **English**, and click **ذخیره و اجرا** (Apply). In the extension, click **English** at the bottom of the popup.

Continue to [Choose your models](#models).

<a id="source"></a>
### Run from source

1. Install [Python for Windows](https://www.python.org/downloads/windows/). The desktop app has been tested with 64-bit Python 3.14 and Tcl/Tk. Enable the installer option to add Python to `PATH`.
2. [Download the main branch](https://github.com/ILIA8400/PersianFlow/archive/refs/heads/main.zip) and extract it. Open the folder containing `backend`, `desktop`, and `extension`. Type `powershell` in the File Explorer address bar and press Enter.
3. Run these commands in order. Installing dependencies requires internet access. The third command generates the extension icons.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r desktop\requirements.txt
.\.venv\Scripts\python.exe extension\tools\make_icons.py
.\.venv\Scripts\python.exe desktop\main.py
```

On subsequent launches, run only the last command from the same folder. Keep PowerShell open while the app is running.

<a id="models"></a>
## 2. Choose your models

| Task | What you need |
|---|---|
| Translate English captions or SRT/VTT files | **NLLB**, a CPU-friendly translation model (about 654 MB) |
| Translate speech in videos or audio files | **Whisper base.en** for English speech recognition (about 148 MB), plus a translation engine |
| Use a larger local translation model | [Ollama for Windows](https://ollama.com/download/windows) and `translategemma:4b` (about 3.3 GB) |
| Translate YouTube captions using your own API key | [OpenAI or OpenRouter](#cloud) with no local translation model required |

For local translation, open **Models** and click **Download / repair** under **Fast translation**. If you used the offline installer, go straight to **Home → Test translation**. A Persian result means the local engine is ready. The first request can take longer while the model loads.

- To resume a paused download, click **Download / repair** again. If you already have model files, use **Import folder** and select the directory containing `model.bin`. The app verifies SHA-256 checksums and downloads missing or mismatched files.
- To use Ollama, install and start it, then select **Models → Get model**. Enable **Use Ollama by default** in **Settings** and click **Apply**. The extension’s **Server default** option follows the app’s engine selection.

<a id="extension"></a>
## 3. Install the browser extension

1. In the app, open **Help → Extension folder** and copy the folder path. If you downloaded the extension separately, extract it to a permanent folder. The folder you select must contain `manifest.json`.
2. Enter the address for your browser in the address bar. You can also copy it by clicking the browser name in **Help**.

| Browser | Extension manager |
|---|---|
| Chrome | `chrome://extensions/` |
| Edge | `edge://extensions/` |
| Brave | `brave://extensions/` |
| Opera | `opera://extensions/` |

3. Enable **Developer mode**, click **Load unpacked**, and select the folder containing `manifest.json`. Keep that folder in place after installation.
4. Pin PersianFlow to the browser toolbar and reload any open YouTube tabs. Open the extension and look for **Online** under **Status**.

The extension uses Manifest V3 and Chromium tab audio capture. Audio mode has not been tested in every browser listed above.

<a id="youtube"></a>
## Translate your first YouTube video

1. Leave the app running. Closing its window keeps it in the Windows system tray.
2. Open a video with English captions on `www.youtube.com`. Toggle Persian subtitles with the **فا** player button or `Alt+Shift+P`. Shift-click **فا** to replay from the start of the last caption. Open the extension to check translation progress.
3. If prompted, turn on YouTube **CC** in English so the extension can read captions as they appear. For videos without captions, install Whisper, open the extension on the video tab, and enable **Audio mode**. Turn it off to stop capture.

| Task | How to do it |
|---|---|
| Show Persian only or both languages | Change **Translation → Overlay**. |
| Adjust the font, size, color, background opacity, or position | Open **Appearance** and check the preview. The extension includes Vazirmatn. |
| Correct subtitle timing | If subtitles appear half a second early, set **Delay (ms)** to `500`. If late, use `-500`. The range is ±10 seconds. |
| Jump to a sentence | Open **Transcript and history**, choose a video, search, and click a line. |
| Copy text or export subtitles | Click **Copy** or **SRT** in the same panel. History can stay off for the current video. |
| Switch translation engines | Choose an engine and click **Re-translate this video**. Restart Audio mode if it was active. |

Search and SRT export require a timed transcript. For live CC or tab audio, use the [local media workflow](#files) if you have the file and need an SRT.

<a id="files"></a>
## Translate local files

Open **Files → Choose file** or drag a file onto the app window. Choose a new output name and location to preserve the original.

| Input | Output |
|---|---|
| UTF-8 `SRT` or `VTT` subtitles up to 2 MB | Persian subtitles in the same format with the original timestamps, such as `movie.fa.srt` |
| English audio or video such as `MP3`, `WAV`, `MP4`, `MKV`, or `WebM` | A separate Persian `SRT` created with Whisper and the local translation engine |

Load the resulting file through your media player’s subtitle menu. Speech is processed in 30-second chunks, so sentences crossing a chunk boundary may need editing. The extension’s cloud settings do not affect desktop file translation.

<a id="cloud"></a>
## Use OpenAI or OpenRouter

Keep the desktop app or [Lite server](#lite) running. Caption translation works without downloading a local model. Audio mode still requires local Whisper transcription.

1. In the extension, select **Engine → Cloud API**.
2. Choose a provider, enter a Chat Completions model ID, and supply your API key. Example IDs include `gpt-4o-mini` for OpenAI and `openai/gpt-4o-mini` for OpenRouter.
3. **Test** sends `Hello!` to the provider. Click **Save & use** to activate cloud translation across enabled YouTube tabs. The provider receives caption text or speech transcripts and may charge for requests.
4. Select NLLB or Ollama to return to local translation. To remove a stored key, select its provider and click **Delete key**.

## Settings, privacy, and updates

- **System resources** — Check CPU and memory usage on **Home**. **Settings** includes low CPU usage, language, theme, and startup options for installed builds. The app unloads internal models after about five idle minutes.
- **Browser history** — Saving history is off by default. When enabled, it stores titles and timed transcripts locally for up to 30 videos or 6 MB total. Use **Clear history** to remove them.
- **Desktop cache** — Disk caching is on by default. Disable **Save translations on disk** and click **Apply** to stop it. **Clear cache** removes saved translations. Browser history has its own controls.
- **Data and backups** — Installed builds store models, settings, and the cache in `%LOCALAPPDATA%\PersianFlow`. Portable builds use the adjacent `data` folder. **Back up settings** exports only preferences as JSON.
- **API keys** — Windows Credential Manager stores keys separately for each provider and extension installation. The browser may sync model selection. Enter keys separately on each computer and delete stored keys before moving or removing the extension.
- **Updates and removal** — Use **Settings → Updates** to check GitHub releases. Before a manual update or uninstall, choose **Exit** from the tray menu. After updating, click **Reload** in the browser’s extension manager and refresh YouTube. Uninstalling leaves the app data folder in place.

<a id="help"></a>
## Troubleshooting

| Problem | What to try |
|---|---|
| No executable in the ZIP | If you see `backend` and `desktop`, follow [Run from source](#source). |
| The browser reports a missing icon or manifest | Extract the ZIP and choose the folder containing `manifest.json`. For source builds, run the icon generation command from the repository root. |
| The extension says “Open PersianFlow” | Start the app, wait a few seconds, then reopen the extension. Launch portable builds manually with `PersianFlow.exe`. Try **Home → Restart** if needed. |
| Connected but no Persian subtitles | For a local engine, run **Test translation**. Enable **فا**, select English CC, then click **Re-translate this video**. |
| Audio mode fails | Check Whisper and the translation engine. Restart capture on the playing video tab. Lite supports text captions only. |
| A model download stopped | Check free disk space and access to Hugging Face, then click **Download / repair** again. |
| An SRT or VTT file fails to load | Save as UTF-8, check `-->` timestamps and the `WEBVTT` header for VTT, and split files over 2 MB. |
| The shortcut does nothing | Check `chrome://extensions/shortcuts` for conflicts or use the **فا** player button. |

<a id="dev"></a>
## Developer guide

Run the PowerShell blocks from the repository root. See the [desktop build guide](desktop/README.md) for Inno Setup packaging and installer tests.

<a id="lite"></a>
### Lite server for cloud captions

This setup runs the extension with cloud translation without the desktop UI. Keep the terminal open, [install the extension](#extension), and [configure the provider](#cloud).

```powershell
python -m venv .venv-lite
.\.venv-lite\Scripts\python.exe -m pip install -r backend\requirements-lite.txt
.\.venv-lite\Scripts\python.exe extension\tools\make_icons.py
.\.venv-lite\Scripts\python.exe backend\scripts\run_server.py
```

### Local server, CLI, and API

The standalone backend reads `backend/config.json` and defaults to Ollama. See the [example configuration](backend/config.example.json) for engine, model path, port, cache, and request limits. These commands select NLLB explicitly.

```powershell
python -m venv .venv-dev
.\.venv-dev\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
Push-Location backend
..\.venv-dev\Scripts\python.exe scripts\download_nllb_ct2.py
..\.venv-dev\Scripts\python.exe -X utf8 -m app.cli --engine nllb "Hello world"
..\.venv-dev\Scripts\python.exe scripts\run_server.py --engine nllb
Pop-Location
```

Stop the server with `Ctrl+C`. Run these examples individually with the development environment above. The `-X utf8` option prevents Windows encoding errors when printing Persian text.

```powershell
Push-Location backend
..\.venv-dev\Scripts\python.exe -X utf8 -m app.cli --engine nllb --subtitles video.srt --show-stats
..\.venv-dev\Scripts\python.exe -X utf8 -m app.cli --engine ollama --interactive
..\.venv-dev\Scripts\python.exe -X utf8 -m app.cli --engine mock "Hello world"
..\.venv-dev\Scripts\python.exe -X utf8 scripts\benchmark.py --engine nllb
Pop-Location
```

For cloud CLI translation, set `PERSIANFLOW_PROVIDER` to `openai` or `openrouter` and configure `OPENAI_API_KEY` or `OPENROUTER_API_KEY` accordingly. Pass `--engine api --model` followed by the model ID.

The desktop app binds to the first available port from `17870` through `17873` on `127.0.0.1`. The extension probes `GET /desktop` and falls back to port `8000` until it finds the desktop app in that browser session. To switch back to the standalone server, exit the desktop app and restart the browser completely.

Open the [interactive API docs](http://127.0.0.1:8000/api/docs) while the standalone server is running on its default port.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/models`, `/api/asr` | Service and model status |
| POST | `/api/translate`, `/api/translate/subtitles` | Translate text or subtitles |
| POST / GET | `/api/subtitles/sessions`, `/api/subtitles/sessions/{session_id}` | Store and retrieve timed subtitles |
| POST | `/api/transcribe` | Transcribe WAV audio with optional translation |
| WebSocket | `/ws/subtitles`, `/ws/transcribe` | Stream translation progress or live audio |

### Tests

Use the `.venv-dev` environment above and Node.js 22 or later. Unit tests run without downloading models. See the [desktop test instructions](desktop/README.md) for real speech and installer checks.

```powershell
Push-Location backend
..\.venv-dev\Scripts\python.exe -m pytest tests -q
Pop-Location
.\.venv-dev\Scripts\python.exe -m unittest discover desktop/tests
node --test extension/tests/*.test.js
```

### Further reading and licenses

- [Windows guide in Persian](docs/windows.fa.md) · [Desktop packaging](desktop/README.md) · [Extension permissions](extension/README.md)
- [Architecture](docs/architecture.md) · [Model benchmarks](docs/model-benchmarks.md) · [Subtitles and API](docs/phases-2-3.md) · [Speech recognition and caching](docs/phase-5-6.md)
- [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M) weights are licensed for noncommercial use under **CC BY-NC 4.0**. TranslateGemma follows the [Gemma Terms of Use](https://ai.google.dev/gemma/terms). Vazirmatn ships with its [Open Font License](extension/fonts/OFL.txt).
