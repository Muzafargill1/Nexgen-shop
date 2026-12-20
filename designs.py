"""Design banana: Gemini Image / OpenRouter Image -> Pollinations -> local fallback."""
import base64
import glob
import random
import re
import time
from io import BytesIO
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

from common import ROOT, env

INBOX = ROOT / "designs_inbox"
MAX_SIDE = 4800
MAX_BYTES = 3_500_000
DARK_WORDS = ("black", "navy", "dark", "forest", "maroon", "charcoal", "brown", "royal", "purple", "burgundy",
              "bottle", "military", "indigo", "midnight", "graphite", "espresso", "storm", "heather navy")
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
]

_IMG_AI = {"gemini_dead": False, "openrouter_dead": False}

# Aapke diye hue image model IDs (priority order):
# gemini-nano-banana-3 -> gemini-3-pro-image
_DEFAULT_GEMINI_IMAGE_MODELS = "gemini-nano-banana-3,gemini-3-pro-image"


# ---------- fonts / colors ----------
def find_font():
    own = env("FONT_PATH")
    paths = ([own] if own else []) + sorted(glob.glob(str(ROOT / "fonts" / "*.ttf"))) + FONT_CANDIDATES
    for p in paths:
        try:
            ImageFont.truetype(p, 20)
            return p
        except OSError:
            continue
    return None


def load_font(size):
    path = find_font()
    if path:
        return ImageFont.truetype(path, int(size))
    return ImageFont.load_default(size=int(size))


def text_color_for(colors):
    name = " ".join(colors).lower()
    override = env("TEXT_COLOR")
    if override:
        return override
    return "white" if any(w in name for w in DARK_WORDS) else "black"


def canvas_size(w, h):
    k = min(1.0, MAX_SIDE / max(w, h))
    return max(int(w * k), 200), max(int(h * k), 200)


# ---------- AI image helpers ----------
def _clean_key(k):
    return re.sub(r"\s+", "", str(k or "").strip().strip("\"'"))


def _gemini_image_models():
    raw = env("GEMINI_IMAGE_MODELS") or env("GEMINI_IMAGE_MODEL") or _DEFAULT_GEMINI_IMAGE_MODELS
    return [m.strip() for m in str(raw).split(",") if m.strip()]


