"""Text-to-image through the stable-diffusion.cpp command-line binary."""
from __future__ import annotations

import random
import re
import subprocess
import time
from pathlib import Path
from typing import Callable

from .. import catalog, config, hardware, realism, safety, timings, upscale

# Pictures smaller than this (longest side) are upscaled 2x with Real-ESRGAN: 384x704 -> 768x1408 in ~11 s
# on an i5-4590. SDXL/Flux pictures (1024+) are already sharp and stay as painted.
UPSCALE_BELOW = 1000
UPSCALE_FACTOR = 2.0
from ..jobs import Cancelled
from .llm import llm

_STEP_RE = re.compile(rb"\|\s*(\d+)/(\d+)([^|\r\n]*)")


_FLAGS = {"model": "-m", "diffusion": "--diffusion-model", "vae": "--vae", "clip_l": "--clip_l",
          "t5xxl": "--t5xxl", "llm": "--llm", "tae": "--tae"}


# CPU fast mode for SD 1.5 models: the LCM-LoRA paints in ~5 steps at guidance 1 (one UNet pass per step
# instead of two) and TAESD decodes in seconds instead of minutes. Used automatically on CPU when both
# files are in data/models/fast. Measured on an i5-4590 (4 cores): ~31 min per picture -> a few minutes.
FAST_DIR = config.DATA / "models" / "fast"
LCM_LORA = FAST_DIR / "lcm-lora-sd15.safetensors"
TAESD = FAST_DIR / "taesd.safetensors"
CPU_MAX_PIXELS = 512 * 640
CPU_FAST_STEPS = 5


def cpu_fast(comp: catalog.Component, backend: str) -> bool:
    return backend == "cpu" and comp.meta.get("arch") == "sd15" and LCM_LORA.exists() and TAESD.exists()


def ensure_boost(on_stage: Callable[[str], None] | None = None,
                 is_cancelled: Callable[[], bool] | None = None) -> bool:
    """Make sure the picture helpers (catalog.IMG_BOOST: CPU fast mode, face finder, upscaler) are on disk,
    downloading them once if needed (~145 MB). Never fails a picture: without them it is just slower."""
    from ..downloads import downloads
    comp = catalog.IMG_BOOST
    if comp.is_installed():
        return True
    t = downloads.start(comp)
    while t["status"] in ("queued", "downloading", "extracting"):
        if is_cancelled and is_cancelled():
            raise Cancelled()
        if on_stage and t.get("total"):
            on_stage(f"Getting fast mode ready, one time only ({int(100 * t['done'] / t['total'])}%)")
        time.sleep(0.5)
    return comp.is_installed()


