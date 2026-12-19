"""Price engine: fees + tax kaat ke profit nikalta hai, aur market range ke andar price chunta hai."""
import json
import math
import time

import common
from common import ROOT, env_bool, env_float

CACHE = ROOT / "market_cache.json"
CACHE_DAYS = 7


def fees():
    """Etsy Pakistan: 6.5% transaction + 6.5% + $0.30 payment processing + $0.20 listing (USD mein list karo to conversion 0)."""
    return {
        "tx_pct": env_float("ETSY_TRANSACTION_PCT", 6.5),
        "pay_pct": env_float("ETSY_PAYMENT_PCT", 6.5),
        "pay_fixed": env_float("ETSY_PAYMENT_FIXED_USD", 0.30),
        "listing": env_float("ETSY_LISTING_FEE_USD", 0.20),
        "conv_pct": env_float("CURRENCY_CONVERSION_PCT", 0.0),
        "payout_pct": env_float("PAYONEER_PCT", 2.0),
        "ads_pct": env_float("OFFSITE_ADS_PCT", 0.0),
        "risk_pct": env_float("RISK_BUFFER_PCT", 3.0),  # refund / reprint ka buffer
        "tax_pct": env_float("TAX_PCT_ON_PROFIT", 0.0),
        "min_profit": env_float("MIN_PROFIT_USD", 6.0),
        "min_margin_pct": env_float("MIN_MARGIN_PCT", 20.0),
    }


def pct_total(f):
    return (f["tx_pct"] + f["pay_pct"] + f["conv_pct"] + f["payout_pct"] + f["ads_pct"] + f["risk_pct"]) / 100.0


def fixed_total(f):
    return f["pay_fixed"] + f["listing"]


def net_profit(price, cost, shipping, f):
    """Ek sale par tax ke baad jo paisa bachta hai (USD)."""
    pre = price * (1 - pct_total(f)) - fixed_total(f) - cost - shipping
    tax = max(pre, 0) * f["tax_pct"] / 100.0
    return pre - tax


def min_price(cost, shipping, f):
    """Sabse kam price jis par MIN_MARGIN_PCT aur MIN_PROFIT_USD dono poore hon. None = mumkin nahi."""
    pct, t, m = pct_total(f), f["tax_pct"] / 100.0, f["min_margin_pct"] / 100.0
    k = fixed_total(f) + cost + shipping
    denom = (1 - pct) * (1 - t) - m
    if denom <= 0 or (1 - pct) <= 0:
        return None
    by_margin = k * (1 - t) / denom
    by_profit = (f["min_profit"] / (1 - t) + k) / (1 - pct)
    return max(by_margin, by_profit)


def nice_price(p):
    """Upar ki taraf .99 tak round (kabhi floor se neeche nahi)."""
    c = math.ceil(p) - 0.01
    if c < p:
        c += 1
    return round(c, 2)


def decide_price(cost, shipping, market, f, position=0.92):
    """Returns dict: viable, price, profit, margin, floor, reason."""
    floor = min_price(cost, shipping, f)
    out = {"viable": False, "price": None, "profit": None, "margin": None, "floor": floor, "reason": ""}
    if floor is None:
        out["reason"] = "fees/margin settings ke saath profit mumkin nahi"
        return out
    ceiling = float(market["high"])
    if floor > ceiling:
        out["reason"] = f"profit ke liye ${floor:.2f} chahiye, market ki upar hadd ${ceiling:.2f} hai"
        return out
    target = max(floor, float(market["typical"]) * position)
    price = nice_price(target)
    price = min(price, ceiling)
    price = max(price, round(math.ceil(floor * 100) / 100, 2))
    profit = net_profit(price, cost, shipping, f)
    out.update(viable=True, price=round(price, 2), profit=round(profit, 2), margin=round(profit / price * 100, 1))
    return out


# ---------- market range (default + optional Gemini search research) ----------
def _load_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _research(prod, niche):
    d = prod["market"]
    prompt = (
        f"What do print-on-demand {prod['label']} products with '{niche}' style designs typically sell for on Etsy "
        f"right now (US dollars, normal listing prices)? Use current search results. Reply with ONLY one JSON object: "
        f'{{"low": number, "typical": number, "high": number}} where low is about the 20th percentile, '
        f"typical the median and high about the 80th percentile."
    )
    text = common.gemini_text(prompt, search=True)
    data = common.extract_json(text)
    low, typ, high = float(data["low"]), float(data["typical"]), float(data["high"])
    # sanity check: default se bahut door ho to ignore (AI ki galti se bachne ke liye)
    if not (low <= typ <= high) or not (0.6 * d["typical"] <= typ <= 1.8 * d["typical"]):
        raise ValueError(f"unrealistic market numbers {data}")
    return {"low": low, "typical": typ, "high": high}


_MEMO = {}  # ek run mein ek product type ki research sirf ek baar


def market_range(prod, niche):
    """Returns (range_dict, source). Source: 'research' ya 'default'."""
    default = {k: float(prod["market"][k]) for k in ("low", "typical", "high")}
    if not env_bool("MARKET_RESEARCH", True):
        return default, "default"
    key = f"{prod['key']}|{niche}"
    if key in _MEMO:
        return _MEMO[key]
    cache = _load_cache()
    hit = cache.get(key)
    if hit:
        ttl = CACHE_DAYS if hit.get("src", "research") == "research" else 1  # fail hone par sirf 1 din default
        if time.time() - hit["ts"] < ttl * 86400:
            _MEMO[key] = (hit["range"], hit.get("src", "research"))
            return _MEMO[key]
    try:
        rng, src = _research(prod, niche), "research"
    except Exception as e:  # research fail ho to default range chalta hai
        print(f"  market research fail ({prod['key']}): {str(e)[:150]} -> default range")
        rng, src = default, "default"
    cache[key] = {"ts": time.time(), "range": rng, "src": src}
    try:
        CACHE.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    except OSError:
        pass
    _MEMO[key] = (rng, src)
    return _MEMO[key]
