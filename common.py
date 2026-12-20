"""Shared helpers: settings, Printify API, Gemini API (retry + fallback), Etsy read-only API."""
import json
import os
import re
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()  # local .env (secrets)
load_dotenv(Path(__file__).parent / "settings.env")  # non-secret settings

ROOT = Path(__file__).parent
PRINTIFY_BASE = "https://api.printify.com/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


# ---------- settings ----------
def env(name, default=None, required=False):
    value = os.getenv(name) or default
    if isinstance(value, str):
        value = value.strip()  # secret mein galti se space/nayi line aa jaye to bhi chale
    if required and not value:
        raise SystemExit(f"'{name}' set karo (GitHub Secrets ya settings.env mein).")
    return value


def env_float(name, default):
    try:
        return float(env(name, str(default)))
    except ValueError:
        return float(default)


def env_int(name, default):
    try:
        return int(float(env(name, str(default))))
    except ValueError:
        return int(default)


def env_bool(name, default=False):
    return str(env(name, str(default))).strip().lower() in ("1", "true", "yes", "y", "on")


# ---------- Printify ----------
def printify(method, path, **kwargs):
    token = env("PRINTIFY_TOKEN", required=True)
    token = re.sub(r"^bearer\s+", "", token, flags=re.I).strip("\"' \n")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "pod-autopilot",
    }
    last = ""
    for attempt in range(4):
        r = requests.request(method, PRINTIFY_BASE + path, headers=headers, timeout=180, **kwargs)
        text = r.text if isinstance(r.text, str) else ""
        low = text.lower()
        retryable_400 = r.status_code == 400 and any(
            w in low for w in ("upload down", "try again", "temporarily", "timeout", "busy")
        )
        if r.status_code == 429 or r.status_code >= 500 or retryable_400:
            last = f"{r.status_code}: {text[:300]}"
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 404 and path.startswith("/shops/"):
            raise RuntimeError("Printify 404: PRINTIFY_SHOP_ID galat hai ya is token ki shop nahi hai. "
                               "Actions > autopilot > Run workflow > catalog_args = shops chala kar sahi ID dekho.")
        if r.status_code in (401, 403):
            raise RuntimeError(f"Printify {r.status_code}: PRINTIFY_TOKEN galat/expire hai. Naya token banao: {text[:200]}")
        if r.status_code >= 400:
            raise RuntimeError(f"Printify error {r.status_code}: {text[:600]}")
        try:
            return r.json() if text else {}
        except ValueError:
            return {}
    raise RuntimeError(f"Printify abhi available nahi: {last}")


_SHOP_CACHE = {}


def shop_id():
    """Printify shop ID. Secret sahi ho to wahi; galat/khali ho aur sirf ek shop ho to wahi khud; warna sahi list ke saath ruko."""
    configured = env("PRINTIFY_SHOP_ID") or ""
    if configured in _SHOP_CACHE:
        return _SHOP_CACHE[configured]
    shops = printify("GET", "/shops.json")
    if not isinstance(shops, list):  # shops.json ka jawab samajh nahi aaya: configured ID par bharosa
        if configured:
            return configured
        raise SystemExit("Printify se shops ki list nahi mili. PRINTIFY_TOKEN check karo.")
    ids = [str(s.get("id")) for s in shops if isinstance(s, dict)]
    if configured and configured in ids:
        chosen = configured
    elif len(ids) == 1:
        chosen = ids[0]
        note = f"PRINTIFY_SHOP_ID '{configured}' galat tha" if configured else "PRINTIFY_SHOP_ID set nahi tha"
        print(f"[shop] {note}; aapki ek hi shop hai, isliye {chosen} khud use kar raha hoon.")
    else:
        raise SystemExit(
            f"\nPRINTIFY_SHOP_ID '{configured}' galat ya khali hai.\n\nSahi shops (ID | Shop Name | Channel):\n"
            f"{format_shops(shops)}\n\n"
            "GitHub > Settings > Secrets and variables > Actions > PRINTIFY_SHOP_ID mein sirf upar wala ID number daalo."
        )
    _SHOP_CACHE[configured] = chosen
    return chosen


