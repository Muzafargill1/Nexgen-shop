"""Main automation: idea -> design -> Printify -> price -> (optional publish).
Self-healing: all-variants payload (no 8251), upload down transient skip, art fallback chain, duplicate skip."""
import base64
import csv
import json
import re
import time
from datetime import date
from io import BytesIO

from PIL import Image

import common
import designs
import pricing
from catalog import find_position, load_products, resolve
from common import ROOT, env, env_bool, env_int

OUT = ROOT / "designs_out"
PENDING = ROOT / "pending_ideas.json"
LOG = ROOT / "products_log.csv"
ART_FAIL_LOG = ROOT / "art_failures.csv"
OUT.mkdir(exist_ok=True)
designs.INBOX.mkdir(exist_ok=True)

LOG_FIELDS = ["date", "slug", "product_key", "title", "printify_product_id", "status", "price_min", "price_max",
              "cost_max", "profit_min", "margin_min", "positions", "note", "pin_title", "pin_description"]


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:50] or "design"


def load_pending():
    return json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []


def save_pending(items):
    PENDING.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def past_titles():
    if not LOG.exists():
        return []
    with LOG.open(encoding="utf-8") as f:
        return [row.get("title", "") for row in csv.DictReader(f)]


def past_slugs():
    if not LOG.exists():
        return set()
    with LOG.open(encoding="utf-8") as f:
        return {row.get("slug", "") for row in csv.DictReader(f) if row.get("slug")}


def _duplicate_slogan(slogan, avoid):
    slug = slugify(slogan)
    if slug in past_slugs():
        return True
    words = set(re.findall(r"[a-z0-9]+", str(slogan).lower()))
    if len(words) < 3:
        return False
    for t in avoid:
        tw = set(re.findall(r"[a-z0-9]+", str(t).lower()))
        if len(words & tw) >= 3:
            return True
    return False


def log_row(row):
    if LOG.exists():
        with LOG.open(encoding="utf-8") as f:
            header = f.readline().strip().split(",")
        if header != LOG_FIELDS:
            LOG.rename(LOG.with_name(f"products_log_old_{date.today().isoformat()}.csv"))
    new = not LOG.exists()
    with LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in LOG_FIELDS})


def log_art_failure(idea, err):
    new = not ART_FAIL_LOG.exists()
    try:
        with ART_FAIL_LOG.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["date", "slug", "error"])
            if new:
                w.writeheader()
            w.writerow({"date": date.today().isoformat(), "slug": idea.get("slug", ""), "error": str(err)[:300]})
    except OSError:
        pass


def generate_ideas(n, avoid):
    niche = env("NICHE", "funny coffee lovers")
    prompt = f"""You are an Etsy print-on-demand merch strategist. Today is {date.today():%d %B %Y}.
Niche: {niche}
Create {n} ORIGINAL apparel design ideas that fit this niche and any upcoming season/occasion.

Hard rules:
- NO brand names, trademarks, celebrities, movie/TV/game/song references or famous quotes.
- slogan: max 6 words, original, easy to read.
- art_prompt: bold, simple illustration. NO text/letters. Flat vector, centered, plain white background.
- back_text: 2-5 words or empty. sleeve_text: 1-3 words or empty.
- title: Etsy SEO max 110 chars, natural, no keyword stuffing, no garment type.
- tags: exactly 13, each max 20 chars.
- description: 120-180 words, friendly, mention gift ideas. No specific fabric claims.
- pin_title (max 90) and pin_description (max 400) for Pinterest.

Avoid: {avoid[:40]}

Return JSON list with keys: slogan, art_prompt, back_text, sleeve_text, title, tags, description, pin_title, pin_description."""
    ideas = common.gemini_json(prompt)
    if isinstance(ideas, dict):
        ideas = ideas.get("ideas", [])
    cleaned = []
    for i in ideas:
        if not isinstance(i, dict) or not all(i.get(k) for k in ("slogan", "art_prompt", "title", "description")):
            continue
        if _duplicate_slogan(i["slogan"], avoid):
            continue
        tags, seen = [], set()
        for t in i.get("tags", []):
            t = str(t).strip()[:20]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                tags.append(t)
        i["tags"] = tags[:13]
        i["title"] = str(i["title"]).strip()[:140]
        i["slug"] = slugify(i["slogan"])
        i["done"] = []
        cleaned.append(i)
    return cleaned[:n]


