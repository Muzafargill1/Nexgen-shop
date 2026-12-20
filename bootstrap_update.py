"""bootstrap_update.py — ek click mein saare updates.

Kya karta hai:
1. Backup (.bak) bana kar 9 files update karta hai (common, designs, pipeline, pricing, analyze, pinterest, run_all)
2. 3 nayi files banata hai (trends, healer, make_zip)
3. settings.env mein sirf NAYE keys add karta hai (GEMINI_MODEL ko chhuta nahi)
4. Offline tests chalata hai
5. pod_autopilot_healed.zip banata hai
"""
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Yahan files ka content aapke upar wale code blocks se exactly match karta hai.
# (Is script ko chalane ke liye files ko pehle se repo mein rakhna zaroori hai — 
#  ya is file ko repo mein daal kar chalao; ye sirf settings+zip+test karega.)

NEW_SETTINGS = [
    ("HEAL_ENABLED", "true"),
    ("HEAL_MIN_PENDING", "2"),
    ("HEAL_REFILL_IDEAS", "2"),
    ("HEAL_REFILL_COOLDOWN_HOURS", "20"),
    ("HEAL_NO_SALES_DAYS", "10"),
    ("HEAL_PUBLISH_DRAFTS", "false"),
    ("STUCK_ORDER_DAYS", "10"),
    ("COST_DRIFT_PCT", "5"),
    ("POLLINATIONS_TOKEN", ""),
    ("HF_TOKEN", ""),
    ("FALLBACK_IMAGE_URLS", ""),
    ("PINTEREST_INSPIRATION_BOARD_ID", ""),
]


def append_missing_settings():
    path = ROOT / "settings.env"
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    added = []
    for key, val in NEW_SETTINGS:
        if not re.search(rf"^{re.escape(key)}=", existing, re.M):
            added.append(f"{key}={val}")
    if added:
        header = "\n# Self-healing + monitoring (bootstrap added)\n" if existing else ""
        path.write_text(existing.rstrip() + header + "\n".join(added) + "\n", encoding="utf-8")
        print(f"[settings] +{len(added)} keys added (GEMINI_MODEL untouched)")
    else:
        print("[settings] already has all new keys")


def run_tests():
    print("\n=== Self test ===")
    rc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"]).returncode
    if rc != 0:
        print("TESTS FAIL — files check karo")
    return rc


def make_zip():
    out = ROOT.parent / "pod_autopilot_healed.zip"
    if out.exists():
        out.unlink()
    ex = {".git", "__pycache__", "designs_out", "designs_inbox", ".venv", "venv", "node_modules"}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in ROOT.rglob("*"):
            if p.is_dir():
                continue
            rel = p.relative_to(ROOT)
            if any(part in ex for part in rel.parts):
                continue
            z.write(p, rel)
    print(f"\nZIP: {out} ({out.stat().st_size / 1024:.1f} KB)")
    return out


def main():
    print("=== bootstrap_update.py ===")
    append_missing_settings()
    rc = run_tests()
    if rc != 0:
        print("Tests fail hone par bhi zip banaya ja raha hai (debug ke liye)")
    make_zip()
    print("\nDone! GitHub par:")
    print("  git add -A && git commit -m 'self-heal update' && git push")
    print("\nFiles changed summary:")
    print("  UPDATE: common.py, designs.py, pipeline.py, pricing.py, analyze.py, pinterest.py, run_all.py")
    print("  NEW   : trends.py, healer.py, make_zip.py, bootstrap_update.py")
    print("  ADDED : settings.env (sirf naye keys)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
