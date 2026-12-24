"""Shared helpers: settings, Printify API, Grok+Gemini+OpenRouter AI (auto fallback), Etsy API."""
import json
import os
import re
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()
load_dotenv(Path(__file__).parent / "settings.env")

ROOT = Path(__file__).parent
PRINTIFY_BASE = "https://api.printify.com/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GROK_BASE = "https://api.x.ai/v1/chat/completions"
OPENROUTER_BASE = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


# ---------- settings ----------
def env(name, default=None, required=False):
    value = os.getenv(name) or default
    if isinstance(value, str):
        value = value.strip()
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


# ---------- token helpers ----------
def _clean_token(tok):
    tok = str(tok or "").strip()
    tok = re.sub(r"^bearer\s+", "", tok, flags=re.I).strip("\"' \n\r\t")
    return re.sub(r"\s+", "", tok)


def _printify_tokens():
    out = []
    raw = env("PRINTIFY_TOKEN") or ""
    for part in re.split(r"[,\n]+", raw):
        t = _clean_token(part)
        if t and t not in out:
            out.append(t)
    for i in range(2, 10):
        t = _clean_token(env(f"PRINTIFY_TOKEN_{i}") or "")
        if t and t not in out:
            out.append(t)
    return out


_TOKEN_CACHE = {"access": "", "exp": 0.0}


def _oauth_access_token(force=False):
    rt = _clean_token(env("PRINTIFY_REFRESH_TOKEN") or "")
    cid = _clean_token(env("PRINTIFY_CLIENT_ID") or "")
    csec = _clean_token(env("PRINTIFY_CLIENT_SECRET") or "")
    if not (rt and cid and csec):
        return ""
    now = time.time()
    if not force and _TOKEN_CACHE["access"] and _TOKEN_CACHE["exp"] > now + 60:
        return _TOKEN_CACHE["access"]
    r = requests.post(
        f"{PRINTIFY_BASE}/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": rt,
              "client_id": cid, "client_secret": csec},
        timeout=60,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Printify token refresh fail {r.status_code}: {r.text[:200]}")
    data = r.json()
    tok = _clean_token(data.get("access_token") or "")
    if tok:
        _TOKEN_CACHE["access"] = tok
        _TOKEN_CACHE["exp"] = now + int(data.get("expires_in") or 3600)
    return tok


# ---------- Printify ----------
def printify(method, path, **kwargs):
    tokens = _printify_tokens()
    try:
        oauth = _oauth_access_token(force=False)
        if oauth and oauth not in tokens:
            tokens.insert(0, oauth)
    except Exception as e:
        print(f"[printify] oauth refresh warning: {e}")
    if not tokens:
        raise SystemExit("PRINTIFY_TOKEN set karo (GitHub Secrets ya settings.env mein).")

    last = ""
    token_idx = 0
    for attempt in range(6):
        token = tokens[token_idx] if token_idx < len(tokens) else tokens[-1]
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "pod-autopilot",
        }
        try:
            r = requests.request(method, PRINTIFY_BASE + path, headers=headers, timeout=180, **kwargs)
        except requests.RequestException as e:
            last = f"network: {e}"
            time.sleep(5 * (attempt + 1))
            continue

        text = r.text if isinstance(r.text, str) else ""
        low = text.lower()

        if r.status_code == 401:
            last = f"401: {text[:300]}"
            if token_idx + 1 < len(tokens):
                token_idx += 1
                continue
            try:
                fresh = _oauth_access_token(force=True)
                if fresh:
                    tokens.insert(0, fresh)
                    token_idx = 0
                    continue
            except Exception as e:
                last = f"401 + oauth refresh fail: {e}"
            raise RuntimeError(
                f"Printify 401: PRINTIFY_TOKEN galat/expire hai ya line break/space aa gaya hai. "
                f"Naya token banao aur GitHub Secret update karo: {text[:200]}"
            )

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
    configured = env("PRINTIFY_SHOP_ID") or ""
    if configured in _SHOP_CACHE:
        return _SHOP_CACHE[configured]
    shops = printify("GET", "/shops.json")
    if not isinstance(shops, list):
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
    if not isinstance(shops, list) or not shops:
        return "(koi shop nahi mili: Printify > My stores mein Etsy connect karo)"
    return "\n".join(
        f"{s.get('id')} | {s.get('title', '-')} | {s.get('sales_channel', '-')}"
        for s in shops if isinstance(s, dict)
    )


# ---------- AI ----------
def extract_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", str(text).strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\[.*\]|\{.*\})", text, re.S)
        if not m:
            raise
        return json.loads(m.group(1))


class GeminiUnavailable(RuntimeError):
    pass


_GROK = {"dead": ""}
_GEMINI = {"dead": ""}
_OPENROUTER = {"dead": ""}


def _grok_key():
    return _clean_token(env("GROK_API_KEY") or env("XAI_API_KEY") or "")


