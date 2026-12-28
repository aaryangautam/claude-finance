"""Save a Plaid Link result: which institution it is comes from Plaid, never from the page.

One plaid_items row per institution. Linking an institution again after its token was lost replaces the old item:
its accounts keep their ids, and the next sync adopts the existing transactions instead of duplicating them
(see ingest.plaid_sync). A healthy item is never replaced, and one institution's token never overwrites another's.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3

from .config import Config
from .ingest.plaid_sync import account_name, account_type, register_accounts
from .plaid_client import PlaidClient, PlaidError


class LinkError(RuntimeError):
    pass


def write_env_token(env_path, key: str, value: str) -> None:
    """Atomic: a crash leaves either the old file or the new one, never half a file."""
    lines = env_path.read_text().splitlines() if env_path.exists() else []
    lines = [l for l in lines if not l.startswith(f"{key}=")] + [f"{key}={value}"]
    tmp = env_path.with_name(env_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, env_path)


def _still_works(client: PlaidClient, cfg: Config, row: sqlite3.Row) -> bool:
    token = cfg.optional_secret(row["token_env_key"])
    if not token:
        return False
    try:
        return client.item(token)["item"]["item_id"] == row["item_id"]
    except PlaidError as e:
        if e.code in ("INVALID_ACCESS_TOKEN", "ITEM_NOT_FOUND"):
            return False
        raise


def _env_key(conn: sqlite3.Connection, cfg: Config, name: str) -> str:
    base = "PLAID_TOKEN_" + (re.sub(r"[^A-Z0-9]", "", name.upper()) or "ITEM")
    key, n = base, 2
    while cfg.optional_secret(key) or conn.execute("SELECT 1 FROM plaid_items WHERE token_env_key=?", (key,)).fetchone():
        key, n = f"{base}{n}", n + 1
    return key


def _rebind_accounts(conn: sqlite3.Connection, old: sqlite3.Row, item_id: str, accounts: list[dict]) -> None:
    """Point the existing account rows at the new item's account ids. Every mapped account must match exactly one."""
    free = list(accounts)
    for a in conn.execute("SELECT id, name, type FROM accounts WHERE plaid_item_id=?", (old["item_id"],)).fetchall():
        same_type = [x for x in free if account_type(x) == a["type"]]
        hits = [x for x in same_type if account_name(x) == a["name"]]
        if len(hits) != 1:
            hits = same_type
        if len(hits) != 1:
            if a["id"].startswith("plaid:"):
                continue
            raise LinkError(f"can't tell which new account is {a['id']} ({len(hits)} candidates); nothing was changed")
        free.remove(hits[0])
        conn.execute("UPDATE accounts SET plaid_item_id=?, plaid_account_id=? WHERE id=?", (item_id, hits[0]["account_id"], a["id"]))


def save_link(conn: sqlite3.Connection, cfg: Config, client: PlaidClient, public_token: str) -> dict:
    token, item_id = client.exchange_public_token(public_token)
    try:
        item = client.item(token)["item"]
        ins_id = item.get("institution_id")
        name = (item.get("institution_name") or ins_id or "Unknown").split(" - ")[0].strip()
        products = json.dumps(item.get("products") or item.get("billed_products") or [])
        accounts = client.balances(token)
        # Usually one row at most; an older version could save the same bank under two labels.
        rows = conn.execute("SELECT * FROM plaid_items WHERE institution_id=? ORDER BY created_at", (ins_id,)).fetchall() if ins_id else []
        old = next((r for r in rows if not _still_works(client, cfg, r)), None)
        if rows and not old:
            raise LinkError(f"{rows[0]['institution']} is already linked. Use Refresh sign-in on its card instead.")
        if old:
            name = old["institution"]
            if "investments" in (old["products"] or ""):
                raise LinkError(f"{name} has investment history, which can't be moved to a new link yet; nothing was changed")
        key = old["token_env_key"] if old else _env_key(conn, cfg, name)
        conn.execute("BEGIN IMMEDIATE")
        if old:
            _rebind_accounts(conn, old, item_id, accounts)
            conn.execute("UPDATE plaid_items SET item_id=?, cursor=NULL, products=?, status='ok', last_error=NULL WHERE item_id=?",
                         (item_id, products, old["item_id"]))
        else:
            conn.execute("INSERT INTO plaid_items (item_id, institution, institution_id, token_env_key, products, status) "
                         "VALUES (?,?,?,?,?,'ok')", (item_id, name, ins_id, key, products))
        # the row is known to be valid before the token file is touched
        write_env_token(cfg.root / ".env", key, token)
        conn.commit()
    except Exception:
        conn.rollback()
        try:
            client.remove_item(token)  # unsaved: don't leave a live connection nobody holds the token for
        except PlaidError:
            pass
        raise
    register_accounts(conn, item_id, name, accounts)
    return dict(ok=True, item_id=item_id, institution=name, relinked=bool(old))
