""""Real photo" mode: pictures that look like camera photos of real people, not AI renders.

Four parts, used with any image model:
  1. a photographic prompt (real camera and lens, unretouched; skin texture only when people are asked for),
  2. a negative prompt against the typical AI look (plastic/airbrushed skin, CGI, doll faces) and the
     typical AI mistakes (distorted faces, odd eyes, wrong body proportions),
  3. a face detailer: every face is found (YuNet, ~230 KB) and repainted lightly at 512x512, where SD 1.5
     draws eyes, skin and lips well, instead of at the ~90 px a face gets in a full-body picture,
  4. a light photo finish: calmer colours, a soft vignette and gentle sharpening (no grain: it
     showed up as noise dots).
Skipped for the illustration styles (anime, 3D cartoon, watercolor, comic).
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import config, safety

# Camera, lens, film and "candid" words describe portraits: Realistic Vision and similar models answer
# them with a person (often unclothed), whatever the prompt says. So they are only for prompts about people;
# scenes, products and designs get neutral photo words (tested: a banner prompt then paints a banner).
REAL_PROMPT = ("RAW candid photo, shot on Canon EOS R5, 50mm lens, Kodak Portra 400 colors, natural light, "
               "muted true-to-life colors, unretouched, documentary photography")
SCENE_PROMPT = "photograph, natural light, true-to-life colors, unretouched"
# Only for prompts about people: added to a banner, a street or a product, skin words make the model
# paint a person (often unclothed) instead of what was asked for.
PERSON_PROMPT = "realistic skin texture with visible pores and small imperfections, natural hair strands"

REAL_NEGATIVE = ("3d render, cgi, cartoon, anime, illustration, painting, digital art, doll, wax figure, "
                 "hyperrealistic, glamour, plastic skin, airbrushed, smooth skin, porcelain skin, beauty filter, "
                 "makeup heavy, oversaturated, vibrant colors, hdr, glossy, deformed face, distorted face, "
                 "asymmetric eyes, cross-eyed, lazy eye, bad teeth, bad anatomy, bad proportions, long neck, "
                 "extra limbs, extra fingers, fused fingers, mutated hands, blurry, watermark, text")

# Words people add to "make it real" that, for Stable Diffusion, mean the polished digital-art look instead:
# they come from captions of renders and retouched glamour shots, not of camera photos.
_AI_BOOSTERS = re.compile(
    r"\b(ultra[- ]?realistic|hyper[- ]?realistic|photo[- ]?realistic|ultra[- ]?detailed|highly detailed|"
    r"extremely detailed|(?:8|16|4)k(?: (?:detail|uhd|resolution|quality))?|uhd|masterpiece|best quality|"
    r"high[- ]quality|flawless(?: yet)?(?: skin)?|perfect (?:skin|face|body)|stunning|cinematic(?: lighting)?|"
    r"octane(?: render)?|unreal engine|award[- ]winning|trending on artstation|sharp focus|"
    r"(?:not|doesn'?t look) (?:ai|AI)[- ]generated)\b", re.I)

UPSCALE_STRENGTH = 0.85  # mostly Real-ESRGAN: 0.5 (half plain enlargement) left pictures blurry (tested)

FACE_PROMPT = ("natural eyes with clear irises, realistic skin texture with pores, natural lips, in focus")

NON_PHOTO_STYLES = {"anime", "3d", "watercolor", "comic"}

FACE_MODEL = config.DATA / "models" / "fast" / "face_yunet.onnx"
FACE_SIZE = 512          # SD 1.5's native size: where it paints faces best
FACE_STRENGTH = 0.35     # tested 0.35 and 0.5: 0.35 fixes eyes and skin and keeps the person's look and pose
MAX_FACES = 3
MIN_FACE_PX = 20         # smaller than this is a face in a crowd: not worth a pass


def applies(style: str, real: bool) -> bool:
    return real and style not in NON_PHOTO_STYLES


def enhance(prompt: str, negative: str) -> tuple[str, str]:
    """Prompt and negative prompt for Real photo mode (the person's own negative words are kept)."""
    prompt = clean_prompt(prompt)
    real = f"{REAL_PROMPT}, {PERSON_PROMPT}" if safety.mentions_person(prompt) else SCENE_PROMPT
    prompt = f"{prompt}, {real}" if prompt else real
    negative = f"{negative.strip()}, {REAL_NEGATIVE}" if negative.strip() else REAL_NEGATIVE
    return prompt, negative


def clean_prompt(prompt: str) -> str:
    """Drop the 'AI booster' words, then tidy the commas and spaces they leave behind."""
    p = _AI_BOOSTERS.sub("\x00", prompt.replace("\n", ", "))
    p = re.sub(r"(?:\s*,)?\s*\x00", "", p)      # each removed word takes the comma before it along
    p = re.sub(r"\s*,(\s*,)+", ",", p)          # ", ," -> ","
    p = re.sub(r"\s{2,}", " ", p)
    return p.strip(" ,.")


def face_prompt(prompt: str) -> str:
    """The person's whole prompt plus face detail: a generic 'a face' prompt changes who the person is."""
    return f"{prompt}, {FACE_PROMPT}"


# ---------------------------------------------------------------- face detailer
def can_fix_faces() -> bool:
    if not FACE_MODEL.exists():
        return False
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False
    return True


def find_faces(path: Path) -> list[tuple[int, int, int, int]]:
    """Square boxes (x0, y0, x1, y1) around each face, about 2x the face so hair and jaw blend in."""
    import cv2
    im = cv2.imread(str(path))
    if im is None:
        return []
    h, w = im.shape[:2]
    det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (w, h), 0.7)
    _, faces = det.detect(im)
    if faces is None:
        return []
    boxes = []
    for f in sorted(faces, key=lambda f: -f[2] * f[3])[:MAX_FACES]:
        x, y, fw, fh = (float(v) for v in f[:4])
        if min(fw, fh) < MIN_FACE_PX:
            continue
        side = int(min(max(fw, fh) * 2.0, w, h))
        x0 = int(min(max(0, x + fw / 2 - side / 2), w - side))
        y0 = int(min(max(0, y + fh / 2 - side / 2), h - side))
        boxes.append((x0, y0, x0 + side, y0 + side))
    return boxes