def _grok(prompt, as_json, search=False):
    if _GROK["dead"]:
        raise GeminiUnavailable(f"Grok is run mein band: {_GROK['dead']}")
    api_key = _grok_key()
    if not api_key:
        raise GeminiUnavailable("GROK_API_KEY / XAI_API_KEY set nahi hai")

    raw_models = env("GROK_MODELS") or env("GROK_MODEL") or "grok-4,grok-3,grok-3-mini,grok-2-latest"
    models = [m.strip() for m in str(raw_models).split(",") if m.strip()]
    if not models:
        models = ["grok-3", "grok-3-mini", "grok-2-latest"]

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    user_prompt = prompt
    if search:
        user_prompt += ("\n\n(Use LIVE SEARCH on X/Twitter + web + news to base your answer on the very latest "
                        "Etsy/Pinterest/X trends, current season, and today's market pricing.)")

    last = "unknown"
    for model in models:
        search_enabled = bool(search)
        for attempt in range(2):
            body = {
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are a precise Etsy print-on-demand strategist. Return only valid JSON when asked for JSON."},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.7,
            }
            if search_enabled:
                body["search_parameters"] = {
                    "mode": "on",
                    "return_citations": False,
                    "max_search_results": 15,
                    "sources": [{"type": "web"}, {"type": "news"}, {"type": "x"}],
                }
            try:
                r = requests.post(GROK_BASE, headers=headers, json=body, timeout=150)
            except requests.RequestException as e:
                last = f"{model} network: {e}"
                time.sleep(6 * (attempt + 1))
                continue

            if r.status_code == 400 and search_enabled:
                last = f"{model} 400 (search unsupported) -> retry without"
                search_enabled = False
                continue
            if r.status_code in (401, 403):
                _GROK["dead"] = "auth fail"
                raise GeminiUnavailable(f"Grok {r.status_code}: {r.text[:200]}")
            if r.status_code == 404:
                last = f"{model} 404 model not found"
                break
            if r.status_code == 429:
                last = f"{model} 429: {r.text[:150]}"
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code >= 500:
                last = f"{model} {r.status_code}: {r.text[:150]}"
                time.sleep(6 * (attempt + 1))
                continue
            if r.status_code >= 400:
                last = f"{model} {r.status_code}: {r.text[:200]}"
                break

            try:
                data = r.json()
                text = data["choices"][0]["message"]["content"]
                if isinstance(text, list):
                    text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
            except Exception as e:
                last = f"{model} bad response: {e}"
                continue

            if as_json:
                try:
                    return extract_json(text)
                except Exception as e:
                    last = f"{model} JSON parse fail: {e}"
                    continue
            return str(text).strip()

    if "429" in last:
        _GROK["dead"] = "rate limit/quota"
    raise GeminiUnavailable(f"Grok available nahi: {last}")


def _gemini_google(prompt, as_json, search=False):
    if _GEMINI["dead"]:
        raise GeminiUnavailable(f"Gemini is run mein band: {_GEMINI['dead']}")
    api_key = _clean_token(env("GEMINI_API_KEY") or "")
    if not api_key:
        _GEMINI["dead"] = "GEMINI_API_KEY khali hai"
        raise GeminiUnavailable("GEMINI_API_KEY khali hai")

    primary = env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    fallback = env("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")
    extra_raw = env("GEMINI_MODELS") or "gemini-2.5-flash,gemini-3.8-flash"
    extra = [m.strip() for m in str(extra_raw).split(",") if m.strip()]

    models = []
    for m in [primary, fallback] + extra:
        if m and m not in models:
            models.append(m)

    headers = {"x-goog-api-key": api_key}
    max_wait = env_int("GEMINI_MAX_WAIT_SEC", 120)
    started, last_error = time.time(), "unknown error"

    for m_idx, model in enumerate(models):
        tries = 3 if m_idx < 2 else 2
        model_dead = False
        for attempt in range(tries):
            if time.time() - started > max_wait:
                break
            body = {"contents": [{"parts": [{"text": prompt}]}]}
            if search:
                body["tools"] = [{"google_search": {}}]
            elif as_json:
                body["generationConfig"] = {"responseMimeType": "application/json"}
            try:
                r = requests.post(f"{GEMINI_BASE}/{model}:generateContent", headers=headers, json=body, timeout=120)
            except requests.RequestException as e:
                last_error = f"network error: {e}"
                time.sleep(8 * (attempt + 1))
                continue

            if r.status_code == 400 and search:
                search = False
                last_error = "search tool unsupported"
                continue
            if r.status_code in (400, 401, 403):
                _GEMINI["dead"] = f"auth/key error {r.status_code}"
                raise GeminiUnavailable(f"Gemini {r.status_code}: {r.text[:200]}")
            if r.status_code == 404:
                last_error = f"{model} 404 model not found"
                model_dead = True
                break
            if r.status_code == 429:
                flat = r.text.lower().replace(" ", "").replace("_", "")
                last_error = f"{model} 429: {r.text[:150]}"
                if "perday" in flat:
                    _GEMINI["dead"] = "daily quota khatam"
                    raise GeminiUnavailable(f"Gemini daily quota khatam ({model})")
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code in (500, 502, 503, 504):
                last_error = f"{model} {r.status_code}: {r.text[:150]}"
                time.sleep(6 * (attempt + 1))
                continue
            if r.status_code >= 400:
                last_error = f"{model} {r.status_code}: {r.text[:200]}"
                continue

            data = r.json()
            try:
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            except (KeyError, IndexError, TypeError):
                last_error = f"{model}: khali/blocked response"
                continue
            if as_json:
                try:
                    return extract_json(text)
                except json.JSONDecodeError:
                    last_error = f"{model}: JSON galat aaya"
                    continue
            return text.strip()
        if model_dead:
            continue

    _GEMINI["dead"] = "available nahi"
    raise GeminiUnavailable(f"Gemini abhi available nahi: {last_error}")


