import json
import os
import re
import time

import requests
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # local .env (secrets)
load_dotenv(Path(__file__).parent / 'settings.env')  # non-secret settings, repo mein rehti hai

PRINTIFY_BASE = "https://api.printify.com/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def env(name, default=None, required=False):
    value = os.getenv(name) or default
    if required and not value:
        raise SystemExit(f"'{name}' .env file mein set karo.")
    return value


def printify(method, path, **kwargs):
    headers = {
        "Authorization": f"Bearer {env('PRINTIFY_TOKEN', required=True)}",
        "Content-Type": "application/json",
        "User-Agent": "pod-autopilot",
    }
    r = requests.request(method, PRINTIFY_BASE + path, headers=headers, timeout=180, **kwargs)
    if r.status_code >= 400:
        raise RuntimeError(f"Printify error {r.status_code}: {r.text[:600]}")
    return r.json() if r.text else {}


def _gemini(prompt, as_json):
    model = env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    headers = {"x-goog-api-key": env("GEMINI_API_KEY", required=True)}
    config = {"temperature": 0.9}
    if as_json:
        config["responseMimeType"] = "application/json"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": config}
    for attempt in range(4):
        r = requests.post(f"{GEMINI_BASE}/{model}:generateContent", headers=headers, json=body, timeout=120)
        if r.status_code == 429:  # free tier rate limit
            time.sleep(20 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:500]}")
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        if as_json:
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            return json.loads(text)
        return text.strip()
    raise RuntimeError("Gemini rate limit: thodi der baad try karo")


def gemini_json(prompt):
    return _gemini(prompt, True)


def gemini_text(prompt):
    return _gemini(prompt, False)
