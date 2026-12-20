"""Design banana: self-healing image generation.

Chain: manual inbox -> Pollinations (turbo -> flux, catch ALL errors including 402) -> HF_TOKEN
       -> Pinterest trending prompt -> FALLBACK_IMAGE_URLS -> procedural art (never fails).
"""
import glob
import hashlib
import random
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
STYLE_SUFFIX = ("flat vector illustration, bold clean design, centered composition, "
                "isolated on plain white background, no text, no letters, no words, no watermark, print-ready")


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


def _valid_image(img):
    try:
        if img is None:
            return False
        if img.width < 256 or img.height < 256:
            return False
        small = img.convert("RGB").resize((32, 32))
        pixels = list(small.getdata())
        if len(set(pixels)) < 5:
            return False
        white = sum(1 for r, g, b in pixels if r > 240 and g > 240 and b > 240)
        if white == len(pixels):
            return False
        if white / len(pixels) > 0.95:
            return False
        return True
    except Exception:
        return False


def _procedural_art(idea):
    """Always valid: deterministic abstract shapes, white bg, >= 5 colors."""
    seed_str = str(idea.get("art_prompt", idea.get("slogan", "pod")))
    seed = int(hashlib.md5(seed_str.encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    w = h = 1024
    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    palette = [(230, 57, 70), (29, 53, 87), (241, 196, 15), (42, 157, 143), (231, 111, 81), (69, 123, 157)]
    for _ in range(7):
        c = rng.choice(palette)
        r = rng.randint(120, 360)
        cx, cy = rng.randint(0, w), rng.randint(0, h)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c + (255,))
    d.ellipse([w * 0.22, h * 0.22, w * 0.78, h * 0.78], outline=(255, 255, 255, 255), width=60)
    return img


def _fetch_url_art():
    urls = [u.strip() for u in (env("FALLBACK_IMAGE_URLS", "") or "").split(",") if u.strip()]
    if not urls:
        return None
    for url in random.sample(urls, min(2, len(urls))):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code < 400 and len(r.content) > 5000:
                img = Image.open(BytesIO(r.content))
                img.load()
                if _valid_image(img):
                    return img
        except Exception as e:
            print(f"  fallback image URL fail: {str(e)[:120]}")
    return None


def _hf_art(prompt):
    token = env("HF_TOKEN")
    if not token:
        return None
    try:
        r = requests.post(
            "https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell",
            headers={"Authorization": f"Bearer {token}"},
            json={"inputs": prompt, "parameters": {"width": 1024, "height": 1024}},
            timeout=240,
        )
        if r.status_code == 200 and len(r.content) > 10000:
            img = Image.open(BytesIO(r.content))
            img.load()
            if _valid_image(img):
                return img
        else:
            print(f"  HF art fail: {r.status_code} {r.text[:120]}")
    except Exception as e:
        print(f"  HF art error: {str(e)[:120]}")
    return None


def _pollinations_art(prompt):
    """Catch ALL HTTP errors (including 402). Try turbo first (free tier), then flux."""
    token = env("POLLINATIONS_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    models = ["turbo", "flux", None]  # None = default endpoint model
    waits = [2, 8, 20, 40, 60]
    last = "unknown"
    for attempt in range(5):
        model = models[min(attempt, len(models) - 1)]
        params = {"width": 1024, "height": 1024, "nologo": "true", "enhance": "true",
                  "seed": random.randint(1, 10**6)}
        if model:
            params["model"] = model
        if not token:
            params["referrer"] = "pod-autopilot"
        try:
            time.sleep(waits[attempt])
        except Exception:
            pass
        try:
            r = requests.get("https://image.pollinations.ai/prompt/" + quote(prompt),
                             params=params, headers=headers, timeout=180)
        except Exception as e:
            last = f"network: {str(e)[:100]}"
            continue
        if r.status_code >= 400:
            last = f"{model or 'default'} {r.status_code}: {r.text[:120]}"
            continue
        try:
            img = Image.open(BytesIO(r.content))
            img.load()
            if _valid_image(img):
                return img
            last = f"{model or 'default'}: invalid image"
        except Exception as e:
            last = f"bad image: {str(e)[:100]}"
    print(f"  Pollinations fail (last: {last})")
    return None


def _pinterest_trend_art():
    if not (env("PINTEREST_INSPIRATION_BOARD_ID") or env("PINTEREST_BOARD_ID")):
        return None
    try:
        import trends
        data = trends.get_trends(force=False, niche=env("NICHE", "funny coffee lovers"))
        themes = data.get("themes", [])[:3]
        keywords = data.get("keywords", [])[:3]
        if not themes and not keywords:
            return None
        visual = themes[0] if themes else "bold minimal graphic"
        kw = keywords[0] if keywords else env("NICHE", "coffee lover")
        prompt = f"{visual}, illustration of {kw}, {STYLE_SUFFIX}"
        print(f"  Pinterest trending prompt: {prompt[:120]}")
        img = _pollinations_art(prompt)
        if img is not None:
            return img
        img = _hf_art(prompt)
        if img is not None:
            return img
    except Exception as e:
        print(f"  Pinterest trend art fail: {str(e)[:120]}")
    return None


def build_art(idea):
    """NEVER raises. Always returns valid Image."""
    try:
        manual = INBOX / f"{idea['slug']}.png"
        if manual.exists():
            try:
                img = Image.open(manual)
                img.load()
                if _valid_image(img):
                    return img
            except Exception as e:
                print(f"  manual inbox image kharab: {e}")
    except Exception:
        pass

    if env("IMAGE_PROVIDER", "pollinations") == "pollinations":
        try:
            prompt = f"{idea['art_prompt']}, {STYLE_SUFFIX}"
            img = _pollinations_art(prompt)
            if img is not None:
                return img
            img = _hf_art(prompt)
            if img is not None:
                print("  art fallback: Hugging Face FLUX")
                return img
            img = _pinterest_trend_art()
            if img is not None:
                print("  art fallback: Pinterest trending")
                return img
        except Exception as e:
            print(f"  AI art exception: {str(e)[:120]}")

    try:
        img = _fetch_url_art()
        if img is not None:
            print("  art fallback: FALLBACK_IMAGE_URLS")
            return img
    except Exception:
        pass

    print("  art fallback: procedural (always valid)")
    return _procedural_art(idea)


def remove_bg(img):
    img = img.convert("RGBA")
    try:
        if img.getextrema()[3][0] < 255:
            return img
    except Exception:
        pass
    try:
        from rembg import remove
        return remove(img)
    except Exception:
        px = [(r, g, b, 0) if r > 240 and g > 240 and b > 240 else (r, g, b, a) for r, g, b, a in img.getdata()]
        img.putdata(px)
        return img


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
    k = min(max_w / max(art.width, 1), max_h / max(art.height, 1))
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
