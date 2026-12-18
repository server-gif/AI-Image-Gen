"""Sharp, high-resolution output: Real-ESRGAN General x4v3 (the 4.8 MB "compact" model) through onnxruntime.

stable-diffusion.cpp's own ESRGAN mode only runs the big RRDB model, measured at 814 s for one picture on a
4-core CPU. The compact model on onnxruntime adds real detail (hair strands, skin, fabric) in seconds.
The ONNX export (Qualcomm AI Hub) takes fixed 128x128 RGB tiles in [0, 1] and returns 512x512, so the
picture is cut into overlapping tiles; only each tile's centre is kept, which hides the tile seams.
"""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from . import config

MODEL = config.DATA / "models" / "upscale" / "real_esrgan_general_x4v3.onnx"
TILE, SCALE, PAD = 128, 4, 12      # PAD: overlap on each side that is computed but thrown away


def available() -> bool:
    if not MODEL.exists():
        return False
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


@functools.lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    return ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def upscale(src: Path, out: Path, factor: float = 2.0, on_progress: Callable[[float], None] | None = None,
            is_cancelled: Callable[[], bool] | None = None, strength: float = 1.0) -> Path:
    """Upscale x4 with the model, then resize to `factor` x the original with Lanczos (sharper than x2 directly).

    `strength` < 1 mixes in a plain Lanczos enlargement: the model alone smooths skin and hair into brush
    strokes (a give-away of AI pictures); half and half keeps its sharp edges and the picture's real texture."""
    sess = _session()
    name = sess.get_inputs()[0].name
    im = Image.open(src).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255.0
    h, w = a.shape[:2]
    padded = np.pad(a, ((PAD, PAD + TILE), (PAD, PAD + TILE), (0, 0)), mode="reflect")
    step = TILE - 2 * PAD
    big = np.zeros((h * SCALE, w * SCALE, 3), dtype=np.float32)
    ys, xs = range(0, h, step), range(0, w, step)
    total, done = len(ys) * len(xs), 0
    for y in ys:
        for x in xs:
            if is_cancelled and is_cancelled():
                from .jobs import Cancelled
                raise Cancelled()
            tile = padded[y:y + TILE, x:x + TILE].transpose(2, 0, 1)[None]
            res = sess.run(None, {name: np.ascontiguousarray(tile)})[0][0].transpose(1, 2, 0)
            ch, cw = min(step, h - y), min(step, w - x)
            big[y * SCALE:(y + ch) * SCALE, x * SCALE:(x + cw) * SCALE] = \
                res[PAD * SCALE:(PAD + ch) * SCALE, PAD * SCALE:(PAD + cw) * SCALE]
            done += 1
            if on_progress:
                on_progress(done / total)
    result = Image.fromarray((np.clip(big, 0, 1) * 255 + 0.5).astype(np.uint8))
    size = (round(w * factor), round(h * factor))
    if factor != SCALE:
        result = result.resize(size, Image.LANCZOS)
    if strength < 1.0:
        result = Image.blend(im.resize(size, Image.LANCZOS), result, strength)
    result.save(out)
    return out
