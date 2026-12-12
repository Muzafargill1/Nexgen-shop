"""Design banana: AI art (free), front/back/sleeve ke liye har print area ke size ke hisaab se image."""
import glob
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
    return ImageFont.load_default(size=int(size))  # bahut simple font, par chalta hai


def text_color_for(colors):
    name = " ".join(colors).lower()
    override = env("TEXT_COLOR")
    if override:
        return override
    return "white" if any(w in name for w in DARK_WORDS) else "black"


def canvas_size(w, h):
    """Print area ke aspect ratio ka canvas (taaki scale=1 par bilkul fit ho)."""
    k = min(1.0, MAX_SIDE / max(w, h))
    return max(int(w * k), 200), max(int(h * k), 200)


# ---------- art ----------
def build_art(idea):
    manual = INBOX / f"{idea['slug']}.png"
    if manual.exists():
        return Image.open(manual)
    if env("IMAGE_PROVIDER", "pollinations") != "pollinations":
        return None
    prompt = idea["art_prompt"] + ", no text, no letters, isolated on plain white background"
    for _ in range(4):
        time.sleep(16)  # anonymous free tier: ~1 request / 15 sec
        r = requests.get(
            "https://image.pollinations.ai/prompt/" + quote(prompt),
            params={"width": 1024, "height": 1024, "nologo": "true", "seed": random.randint(1, 10**6)},
            timeout=240,
        )
        if r.status_code == 429:
            continue
        r.raise_for_status()
        return Image.open(BytesIO(r.content))
    raise RuntimeError("Image generator ne bahut requests ke baad mana kar diya, baad mein try karo")


def remove_bg(img):
    img = img.convert("RGBA")
    if img.getextrema()[3][0] < 255:  # already transparent
        return img
    try:
        from rembg import remove

        return remove(img)
    except ImportError:
        px = [(r, g, b, 0) if r > 240 and g > 240 and b > 240 else (r, g, b, a) for r, g, b, a in img.getdata()]
        img.putdata(px)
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
    """Transparent canvas (w x h) par centered, auto-fit bold text."""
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
    """position: front/back/left_sleeve/right_sleeve. None = is position ka design nahi."""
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
        if h >= w:  # lambi patli sleeve: text ko 90 degree ghuma ke likho
            return text_block(txt, h, w, color).rotate(90, expand=True)
        return text_block(txt, w, h, color)
    return None


def save_png(img, path):
    """Printify upload limit ke liye file chhoti rakho."""
    for _ in range(6):
        img.save(path, optimize=True)
        if path.stat().st_size < MAX_BYTES:
            return path
        img = img.resize((int(img.width * 0.8), int(img.height * 0.8)), Image.LANCZOS)
    return path
