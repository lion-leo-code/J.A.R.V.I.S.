"""download the bundled fonts and verify them. run from the project root:

    .\\.venv\\Scripts\\python.exe scripts\\fetch_fonts.py            (skips files that are already correct)
    .\\.venv\\Scripts\\python.exe scripts\\fetch_fonts.py --force    (re-download everything)

files come from a pinned commit of the google fonts repository and are checked against
sha-256 checksums, so a wrong or tampered download is rejected and never saved.
"""

import argparse
import hashlib
import os
import sys
import urllib.request
from pathlib import Path

from jarvis.ui.font_manifest import ASSETS


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="download even if file is correct")
    parser.add_argument("--dest", type=Path, default=None, help="target folder (default: bundled)")
    args = parser.parse_args()

    dest = args.dest or Path(__file__).resolve().parents[1] / "src" / "jarvis" / "ui" / "assets" / "fonts"
    dest.mkdir(parents=True, exist_ok=True)
    failures = 0
    for asset in ASSETS:
        target = dest / asset.filename
        if target.exists() and not args.force and sha256_of(target) == asset.sha256:
            print(f"ok       {asset.filename}")
            continue
        try:
            with urllib.request.urlopen(asset.url, timeout=60) as response:
                data = response.read()
        except Exception as exc:
            print(f"FAILED   {asset.filename}: could not download ({exc.__class__.__name__})")
            failures += 1
            continue
        if hashlib.sha256(data).hexdigest() != asset.sha256:
            print(f"REJECTED {asset.filename}: checksum mismatch, file not saved")
            failures += 1
            continue
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        print(f"saved    {asset.filename} ({len(data) // 1024} kb)")
    print("done" if not failures else f"{failures} file(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())