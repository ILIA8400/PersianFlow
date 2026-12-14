# Windows desktop build

Use Windows x64, a clean CPython 3.14 x64 installation with Tk, .NET Framework 4.x compiler and Inno Setup 6.6.1. Run from the repository root in PowerShell. The builder copies the virtual environment's site packages into a private runtime, so keep this environment dedicated to packaging.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r desktop/requirements.txt
.\.venv\Scripts\python.exe desktop/build.py --offline --iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

`--stage-only` builds `build/app` and the extension archive. Omit `--offline` for Setup, Portable and Extension without the model installer. `--offline` additionally downloads pinned files into `build/models` and creates Offline. Outputs go in `dist/`. Keep `build/models` dedicated to the two model directories. NLLB is [CC BY-NC 4.0](https://huggingface.co/facebook/nllb-200-distilled-600M), converted by [mydubber-org](https://huggingface.co/mydubber-org/nllb-200-distilled-600M-ct2-int8). Speech uses [Systran faster-whisper-base.en](https://huggingface.co/Systran/faster-whisper-base.en). Review third-party terms before distribution.

Run the desktop integration test after an offline build with a short spoken English fixture. It opens a temporary tray app using the staged interpreter and `build` for test data. Run backend pytest separately and `node --test extension/tests/*.test.js` from the root.

```powershell
.\build\app\runtime\python.exe -E -s -B desktop/tests/smoke.py C:\fixtures\english.wav
.\.venv\Scripts\python.exe desktop/tests/installer.py
```

Updates use the latest stable GitHub release with a numeric version tag. Attach `PersianFlow-Setup.exe` with a GitHub SHA-256 digest to enable the download prompt. Portable users open the release page. Reinstalling the previous version is manual. Unpacked extensions require a manual reload. Store publication, Authenticode signing and browser-specific validation are separate release steps.
