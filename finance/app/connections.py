"""Accounts page API: connect a bank, reconnect it, and say what each account is used for.

Access tokens go to .env and are never returned. Nothing here can initiate a payment or trade."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import accounts as acct_mod
from ..config import ConfigError
from ..db import open_db
from ..linking import LinkError, save_link
from ..plaid_client import PlaidClient, PlaidError
from ..vault import SchemaError, load_budget_schema
from .api import get_cfg

router = APIRouter(prefix="/api")
LOST_TOKEN = ("INVALID_ACCESS_TOKEN", "ITEM_NOT_FOUND")


def _state(c, item) -> str:
    """ok | reconnect (sign in again) | relink (the saved connection is gone) | error (last sync failed)"""
    err = item["last_error"] or ""
    if not c.optional_secret(item["token_env_key"]) or err.startswith(LOST_TOKEN):
        return "relink"
    return {"ok": "ok", "login_required": "reconnect"}.get(item["status"], "error")


@router.get("/connections")
def connections(c=Depends(get_cfg)):
    try:
        schema = load_budget_schema(c.budget_schema_path)
        known, schema_error = set(schema.account_ids), None
    except SchemaError as e:
        schema, known, schema_error = None, set(), str(e)
    conn = open_db(c.db_path)
    try:
        taken = known | {r[0] for r in conn.execute("SELECT id FROM accounts")}
        open_ = acct_mod.open_accounts(conn, schema) if schema else []
        by_item: dict[str | tuple[str, str], list[dict]] = {}  # Plaid item id, or ("provider", name)
        for a in conn.execute(
            "SELECT a.*, (SELECT balance_usd FROM balance_snapshots b WHERE b.account_id=a.id ORDER BY date DESC LIMIT 1) balance_usd "
            "FROM accounts a ORDER BY a.institution, a.name"
        ):
            if not a["plaid_item_id"] and not a["provider"]:
                continue  # CSV-only: nothing to connect
            ready = not acct_mod.is_provisional(a["id"])
            by_item.setdefault(a["plaid_item_id"] or ("provider", a["provider"]), []).append(dict(
                id=a["id"], name=a["name"] or a["id"], type=a["type"], role=a["role"] if ready else None, currency=a["currency"],
                balance_usd=a["balance_usd"], ready=ready,
                suggested=None if ready else dict(role=acct_mod.suggest_role(a["institution"], a["type"]),
                                                  id=acct_mod.suggest_id(a["institution"], a["name"], taken),
                                                  existing=acct_mod.suggest_existing(open_, a["institution"], a["type"])),
            ))
        banks = [dict(item_id=i["item_id"], institution=i["institution"], state=_state(c, i), error=i["last_error"],
                      last_synced=i["last_synced"], products=json.loads(i["products"] or "[]"), accounts=by_item.get(i["item_id"], []))
                 for i in conn.execute("SELECT * FROM plaid_items ORDER BY institution")]
        for p in conn.execute("SELECT provider, MIN(institution) institution FROM accounts WHERE provider IS NOT NULL GROUP BY provider").fetchall():
            src = f"provider:{p['provider']}"
            last = conn.execute("SELECT error FROM sync_runs WHERE source=? ORDER BY id DESC LIMIT 1", (src,)).fetchone()
            good = conn.execute("SELECT MAX(finished) FROM sync_runs WHERE source=? AND error IS NULL", (src,)).fetchone()[0]
            banks.append(dict(item_id=None, institution=p["institution"] or p["provider"], state="error" if last and last["error"] else "ok",
                              error=last["error"] if last else None, last_synced=good, products=[],
                              accounts=by_item.get(("provider", p["provider"]), [])))
        order = {"relink": 0, "reconnect": 0, "error": 1, "ok": 2}
        banks.sort(key=lambda b: (min(order[b["state"]], 2 if all(a["ready"] for a in b["accounts"]) else 1), b["institution"]))
        return dict(banks=banks, roles=[dict(id=k, label=l, help=h) for k, (l, h) in acct_mod.ROLE_CHOICES.items()],
                    open_accounts=[dict(id=a.id, institution=a.institution, role=a.role) for a in open_],
                    test_mode=(c.optional_secret("PLAID_ENV") or "").lower() != "production", schema_error=schema_error)
    finally:
        conn.close()


class LinkToken(BaseModel):
    item_id: str | None = None


@router.post("/connections/link-token")
def link_token(body: LinkToken, c=Depends(get_cfg)):
    try:
        access_token = None
        if body.item_id:
            conn = open_db(c.db_path)
            try:
                row = conn.execute("SELECT token_env_key FROM plaid_items WHERE item_id=?", (body.item_id,)).fetchone()
            finally:
                conn.close()
            if not row:
                raise HTTPException(404, "unknown bank")
            access_token = c.secret(row["token_env_key"])
        return {"link_token": PlaidClient(c).create_link_token("finance-local", access_token=access_token)}
    except ConfigError as e:
        raise HTTPException(409, str(e))
    except PlaidError as e:
        raise HTTPException(502, str(e))


class Exchange(BaseModel):
    public_token: str


@router.post("/connections/exchange")
def exchange(body: Exchange, c=Depends(get_cfg)):
    conn = open_db(c.db_path)
    try:
        return save_link(conn, c, PlaidClient(c), body.public_token)
    except LinkError as e:
        raise HTTPException(409, str(e))
    except (PlaidError, ConfigError) as e:
        raise HTTPException(502, str(e))
    finally:
        conn.close()


class Reconnected(BaseModel):
    item_id: str


@router.post("/connections/reconnected")
def reconnected(body: Reconnected, c=Depends(get_cfg)):
    conn = open_db(c.db_path)
    try:
        n = conn.execute("UPDATE plaid_items SET status='ok', last_error=NULL WHERE item_id=?", (body.item_id,)).rowcount
        conn.commit()
    finally:
        conn.close()
    if not n:
        raise HTTPException(404, "unknown bank")
    return {"ok": True}


class Setup(BaseModel):
    account_id: str
    new_id: str
    role: str


@router.post("/accounts/setup")
def setup_account(body: Setup, c=Depends(get_cfg)):
    """Add the account to the Budget Schema note (unless it's already there) and switch the db row to that id."""
    conn = open_db(c.db_path)
    try:
        acct_mod.setup_account(conn, c.budget_schema_path, body.account_id, body.new_id.strip(), body.role)
    except (ValueError, SchemaError) as e:
        raise HTTPException(422, str(e))
    finally:
        conn.close()
    return {"ok": True, "id": body.new_id.strip()}
