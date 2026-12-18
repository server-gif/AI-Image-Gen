# AI Image Generator Desktop (Electron)

Builds a Windows installer (`.exe`) that bundles everything: Electron window, a private Python
runtime, the FastAPI backend and the built React UI. Nothing is hosted online; the backend runs
on `127.0.0.1` only.

## Build

Requirements (build PC only): `backend\.venv` (run `start.bat` once) and Node 18+.

```bat
cd electron
npm install
npm run dist            :: -> dist\AI Image Generator-Desktop-Setup-<version>.exe
```

`npm run dist:portable` makes a single portable `.exe` instead (no install, but slower to start).

`npm run stage` alone refreshes `build\stage` (Python + backend + UI); `npm start` then runs the app
from that stage without packaging it.

## How it works

- `main.js` picks a free port (8420 if available), starts `resources\fb\python\pythonw.exe run.py
  --no-browser` with no console window, shows a loading screen, then loads the UI.
- Closing the window calls `/api/shutdown` with a one-time token and kills the process tree
  (engines, ffmpeg), so nothing keeps running.
- Models, videos and settings live in `%LOCALAPPDATA%\AI Image Generator\data`, so updating or
  uninstalling the app keeps them.

## Note: "Cannot create symbolic link" error on first build

electron-builder's `winCodeSign` archive contains macOS symlinks that Windows can't create without
Developer Mode. Either turn on Developer Mode, or extract it once by hand:

```bash
cd %LOCALAPPDATA%\electron-builder\Cache\winCodeSign
7za x -snld <downloaded>.7z -owinCodeSign-2.6.0
```

The installer is unsigned: SmartScreen shows "Windows protected your PC" → More info → Run anyway.
