# AI Image Generator

**Local AI on your own PC.** Make pictures, short videos, voiceovers and subtitles with AI models that
run entirely on your computer: no cloud, no account, no subscription. Built for ordinary laptops with
4–6 GB graphics cards, and it also works on PCs without one (more slowly).

## Download

**[⬇ Download AI-Image-Generator-Setup.exe](https://github.com/server-gif/AI-Image-Gen/releases/latest/download/AI-Image-Generator-Setup.exe)**
(Windows 10/11, 64-bit) · [All releases](https://github.com/server-gif/AI-Image-Gen/releases)

1. Run `AI-Image-Generator-Setup.exe`. No admin rights are needed; Python and everything else is inside.
2. Windows may say "Windows protected your PC" because the installer isn't code-signed yet:
   click **More info → Run anyway**.
3. Open **AI Image Generator** from the desktop or Start menu.
4. First start: **Models → One-click setup** downloads the AI engines and models that suit your PC
   (once; a few GB). After that everything works offline.

Your models, pictures, videos and settings are kept in `%LOCALAPPDATA%\AI Image Generator\data`, so
installing a newer version or uninstalling the app doesn't delete them.

## What it does

- **Image**: describe a picture and your PC paints it. "Real photo" mode gives camera-like photos
  with a face detailer, and every picture can be upscaled 4× with Real-ESRGAN.
- **Online image models (optional)**: Google's Nano Banana 3 and Meta's Muse Image 2 can be picked
  in the Image page's model list. They need your own API key
  ([Google AI Studio](https://aistudio.google.com/apikey), [dev.meta.ai](https://dev.meta.ai)), which is
  billed per picture: neither API has a free tier. The key is kept only on your PC
  (`data/online_keys.json`). With these models, the prompt is sent to Google or Meta. Everything
  else stays on your PC.
- **Video**: short AI clips from text or from a picture.
- **Studio**: type a topic and get a finished vertical video with a script, voiceover, pictures or AI
  motion, captions and music.
- **Voice**: natural voiceovers in English, Hindi and more.
- **Transcribe**: speech to text and subtitles (SRT/VTT) in 99 languages, from files, videos or the
  microphone.
- **Chat** with a local text model.
- **Models**: a catalog of text, image, video and voice models with plain "will it run on this PC?"
  advice. Add your own Hugging Face links too.

## Requirements

| | Minimum | Better |
|---|---|---|
| System | Windows 10/11 64-bit | |
| Memory | 8 GB RAM | 16 GB RAM |
| Graphics | none (CPU works, slowly) | NVIDIA, AMD or Intel GPU with 4–6 GB+ |
| Disk | about 10 GB free for models | |

## Build the installer yourself

Needs Windows, Python 3.11+ and Node 18+.

```bat
start.bat                 :: first run creates backend\.venv and builds the UI
cd electron
npm install
npm run dist              :: -> electron\dist\AI-Image-Generator-Setup.exe
```

See [electron/README.md](electron/README.md) for how the desktop app is put together.

### Releases and automatic updates

Every push to `main` is built by GitHub Actions ([release.yml](.github/workflows/release.yml)) and
published as a release `v1.0.<run number>`, with the last commit message as its notes. Installed apps
check GitHub every few hours, download a new version in the background and show **Restart to update**;
if the user doesn't restart, it installs when the app is closed. Nothing is restarted while a picture,
video or model download is in progress. Users can turn this off in **Models → Updates**.

Pushes that only change `*.md`, `docs/` or `tests/` don't make a release. For a bigger version step,
raise MAJOR.MINOR in `electron/package.json` (for example `1.1.0`).

## Run from source

```bat
start.bat                 :: Windows: sets up on first run, then opens http://127.0.0.1:8420
run.bat -Stop             :: stop it
```

```bash
./start.sh                # Linux (x86-64, Ubuntu 24.04 or newer)
```

Development with hot reload:

```bash
cd backend && .venv/Scripts/python run.py --no-browser     # API on port 8420
cd frontend && npm run dev                                 # UI on port 5173
backend/.venv/Scripts/python -m unittest discover -s tests -t .   # tests
```

The data folder can be moved with the `AIIMAGEGEN_DATA` environment variable.

## License

Released under the [MIT License](LICENSE). The AI engines and models it downloads keep their own licenses:

| Component | License |
|---|---|
| llama.cpp, stable-diffusion.cpp | MIT |
| Qwen2.5 / Qwen3 / Qwen3.5 / Qwen3.6 models, Gemma 4, Mistral Nemo, Sarvam-M | Apache-2.0 |
| Llama 3.1 / 3.2 | Llama Community License |
| Gemma 3 | Gemma Terms of Use |
| DreamShaper 8, Realistic Vision 6, Counterfeit 2.5, Juggernaut XL | CreativeML OpenRAIL-M |
| DreamShaper XL Lightning | OpenRAIL++ |
| Z-Image Turbo, FLUX.1 schnell, Wan 2.1 / 2.2 (and Wan 2.2 5B Turbo) | Apache-2.0 |
| FLUX.3 Image Klein | FLUX Kommunity License (check before commercial use) |
| Qwen-Image 2.1 Turbo | Qwen Research License (not for commercial use) |
| Kokoro TTS | Apache-2.0 |
| Real-ESRGAN | BSD-3-Clause |
| whisper.cpp, Whisper models (OpenAI), Silero VAD | MIT |
| FFmpeg (BtbN GPL build) | GPL |

Check each license before selling the app or using generated content commercially.
