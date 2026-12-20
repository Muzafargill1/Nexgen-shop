"""Ek hi entry point: GitHub workflow sirf `python run_all.py` chalata hai.
Steps: preflight (token scope check) -> self test -> products -> flop fixer -> Pinterest
       -> sales report -> self healer -> logs save."""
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
_SUMMARY_WRITTEN = False


def say(msg=""):
    print(msg, flush=True)


def write_summary(text):
    global _SUMMARY_WRITTEN
    if not SUMMARY:
        return
    mode = "a" if _SUMMARY_WRITTEN else "w"
    with open(SUMMARY, mode, encoding="utf-8") as f:
        f.write(text + "\n")
    _SUMMARY_WRITTEN = True


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd or ROOT)


def preflight():
    """Returns True/False (bool) — tests isi par based hain."""
    token = common.clean_secret(common.env("PRINTIFY_TOKEN") or "")
    gem = common.clean_secret(common.env("GEMINI_API_KEY") or "")
    say("== Secrets check ==")
    say(f"PRINTIFY_TOKEN : {'set' if token else 'KHALI'} | lambai {len(token)} | shuruaat '{token[:3]}'")
    say(f"GEMINI_API_KEY : {'set' if gem else 'KHALI'} | lambai {len(gem)} | shuruaat '{gem[:4]}'")
    problems, warnings = [], []

    if not token:
        problems.append("PRINTIFY_TOKEN khali hai. GitHub Secret ka naam bilkul PRINTIFY_TOKEN hona chahiye.")
    else:
        diag = common.token_diagnosis(token)
        if not diag["starts_eyJ"] or diag["parts"] != 3:
            problems.append(
                f"PRINTIFY_TOKEN format galat hai (len={diag['length']}, starts_eyJ={diag['starts_eyJ']}, "
                f"parts={diag['parts']}). Printify JWT token ('eyJ...') copy karo, Bearer/quotes/spaces hatao.")
        elif diag["expired"]:
            problems.append("PRINTIFY_TOKEN EXPIRE ho gaya hai. Printify se NAYA token generate karo.")
        else:
            mw = common.missing_write_scopes(token)
            if mw:
                problems.append(
                    f"PRINTIFY_TOKEN read-only hai — write scopes missing: {', '.join(mw)}. "
                    "Printify > My Account > Connections > API tokens > Generate NEW token > ALL scopes "
                    "(shops, products, orders, catalog, print_providers, uploads — READ + WRITE) select karo.")
            else:
                try:
                    shops = common.printify("GET", "/shops.json")
                    say("Printify token theek hai. Shops:\n" + common.format_shops(shops))
                except requests.RequestException as e:
                    problems.append(f"Printify tak pahunch nahi paya (network): {str(e)[:150]}")
                except Exception as e:
                    problems.append(str(e))

    if not gem:
        warnings.append("GEMINI_API_KEY khali hai — ideas/trends ke liye static fallback chalega.")
    elif not gem.startswith("AIza"):
        warnings.append("GEMINI_API_KEY 'AIza' se shuru nahi hoti; shayad galat key hai.")

    for w in warnings:
        say(f"NOTE: {w}")

    if problems:
        say("\nPROBLEM:\n- " + "\n- ".join(problems))
        lines = ["## ❌ Secrets / Token problem"] + [f"- {p}" for p in problems]
        if warnings:
            lines += ["", "## Notes"] + [f"- {w}" for w in warnings]
        lines += ["", "**Fix:** Printify > My Account > Connections > API tokens > Generate NEW token > ALL scopes "
                       "(READ+WRITE: shops, products, orders, catalog, print_providers, uploads) > copy > "
                       "GitHub Secret `PRINTIFY_TOKEN` update karo."]
        write_summary("\n".join(lines))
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
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd,
                            capture_output=True, text=True).stdout.strip() or "main"
    for _ in range(3):
        if run(["git", "pull", "--rebase", "--autostash", "origin", branch], cwd).returncode == 0 and \
                run(["git", "push", "origin", f"HEAD:{branch}"], cwd).returncode == 0:
            say("Logs save ho gaye.")
            return True
        time.sleep(5)
    say("Logs push nahi ho sake (3 koshish). permissions: contents: write check karo.")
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
        ("Flop fixer", "flops.py"),
        ("Pinterest", "pinterest.py"),
    ]
    steps.append(("Sales report", "analyze.py"))
    if not only_report:
        steps.append(("Self healer", "healer.py"))

    results = []
    for label, script in steps:
        say(f"\n== {label} ({script}) ==")
        results.append((label, run([sys.executable, script]).returncode))
    say("\n== Logs save ==")
    saved = save_logs()
    results.append(("Logs save", 0 if saved else 1))

    failed = [(label, rc) for label, rc in results if rc != 0]
    if failed and common.env_bool("NOTIFY", False):
        try:
            from notify import notify
            notify(f"⚠️ POD autopilot: {len(failed)} step fail",
                   "Failed steps: " + ", ".join(label for label, _ in failed))
        except Exception as e:
            print(f"notify fail: {e}")

    lines = ["## Run status"] + [f"- {'✅' if rc == 0 else '❌'} {label}" for label, rc in results]
    lines.append("\nProducts: `products_log.csv`. Report: `reports/report_latest.md`. Heal: `reports/heal_latest.md`.")
    write_summary("\n".join(lines))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
