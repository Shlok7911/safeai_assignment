"""Compile the page for a Vercel build.

`python run.py` does this locally before it starts the server. Vercel runs
this script after installing Python dependencies, then serves `api.main:app`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


def main() -> None:
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    subprocess.check_call([npm, "install"], cwd=WEB)
    subprocess.check_call([npm, "run", "build"], cwd=WEB)
    dist = WEB / "dist"
    dist.mkdir(exist_ok=True)
    shutil.copyfile(WEB / "src" / "styles.css", dist / "styles.css")


if __name__ == "__main__":
    main()
