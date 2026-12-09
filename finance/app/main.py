"""Localhost app: Plaid Link (link / re-auth), account mapping, dashboard charts, unclear queue (read-only).

Access tokens are written to .env and never rendered. Nothing here can initiate a payment or trade.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import accounts as acct_mod
from . import sync_job
from .api import router as api_router
from .queries import last_sync
from .. import config as cfgmod
from ..db import open_db
from ..linking import register_item
from ..plaid_client import PlaidClient, PlaidError
from ..vault import SchemaError, load_budget_schema

app = FastAPI(title="Finance")
app.include_router(api_router)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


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


# --- Accounts / Link ---------------------------------------------------------
@app.get("/accounts", response_class=HTMLResponse)
def accounts_page(request: Request):
    c = cfg()
    conn = open_db(c.db_path)
    items = conn.execute("SELECT * FROM plaid_items ORDER BY institution").fetchall()
    accts = conn.execute("SELECT * FROM accounts ORDER BY institution, id").fetchall()
    s = schema_or_none(c)
    mapped_ids = {a["id"] for a in accts}
    free_schema_ids = [a.id for a in s.accounts if a.id not in mapped_ids] if s else []
    return templates.TemplateResponse(
        request,
        "accounts.html",
        dict(items=items, accounts=accts, free_schema_ids=free_schema_ids, env=c.secret("PLAID_ENV"), schema_ok=s is not None,
             institutions=c.link_institutions),
    )


@app.post("/link/token")
def link_token(item_id: str | None = Form(None)):
    c = cfg()
    client = PlaidClient(c)
    access_token = None
    if item_id:
        conn = open_db(c.db_path)
        row = conn.execute("SELECT token_env_key FROM plaid_items WHERE item_id=?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown item")
        access_token = c.secret(row["token_env_key"])
    try:
        return {"link_token": client.create_link_token("finance-local", access_token=access_token)}
    except PlaidError as e:
        raise HTTPException(502, str(e))


@app.post("/link/exchange")
def link_exchange(public_token: str = Form(...), institution: str = Form(...)):
    c = cfg()
    try:
        return register_item(c, PlaidClient(c), public_token, institution)
    except PlaidError as e:
        raise HTTPException(502, str(e))


@app.post("/link/reauth-done")
def reauth_done(item_id: str = Form(...)):
    c = cfg()
    conn = open_db(c.db_path)
    conn.execute("UPDATE plaid_items SET status='ok', last_error=NULL WHERE item_id=?", (item_id,))
    conn.commit()
    return {"ok": True}


@app.post("/accounts/map")
def accounts_map(old_id: str = Form(...), new_id: str = Form(...)):
    c = cfg()
    conn = open_db(c.db_path)
    s = load_budget_schema(c.budget_schema_path)
    try:
        acct_mod.map_account(conn, s, old_id, new_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse("/accounts", status_code=303)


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