def cut_face(path: Path, box: tuple[int, int, int, int], out: Path) -> None:
    Image.open(path).convert("RGB").crop(box).resize((FACE_SIZE, FACE_SIZE), Image.LANCZOS).save(out)


def paste_face(path: Path, box: tuple[int, int, int, int], face: Path) -> None:
    """Blend the repainted face back through a soft oval mask, so no edge shows."""
    im = Image.open(path).convert("RGB")
    size = (box[2] - box[0], box[3] - box[1])
    f = Image.open(face).convert("RGB").resize(size, Image.LANCZOS)
    mask = Image.new("L", size, 0)
    pad = int(size[0] * 0.12)
    ImageDraw.Draw(mask).ellipse((pad, pad, size[0] - pad, size[1] - pad), 255)
    mask = mask.filter(ImageFilter.GaussianBlur(size[0] * 0.08))
    im.paste(f, box[:2], mask)
    im.save(path)


# ---------------------------------------------------------------- finish
def photo_finish(path: Path, seed: int = 0) -> None:
    """A light camera-like finish, in place: slightly calmer colours than SD's vivid output, a soft lens
    vignette and a gentle sharpen. No film grain, colour fringing or JPEG recompression: on the small
    pictures a CPU paints, those showed up as noise dots and blur ("blurry, dotted" pictures)."""
    im = Image.open(path).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255.0
    H, W = a.shape[:2]
    luma = (a @ np.array([0.299, 0.587, 0.114], dtype=np.float32))[..., None]
    a = luma + (a - luma) * 0.92                 # a little less saturated than SD's output
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r2 = ((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2
    a *= (1.0 - 0.03 * r2)[..., None]            # soft lens vignette
    out = Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
    out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=70, threshold=3)).save(path)
