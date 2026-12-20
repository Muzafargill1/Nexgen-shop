"""Repo ko zip karo: python make_zip.py -> ../pod_autopilot_healed.zip"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "pod_autopilot_healed.zip"
EX_DIRS = {".git", "__pycache__", "designs_out", "designs_inbox", ".venv", "venv", "node_modules"}


def main():
    if OUT.exists():
        OUT.unlink()
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for p in ROOT.rglob("*"):
            if p.is_dir():
                continue
            rel = p.relative_to(ROOT)
            if any(part in EX_DIRS for part in rel.parts):
                continue
            if p.name == OUT.name:
                continue
            z.write(p, rel)
    print(f"ZIP ban gayi: {OUT}")
    print(f"Size: {OUT.stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
