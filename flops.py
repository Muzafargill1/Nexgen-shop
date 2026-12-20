"""Flop fixer: jis published product par STAGE_DAYS (default 5) din mein sale nahi:
   stage 1: naya title + tags (Etsy par re-publish)
   stage 2: price thoda kam (profit floor se neeche kabhi nahi)
   stage 3: listing band (unpublish)
Jis product par ek bhi order aa gaya, use ye script chhoota nahi.
"""
import csv
import json
import math
from datetime import date

import analyze
import common
import pricing
from catalog import all_products
from common import ROOT, env, env_bool, env_float, env_int

STATE = ROOT / "flop_state.json"
FLOP_LOG = ROOT / "flop_log.csv"
LOG_FIELDS = ["date", "product_id", "title", "action", "detail"]


def today():
    return date.today()


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def log_action(pid, title, action, detail):
    new = not FLOP_LOG.exists()
    with FLOP_LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": today().isoformat(), "product_id": pid, "title": title[:80], "action": action, "detail": detail})


def shop():
    return common.shop_id()


def sync_to_etsy(pid, **flags):
    base = {k: False for k in ("title", "description", "images", "variants", "tags", "keyfeatures", "shipping_template")}
    base.update(flags)
    common.printify("POST", f"/shops/{shop()}/products/{pid}/publish.json", json=base)


# ---------- actions ----------
def offline_retitle_data(p, label):
    """GEMINI_API_KEY khali/quota khatam ho to local naya title/tags."""
    old_title = str(p.get("title", "")).strip()
    old_tags = [str(t).strip() for t in (p.get("tags") or []) if str(t).strip()]
    stamp = str(today().isoformat())
    boosters = ["Gift Idea", "Funny Present", "Lover Edition", "Graphic Apparel", "Cozy Gift", "Trendy Tee"]
    pick = boosters[date.today().toordinal() % len(boosters)]
    base = old_title.split("|")[0].strip()
    # thoda modify karo taaki naya title lage
    words = base.split()
    if len(words) > 3:
        base = " ".join(words[:5])
    title = f"{base} {pick} {stamp[-2:]}"
    if label and label.lower() not in title.lower():
        title = f"{title[:140 - len(label) - 3].rstrip()} | {label}"
    title = title[:140]
    base_tags = ["gift idea", "funny gift", "lover gift", "present idea", "graphic tee", "unisex gift",
                 "birthday gift", "novelty gift", "trendy apparel", "casual wear", "daily wear", "cozy gift", "fan gift"]
    tags, seen = [], set()
    for t in old_tags + base_tags:
        t = str(t).strip()[:20]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    return {"title": title, "tags": tags[:13]}


def retitle(p, label):
    old_tags = p.get("tags") or []
    prompt = (f"Etsy listing is not selling. Old title: {p.get('title')}\nOld tags: {old_tags}\n"
              "Write a DIFFERENT SEO title (max 110 chars, natural keywords, no brand names, no keyword stuffing) and "
              "13 DIFFERENT tags (max 20 chars each, long-tail phrases buyers search for). "
              'Return JSON: {"title": "...", "tags": ["..."]}')
    try:
        data = common.gemini_json(prompt)
    except common.GeminiUnavailable:
        if not (env("GEMINI_API_KEY") or ""):
            data = offline_retitle_data(p, label)
        else:
            raise
    title = str(data["title"]).strip()[:140]
    tags, seen = [], set()
    for t in data["tags"]:
        t = str(t).strip()[:20]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    if len(title) < 15 or len(tags) < 8:
        data = offline_retitle_data(p, label)
        title = str(data["title"]).strip()[:140]
        tags = data["tags"]
    if label and label.lower() not in title.lower():
        title = f"{title[:140 - len(label) - 3].rstrip()} | {label}"
    common.printify("PUT", f"/shops/{shop()}/products/{p['id']}.json", json={"title": title, "tags": tags[:13]})
    sync_to_etsy(p["id"], title=True, tags=True)
    return f"naya title: {title}"


