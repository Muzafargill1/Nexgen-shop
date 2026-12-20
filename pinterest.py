"""Pinterest auto-pins + trend signal reading (text only, no image downloads)."""
import json
import time
from datetime import date, timedelta

import requests

import analyze
import common
from common import ROOT, env, env_bool, env_int

API = "https://api.pinterest.com/v5"
STATE = ROOT / "pin_state.json"


def today():
    return date.today()


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def access_token():
    rt, app, secret = env("PINTEREST_REFRESH_TOKEN"), env("PINTEREST_APP_ID"), env("PINTEREST_APP_SECRET")
    if rt and app and secret:
        r = requests.post(f"{API}/oauth/token", auth=(app, secret), timeout=30,
                          data={"grant_type": "refresh_token", "refresh_token": rt})
        if r.status_code >= 400:
            raise RuntimeError(f"Pinterest token refresh fail {r.status_code}: {r.text[:200]}")
        return r.json()["access_token"]
    tok = env("PINTEREST_ACCESS_TOKEN")
    if not tok:
        raise RuntimeError("Pinterest token set nahi (PINTEREST_ACCESS_TOKEN ya refresh token + app id/secret)")
    return tok


def create_pin(token, board_id, title, description, link, image_url):
    body = {"board_id": board_id, "title": title[:100], "description": description[:800], "link": link,
            "media_source": {"source_type": "image_url", "url": image_url}}
    r = requests.post(f"{API}/pins", headers={"Authorization": f"Bearer {token}"}, json=body, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Pinterest error {r.status_code}: {r.text[:300]}")
    return r.json().get("id", "")


def fetch_board_pins(board_id, max_pins=50):
    """Text-only trend signal from a board (no image downloads - copyright safe)."""
    if not board_id:
        return []
    try:
        token = access_token()
    except Exception as e:
        print(f"[pinterest] board read fail (no token): {str(e)[:120]}")
        return []
    try:
        r = requests.get(f"{API}/boards/{board_id}/pins",
                         headers={"Authorization": f"Bearer {token}"},
                         params={"page_size": min(max_pins, 50)}, timeout=30)
        if r.status_code >= 400:
            print(f"[pinterest] board read fail {r.status_code}: {r.text[:120]}")
            return []
        out = []
        for pin in r.json().get("items", []):
            txt = " ".join(str(pin.get(k, "")) for k in ("title", "description")).strip()
            if txt:
                out.append(txt[:120])
        return out[:max_pins]
    except Exception as e:
        print(f"[pinterest] board read error: {e}")
        return []


def etsy_link(p):
    return f"https://www.etsy.com/listing/{p['external']['id']}"


def pick_image(p, n):
    imgs = [i for i in p.get("images", []) if i.get("src")]
    if not imgs:
        return None
    imgs.sort(key=lambda i: not i.get("is_default"))
    return imgs[n % len(imgs)]["src"]


def pin_text(p, log_row, n):
    if n == 0 and log_row and log_row.get("pin_title"):
        title, desc = log_row["pin_title"], log_row.get("pin_description") or p.get("title", "")
    else:
        try:
            data = common.gemini_json(
                f"Write a fresh Pinterest pin for this Etsy product: {p.get('title')}. Different angle than before "
                'e.g. gift idea or outfit idea. JSON: {"title": "max 90 chars", "description": "max 400 chars, friendly, no hashtags spam"}')
            title, desc = str(data["title"]), str(data["description"])
        except Exception:
            title, desc = p.get("title", "")[:90], p.get("title", "")
    tags = " ".join("#" + "".join(c for c in t if c.isalnum()) for t in (p.get("tags") or [])[:4] if t)
    return title[:100], f"{desc[:600]} {tags}".strip()


def choose(products, state):
    repeat = timedelta(days=env_int("PIN_REPEAT_DAYS", 14))
    max_pins = env_int("PIN_MAX_PER_PRODUCT", 3)
    out = []
    for p in products:
        pid = str(p.get("id"))
        if not (p.get("external") or {}).get("id") or not p.get("images"):
            continue
        s = state.get(pid, {"count": 0, "last": None})
        if s["count"] >= max_pins:
            continue
        if s["last"] and today() - date.fromisoformat(s["last"]) < repeat:
            continue
        out.append((s["count"], str(p.get("created_at", "")), p))
    out.sort(key=lambda x: (x[0], x[1]))
    return [p for _, _, p in out]


def main():
    if not env_bool("PINTEREST_ENABLED", False):
        print("Pinterest band hai (PINTEREST_ENABLED=false)")
        return 0
    board = env("PINTEREST_BOARD_ID")
    if not board:
        print("PINTEREST_BOARD_ID set karo")
        return 0
    try:
        token = access_token()
        products = analyze.fetch_products()
    except Exception as e:
        print(f"Pinterest ruka: {e}")
        return 0
    state, log_map, made = load_state(), analyze.load_log_map(), 0
    for p in choose(products, state)[: env_int("PINS_PER_RUN", 3)]:
        pid = str(p["id"])
        s = state.setdefault(pid, {"count": 0, "last": None, "pins": []})
        try:
            title, desc = pin_text(p, log_map.get(pid), s["count"])
            pin_id = create_pin(token, board, title, desc, etsy_link(p), pick_image(p, s["count"]))
        except Exception as e:
            print(f"  pin fail ({p.get('title', '')[:40]}): {e}")
            if "429" in str(e):
                break
            continue
        s["count"] += 1
        s["last"] = today().isoformat()
        s.setdefault("pins", []).append(pin_id)
        made += 1
        print(f"[pin] {title[:60]}")
        time.sleep(3)
    save_state(state)
    print(f"Pinterest: {made} pins")
    return made


if __name__ == "__main__":
    main()