def format_shops(shops):
    """Shops ki saaf list: 'ID | Shop Name | Channel' (har line mein ek shop)."""
    if not isinstance(shops, list) or not shops:
        return "(koi shop nahi mili: Printify > My stores mein Etsy connect karo)"
    return "\n".join(
        f"{s.get('id')} | {s.get('title', '-')} | {s.get('sales_channel', '-')}"
        for s in shops if isinstance(s, dict)
    )


# ---------- Gemini ----------
def extract_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\[.*\]|\{.*\})", text, re.S)
        if not m:
            raise
        return json.loads(m.group(1))


class GeminiUnavailable(RuntimeError):
    pass


_GEMINI = {"dead": ""}  # quota khatam ho jaye to is run mein dobara waqt barbaad na ho


def _gemini(prompt, as_json, search=False):
    if _GEMINI["dead"]:
        raise GeminiUnavailable(f"Gemini is run mein band: {_GEMINI['dead']}")
    api_key = env("GEMINI_API_KEY") or ""
    if not api_key:
        _GEMINI["dead"] = "GEMINI_API_KEY khali hai"
        raise GeminiUnavailable("GEMINI_API_KEY khali hai (offline fallback use hoga)")
    primary = env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    fallback = env("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")
    headers = {"x-goog-api-key": api_key}
    max_wait = env_int("GEMINI_MAX_WAIT_SEC", 150)
    started, last_error = time.time(), "unknown error"
    for attempt in range(6):
        if time.time() - started > max_wait:
            break
        model = primary if attempt < 3 else fallback
        body = {"contents": [{"parts": [{"text": prompt}]}]}
        if search:
            body["tools"] = [{"google_search": {}}]
        elif as_json:
            body["generationConfig"] = {"responseMimeType": "application/json"}
        try:
            r = requests.post(f"{GEMINI_BASE}/{model}:generateContent", headers=headers, json=body, timeout=120)
        except requests.RequestException as e:
            last_error = f"network error: {e}"
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code == 400 and search:
            search = False
            last_error = "search tool unsupported"
            continue
        if r.status_code == 429:
            flat = r.text.lower().replace(" ", "").replace("_", "")
            last_error = f"{model} 429: {r.text[:150]}"
            if "perday" in flat:
                _GEMINI["dead"] = "daily quota khatam"
                raise GeminiUnavailable(f"Gemini daily quota khatam ({model}). Kal dobara chalega. {r.text[:150]}")
            time.sleep(20 * (attempt % 3 + 1))
            continue
        if r.status_code in (500, 502, 503, 504):
            last_error = f"{model} {r.status_code}: {r.text[:150]}"
            time.sleep(8 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except (KeyError, IndexError, TypeError):
            last_error = f"{model}: khali/blocked response: {str(data)[:200]}"
            time.sleep(5)
            continue
        if as_json:
            try:
                return extract_json(text)
            except json.JSONDecodeError:
                last_error = f"{model}: JSON galat aaya"
                continue
        return text.strip()
    if "429" in last_error:
        _GEMINI["dead"] = "quota/rate limit"
    raise GeminiUnavailable(f"Gemini abhi available nahi: {last_error}")


def gemini_json(prompt, search=False):
    return _gemini(prompt, True, search)


def gemini_text(prompt, search=False):
    return _gemini(prompt, False, search)


# ---------- Etsy (read only, optional) ----------
def etsy_get(path, params=None):
    key = env("ETSY_API_KEY")
    if not key:
        raise RuntimeError("ETSY_API_KEY set nahi hai")
    r = requests.get("https://openapi.etsy.com/v3/application" + path, headers={"x-api-key": key},
                     params=params or {}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Etsy error {r.status_code}: {r.text[:300]}")
    return r.json()
