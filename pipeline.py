"""Main automation: idea -> design -> listing text -> Printify product (-> optional publish).

Chalane ke liye: python pipeline.py
Har run mein ITEMS_PER_RUN naye products bante hain. Jo kaam adhoora rah jaye (jaise image
nahi mili) woh pending_ideas.json mein save rehta hai aur agle run mein continue hota hai.
"""
import base64
import csv
import json
import random
import time
import re
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

from common import env, gemini_json, printify

ROOT = Path(__file__).parent
INBOX = ROOT / "designs_inbox"
OUT = ROOT / "designs_out"
PENDING = ROOT / "pending_ideas.json"
LOG = ROOT / "products_log.csv"
INBOX.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

CANVAS = (4500, 5400)
LOG_FIELDS = ["date", "slug", "title", "printify_product_id", "status", "pin_title", "pin_description"]


# ---------- helpers ----------
def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "design"


def load_pending():
    return json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []


def save_pending(items):
    PENDING.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def past_titles():
    if not LOG.exists():
        return []
    with LOG.open(encoding="utf-8") as f:
        return [row["title"] for row in csv.DictReader(f)]


def log_row(row):
    new = not LOG.exists()
    with LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in LOG_FIELDS})


# ---------- 1. ideas + listing text ----------
def generate_ideas(n, avoid):
    niche = env("NICHE", "funny coffee lovers")
    prompt = f"""You are an Etsy print-on-demand merch strategist. Today is {date.today():%d %B %Y}.
Niche: {niche}
Create {n} ORIGINAL t-shirt design ideas that fit this niche and any upcoming season/occasion.

Hard rules:
- NO brand names, trademarks, celebrities, movie/TV/game/song references or famous quotes.
- slogan: max 6 words, original, easy to read.
- art_prompt: a bold, simple illustration to go with the slogan. NO text or letters in the art. Flat vector style, centered, plain white background.
- title: Etsy SEO title, max 130 characters, natural keywords, no keyword stuffing.
- tags: exactly 13 tags, each max 20 characters.
- description: 120-180 words, friendly, mention gift ideas. Do not claim specific fabric/material details.
- pin_title (max 90 chars) and pin_description (max 400 chars) for Pinterest.

Avoid ideas similar to these already used: {avoid[:40]}

Return a JSON list of objects with keys:
slogan, art_prompt, title, tags, description, pin_title, pin_description"""
    ideas = gemini_json(prompt)
    if isinstance(ideas, dict):
        ideas = ideas.get("ideas", [])
    cleaned = []
    for i in ideas[:n]:
        tags, seen = [], set()
        for t in i.get("tags", []):
            t = str(t).strip()[:20]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                tags.append(t)
        i["tags"] = tags[:13]
        i["title"] = str(i["title"]).strip()[:140]
        i["slug"] = slugify(i["slogan"])
        cleaned.append(i)
    return cleaned


# ---------- 2. design ----------
def build_art(idea):
    manual = INBOX / f"{idea['slug']}.png"
    if manual.exists():
        return Image.open(manual)
    if env("IMAGE_PROVIDER", "pollinations") != "pollinations":
        return None
    prompt = idea["art_prompt"] + ", no text, no letters, isolated on plain white background"
    for attempt in range(4):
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
    if img.getextrema()[3][0] < 255:  # already has transparency
        return img
    try:
        from rembg import remove

        return remove(img)
    except ImportError:
        # simple fallback: near-white pixels ko transparent karo
        px = [(r, g, b, 0) if r > 240 and g > 240 and b > 240 else (r, g, b, a) for r, g, b, a in img.getdata()]
        img.putdata(px)
        return img


