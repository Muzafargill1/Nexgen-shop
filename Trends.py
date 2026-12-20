"""Trend engine: Gemini search + Pinterest board text signal -> original design ideas."""
import json
import re
import time
from datetime import date

import common
from common import ROOT, env, env_int

CACHE = ROOT / "trends_cache.json"
CACHE_DAYS = 7

FALLBACK_THEMES = [
    "bold retro typography with simple icon",
    "minimal line art, single colour, clean",
    "vintage sunset and silhouette, flat vector",
    "cute cartoon style, thick outlines",
    "grunge distressed text, high contrast",
    "modern geometric shapes, bold colours",
]


def _load_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(data):
    try:
        CACHE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:50] or "design"


def _pinterest_signal():
    board = env("PINTEREST_INSPIRATION_BOARD_ID") or env("PINTEREST_BOARD_ID")
    if not board:
        return []
    try:
        import pinterest
        return pinterest.fetch_board_pins(board, max_pins=30)
    except Exception as e:
        print(f"[trends] Pinterest signal skip: {str(e)[:120]}")
        return []


def _gemini_trends(niche):
    prompt = f"""You are an Etsy + Pinterest trend researcher. Today is {date.today():%d %B %Y}.
Find what buyers are currently searching for in this niche: "{niche}".
Use current web/search results if available. No brand names, no trademarks, no celebrities.
Return ONLY one JSON object:
{{"keywords": ["12-20 short buyer search phrases, max 30 chars each"],
  "themes": ["5-10 short visual design themes"],
  "pinterest_queries": ["5-10 short Pinterest search queries"]}}"""
    data = common.gemini_json(prompt, search=True)
    if not isinstance(data, dict):
        raise ValueError("trends JSON object nahi aaya")
    keywords = [str(x).strip()[:40] for x in data.get("keywords", []) if str(x).strip()]
    themes = [str(x).strip()[:80] for x in data.get("themes", []) if str(x).strip()]
    queries = [str(x).strip()[:60] for x in data.get("pinterest_queries", []) if str(x).strip()]
    if not keywords:
        raise ValueError("keywords khali")
    return {"keywords": keywords[:20], "themes": themes[:10] or FALLBACK_THEMES[:5],
            "pinterest_queries": queries[:10] or keywords[:5], "source": "gemini"}


def get_trends(force=False, niche=None):
    niche = niche or env("NICHE", "funny coffee lovers")
    cache = _load_cache()
    hit = cache.get(niche)
    if not force and hit and time.time() - hit.get("ts", 0) < CACHE_DAYS * 86400:
        return hit.get("data", {})
    data = {}
    try:
        data = _gemini_trends(niche)
    except Exception as e:
        print(f"[trends] Gemini fail: {str(e)[:160]}; fallback keywords")
    signal = _pinterest_signal()
    if signal:
        data["inspiration"] = signal
    if not data.get("keywords"):
        base = niche.strip() or "coffee lover"
        kws = [f"{base} shirt", f"{base} gift", f"funny {base}", f"{base} lover",
               f"{base} hoodie", f"{base} mug", f"cute {base}", f"{base} present"]
        data = {"keywords": kws, "themes": FALLBACK_THEMES[:6],
                "pinterest_queries": kws[:5], "source": "fallback"}
    cache[niche] = {"ts": time.time(), "data": data}
    _save_cache(cache)
    return data


def refresh(force=True, niche=None):
    return get_trends(force=force, niche=niche)


def _clean_ideas(raw, n):
    if isinstance(raw, dict):
        raw = raw.get("ideas", [])
    out = []
    for i in raw:
        if not isinstance(i, dict):
            continue
        if not all(i.get(k) for k in ("slogan", "art_prompt", "title", "description")):
            continue
        tags, seen = [], set()
        for t in i.get("tags", []):
            t = str(t).strip()[:20]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                tags.append(t)
        while len(tags) < 13:
            t = f"gift idea {len(tags) + 1}"[:20]
            if t.lower() in seen:
                break
            seen.add(t.lower())
            tags.append(t)
        i["tags"] = tags[:13]
        i["title"] = str(i["title"]).strip()[:140]
        i["slug"] = _slugify(i["slogan"])
        i["done"] = []
        out.append(i)
    return out[:n]


def _static_ideas(n, niche, keywords, themes):
    out = []
    kw_list = keywords or [niche]
    theme_list = themes or FALLBACK_THEMES
    for i in range(n):
        kw = str(kw_list[i % len(kw_list)]).strip().title() or "Coffee Lover"
        theme = str(theme_list[i % len(theme_list)])
        slogan = f"{kw} Club"[:40]
        title = f"{kw} Gift Idea | Funny {niche.title()} Present"[:140]
        tags, seen = [], set()
        for t in [kw[:20], niche[:20], "funny gift", "gift idea", "present", "lover", "novelty",
                  "tee", "hoodie", "sweatshirt", "birthday", "christmas", "trending"]:
            t = str(t).strip()[:20]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                tags.append(t)
        while len(tags) < 13:
            tags.append(f"gift{len(tags)}")
        out.append({
            "slogan": slogan,
            "art_prompt": f"{theme}, illustration for {kw.lower()}, bold flat vector, isolated on plain white background, no text, no letters",
            "back_text": "Wear It Proud",
            "sleeve_text": "Club",
            "title": title,
            "tags": tags[:13],
            "description": (f"A fun {niche} design for {kw.lower()} fans. Great as a birthday, holiday or everyday gift. "
                            "Soft, comfortable everyday wear for lovers of the theme. Printed on demand and shipped with care. "
                            "Perfect present for friends, family and coworkers who enjoy this niche."),
            "pin_title": f"{kw} Gift Idea"[:90],
            "pin_description": f"Funny {niche} gift idea for {kw.lower()} lovers. Great present for birthdays and holidays."[:400],
            "slug": _slugify(f"{kw}-{i}-{date.today().isoformat()}"),
            "done": [],
        })
    return out[:n]


def ideas_from_trends(n, niche=None):
    niche = niche or env("NICHE", "funny coffee lovers")
    data = get_trends(False, niche)
    kws = data.get("keywords", [])[:12]
    themes = data.get("themes", [])[:6]
    inspiration = data.get("inspiration", [])[:8]
    prompt = f"""You are an Etsy print-on-demand merch strategist. Today is {date.today():%d %B %Y}.
Niche: {niche}
Trending buyer keywords: {kws}
Visual themes: {themes}
Pinterest inspiration text (titles/descriptions, do NOT copy): {inspiration}

Create {n} ORIGINAL apparel design ideas that ride these trends without copying anyone.
Rules: no brands/trademarks/celebrities; slogan max 6 words; art_prompt describes bold simple illustration, NO text/letters, flat vector, plain white background; back_text 2-5 words or empty; sleeve_text 1-3 words or empty; title Etsy SEO max 110 chars; tags exactly 13 each max 20 chars; description 120-180 words; pin_title max 90; pin_description max 400.
Return a JSON list of objects with keys: slogan, art_prompt, back_text, sleeve_text, title, tags, description, pin_title, pin_description."""
    try:
        raw = common.gemini_json(prompt)
        out = _clean_ideas(raw, n)
        if out:
            return out
    except Exception as e:
        print(f"[trends] idea generation fail: {str(e)[:160]}")
    return _static_ideas(n, niche, kws, themes)
