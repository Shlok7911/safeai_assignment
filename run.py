"""Install anything missing, compile the page, and start the briefing.

    python run.py

Then open http://127.0.0.1:8000
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ensure_python() -> None:
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")]
        )


def build_web() -> None:
    web = ROOT / "web"
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    if not (web / "node_modules").is_dir():
        subprocess.check_call([npm, "install"], cwd=web)
    subprocess.check_call([npx, "tsc", "-p", "tsconfig.json"], cwd=web)
    dist = web / "dist"
    dist.mkdir(exist_ok=True)
    css = (web / "src" / "styles.css").read_text(encoding="utf-8")
    (dist / "styles.css").write_text(css, encoding="utf-8")


def main() -> None:
    ensure_python()
    build_web()
    print("Morning briefing at http://127.0.0.1:8000")
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=ROOT,
    )


if __name__ == "__main__":
    main()