def fit_pixels(w: int, h: int, max_pixels: int = CPU_MAX_PIXELS, step: int = 64) -> tuple[int, int]:
    """Shrink (w, h) to at most max_pixels, keeping the shape, in multiples of `step`."""
    if w * h <= max_pixels:
        return w, h
    k = (max_pixels / (w * h)) ** 0.5
    return max(step, int(w * k) // step * step), max(step, int(h * k) // step * step)


def model_args(comp: catalog.Component, skip: tuple[str, ...] = ()) -> list[str]:
    """Command-line flags that load every file of a model (checkpoint, VAE, text encoders...)."""
    args: list[str] = []
    for f in comp.files:
        if f.role in skip:
            continue
        args += [_FLAGS[f.role], str(config.DATA / f.dest)]
    return args


class ImageEngine:
    def default_model(self) -> str:
        wanted = config.load_settings().get("image_model")
        have = catalog.installed("image")
        if wanted and any(c.id == wanted for c in have):
            return wanted
        if not have:
            raise RuntimeError("No image model installed. Open Models and run One-click setup.")
        return have[0].id

    def output_size(self, model_id: str, width: int, height: int) -> tuple[int, int]:
        """The size generate() will really paint at (smaller in CPU fast mode)."""
        _, backend = catalog.engine_exe("image", hardware.detect()["backend"])
        return fit_pixels(width, height) if cpu_fast(catalog.get(model_id), backend) else (width, height)

    def generate(self, prompt: str, out: Path, negative: str = "", width: int | None = None,
                 height: int | None = None, steps: int | None = None, cfg: float | None = None,
                 seed: int = -1, model_id: str | None = None,
                 on_progress: Callable[[float], None] | None = None,
                 is_cancelled: Callable[[], bool] | None = None, real: bool = False,
                 quality: str = "best") -> Path:
        """`real`: Real photo mode (see realism.py): the caller passes the realism prompts; here the
        negative prompt is honoured in CPU fast mode too, and the photo finish is applied.
        `quality` "fast" skips the slow extras (face touch-up, full-size decoder, guidance 1.5 on CPU):
        on a 4-core CPU a Real photo takes about a third of the time, still with the photo prompts."""
        fast = quality == "fast"
        prompt, negative = safety.apply(prompt, negative)    # what was asked for, clothed: every picture
        hw = hardware.detect()
        exe, backend = catalog.engine_exe("image", hw["backend"])
        comp = catalog.get(model_id or self.default_model())
        m = comp.meta
        if backend != "cpu":
            llm.stop()            # small GPUs can't hold the text model and the image model at once
        seed = seed if seed >= 0 else random.randint(0, 2**31 - 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        width, height = width or m["width"], height or m["height"]
        if cpu_fast(comp, backend):
            width, height = fit_pixels(width, height)
        # Real photo on CPU: the full VAE decodes the picture (TAESD leaves blotchy skin and soft eyes,
        # the first things that make a picture look AI-made). Measured ~+60 s on an i5-4590.
        cmd = self._cmd(exe, comp, backend, hw, prompt, negative, width, height, seed, out,
                        steps, cfg, real and not fast, tiny_decoder=fast or not real)
        t0 = time.monotonic()
        faces = real and not fast and realism.can_fix_faces()
        hires = upscale.available() and max(width, height) < UPSCALE_BELOW
        # progress slices: painting, then face detailer, then upscaling (~10 s, so a thin slice)
        paint_end = 0.65 if faces else (0.93 if hires else 1.0)
        face_end = 0.93 if hires else 1.0
        sub = lambda lo, hi: (lambda p: on_progress(lo + (hi - lo) * p)) if on_progress else None  # noqa: E731
        path = _run_sd(cmd, exe, out, "Image engine", sub(0.0, paint_end), is_cancelled)
        if faces:
            self._fix_faces(exe, comp, backend, hw, path, prompt, negative, seed, steps, cfg,
                            sub(paint_end, face_end), is_cancelled)
        if hires:   # before the photo finish, so its sharpening applies to the final size
            upscale.upscale(path, path, UPSCALE_FACTOR, sub(face_end, 1.0), is_cancelled,
                            strength=realism.UPSCALE_STRENGTH if real else 1.0)
        if real:
            realism.photo_finish(path, seed)
        timings.record(f"image:{comp.id}" + (":fast" if fast else ""), time.monotonic() - t0)   # whole wait
        return path

    def _cmd(self, exe: Path, comp: catalog.Component, backend: str, hw: dict, prompt: str, negative: str,
             width: int, height: int, seed: int, out: Path, steps: int | None, cfg: float | None, real: bool,
             tiny_decoder: bool = True, init: Path | None = None, strength: float = 0.0) -> list[str]:
        """stable-diffusion.cpp command line: text-to-image, or image-to-image when `init` is given."""
        m = comp.meta
        if cpu_fast(comp, backend):
            cmd = [str(exe), *model_args(comp), "-p", f"{prompt} <lora:{LCM_LORA.stem}:1>",
                   "--lora-model-dir", str(FAST_DIR), "--lora-apply-mode", "immediately",
                   "-W", str(width), "-H", str(height), "--sampling-method", "lcm", "-s", str(seed), "-o", str(out),
                   # img2img only runs `strength` of the steps, so it asks for more to keep ~3-4 real ones
                   "--steps", str(CPU_FAST_STEPS if init is None else 8)]
            if tiny_decoder:
                cmd += ["--taesd", str(TAESD)]
            # Guidance 1 ignores the negative prompt, and with it the no-nudity words (safety.py) and the
            # Real photo look fixes. So always 1.5: ~1.5x slower on CPU, but at guidance 1 Realistic Vision
            # painted nude people for prompts without any people (tested).
            cmd += ["--cfg-scale", "1.5", "-n", negative] if negative else ["--cfg-scale", "1"]
        else:
            cmd = [str(exe), *model_args(comp), "-p", prompt, "-W", str(width), "-H", str(height),
                   "--steps", str(steps or m["steps"]), "--cfg-scale", str(cfg or m["cfg"]),
                   "--sampling-method", m.get("sampler", "euler_a"), "-s", str(seed), "-o", str(out)]
            if m.get("cfg", 7) > 1:            # distilled models (cfg 1) ignore the negative prompt
                cmd += ["-n", negative]
            if m.get("scheduler"):
                cmd += ["--scheduler", m["scheduler"]]
            cmd += m.get("extra", [])          # model-specific options, e.g. Qwen-Image Turbo's fixed schedule
        if init is not None:
            cmd += ["-i", str(init), "--strength", str(strength)]
        vram = hw.get("vram_mb", 0)
        if backend == "cpu":
            cmd += ["-t", str(hw["cores"])]
        else:
            if vram < 6144:
                cmd += ["--vae-tiling"]
            if vram and vram < m.get("vram_mb", 3000) + 2048 and m.get("arch") != "sd15":
                cmd += ["--offload-to-cpu"]   # keep weights in RAM, stream them to the GPU as needed
        return cmd

    def _fix_faces(self, exe: Path, comp: catalog.Component, backend: str, hw: dict, path: Path, prompt: str,
                   negative: str, seed: int, steps: int | None, cfg: float | None,
                   on_progress: Callable[[float], None] | None, is_cancelled: Callable[[], bool] | None) -> None:
        """Face detailer: each face is cut out, repainted lightly at 512x512 (where the model draws eyes,
        skin and lips well, instead of at the ~90 px it got in the full picture) and blended back."""
        boxes = realism.find_faces(path)
        for k, box in enumerate(boxes):
            lo, hi = k / len(boxes), (k + 1) / len(boxes)
            if on_progress:
                on_progress(lo)
            crop_in, crop_out = path.with_name(f"{path.stem}.face{k}.png"), path.with_name(f"{path.stem}.face{k}.out.png")
            realism.cut_face(path, box, crop_in)
            # The small fast decoder is fine here: the face is shrunk back afterwards, which hides it.
            # real=False -> guidance 1 in CPU fast mode: at this light strength it looked the same as 1.5
            # (the painted picture already fixes the look) and took 75 s instead of ~125 s.
            cmd = self._cmd(exe, comp, backend, hw, realism.face_prompt(prompt), negative, realism.FACE_SIZE,
                            realism.FACE_SIZE, seed + 1 + k, crop_out, steps, cfg, real=False, tiny_decoder=True,
                            init=crop_in, strength=realism.FACE_STRENGTH)
            try:
                _run_sd(cmd, exe, crop_out, "Face detailer",
                        (lambda p, lo=lo, hi=hi: on_progress(lo + (hi - lo) * p)) if on_progress else None,
                        is_cancelled)
                realism.paste_face(path, box, crop_out)
            except Cancelled:
                raise
            except RuntimeError:
                pass        # a failed touch-up keeps the picture as painted rather than failing the whole job
            finally:
                crop_in.unlink(missing_ok=True)
                crop_out.unlink(missing_ok=True)


def _run_sd(cmd: list[str], exe: Path, out: Path, what: str,
            on_progress: Callable[[float], None] | None, is_cancelled: Callable[[], bool] | None,
            phases: list[tuple[float, float]] | None = None, steps: int | None = None) -> Path:
    """Run stable-diffusion.cpp, stream its step counter as progress, log everything to sd.log."""
    log = config.LOGS / "sd.log"
    phase = [0]
    proc = subprocess.Popen(cmd, cwd=exe.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=config.NO_WINDOW)
    config.full_speed(proc)
    tail = b""
    assert proc.stdout
    with open(log, "ab") as fh:
        fh.write(b"\n$ " + " ".join(cmd).encode("utf-8", "replace") + b"\n")
        while True:
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
            if not chunk:
                break
            fh.write(chunk)
            tail = (tail + chunk)[-4000:]
            # Progress bars look like "|====>   | 6/20 - 6.78s/it". Bars ending in MB/s or GB/s are file
            # loading, not work, so they are skipped. With `phases` = [(lo, hi) sampling, (lo, hi) decode],
            # the bars after "sampling completed" (video VAE decode tiles) fill the second slice.
            if phases and b"sampling completed" in chunk:
                phase[0] = 1
                if on_progress:
                    on_progress(phases[1][0])
            hits = [(int(i), int(n)) for i, n, unit in _STEP_RE.findall(chunk) if b"B/s" not in unit]
            if phases and phase[0] == 0 and steps:
                hits = [h for h in hits if h[1] == steps]     # other short bars before sampling aren't steps
            if hits and on_progress:
                i, n = hits[-1]
                if n:
                    lo, hi = phases[phase[0]] if phases else (0.0, 1.0)
                    on_progress(lo + (hi - lo) * i / n)
            if is_cancelled and is_cancelled():
                proc.kill()
                raise Cancelled()
    rc = proc.wait()
    if rc != 0 or not out.exists():
        text = tail.decode("utf-8", "replace")
        if re.search(r"cannot make enough memory|out of memory|failed to allocate", text, re.I):
            free, total = hardware.free_vram_mb(), hardware.detect().get("vram_mb", 0)
            others = hardware.other_gpu_programs()
            hint = (f" Another program is using the graphics card: {'; '.join(others)}. Close it and try again."
                    if others else " Close other programs that use the graphics card (games, other AI apps) and try again.")
            raise RuntimeError(f"Not enough free graphics memory: only {free} MB of {total} MB is free right now.{hint}")
        msg = text.strip().splitlines()[-8:]
        if not msg:
            # Exited before printing anything: Windows couldn't start it (0xC0000135 = a DLL is missing).
            code = rc & 0xFFFFFFFF
            if code == 0xC0000135:
                raise RuntimeError(f"{what} couldn't start: a Windows component it needs (a Microsoft C++ runtime DLL) "
                                   "is missing. Install the Microsoft Visual C++ Redistributable (x64) and try again.")
            msg = [f"The engine stopped without a message (exit code 0x{code:08X}). See logs\\sd.log in the data folder."]
        raise RuntimeError(f"{what} failed:\n" + "\n".join(msg))
    return out


# Wan's standard negative prompt (it was trained with this Chinese list): oversaturated, static, blurry,
# subtitles, still frame, grey, worst quality, JPEG artefacts, deformed hands/faces, extra limbs, crowds...
WAN_NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
                "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，"
                "形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")


class VideoEngine:
    """Short AI clips with Wan through stable-diffusion.cpp (`-M vid_gen`)."""

    def installed(self) -> list[catalog.Component]:
        return catalog.installed("video")

    def default_model(self) -> str:
        wanted = config.load_settings().get("video_model")
        have = self.installed()
        if wanted and any(c.id == wanted for c in have):
            return wanted
        if not have:
            raise RuntimeError("No video model installed. Open Models → Video to download one.")
        return have[0].id

    def generate(self, prompt: str, out: Path, init_image: Path | None = None, seed: int = -1,
                 model_id: str | None = None, on_progress: Callable[[float], None] | None = None,
                 is_cancelled: Callable[[], bool] | None = None,
                 width: int | None = None, height: int | None = None) -> Path:
        hw = hardware.detect()
        exe, backend = catalog.engine_exe("image", hw["backend"])
        comp = catalog.get(model_id or self.default_model())
        m = comp.meta
        if backend != "cpu":
            llm.stop()
        seed = seed if seed >= 0 else random.randint(0, 2**31 - 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        # Fast: the tiny TAEHV decoder (22 MB). Measured on a 4 GB RTX 3050: decode 1.4 s instead of ~220 s,
        # a clip in ~2.3 min instead of ~6, slightly softer detail, first frame still true to the picture.
        tae = next((f for f in comp.files if f.role == "tae"), None)
        fast = (config.load_settings().get("video_quality", "fast") == "fast" and tae is not None
                and (config.DATA / tae.dest).exists())
        prompt, negative = safety.apply(prompt, WAN_NEGATIVE)   # what was asked for, clothed: every clip
        cmd = [str(exe), "-M", "vid_gen", *model_args(comp, skip=() if fast else ("tae",)),
               "-p", prompt, "-n", negative,
               "-W", str(width or m["width"]), "-H", str(height or m["height"]), "--video-frames", str(m["frames"]),
               "--fps", str(m["fps"]), "--steps", str(m["steps"]), "--cfg-scale", str(m["cfg"]),
               "--sampling-method", "euler", "--flow-shift", str(m["flow_shift"]), "-s", str(seed),
               "-o", str(out)]
        if init_image is not None and m.get("i2v"):
            cmd += ["-i", str(init_image)]
        if backend == "cpu":
            cmd += ["-t", str(hw["cores"])]
        else:
            vram = hw.get("vram_mb", 0)
            cmd += ["--vae-tiling"]           # (the Fast test ran with it too)
            if vram < 10240 and not fast:
                # Measured on a 4 GB RTX 3050: the default 256 px tiles run out of memory and the engine
                # retries smaller (426 s decode); asking for 128 px tiles with less overlap up front, plus
                # temporal tiling, decodes the same clip in ~220 s with no visible seams.
                cmd += ["--temporal-tiling", "--vae-tile-size", "128x128", "--vae-tile-overlap", "0.25"]
            if vram < m.get("vram_mb", 8000) + 2048:
                cmd += ["--offload-to-cpu"]
        t0 = time.monotonic()
        path = _run_sd(cmd, exe, out, "Video engine", on_progress, is_cancelled,
                       # Best: decoding is ~2/3 of the time on 4 GB; Fast: it takes seconds
                       phases=[(0.0, 0.97), (0.97, 1.0)] if fast else [(0.0, 0.35), (0.35, 1.0)], steps=m["steps"])
        timings.record(f"video:{comp.id}:{'fast' if fast else 'best'}", time.monotonic() - t0)
        return path


image_engine = ImageEngine()
video_engine = VideoEngine()