def static_ideas(n, niche):
    templates = [
        ("Coffee First", "bold flat vector coffee cup with steam", "Then Everything Else", "Brew"),
        ("Powered By Caffeine", "energetic lightning bolt and coffee bean, flat vector", "No Sleep Club", "Caffeine"),
        ("Weekend Forecast", "sun, coffee cup and chill vibes, flat vector", "Coffee And Chill", "Chill"),
        ("Professional Overthinker", "brain with gears and coffee, flat vector", "Thinking Cap On", "Overthink"),
    ]
    base = (niche or "coffee lover").strip()
    out = []
    for i in range(n):
        slogan, art_prompt, back, sleeve = templates[i % len(templates)]
        tags, seen = [], set()
        for t in [base[:20], "funny gift", "gift idea", "coffee lover", "caffeine", "morning", "espresso",
                  "latte", "mug", "hoodie", "tshirt", "present", "sarcastic"]:
            t = str(t).strip()[:20]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                tags.append(t)
        while len(tags) < 13:
            tags.append(f"gift{len(tags)}")
        out.append({
            "slogan": slogan, "art_prompt": art_prompt, "back_text": back, "sleeve_text": sleeve,
            "title": f"{slogan} Funny {base.title()} Gift Idea"[:140],
            "tags": tags[:13],
            "description": (f"A fun {base} design for lovers of this theme. Great as a birthday, holiday or everyday gift. "
                            "Soft, comfortable everyday wear. Printed on demand and shipped with care. "
                            "Perfect present for friends, family and coworkers who enjoy this niche."),
            "pin_title": f"{slogan} Gift Idea"[:90],
            "pin_description": f"Funny {base} gift idea for lovers. Great present for birthdays and holidays."[:400],
            "slug": slugify(f"{slogan}-{date.today().isoformat()}"),
            "done": [],
        })
    return out[:n]


def _upload_payload(payload):
    res = common.printify("POST", "/uploads/images.json", json=payload)
    if isinstance(res, dict) and res.get("id"):
        return res["id"]
    raise RuntimeError(f"jawab mein id nahi mila: {str(res)[:120]}")


def upload_image(path):
    data = base64.b64encode(path.read_bytes()).decode()
    payload = {"file_name": path.name, "contents": data}
    last = "unknown"
    waits = [5, 15, 30, 45]
    for attempt in range(4):
        try:
            return _upload_payload(payload)
        except Exception as e:
            last = str(e)
            low = last.lower()
            if "401" in low or "403" in low or "404" in low:
                raise
            if "upload down" in low or attempt == 3:
                try:
                    img = Image.open(path).convert("RGBA")
                    img = img.resize((max(256, int(img.width * 0.55)), max(256, int(img.height * 0.55))), Image.LANCZOS)
                    buf = BytesIO()
                    img.save(buf, format="PNG", optimize=True)
                    small_payload = {"file_name": path.stem + "_small.png",
                                     "contents": base64.b64encode(buf.getvalue()).decode()}
                    return _upload_payload(small_payload)
                except Exception as e2:
                    last = f"{last} | small retry: {str(e2)[:120]}"
        try:
            time.sleep(waits[attempt])
        except Exception:
            pass
    raise RuntimeError(f"image upload fail: {last}")


def print_areas(variant_ids, images):
    placeholders = [
        {"position": pos, "images": [{"id": iid, "x": 0.5, "y": 0.5, "scale": 1, "angle": 0}]}
        for pos, iid in images.items()
    ]
    return [{"variant_ids": variant_ids, "placeholders": placeholders}]


def product_title(idea, prod):
    label = prod["label"]
    base = idea["title"]
    if label.lower() in base.lower():
        return base[:140]
    return f"{base[:140 - len(label) - 3].rstrip()} | {label}"


def shop_id():
    return common.shop_id()


def create_product(idea, prod, res, images, provisional_price, include_all=True):
    price = int(round(provisional_price * 100))
    ids = list(res["variant_ids"])
    all_ids = list(res.get("all_variant_ids") or ids)
    wanted = set(ids)
    if include_all:
        variants = [{"id": v, "price": price, "is_enabled": v in wanted} for v in all_ids]
        area_ids = all_ids
    else:
        variants = [{"id": v, "price": price, "is_enabled": True} for v in ids]
        area_ids = ids
    body = {
        "title": product_title(idea, prod),
        "description": idea["description"],
        "tags": idea["tags"],
        "blueprint_id": int(res["blueprint_id"]),
        "print_provider_id": int(res["provider_id"]),
        "variants": variants,
        "print_areas": print_areas(area_ids, images),
    }
    return common.printify("POST", f"/shops/{shop_id()}/products.json", json=body)


def is_variant_mismatch(e):
    s = str(e)
    return "8251" in s or "Variants do not match" in s


def diagnose_mismatch(res):
    try:
        data = common.printify("GET", f"/catalog/blueprints/{res['blueprint_id']}/print_providers/{res['provider_id']}/variants.json")
        live = {v["id"] for v in data.get("variants", [])}
        sent = set(res.get("all_variant_ids") or res.get("variant_ids") or [])
        print(f"  DIAGNOSE: blueprint {res['blueprint_id']} provider {res['provider_id']}: bheje {len(sent)}, "
              f"live {len(live)}, missing: {sorted(sent - live)[:8]}")
    except Exception as e:
        print(f"  DIAGNOSE fail: {e}")