def compose(art, slogan, out_path):
    art = remove_bg(art)
    bbox = art.getbbox()
    if bbox:
        art = art.crop(bbox)
    font_path = env("FONT_PATH")
    max_w, max_h = 4000, (4300 if font_path else 4800)
    scale = min(max_w / art.width, max_h / art.height)
    art = art.resize((int(art.width * scale), int(art.height * scale)), Image.LANCZOS)

    canvas = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    top = 300
    canvas.paste(art, ((CANVAS[0] - art.width) // 2, top), art)

    if font_path and slogan:
        draw = ImageDraw.Draw(canvas)
        text = slogan.upper()
        size = 450
        while True:
            font = ImageFont.truetype(font_path, size)
            l, t, r, b = draw.textbbox((0, 0), text, font=font)
            if r - l <= 4000 or size <= 100:
                break
            size -= 20
        y = top + art.height + 150
        draw.text(((CANVAS[0] - (r - l)) // 2 - l, y - t), text, font=font, fill=env("TEXT_COLOR", "white"))

    # Printify base64 upload ki size limit ke liye file chhoti rakho
    for _ in range(6):
        canvas.save(out_path, optimize=True)
        if out_path.stat().st_size < 3_500_000:
            break
        canvas = canvas.resize((int(canvas.width * 0.8), int(canvas.height * 0.8)), Image.LANCZOS)


# ---------- 3. Printify ----------
def upload_image(path):
    data = base64.b64encode(path.read_bytes()).decode()
    return printify("POST", "/uploads/images.json", json={"file_name": path.name, "contents": data})["id"]


def pick_variants():
    bp = env("BLUEPRINT_ID", required=True)
    pp = env("PRINT_PROVIDER_ID", required=True)
    data = printify("GET", f"/catalog/blueprints/{bp}/print_providers/{pp}/variants.json")
    colors = [c.strip().lower() for c in env("COLORS", "Black").split(",")]
    sizes = [s.strip().lower() for s in env("SIZES", "S,M,L,XL").split(",")]
    chosen = []
    for v in data["variants"]:
        parts = [p.strip() for p in v["title"].lower().split("/")]  # e.g. "Black / S"
        if any(c in parts for c in colors) and any(s in parts for s in sizes):
            chosen.append(v["id"])
    if not chosen:
        raise SystemExit("Koi variant match nahi hua. 'python find_catalog.py variants BP PP' se exact color/size naam dekho.")
    return chosen[:100]


def create_product(idea, image_id, variant_ids):
    price = int(round(float(env("PRICE_USD", "24.99")) * 100))
    body = {
        "title": idea["title"],
        "description": idea["description"],
        "tags": idea["tags"],
        "blueprint_id": int(env("BLUEPRINT_ID", required=True)),
        "print_provider_id": int(env("PRINT_PROVIDER_ID", required=True)),
        "variants": [{"id": v, "price": price, "is_enabled": True} for v in variant_ids],
        "print_areas": [
            {
                "variant_ids": variant_ids,
                "placeholders": [
                    {
                        "position": "front",
                        "images": [{"id": image_id, "x": 0.5, "y": 0.5, "scale": 1, "angle": 0}],
                    }
                ],
            }
        ],
    }
    shop = env("PRINTIFY_SHOP_ID", required=True)
    return printify("POST", f"/shops/{shop}/products.json", json=body)["id"]


def publish_product(product_id):
    shop = env("PRINTIFY_SHOP_ID", required=True)
    flags = {k: True for k in ("title", "description", "images", "variants", "tags", "keyfeatures", "shipping_template")}
    printify("POST", f"/shops/{shop}/products/{product_id}/publish.json", json=flags)


# ---------- main ----------
def main():
    n = int(env("ITEMS_PER_RUN", "3"))
    auto_publish = env("AUTO_PUBLISH", "false").lower() == "true"

    pending = load_pending()
    if len(pending) < n:
        avoid = past_titles() + [p["title"] for p in pending]
        pending += generate_ideas(n - len(pending), avoid)
        save_pending(pending)

    variant_ids = pick_variants()
    done, remaining = 0, []
    for idea in pending:
        if done >= n:
            remaining.append(idea)
            continue
        print(f"\n> {idea['slogan']}")
        try:
            art = build_art(idea)
            if art is None:
                print(f"  Image nahi mili. Is prompt se image banao aur designs_inbox/{idea['slug']}.png naam se rakho:")
                print(f"  {idea['art_prompt']}")
                remaining.append(idea)
                continue
            out_path = OUT / f"{idea['slug']}.png"
            compose(art, idea["slogan"], out_path)
            image_id = upload_image(out_path)
            product_id = create_product(idea, image_id, variant_ids)
            status = "draft"
            if auto_publish:
                publish_product(product_id)
                status = "published"
            log_row({"date": date.today().isoformat(), "slug": idea["slug"], "title": idea["title"],
                     "printify_product_id": product_id, "status": status,
                     "pin_title": idea.get("pin_title", ""), "pin_description": idea.get("pin_description", "")})
            print(f"  OK: {status} (product {product_id})")
            done += 1
        except Exception as e:  # ek item fail ho to baaki chalte rahein
            print(f"  FAIL: {e}")
            remaining.append(idea)
    save_pending(remaining)
    print(f"\nKhatam: {done} product ban gaye, {len(remaining)} pending.")


if __name__ == "__main__":
    main()
