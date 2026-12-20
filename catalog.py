"""Printify catalog se product type resolve karna: blueprint, provider, variants, print positions, shipping."""
import hashlib
import json
import time

import common
from common import ROOT, env

PRODUCTS_FILE = ROOT / "products.json"
CACHE = ROOT / "catalog_cache.json"
CACHE_DAYS = 14
CACHE_VERSION = 3


def load_products():
    data = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
    only = [k.strip() for k in env("PRODUCT_KEYS", "").split(",") if k.strip()]
    out = []
    for p in data["products"]:
        if only:
            if p["key"] not in only:
                continue
        elif not p.get("enabled", True):
            continue
        out.append(p)
    return out


def variant_values(v):
    vals = set()
    opts = v.get("options")
    if isinstance(opts, dict):
        vals.update(str(x).strip().lower() for x in opts.values())
    vals.update(p.strip().lower() for p in str(v.get("title", "")).split("/"))
    return vals


def variant_matches(v, colors, sizes):
    vals = variant_values(v)
    return any(c.strip().lower() in vals for c in colors) and any(s.strip().lower() in vals for s in sizes)


def title_ok(title, prod):
    t = title.lower()
    return all(w in t for w in prod.get("title_has", [])) and not any(w in t for w in prod.get("title_not", []))


def find_position(available, wanted):
    wanted = wanted.lower()
    for a in available:
        if a.lower() == wanted:
            return a
    toks = [t for t in wanted.replace("-", "_").split("_") if t]
    for a in available:
        low = a.lower().replace("-", "_")
        if all(t in low for t in toks):
            return a
    return None


def available_positions(variants):
    sizes = {}
    for v in variants:
        for ph in v.get("placeholders") or []:
            pos = ph.get("position")
            if pos and pos not in sizes and ph.get("width") and ph.get("height"):
                sizes[pos] = (int(ph["width"]), int(ph["height"]))
    return sizes


def search_blueprints(prod):
    items = common.printify("GET", "/catalog/blueprints.json")
    hits = [b for b in items if title_ok(b.get("title", ""), prod)]
    return [b["id"] for b in hits]


def ordered_providers(bp, prod):
    provs = common.printify("GET", f"/catalog/blueprints/{bp}/print_providers.json")

    def rank(p):
        title = str(p.get("title", "")).lower()
        country = str((p.get("location") or {}).get("country", "")).upper()
        return (
            0 if p.get("id") == prod.get("provider_id") else 1,
            0 if "printify choice" in title else 1,
            0 if country == "US" else 1,
        )

    return sorted(provs, key=rank)


def shipping_usd(bp, pp, prod):
    fallback = float(prod.get("shipping_usd", 6.0))
    try:
        data = common.printify("GET", f"/catalog/blueprints/{bp}/print_providers/{pp}/shipping.json")
        costs = []
        for pr in data.get("profiles", []):
            countries = [c.upper() for c in pr.get("countries", [])]
            if "US" in countries:
                costs.append(float(pr["first_item"]["cost"]) / 100.0)
        if costs:
            return max(costs), "printify"
    except Exception as e:
        print(f"  shipping lookup fail ({prod['key']}): {e}")
    return fallback, "default"


def _signature(prod):
    keys = ("blueprint_id", "provider_id", "title_has", "title_not", "colors", "sizes", "positions")
    payload = {k: prod.get(k) for k in keys}
    payload["_cache_version"] = CACHE_VERSION
    return hashlib.md5(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def resolve(prod, use_cache=True, exclude_providers=()):
    cache = {}
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    hit = cache.get(prod["key"])
    if use_cache and hit and hit.get("sig") == _signature(prod) and time.time() - hit["ts"] < CACHE_DAYS * 86400:
        data = hit.get("data", {})
        if data.get("cache_version") == CACHE_VERSION:
            return data

    candidates = []
    bp = prod.get("blueprint_id")
    if bp:
        try:
            info = common.printify("GET", f"/catalog/blueprints/{bp}.json")
            if title_ok(info.get("title", ""), prod):
                candidates.append(bp)
            else:
                print(f"  blueprint {bp} ka naam '{info.get('title')}' match nahi hua, khud dhoond raha hoon")
        except Exception as e:
            print(f"  blueprint {bp} check fail: {e}")
    if not candidates:
        candidates = search_blueprints(prod)[:6]
    if not candidates:
        raise RuntimeError(f"'{prod['key']}' ke liye catalog mein koi blueprint nahi mila")

    errors = []
    for bp in candidates:
        for prov in ordered_providers(bp, prod)[:6]:
            pp = prov["id"]
            if pp in exclude_providers:
                continue
            try:
                data = common.printify("GET", f"/catalog/blueprints/{bp}/print_providers/{pp}/variants.json")
            except Exception as e:
                errors.append(f"bp{bp}/pp{pp}: {e}")
                continue
            all_variants = data.get("variants", [])
            chosen = [v for v in all_variants if variant_matches(v, prod["colors"], prod["sizes"])]
            if not chosen:
                errors.append(f"bp{bp}/pp{pp}: color/size match nahi")
                continue
            avail = available_positions(chosen)
            front = find_position(list(avail), "front")
            if not front:
                errors.append(f"bp{bp}/pp{pp}: front print area nahi")
                continue
            positions = {}
            for want in prod.get("positions", ["front"]):
                real = find_position(list(avail), want)
                if real and want not in positions:
                    positions[want] = [real, list(avail[real])]
            positions.setdefault("front", [front, list(avail[front])])
            ship, src = shipping_usd(bp, pp, prod)

            chosen_ids = [v["id"] for v in chosen]
            chosen_set = set(chosen_ids)
            other_ids = [v["id"] for v in all_variants if v["id"] not in chosen_set]
            seen, all_ids = set(), []
            for vid in chosen_ids + other_ids:
                if vid not in seen:
                    seen.add(vid)
                    all_ids.append(vid)

            result = {
                "cache_version": CACHE_VERSION,
                "blueprint_id": bp,
                "provider_id": pp,
                "provider_title": prov.get("title", ""),
                "variant_ids": chosen_ids[:500],
                "all_variant_ids": all_ids[:500],
                "positions": positions,
                "shipping_usd": ship,
                "shipping_source": src,
            }
            cache[prod["key"]] = {"sig": _signature(prod), "ts": time.time(), "data": result}
            try:
                CACHE.write_text(json.dumps(cache, indent=2), encoding="utf-8")
            except OSError:
                pass
            return result
    raise RuntimeError(f"'{prod['key']}' resolve nahi hua: " + " | ".join(errors[:4]))


def all_products():
    return json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))["products"]