def create_with_recovery(idea, prod, res, images, price):
    try:
        return create_product(idea, prod, res, images, price, include_all=True)
    except RuntimeError as e:
        if not is_variant_mismatch(e):
            raise
        print("  variant mismatch (8251): catalog fresh la raha hoon")

    fresh = resolve(prod, use_cache=False)
    names = {v[0] for v in fresh["positions"].values()}
    imgs = {k: v for k, v in images.items() if k in names} or images
    try:
        product = create_product(idea, prod, fresh, imgs, price, include_all=True)
    except RuntimeError as e:
        if not is_variant_mismatch(e):
            raise
        print("  phir mismatch: subset variants ke saath try")
        try:
            product = create_product(idea, prod, fresh, imgs, price, include_all=False)
        except RuntimeError as e2:
            if not is_variant_mismatch(e2):
                raise
            diagnose_mismatch(fresh)
            print("  last koshish: doosra print provider")
            try:
                alt = resolve(prod, use_cache=False, exclude_providers={fresh["provider_id"]})
            except RuntimeError:
                raise e2
            names = {v[0] for v in alt["positions"].values()}
            imgs = {k: v for k, v in images.items() if k in names} or images
            product = create_product(idea, prod, alt, imgs, price, include_all=True)
            fresh = alt
    res.clear()
    res.update(fresh)
    return product


def publish_product(product_id):
    flags = {k: True for k in ("title", "description", "images", "variants", "tags", "keyfeatures", "shipping_template")}
    common.printify("POST", f"/shops/{shop_id()}/products/{product_id}/publish.json", json=flags)


def analyze_variants(variants, res, market, f):
    decisions, cost_known = {}, True
    cache = {}
    for v in variants:
        if not v.get("is_enabled"):
            continue
        cents = v.get("cost")
        if not cents:
            cost_known = False
            continue
        cost = cents / 100.0
        if cost not in cache:
            cache[cost] = pricing.decide_price(cost, res["shipping_usd"], market, f,
                                               position=common.env_float("PRICE_POSITION", 0.92))
            cache[cost]["cost"] = cost
        decisions[v["id"]] = cache[cost]
    return decisions, cost_known


def apply_prices(product, decisions):
    variants = []
    for v in product["variants"]:
        d = decisions.get(v["id"])
        if d and d["viable"]:
            variants.append({"id": v["id"], "price": int(round(d["price"] * 100)), "is_enabled": True})
        else:
            variants.append({"id": v["id"], "price": v.get("price", 1999), "is_enabled": False})
    return common.printify("PUT", f"/shops/{shop_id()}/products/{product['id']}.json", json={"variants": variants})


def make_product(idea, art, prod, res, niche, f):
    color = designs.text_color_for(prod["colors"])
    wanted = [p for p in prod.get("positions", ["front"]) if p in res["positions"]]
    if "front" not in wanted:
        wanted.insert(0, "front")

    images, shown = {}, []
    for pos in wanted:
        api_name, size = res["positions"][pos]
        img = designs.compose_position(pos, idea, art, tuple(size), color)
        if img is None:
            continue
        path = designs.save_png(img, OUT / f"{idea['slug']}_{prod['key']}_{pos}.png")
        images[api_name] = upload_image(path)
        shown.append(pos)
    if not any(find_position([k], "front") for k in images):
        raise RuntimeError("front design nahi ban paya")

    market, msrc = pricing.market_range(prod, niche)
    product = create_with_recovery(idea, prod, res, images, market["typical"])
    pid = product["id"]
    decisions, cost_known = analyze_variants(product["variants"], res, market, f)
    note = f"provider {res['provider_title']}; market {msrc}: ${market['low']:.0f}-${market['typical']:.0f}-${market['high']:.0f}; ship ${res['shipping_usd']:.2f} ({res['shipping_source']})"

    viable = [d for d in decisions.values() if d["viable"]]
    if cost_known and decisions and not viable and len(shown) > 1:
        front_name = next(k for k in images if find_position([k], "front"))
        area_ids = list(res.get("all_variant_ids") or res["variant_ids"])
        updated = common.printify("PUT", f"/shops/{shop_id()}/products/{pid}.json",
                                  json={"print_areas": print_areas(area_ids, {front_name: images[front_name]})})
        product = updated if updated.get("variants") else common.printify("GET", f"/shops/{shop_id()}/products/{pid}.json")
        product.setdefault("id", pid)
        decisions, cost_known = analyze_variants(product["variants"], res, market, f)
        viable = [d for d in decisions.values() if d["viable"]]
        shown = ["front"]
        note += "; extra prints hata diye (mehnge the)"

    row = {"date": date.today().isoformat(), "slug": idea["slug"], "product_key": prod["key"],
           "title": product_title(idea, prod), "printify_product_id": pid, "positions": "+".join(shown),
           "pin_title": idea.get("pin_title", ""), "pin_description": idea.get("pin_description", "")}

    if not cost_known:
        row.update(status="draft_cost_unknown", note=note + "; Printify ne cost nahi di")
        return row
    if not viable:
        reasons = sorted({d["reason"] for d in decisions.values() if d["reason"]})
        common.printify("DELETE", f"/shops/{shop_id()}/products/{pid}.json")
        row.update(status="skipped_not_viable", printify_product_id="", note=note + "; " + "; ".join(reasons))
        return row

    product.setdefault("id", pid)
    apply_prices(product, decisions)
    prices = [d["price"] for d in viable]
    row.update(status="draft", price_min=min(prices), price_max=max(prices),
               cost_max=max(d["cost"] for d in viable), profit_min=min(d["profit"] for d in viable),
               margin_min=min(d["margin"] for d in viable))
    disabled = len(decisions) - len(viable)
    if disabled:
        note += f"; {disabled} variant band (unme profit nahi)"
    if env_bool("AUTO_PUBLISH", False):
        publish_product(pid)
        row["status"] = "published"
    row["note"] = note
    return row


