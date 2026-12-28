"""Localhost app: the JSON API plus the built React app. Nothing here can initiate a payment or trade."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import sync_job
from .api import router as api_router
from .connections import router as connections_router
from .. import config as cfgmod
from ..vault import SchemaError, load_budget_schema

app = FastAPI(title="Finance")
app.include_router(api_router)
app.include_router(connections_router)


def cfg():
    return cfgmod.load()


@app.post("/sync")
def sync_now():
    c = cfg()
    sync_job.start(c.root)
    return RedirectResponse("/", status_code=303)


def schema_or_none(c):
    try:
        return load_budget_schema(c.budget_schema_path)
    except SchemaError:
        return None


# --- Dashboard -----------------------------------------------------------------
@app.get("/dashboard")
def dashboard_moved():
    return RedirectResponse("/", status_code=308)


@app.get("/unclear")
def unclear_moved():
    return RedirectResponse("/review", status_code=308)


@app.get("/api/health")
def health():
    c = cfg()
    return JSONResponse({"db": c.db_path.exists(), "schema": schema_or_none(c) is not None})


# --- React app ------------------------------------------------------------------
# Built by `npm run build` in web/ into web_dist/, committed, so `finance app` needs no Node.
WEB_DIST = Path(__file__).parent / "web_dist"
if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/{path:path}", response_class=HTMLResponse, include_in_schema=False)
def web_app(path: str):
    """Every other path is a page of the React app (it routes in the browser)."""
    if path.startswith("api/"):
        raise HTTPException(404)
    index = WEB_DIST / "index.html"
    if not index.exists():
        return HTMLResponse("<p>The web app isn't built. Run <code>npm install && npm run build</code> in <code>web/</code>.</p>", 503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})  # always pick up a new build
