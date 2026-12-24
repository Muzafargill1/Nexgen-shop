"""Ek hi entry point: GitHub workflow sirf `python run_all.py` chalata hai."""
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import requests

import common

ROOT = Path(__file__).parent
SUMMARY = os.getenv("GITHUB_STEP_SUMMARY")


def say(msg=""):
    print(msg, flush=True)


def write_summary(text):
    if SUMMARY:
        with open(SUMMARY, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd or ROOT)


def preflight():
    token = common.env("PRINTIFY_TOKEN") or ""
    gem = common.env("GEMINI_API_KEY") or ""
    grok = common.env("GROK_API_KEY") or common.env("XAI_API_KEY") or ""
    orkey = common.env("OPENROUTER_API_KEY") or ""
    say("== Secrets check ==")
    say(f"PRINTIFY_TOKEN    : {'set' if token else 'KHALI'} | lambai {len(token)} | shuruaat '{token[:3]}'")
    say(f"GROK_API_KEY      : {'set' if grok else 'KHALI'} | lambai {len(grok)} | shuruaat '{grok[:5]}'")
    say(f"GEMINI_API_KEY    : {'set' if gem else 'KHALI'} | lambai {len(gem)} | shuruaat '{gem[:4]}'")
    say(f"OPENROUTER_API_KEY: {'set' if orkey else 'KHALI'} | lambai {len(orkey)} | shuruaat '{orkey[:4]}'")
    say(f"AI_ORDER          : {common.env('AI_ORDER') or 'grok,gemini,openrouter'}")
    say(f"AI_SEARCH_ORDER   : {common.env('AI_SEARCH_ORDER') or 'grok,gemini,openrouter'}")
    say(f"Grok text models  : {common.env('GROK_MODELS') or 'grok-4,grok-3,grok-3-mini,grok-2-latest'}")
    say(f"Gemini text model : {common.env('GEMINI_MODEL') or 'gemini-3.5-flash-lite'}")
    say(f"Image models      : {common.env('GEMINI_IMAGE_MODELS') or 'gemini-nano-banana-3,gemini-3-pro-image'}")

    problems, network_only = [], False
    if not token:
        problems.append("PRINTIFY_TOKEN khali hai. Secret ka naam bilkul PRINTIFY_TOKEN hona chahiye (Repository secrets mein).")
    if not gem and not grok and not orkey:
        say("Dhyan: GROK_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY teeno khali hain -> offline fallback use hoga, run nahi rukega.")
    elif not grok:
        say("Dhyan: GROK_API_KEY khali hai -> Gemini/OpenRouter use hoga.")
    if gem and not gem.startswith("AIza"):
        say("Dhyan: Gemini key aam taur par 'AIza' se shuru hoti hai. Agar Gemini fail ho to OpenRouter automatic chal jayega.")
    if grok and not grok.startswith("xai-"):
        say("Dhyan: Grok key aam taur par 'xai-' se shuru hoti hai (console.x.ai se). Agar Grok fail ho to next provider chalega.")
    if token:
        if not token.startswith("eyJ") or len(token) < 150:
            say("Dhyan: Printify token lamba hota hai (200+ akshar) aur 'eyJ' se shuru hota hai. "
                "Aapka secret is jaisa nahi dikhta: shayad shop ID ya koi aur cheez paste hui hai.")
        try:
            shops = common.printify("GET", "/shops.json")
            say("Printify token theek hai. Shops:\n" + common.format_shops(shops))
        except requests.RequestException as e:
            problems.append(f"Printify tak pahunch nahi paya (network masla, token ka nahi): {str(e)[:120]}. Thodi der baad dobara run karo.")
            network_only = True
        except Exception as e:
            problems.append(str(e))
    if problems:
        say("\nPROBLEM:\n- " + "\n- ".join(problems))
        if not network_only:
            say("\nKaise theek karein: Printify > My Account > Connections > API tokens > Generate (saare scopes) > copy.\n"
                "Phir GitHub > Settings > Secrets and variables > Actions > Repository secrets > PRINTIFY_TOKEN > Update.")
        write_summary("## ❌ Secrets mein problem\n" + "\n".join(f"- {p}" for p in problems))
        return False
    return True


def catalog_mode(args):
    p = subprocess.run([sys.executable, "find_catalog.py", *shlex.split(args)], cwd=ROOT, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    say(out)
    write_summary("```\n" + out.strip() + "\n```")
    return p.returncode


def save_logs(cwd=None):
    cwd = cwd or ROOT
    run(["git", "config", "user.name", "autopilot"], cwd)
    run(["git", "config", "user.email", "autopilot@users.noreply.github.com"], cwd)
    run(["git", "add", "-A"], cwd)
    run(["git", "reset", "-q", "--", "designs_out", "__pycache__"], cwd)
    if run(["git", "diff", "--cached", "--quiet"], cwd).returncode == 0:
        say("Koi change nahi, logs save karne ki zarurat nahi.")
        return True
    if run(["git", "commit", "-q", "-m", "update logs"], cwd).returncode != 0:
        return False
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, capture_output=True, text=True).stdout.strip() or "main"
    for _ in range(3):
        if run(["git", "pull", "--rebase", "--autostash", "origin", branch], cwd).returncode == 0 and \
                run(["git", "push", "origin", f"HEAD:{branch}"], cwd).returncode == 0:
            say("Logs save ho gaye.")
            return True
        time.sleep(5)
    say("Logs push nahi ho sake (3 koshish).")
    return False


def main():
    if not preflight():
        return 1
    catalog_args = os.getenv("CATALOG_ARGS", "").strip()
    if catalog_args:
        return catalog_mode(catalog_args)
    only_report = os.getenv("ONLY_REPORT", "").strip().lower() == "true"

    say("\n== Self test (offline) ==")
    if run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"]).returncode != 0:
        write_summary("## ❌ Self test fail\nKoi file galat upload hui hai. Saari files dobara upload karo.")
        return 1

    steps = [] if only_report else [
        ("Naye products", "pipeline.py"),
        ("Publish drafts", "publish_all.py"),
        ("Flop fixer", "flops.py"),
        ("Pinterest", "pinterest.py"),
    ]
    steps.append(("Sales report", "analyze.py"))
    results = []
    for label, script in steps:
        say(f"\n== {label} ({script}) ==")
        results.append((label, run([sys.executable, script]).returncode))
    say("\n== Logs save ==")
    saved = save_logs()
    results.append(("Logs save", 0 if saved else 1))

    lines = ["## Run status"] + [f"- {'✅' if rc == 0 else '❌'} {label}" for label, rc in results]
    lines.append("\nProducts: `products_log.csv`. Report: `reports/report_latest.md`.")
    write_summary("\n".join(lines))
    return 1 if any(rc for _, rc in results) else 0


if __name__ == "__main__":
    sys.exit(main())