def check_shop():
    return common.shop_id()


def main():
    check_shop()
    n_ideas = env_int("ITEMS_PER_RUN", 2)
    max_products = env_int("MAX_PRODUCTS_PER_RUN", 10)
    niche = env("NICHE", "funny coffee lovers")
    f = pricing.fees()

    resolved = {}
    for prod in load_products():
        try:
            resolved[prod["key"]] = (prod, resolve(prod))
            r = resolved[prod["key"]][1]
            print(f"[{prod['key']}] blueprint {r['blueprint_id']} / provider {r['provider_id']} ({r['provider_title']}), "
                  f"positions: {', '.join(r['positions'])}, all_variants: {len(r.get('all_variant_ids') or [])}")
        except Exception as e:
            print(f"[{prod['key']}] SKIP: {e}")
    if not resolved:
        raise SystemExit("Koi product type resolve nahi hua. products.json aur Printify token check karo.")

    pending = load_pending()
    if len(pending) < n_ideas:
        avoid = past_titles() + [p["title"] for p in pending]
        need = n_ideas - len(pending)
        try:
            pending += generate_ideas(need, avoid)
        except Exception as e:
            print(f"Idea generation fail: {e}")
        need = n_ideas - len(pending)
        if need > 0:
            try:
                import trends
                pending += trends.ideas_from_trends(need, niche)
            except Exception as e:
                print(f"Trends idea fallback fail: {e}")
                pending += static_ideas(need, niche)
        save_pending(pending)

    made, failed, art_failed, ideas_used, remaining = 0, 0, 0, 0, []
    started = time.time()
    budget = env_int("RUN_BUDGET_MIN", 25) * 60
    for idea in pending:
        idea.setdefault("done", [])
        todo = [k for k in resolved if k not in idea["done"]]
        if not todo:
            continue
        if ideas_used >= n_ideas or made >= max_products or time.time() - started > budget:
            remaining.append(idea)
            continue
        ideas_used += 1
        print(f"\n> {idea['slogan']}")
        try:
            art = designs.build_art(idea)
        except Exception as e:
            print(f"  art FAIL: {e}")
            art_failed += 1
            log_art_failure(idea, e)
            remaining.append(idea)
            continue
        if art is None:
            print(f"  Image nahi mili. designs_inbox/{idea['slug']}.png rakho:\n  {idea['art_prompt']}")
            art_failed += 1
            remaining.append(idea)
            continue
        for key in todo:
            if made >= max_products or time.time() - started > budget:
                break
            prod, res = resolved[key]
            try:
                row = make_product(idea, art, prod, res, niche, f)
                log_row(row)
                idea["done"].append(key)
                if row["status"] != "skipped_not_viable":
                    made += 1
                extra = f" ${row['price_min']}-{row['price_max']}, profit >= ${row['profit_min']}" if row.get("price_min") else ""
                print(f"  [{key}] {row['status']}{extra} | {row['note']}")
            except Exception as e:
                msg = str(e)
                if "upload down" in msg.lower():
                    print(f"  [{key}] TRANSIENT upload down (agli run mein retry): {msg[:150]}")
                    remaining.append(idea)
                else:
                    print(f"  [{key}] FAIL: {e}")
                    failed += 1
        if idea not in remaining and [k for k in resolved if k not in idea["done"]]:
            remaining.append(idea)
    save_pending(remaining)
    print(f"\nKhatam: {made} product ban gaye, {failed} product fail, {art_failed} art fail, {len(remaining)} idea pending.")
    if failed and not made:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
