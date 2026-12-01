"""HTTP API for the morning briefing.

One endpoint, GET /api/briefing, serves the cleaned numbers. The same
process serves the compiled page so `python run.py` is the whole app.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from api.clean import build_briefing, load_usage

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "service-usage.json"
WEB_INDEX = ROOT / "web" / "index.html"
WEB_DIST = ROOT / "web" / "dist"

CLEAN = load_usage(DATA_PATH)
KNOWN_SERVICES = {row.service for row in CLEAN.rows}

app = FastAPI(title="Morning briefing")

# Served by hand so Windows does not label the script as text/plain.
# A module script with the wrong type never runs.
ASSET_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
}


@app.get("/assets/{filename}")
def asset(filename: str) -> FileResponse:
    path = (WEB_DIST / filename).resolve()
    if path.parent != WEB_DIST.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Missing asset")
    media = ASSET_TYPES.get(path.suffix)
    if media is None:
        raise HTTPException(status_code=404, detail="Missing asset")
    return FileResponse(path, media_type=media)


@app.get("/")
def index() -> FileResponse:
    if not WEB_INDEX.is_file():
        raise HTTPException(status_code=404, detail="Page is not built")
    return FileResponse(WEB_INDEX)


@app.get("/api/briefing")
def briefing(
    service: str | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
) -> dict:
    if service in ("", "all"):
        service = None
    if service is not None and service not in KNOWN_SERVICES:
        raise HTTPException(status_code=400, detail=f"Unknown service: {service}")
    try:
        payload = build_briefing(
            CLEAN.rows,
            service=service,
            start=_parse_date(start),
            end=_parse_date(end),
            query=q,
            notes=CLEAN.notes,
            source_rows=CLEAN.source_rows,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return payload


def _parse_date(value: str | None):
    if value is None or value == "":
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Bad date: {value}") from exc
