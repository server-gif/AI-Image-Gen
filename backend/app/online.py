"""Online image models: Google's Nano Banana 3 (Gemini API) and Meta's Muse Image 2 (Meta Model API).

Unlike every other model in the app these run on the provider's servers: the prompt is sent to Google or
Meta, and the picture is billed to the user's own API key (neither API has a free tier; the free use people
know is inside the Gemini and Meta AI apps). So they are opt-in: nothing is sent unless the user adds a key
and picks one of these models. Keys stay in data/online_keys.json on this PC and are never sent to the page.
"""
from __future__ import annotations

import base64
import io
import json
import threading
from pathlib import Path

import httpx
from PIL import Image

from . import config

KEYS_FILE = config.DATA / "online_keys.json"
_lock = threading.Lock()

PROVIDERS = {
    "google": {"name": "Google", "key_url": "https://aistudio.google.com/apikey",
               "key_help": "Gemini API key from Google AI Studio (billing must be on: the API has no free tier)"},
    "meta": {"name": "Meta", "key_url": "https://dev.meta.ai",
             "key_help": "Meta Model API key from dev.meta.ai"},
}

# Prices are the providers' published per-picture rates at the size used here (December 2026).
MODELS = {
    "online-nano-banana-3": {"name": "Nano Banana 3 (Google, online)", "provider": "google",
                             "model": "gemini-nano-banana-3", "price": "about $0.034 per picture"},
    "online-muse-image-2": {"name": "Muse Image 2 (Meta, online)", "provider": "meta",
                            "model": "muse-image-2.0", "price": "about $0.01 per picture"},
}

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_REVISION = "2026-05-20"
META_URL = "https://api.meta.ai/v1/images/generations"
_RATIO = {"portrait": "9:16", "square": "1:1", "landscape": "16:9"}
_META_SIZE = {"portrait": "1024x1536", "square": "1024x1024", "landscape": "1536x1024"}
TIMEOUT = httpx.Timeout(30.0, read=180.0)


def is_online(model_id: str | None) -> bool:
    return bool(model_id) and model_id in MODELS


# ---------------------------------------------------------------- keys (kept on this PC only)
def _load() -> dict:
    try:
        data = json.loads(KEYS_FILE.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def has_key(provider: str) -> bool:
    return bool(_load().get(provider))


def set_key(provider: str, key: str) -> None:
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    with _lock:
        data = _load()
        key = key.strip()
        if key:
            data[provider] = key
        else:
            data.pop(provider, None)
        KEYS_FILE.write_text(json.dumps(data, indent=2), "utf-8")


def models_for_ui() -> list[dict]:
    """What the Image page lists: never the keys themselves, only whether one is set."""
    return [{"id": mid, "name": m["name"], "online": True, "provider": m["provider"],
             "provider_name": PROVIDERS[m["provider"]]["name"], "price": m["price"],
             "ready": has_key(m["provider"]), "key_url": PROVIDERS[m["provider"]]["key_url"],
             "key_help": PROVIDERS[m["provider"]]["key_help"]} for mid, m in MODELS.items()]


# ---------------------------------------------------------------- generation
def generate(model_id: str, prompt: str, out: Path, aspect: str = "portrait") -> Path:
    """Paint one picture online and save it as PNG at `out`."""
    m = MODELS[model_id]
    key = _load().get(m["provider"])
    if not key:
        raise RuntimeError(f"Add your {PROVIDERS[m['provider']]['name']} API key to use {m['name']}.")
    raw = _gemini(m["model"], key, prompt, aspect) if m["provider"] == "google" else _meta(m["model"], key, prompt, aspect)
    with Image.open(io.BytesIO(raw)) as im:
        im.convert("RGB").save(out, "PNG")
    return out


def _gemini(model: str, key: str, prompt: str, aspect: str) -> bytes:
    body = {"model": model, "input": [{"type": "text", "text": prompt}],
            "response_format": {"type": "image", "aspect_ratio": _RATIO.get(aspect, "9:16"), "image_size": "1K"}}
    r = _post(GEMINI_URL, body, {"x-goog-api-key": key, "Api-Revision": GEMINI_REVISION}, "Google")
    for step in r.get("steps", []):
        if step.get("type") == "model_output":
            for part in step.get("content", []):
                if part.get("type") == "image" and part.get("data"):
                    return base64.b64decode(part["data"])
    text = " ".join(p.get("text", "") for s in r.get("steps", []) for p in s.get("content", []) if p.get("type") == "text")
    raise RuntimeError("Google didn't return a picture" + (f": {text.strip()[:300]}" if text.strip() else
                                                           " (the prompt may have been blocked). Try other words."))


def _meta(model: str, key: str, prompt: str, aspect: str) -> bytes:
    body = {"model": model, "prompt": prompt, "n": 1, "size": _META_SIZE.get(aspect, "1024x1536")}
    r = _post(META_URL, body, {"Authorization": f"Bearer {key}"}, "Meta")
    for item in r.get("data", []):
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if item.get("url"):
            return httpx.get(item["url"], timeout=TIMEOUT, follow_redirects=True).content
    raise RuntimeError("Meta didn't return a picture (the prompt may have been blocked). Try other words.")


def _post(url: str, body: dict, headers: dict, who: str) -> dict:
    try:
        r = httpx.post(url, json=body, headers={"Content-Type": "application/json", **headers}, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Couldn't reach {who}: check the internet connection ({type(exc).__name__}).") from exc
    if r.status_code in (401, 403):
        raise RuntimeError(f"{who} refused the API key. Check it, and that billing is on for it.")
    if r.status_code == 429:
        raise RuntimeError(f"{who} says the limit or credit for this API key is used up. Try later or check billing.")
    if r.status_code >= 400:
        try:
            err = r.json().get("error")
            msg = err.get("message") if isinstance(err, dict) else err
        except ValueError:
            msg = r.text
        raise RuntimeError(f"{who} returned an error: {str(msg or r.status_code)[:300]}")
    return r.json()