def _openrouter_free_models(api_key):
    try:
        r = requests.get(OPENROUTER_MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        if r.status_code >= 400:
            return []
        data = r.json().get("data", [])
        free = [m.get("id") for m in data if isinstance(m, dict) and str(m.get("id", "")).endswith(":free")]
        return free[:8]
    except Exception:
        return []


def _openrouter(prompt, as_json, search=False):
    if _OPENROUTER["dead"]:
        raise GeminiUnavailable(f"OpenRouter is run mein band: {_OPENROUTER['dead']}")
    api_key = _clean_token(env("OPENROUTER_API_KEY") or "")
    if not api_key:
        raise GeminiUnavailable("OPENROUTER_API_KEY set nahi hai")

    raw_models = env("OPENROUTER_MODELS") or env("OPENROUTER_MODEL") or (
        "google/gemini-2.5-flash,"
        "google/gemini-2.5-flash-lite,"
        "google/gemini-2.0-flash-001,"
        "meta-llama/llama-3.3-70b-instruct:free,"
        "deepseek/deepseek-chat-v3-0324:free,"
        "qwen/qwen-2.5-72b-instruct:free"
    )
    models = [m.strip() for m in str(raw_models).split(",") if m.strip()]

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": env("OPENROUTER_REFERER", "https://github.com"),
        "X-Title": "pod-autopilot",
    }
    user_prompt = prompt
    if search:
        user_prompt += "\n\n(Note: Base your answer on latest Etsy/Pinterest trends and current season/occasions.)"

    last = "unknown"
    tried = set()

    def try_models(model_list):
        nonlocal last
        for model in model_list:
            if not model or model in tried:
                continue
            tried.add(model)
            for attempt in range(2):
                body = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You are a precise Etsy print-on-demand strategist. Return only valid JSON when asked for JSON."},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.7,
                }
                try:
                    r = requests.post(OPENROUTER_BASE, headers=headers, json=body, timeout=120)
                except requests.RequestException as e:
                    last = f"{model} network: {e}"
                    time.sleep(6 * (attempt + 1))
                    continue

                if r.status_code == 429:
                    last = f"{model} 429: {r.text[:120]}"
                    break
                if r.status_code >= 500:
                    last = f"{model} {r.status_code}: {r.text[:120]}"
                    time.sleep(4 * (attempt + 1))
                    continue
                if r.status_code in (401, 403):
                    _OPENROUTER["dead"] = "auth fail"
                    raise GeminiUnavailable(f"OpenRouter {r.status_code}: {r.text[:200]}")
                if r.status_code >= 400:
                    last = f"{model} {r.status_code}: {r.text[:150]}"
                    break

                try:
                    data = r.json()
                    text = data["choices"][0]["message"]["content"]
                    if isinstance(text, list):
                        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
                except Exception as e:
                    last = f"{model} bad response: {e}"
                    continue

                if as_json:
                    try:
                        return extract_json(text)
                    except Exception as e:
                        last = f"{model} JSON parse fail: {e}"
                        continue
                return str(text).strip()
        return None

    result = try_models(models)
    if result is not None:
        return result

    live_free = _openrouter_free_models(api_key)
    if live_free:
        print(f"[openrouter] configured models fail -> live free models try: {live_free[:3]}")
        result = try_models(live_free)
        if result is not None:
            return result

    if "429" in last:
        _OPENROUTER["dead"] = "rate limit/quota"
    raise GeminiUnavailable(f"OpenRouter available nahi: {last}")


def _ai_order(search=False):
    if search:
        raw = env("AI_SEARCH_ORDER") or "grok,gemini,openrouter"
    else:
        raw = env("AI_ORDER") or "grok,gemini,openrouter"
    return [p.strip().lower() for p in str(raw).split(",") if p.strip()]


def _gemini(prompt, as_json, search=False):
    errors = []
    for provider in _ai_order(search):
        try:
            if provider == "grok":
                return _grok(prompt, as_json, search)
            if provider == "gemini":
                return _gemini_google(prompt, as_json, search)
            if provider == "openrouter":
                return _openrouter(prompt, as_json, search)
        except Exception as e:
            msg = str(e)
            errors.append(f"{provider}: {msg[:140]}")
            if "set nahi hai" not in msg and "khali hai" not in msg:
                print(f"[ai] {provider} fail ({msg[:70]}) -> next")
    raise GeminiUnavailable(" | ".join(errors))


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