def cut_price(p, shipping):
    f = pricing.fees()
    f["min_profit"] = env_float("FLOP_MIN_PROFIT_USD", 3.0)
    f["min_margin_pct"] = env_float("FLOP_MIN_MARGIN_PCT", 8.0)
    cut = env_float("FLOP_PRICE_CUT_PCT", 10.0) / 100.0
    variants, changed, lines = [], 0, []
    for v in p.get("variants", []):
        price = (v.get("price") or 0) / 100.0
        new = price
        if v.get("is_enabled") and v.get("cost") and price > 0:
            floor = pricing.min_price(v["cost"] / 100.0, shipping, f)
            if floor is not None:
                new = max(pricing.nice_price(price * (1 - cut)), math.ceil(floor * 100) / 100.0)
                new = min(new, price)
        if new < price - 0.005:
            changed += 1
            lines.append(f"${price:.2f}->${new:.2f}")
        variants.append({"id": v["id"], "price": int(round(new * 100)), "is_enabled": bool(v.get("is_enabled"))})
    if not changed:
        return "price pehle se profit floor par hai, kam nahi kar sakte"
    common.printify("PUT", f"/shops/{shop()}/products/{p['id']}.json", json={"variants": variants})
    sync_to_etsy(p["id"], variants=True)
    return f"{changed} variant sasta: " + ", ".join(sorted(set(lines))[:4])


def retire(p):
    action = env("FLOP_RETIRE_ACTION", "unpublish").lower()
    if action == "delete":
        common.printify("DELETE", f"/shops/{shop()}/products/{p['id']}.json")
        return "Printify se delete"
    if action == "none":
        return "band karne ki salaah (FLOP_RETIRE_ACTION=none)"
    common.printify("POST", f"/shops/{shop()}/products/{p['id']}/unpublish.json")
    return "Etsy se unpublish (Printify mein draft bacha hai)"


# ---------- main logic ----------
def process(products, orders, log_map, defs):
    stage_days = env_int("FLOP_STAGE_DAYS", 5)
    max_actions = env_int("MAX_FLOP_ACTIONS", 5)
    ord_stats = analyze.orders_by_product(orders)
    state = load_state()
    done = []
    for p in products:
        pid = str(p.get("id"))
        if not (p.get("external") or {}).get("id"):
            continue
        s = state.setdefault(pid, {"stage": 0, "stage_date": today().isoformat(), "status": "watching"})
        if ord_stats.get(pid, {}).get("qty", 0) > 0:
            s["status"] = "sold"
            continue
        if s["status"] in ("retired", "sold"):
            continue
        if (today() - date.fromisoformat(s["stage_date"])).days < stage_days or len(done) >= max_actions:
            continue
        key = (log_map.get(pid) or {}).get("product_key", "")
        d = defs.get(key, {})
        try:
            if s["stage"] == 0:
                detail, action = retitle(p, d.get("label", "")), "retitle"
            elif s["stage"] == 1:
                detail, action = cut_price(p, float(d.get("shipping_usd", 8.0))), "price_cut"
            else:
                detail, action = retire(p), "retire"
                s["status"] = "retired"
        except Exception as e:
            print(f"  flop action fail ({pid}): {e}")
            continue
        s["stage"] += 1
        s["stage_date"] = today().isoformat()
        log_action(pid, p.get("title", ""), action, detail)
        done.append((pid, action, detail))
        print(f"[flop] {p.get('title', '')[:50]} -> {action}: {detail}")
    save_state(state)
    return done


def main():
    if not env_bool("FLOPS_ENABLED", True):
        print("Flop fixer band hai (FLOPS_ENABLED=false)")
        return []
    try:
        products, orders = analyze.fetch_products(), analyze.fetch_orders()
    except Exception as e:
        print(f"Flop fixer ruka: Printify data nahi mila ({e}). Kuch change nahi kiya.")
        return []
    defs = {p["key"]: p for p in all_products()}
    return process(products, orders, analyze.load_log_map(), defs)


if __name__ == "__main__":
    main()