def _gemini_image(prompt):
    key = _clean_key(env("GEMINI_API_KEY") or "")
    if not key:
        _IMG_AI["gemini_dead"] = True
        return None

    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    full_prompt = prompt + ", no text, no letters, isolated on plain white background, flat vector style, centered, high detail"

    for model in _gemini_image_models():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = {
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        try:
            r = requests.post(url, headers=headers, json=body, timeout=150)
        except Exception as e:
            print(f"  gemini image network fail ({model}): {str(e)[:100]}")
            continue
        if r.status_code == 404:
            print(f"  gemini image model not found: {model}")
            continue
        if r.status_code >= 400:
            print(f"  gemini image fail {r.status_code} ({model}): {r.text[:140]}")
            if r.status_code in (400, 401, 403):
                _IMG_AI["gemini_dead"] = True
                return None
            continue
        try:
            data = r.json()
            parts = data["candidates"][0]["content"]["parts"]
        except Exception as e:
            print(f"  gemini image parse fail ({model}): {str(e)[:100]}")
            continue
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                try:
                    raw = base64.b64decode(inline["data"])
                    img = Image.open(BytesIO(raw))
                    print(f"  art: Gemini image ({model})")
                    return img
                except Exception as e:
                    print(f"  gemini image decode fail: {str(e)[:80]}")
        print(f"  gemini image: jawab mein image nahi mili ({model})")

    _IMG_AI["gemini_dead"] = True
    return None


def _extract_openrouter_image(data):
    try:
        msg = data["choices"][0]["message"]
    except Exception:
        return None

    def from_url(url):
        if isinstance(url, str) and url.startswith("data:image"):
            try:
                b64 = url.split(",", 1)[1]
                return Image.open(BytesIO(base64.b64decode(b64)))
            except Exception:
                return None
        return None

    imgs = msg.get("images") or []
    for item in imgs:
        if not isinstance(item, dict):
            continue
        url = None
        if isinstance(item.get("image_url"), dict):
            url = item["image_url"].get("url")
        elif isinstance(item.get("url"), str):
            url = item["url"]
        img = from_url(url)
        if img:
            return img
        if item.get("b64_json"):
            try:
                return Image.open(BytesIO(base64.b64decode(item["b64_json"])))
            except Exception:
                pass

    content = msg.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "image_url":
                iu = item.get("image_url")
                url = iu.get("url") if isinstance(iu, dict) else None
                img = from_url(url)
                if img:
                    return img
    return None


def _openrouter_image(prompt):
    key = _clean_key(env("OPENROUTER_API_KEY") or "")
    if not key:
        _IMG_AI["openrouter_dead"] = True
        return None

    raw_models = env("OPENROUTER_IMAGE_MODELS") or (
        "google/gemini-2.5-flash-image-preview,"
        "google/gemini-2.5-flash-image,"
        "google/gemini-2.0-flash-exp:free,"
        "black-forest-labs/flux-schnell"
    )
    models = [m.strip() for m in str(raw_models).split(",") if m.strip()]
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": env("OPENROUTER_REFERER", "https://github.com"),
        "X-Title": "pod-autopilot",
    }
    full_prompt = prompt + ", no text, no letters, isolated on plain white background, flat vector style, centered, high detail"

    for model in models:
        body = {
            "model": model,
            "messages": [{"role": "user", "content": full_prompt}],
            "modalities": ["image", "text"],
        }
        try:
            r = requests.post(OPENROUTER_BASE_URL, headers=headers, json=body, timeout=150)
        except Exception as e:
            print(f"  openrouter image network fail ({model}): {str(e)[:80]}")
            continue
        if r.status_code >= 400:
            print(f"  openrouter image fail {r.status_code} ({model}): {r.text[:120]}")
            if r.status_code in (401, 402, 403):
                _IMG_AI["openrouter_dead"] = True
                return None
            continue
        try:
            data = r.json()
        except Exception:
            continue
        img = _extract_openrouter_image(data)
        if img:
            print(f"  art: OpenRouter image ({model})")
            return img

    # dynamic discovery of image-capable models
    try:
        mr = requests.get("https://openrouter.ai/api/v1/models",
                          headers={"Authorization": f"Bearer {key}"}, timeout=30)
        if mr.status_code < 400:
            items = mr.json().get("data", [])
            dyn = []
            for m in items:
                if not isinstance(m, dict):
                    continue
                arch = m.get("architecture") or {}
                modality = str(arch.get("modality") or "")
                mid = str(m.get("id") or "")
                if "image" in modality and "->image" in modality:
                    dyn.append(mid)
            dyn.sort(key=lambda x: 0 if x.endswith(":free") else 1)
            for model in dyn[:5]:
                body = {
                    "model": model,
                    "messages": [{"role": "user", "content": full_prompt}],
                    "modalities": ["image", "text"],
                }
                try:
                    r = requests.post(OPENROUTER_BASE_URL, headers=headers, json=body, timeout=150)
                except Exception:
                    continue
                if r.status_code >= 400:
                    continue
                try:
                    data = r.json()
                except Exception:
                    continue
                img = _extract_openrouter_image(data)
                if img:
                    print(f"  art: OpenRouter image ({model})")
                    return img
    except Exception:
        pass

    _IMG_AI["openrouter_dead"] = True
    return None


