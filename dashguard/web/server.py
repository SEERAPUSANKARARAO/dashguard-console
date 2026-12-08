"""DashGuard Console: a local, read-only web app over the ``runs/`` folder.

    python3 -m dashguard serve --runs runs            # http://127.0.0.1:8765

Design constraints (the judges run this offline in Docker):
* no network access, no CDN, no build step: the front end is plain HTML, CSS and ES modules;
* read-only: every route is a GET and nothing is written to disk;
* images are served by opaque task id, never by a file name that contains the fault type;
* the answer key is only returned when the request asks for it (see ``dashguard.web.api``).
"""
from __future__ import annotations

import csv
import io
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from dashguard.web import api

STATIC = Path(__file__).resolve().parent / "static"
FONT_FILES = {"DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _font_dir() -> Path:
    import matplotlib

    return Path(matplotlib.get_data_path()) / "fonts" / "ttf"


@lru_cache(maxsize=512)
def _thumb(path: str, mtime: float, width: int) -> bytes:
    return api.make_thumbnail(Path(path), width)


def create_app(runs_root: Any = "runs") -> FastAPI:
    ws = api.Workspace(runs_root)
    app = FastAPI(title="DashGuard Console", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/") or request.url.path in ("/", "/static/app.js", "/static/app.css"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.exception_handler(api.NotFound)
    async def _nf(_: Request, exc: api.NotFound):
        return JSONResponse({"error": "not_found", "detail": str(exc.args[0]) if exc.args else ""}, status_code=404)

    @app.exception_handler(api.BadRequest)
    async def _br(_: Request, exc: api.BadRequest):
        return JSONResponse({"error": "bad_request", "detail": str(exc)}, status_code=400)

    # ------------------------------------------------------------------ pages and assets
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", media_type="text/html")

    @app.get("/fonts/{name}", include_in_schema=False)
    def font(name: str):
        if name not in FONT_FILES:
            raise api.NotFound(name)
        p = _font_dir() / name
        if not p.is_file():
            raise api.NotFound(name)
        return FileResponse(p, media_type="font/ttf", headers={"Cache-Control": "public, max-age=604800"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ------------------------------------------------------------------ JSON API
    @app.get("/api/health")
    def health():
        return {"ok": True, "runs": ws.run_ids(), "read_only": True, "root": ws.root.name}

    @app.get("/api/runs")
    def runs():
        return api.runs_payload(ws)

    @app.get("/api/runs/{run}/overview")
    def overview(run: str, mock: bool = False):
        return api.overview_payload(ws.get(run), include_mock=mock)

    @app.get("/api/runs/{run}/tasks")
    def tasks(run: str, family: list[str] = Query(default=[]), difficulty: list[str] = Query(default=[]),
              domain: list[str] = Query(default=[]), probe: list[str] = Query(default=[]),
              fault: list[str] = Query(default=[]), variant: list[str] = Query(default=[]),
              q: str = "", offset: int = 0, limit: int = 24, spoilers: bool = False):
        return api.tasks_payload(ws.get(run), family=family, difficulty=difficulty, domain=domain, probe=probe,
                                 fault=fault, variant=variant, q=q, offset=offset, limit=limit, spoilers=spoilers)

    @app.get("/api/runs/{run}/tasks/{task_id}")
    def task(run: str, task_id: str, reveal: bool = False, mock: bool = False):
        return api.task_payload(ws.get(run), task_id, reveal=reveal, include_mock=mock)

    @app.get("/api/runs/{run}/models")
    def models(run: str, mock: bool = False):
        return api.models_payload(ws.get(run), include_mock=mock)

    @app.get("/api/runs/{run}/proof")
    def proof(run: str):
        return api.proof_payload(ws.get(run))

    @app.get("/api/runs/{run}/export/{what}")
    def export(run: str, what: str, fmt: str = "csv", mock: bool = False, spoilers: bool = False):
        rows = api.export_rows(ws.get(run), what, include_mock=mock, spoilers=spoilers)
        name = f"dashguard_{run}_{what}.{'json' if fmt == 'json' else 'csv'}"
        disp = {"Content-Disposition": f'attachment; filename="{name}"'}
        if fmt == "json":
            return Response(json.dumps(rows, indent=1), media_type="application/json", headers=disp)
        if fmt != "csv":
            raise api.BadRequest("fmt must be csv or json")
        buf = io.StringIO()
        fields = list(rows[0]) if rows else []
        w = csv.DictWriter(buf, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers=disp)

    # ------------------------------------------------------------------ images (by opaque task id)
    @app.get("/media/{run}/{task_id}.png", include_in_schema=False)
    def media(run: str, task_id: str):
        path = api.media_path(ws.get(run), task_id)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/media/{run}/{task_id}.jpg", include_in_schema=False)
    def thumb(run: str, task_id: str, w: int = 520):
        path = api.media_path(ws.get(run), task_id)
        width = max(160, min(int(w), 1200))
        data = _thumb(str(path), path.stat().st_mtime, width)
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})

    return app


def serve(runs_root: Any = "runs", host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    import uvicorn

    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}/")).start()
    print(f"DashGuard Console on http://{host}:{port}/  (runs: {Path(runs_root).resolve()}, read-only)")
    uvicorn.run(create_app(runs_root), host=host, port=port, log_level="warning")


def app_from_env() -> Optional[FastAPI]:  # pragma: no cover - for `uvicorn --factory`
    import os

    return create_app(os.environ.get("DASHGUARD_RUNS", "runs"))