# ---------- art ----------
def fallback_art(idea):
    img = Image.new("RGBA", (1024, 1024), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([70, 70, 954, 954], radius=48, outline=(30, 30, 30, 255), width=14)
    d.ellipse([250, 220, 774, 744], fill=(240, 240, 240, 255), outline=(30, 30, 30, 255), width=12)
    d.ellipse([330, 300, 694, 664], fill=(200, 40, 40, 255))
    word = (idea.get("slogan") or "POD").strip().upper()[:1] or "P"
    font = load_font(260)
    tw = d.textlength(word, font=font)
    d.text(((1024 - tw) / 2, 360), word, font=font, fill=(255, 255, 255, 255))
    return img


def _pollinations_image(prompt):
    token = env("POLLINATIONS_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    models = ["flux", "turbo"]
    last = "unknown"
    for attempt in range(4):
        model = models[min(attempt // 2, len(models) - 1)]
        params = {"width": 1024, "height": 1024, "nologo": "true", "model": model,
                  "seed": random.randint(1, 10**6)}
        if not token:
            params["referrer"] = "pod-autopilot"
        try:
            time.sleep(16 if attempt == 0 else min(60, 20 + 10 * attempt))
            r = requests.get(
                "https://image.pollinations.ai/prompt/" + quote(prompt),
                params=params, headers=headers, timeout=180,
            )
        except requests.RequestException as e:
            last = f"network: {e}"
            continue
        if r.status_code in (402, 429, 500, 502, 503, 504) or r.status_code >= 400:
            last = f"{model} {r.status_code}: {r.text[:120]}"
            continue
        try:
            return Image.open(BytesIO(r.content))
        except Exception as e:
            last = f"bad image: {e}"
            continue
    print(f"  pollinations fail ({last})")
    return None


def build_art(idea):
    manual = INBOX / f"{idea['slug']}.png"
    if manual.exists():
        return Image.open(manual)

    prompt = idea["art_prompt"] + ", no text, no letters, isolated on plain white background"

    # 1) Gemini image (gemini-nano-banana-3 / gemini-3-pro-image)
    if not _IMG_AI["gemini_dead"]:
        img = _gemini_image(prompt)
        if img:
            return img

    # 2) OpenRouter image
    if not _IMG_AI["openrouter_dead"]:
        img = _openrouter_image(prompt)
        if img:
            return img

    # 3) Pollinations
    if env("IMAGE_PROVIDER", "pollinations") == "pollinations":
        img = _pollinations_image(prompt)
        if img:
            print("  art: Pollinations image")
            return img

    # 4) local fallback
    print("  art: local fallback art")
    return fallback_art(idea)


def remove_bg(img):
    img = img.convert("RGBA")
    if img.getextrema()[3][0] < 255:
        return img
    try:
        from rembg import remove
        return remove(img)
    except ImportError:
        px = img.load()
        w, h = img.size
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if r > 240 and g > 240 and b > 240:
                    px[x, y] = (r, g, b, 0)
        return img


# ---------- text helpers ----------
def _wrap(words, font, draw, max_w):
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def text_block(text, w, h, color):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    words = str(text).upper().split()
    if not words:
        return img
    size = int(h * 0.5)
    while size > 30:
        font = load_font(size)
        lines = _wrap(words, font, d, w * 0.9)
        lh = size * 1.2
        if lh * len(lines) <= h * 0.9 and all(d.textlength(x, font=font) <= w * 0.92 for x in lines):
            break
        size -= 20
    font = load_font(size)
    lines = _wrap(words, font, d, w * 0.9)
    lh = size * 1.2
    y = (h - lh * len(lines)) / 2
    for line in lines:
        tw = d.textlength(line, font=font)
        d.text(((w - tw) / 2, y), line, font=font, fill=color)
        y += lh
    return img


def compose_front(art, slogan, size, color):
    w, h = size
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    art = remove_bg(art)
    bbox = art.getbbox()
    if bbox:
        art = art.crop(bbox)
    has_text = bool(slogan)
    max_w, max_h = int(w * 0.94), int(h * (0.76 if has_text else 0.94))
    k = min(max_w / art.width, max_h / art.height)
    art = art.resize((max(int(art.width * k), 1), max(int(art.height * k), 1)), Image.LANCZOS)
    top = int(h * 0.03)
    canvas.paste(art, ((w - art.width) // 2, top), art)
    if has_text:
        zone_top = top + art.height + int(h * 0.02)
        zone_h = max(h - zone_top - int(h * 0.02), int(h * 0.1))
        block = text_block(slogan, w, zone_h, color)
        canvas.alpha_composite(block, (0, min(zone_top, h - zone_h)))
    return canvas


def compose_position(position, idea, art, size, color):
    w, h = canvas_size(*size)
    if position == "front":
        return compose_front(art, idea.get("slogan", ""), (w, h), color)
    if position == "back":
        txt = (idea.get("back_text") or "").strip()
        return text_block(txt, w, h, color) if txt else None
    if "sleeve" in position:
        txt = (idea.get("sleeve_text") or "").strip()
        if not txt:
            return None
        if h >= w:
            return text_block(txt, h, w, color).rotate(90, expand=True)
        return text_block(txt, w, h, color)
    return None


def save_png(img, path):
    for _ in range(6):
        img.save(path, optimize=True)
        if path.stat().st_size < MAX_BYTES:
            return path
        img = img.resize((int(img.width * 0.8), int(img.height * 0.8)), Image.LANCZOS)
    return path
