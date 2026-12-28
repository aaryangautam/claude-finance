"""Plaid ingestion: /transactions/sync with cursors, balances, holdings, investment transactions.

Sign convention: Plaid reports outflows as positive. We store amount > 0 = money INTO the account, so every Plaid
amount is negated at this boundary and nowhere else.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from ..config import Config, ConfigError
from ..db import now_iso, sync_run, upsert_account
from ..plaid_client import PlaidClient, PlaidError

PLAID_TYPE_MAP = {
    ("depository", "checking"): "checking",
    ("depository", "savings"): "savings",
    ("credit", "credit card"): "credit",
    ("loan", "student"): "loan",
    ("loan", "loan"): "loan",
    ("loan", "consumer"): "loan",
    ("investment", "ira"): "ira",
    ("investment", "roth"): "ira",
    ("investment", "brokerage"): "brokerage",
}


def account_type(acct: dict) -> str:
    t, st = (acct.get("type") or "").lower(), (acct.get("subtype") or "").lower()
    if (t, st) in PLAID_TYPE_MAP:
        return PLAID_TYPE_MAP[(t, st)]
    if t == "loan":
        return "loan"
    if t == "credit":
        return "credit"
    if t == "investment":
        return "ira" if "roth" in st or "ira" in st else "brokerage"
    if t == "depository":
        return "savings" if "sav" in st else "checking"
    return t or "other"


def account_name(a: dict) -> str | None:
    return a.get("official_name") or a.get("name")


def _account_row_id(conn: sqlite3.Connection, plaid_account_id: str) -> str | None:
    r = conn.execute("SELECT id FROM accounts WHERE plaid_account_id=?", (plaid_account_id,)).fetchone()
    return r["id"] if r else None


def register_accounts(conn: sqlite3.Connection, item_id: str, institution: str, accounts: list[dict]) -> list[str]:
    """Create provisional 'plaid:<id>' rows for unseen accounts. Mapping to schema ids happens once via `accounts map`."""
    ids = []
    for a in accounts:
        existing = _account_row_id(conn, a["account_id"])
        aid = existing or f"plaid:{a['account_id']}"
        upsert_account(
            conn,
            id=aid,
            institution=institution,
            plaid_item_id=item_id,
            plaid_account_id=a["account_id"],
            name=account_name(a),
            type=account_type(a),
            currency=(a.get("balances") or {}).get("iso_currency_code") or "USD",
        )
        ids.append(aid)
    conn.commit()
    return ids


def _tx_row(conn: sqlite3.Connection, t: dict) -> dict | None:
    aid = _account_row_id(conn, t["account_id"])
    if not aid:
        return None
    pfc = t.get("personal_finance_category") or {}
    plaid_cat = None
    if pfc:
        plaid_cat = f"{pfc.get('primary')}/{pfc.get('detailed')}"
    d = t.get("date")
    return dict(
        account_id=aid,
        date=d.isoformat() if hasattr(d, "isoformat") else str(d),
        amount_native=-float(t["amount"]),
        currency=t.get("iso_currency_code") or "USD",
        merchant_raw=t.get("merchant_name") or t.get("original_description") or t.get("name"),
        plaid_category=plaid_cat,
        pending=1 if t.get("pending") else 0,
        source="plaid",
        external_id=t["transaction_id"],
        raw_json=json.dumps(t, default=str),
    )


def item_token(cfg: Config, item: sqlite3.Row) -> str:
    """A lost token is that one institution's problem: PlaidError, so the other sources still sync."""
    try:
        return cfg.secret(item["token_env_key"])
    except ConfigError as e:
        raise PlaidError("ITEM_LOGIN_REQUIRED", f"{e}; link {item['institution']} again on the Accounts page") from e


def _adopt(conn: sqlite3.Connection, item_id: str, added: list[dict]) -> dict:
    """First sync of a replaced item. Plaid gives every transaction a new id, so give the rows we already have their
    new ids (keeping categories, notes and transfer matches) instead of inserting everything a second time.
    Exact date first, then the same description within 3 days. Each old row is used once."""
    new = {t["transaction_id"] for t in added}
    left: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT t.id, t.account_id, t.date, t.amount_native, t.merchant_raw, t.pending, t.external_id FROM transactions t "
                          "JOIN accounts a ON a.id=t.account_id WHERE a.plaid_item_id=? AND t.source='plaid'", (item_id,)):
        if r["external_id"] not in new:
            left.setdefault(r["account_id"], []).append(dict(r))
    known = {r[0] for r in conn.execute("SELECT external_id FROM transactions WHERE source='plaid'")}
    todo = [row for t in added if t["transaction_id"] not in known and (row := _tx_row(conn, t))]
    oldest = min((r["date"] for r in todo), default=None)
    adopted = 0

    def gap(o, r):
        return abs((date.fromisoformat(o["date"]) - date.fromisoformat(r["date"])).days)

    tests = (
        lambda o, r: o["date"] == r["date"] and o["merchant_raw"] == r["merchant_raw"],
        lambda o, r: o["date"] == r["date"],
        lambda o, r: gap(o, r) <= 3 and o["merchant_raw"] == r["merchant_raw"],
    )
    for test in tests:
        rest = []
        for r in todo:
            pool = left.get(r["account_id"], [])
            hits = [o for o in pool if abs(o["amount_native"] - r["amount_native"]) < 0.005 and test(o, r)]
            if not hits:
                rest.append(r)
                continue
            best = min(hits, key=lambda o: gap(o, r))
            pool.remove(best)
            conn.execute("UPDATE transactions SET external_id=? WHERE id=?", (r["external_id"], best["id"]))
            adopted += 1
        todo = rest
    unmatched = 0
    for pool in left.values():
        for o in pool:
            if o["pending"]:
                conn.execute("DELETE FROM transactions WHERE id=?", (o["id"],))  # its posted version came with a new id
            elif oldest and o["date"] >= oldest:
                unmatched += 1
    return dict(adopted=adopted, new=len(todo), old_rows_not_found=unmatched)


def sync_item(conn: sqlite3.Connection, client: PlaidClient, cfg: Config, item: sqlite3.Row) -> dict:
    """Full /transactions/sync loop for one item. Persists the cursor only after each page is committed."""
    stats_out = {}
    replaced = item["cursor"] is None and conn.execute(
        "SELECT 1 FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE a.plaid_item_id=? AND t.source='plaid' LIMIT 1",
        (item["item_id"],)).fetchone()
    relink = None
    with sync_run(conn, f"plaid:{item['institution']}") as stats:
        cursor = item["cursor"]
        try:
            token = item_token(cfg, item)
            if replaced:
                pages, cur = [], None
                while True:
                    pages.append(client.transactions_sync(token, cur))
                    cur = pages[-1]["next_cursor"]
                    if not pages[-1]["has_more"]:
                        break
                if any(p.get("transactions_update_status") == "NOT_READY" for p in pages) or not any(p["added"] for p in pages):
                    raise PlaidError("PRODUCT_NOT_READY", f"{item['institution']} history isn't ready yet; sync again in a few minutes")
                for p in pages:
                    register_accounts(conn, item["item_id"], item["institution"], p.get("accounts", []))
                relink = _adopt(conn, item["item_id"], [t for p in pages for t in p["added"]])
                conn.commit()
            while True:
                page = client.transactions_sync(token, cursor)
                register_accounts(conn, item["item_id"], item["institution"], page.get("accounts", []))
                for t in page["added"]:
                    row = _tx_row(conn, t)
                    if row is None:
                        continue
                    cols = ", ".join(row)
                    conn.execute(
                        f"INSERT INTO transactions ({cols}) VALUES ({', '.join('?' for _ in row)}) "
                        "ON CONFLICT(source, external_id) DO UPDATE SET amount_native=excluded.amount_native, "
                        "merchant_raw=excluded.merchant_raw, plaid_category=excluded.plaid_category, pending=excluded.pending, "
                        "raw_json=excluded.raw_json, updated_at=datetime('now')",
                        tuple(row.values()),
                    )
                    stats["added"] += 1
                for t in page["modified"]:
                    row = _tx_row(conn, t)
                    if row is None:
                        continue
                    conn.execute(
                        "UPDATE transactions SET date=?, amount_native=?, currency=?, merchant_raw=?, plaid_category=?, pending=?, "
                        "raw_json=?, amount_usd=NULL, updated_at=datetime('now') WHERE source='plaid' AND external_id=?",
                        (row["date"], row["amount_native"], row["currency"], row["merchant_raw"], row["plaid_category"],
                         row["pending"], row["raw_json"], row["external_id"]),
                    )
                    stats["modified"] += 1
                for t in page["removed"]:
                    conn.execute("DELETE FROM transactions WHERE source='plaid' AND external_id=?", (t["transaction_id"],))
                    stats["removed"] += 1
                cursor = page["next_cursor"]
                conn.execute("UPDATE plaid_items SET cursor=?, status='ok', last_error=NULL WHERE item_id=?", (cursor, item["item_id"]))
                conn.commit()
                if not page["has_more"]:
                    break
            conn.execute("UPDATE plaid_items SET last_synced=? WHERE item_id=?", (now_iso(), item["item_id"]))
            conn.commit()
        except PlaidError as e:
            status = "login_required" if e.code == "ITEM_LOGIN_REQUIRED" else "error"
            conn.execute("UPDATE plaid_items SET status=?, last_error=? WHERE item_id=?", (status, str(e), item["item_id"]))
            conn.commit()
            raise
        stats_out = dict(stats)
        if relink:
            stats_out["relink"] = relink
    return stats_out


def sync_investments(conn: sqlite3.Connection, client: PlaidClient, cfg: Config, item: sqlite3.Row, since: date | None = None) -> dict:
    """Investment transactions for one item (only if its products include investments)."""
    products = json.loads(item["products"] or "[]")
    if "investments" not in products:
        return {"skipped": True}
    token = cfg.secret(item["token_env_key"])
    start = since or (date.today() - timedelta(days=730))
    with sync_run(conn, f"plaid-investments:{item['institution']}") as stats:
        data = client.investment_transactions(token, start, date.today())
        register_accounts(conn, item["item_id"], item["institution"], data["accounts"])
        secs = {s["security_id"]: s for s in data["securities"]}
        for it in data["investment_transactions"]:
            aid = _account_row_id(conn, it["account_id"])
            if not aid:
                continue
            sec = secs.get(it.get("security_id") or "", {})
            typ = (it.get("type") or "other").lower()
            sub = (it.get("subtype") or "").lower()
            if typ == "cash" and "dividend" in sub:
                typ = "dividend"
            elif typ == "cash" and sub in ("contribution", "deposit"):
                typ = "contribution"
            elif typ == "cash" and sub in ("withdrawal",):
                typ = "withdrawal"
            elif typ == "transfer":
                typ = "contribution" if float(it["amount"]) < 0 else "withdrawal"
            d = it["date"]
            conn.execute(
                "INSERT INTO investment_transactions (account_id, date, ticker, type, quantity, price, amount_usd, source, external_id, raw_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source, external_id) DO UPDATE SET amount_usd=excluded.amount_usd, "
                "quantity=excluded.quantity, price=excluded.price, type=excluded.type",
                (aid, d.isoformat() if hasattr(d, "isoformat") else str(d), sec.get("ticker_symbol"), typ,
                 it.get("quantity"), it.get("price"), -float(it["amount"]), "plaid", it["investment_transaction_id"],
                 json.dumps(it, default=str)),
            )
            stats["added"] += 1
        conn.commit()
        return dict(stats)


def sync_liabilities(conn: sqlite3.Connection, client: PlaidClient, cfg: Config, item: sqlite3.Row) -> dict:
    """Credit card statement details (statement balance, due date, minimum, last payment, APR, limit) for the card
    dashboard. Only for items whose products include liabilities."""
    products = json.loads(item["products"] or "[]")
    if "liabilities" not in products:
        return {"skipped": True}
    data = client.liabilities(cfg.secret(item["token_env_key"]))
    limits = {a["account_id"]: (a.get("balances") or {}) for a in data.get("accounts", [])}
    n = 0
    for c in (data.get("liabilities") or {}).get("credit") or []:
        aid = _account_row_id(conn, c["account_id"])
        if not aid:
            continue
        bal = limits.get(c["account_id"], {})
        aprs = c.get("aprs") or []
        purchase = next((a.get("apr_percentage") for a in aprs if a.get("apr_type") == "purchase_apr"), None)
        d = lambda v: v.isoformat() if hasattr(v, "isoformat") else v  # noqa: E731
        conn.execute(
            "INSERT OR REPLACE INTO card_status (account_id, as_of, current_balance, credit_limit, statement_balance, statement_date, "
            "due_date, minimum_payment, last_payment_amount, last_payment_date, purchase_apr, is_overdue) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, date.today().isoformat(), bal.get("current"), bal.get("limit"), c.get("last_statement_balance"),
             d(c.get("last_statement_issue_date")), d(c.get("next_payment_due_date")), c.get("minimum_payment_amount"),
             c.get("last_payment_amount"), d(c.get("last_payment_date")), purchase, int(bool(c.get("is_overdue")))),
        )
        n += 1
    conn.commit()
    return {"cards": n}


def sync_all(conn: sqlite3.Connection, cfg: Config, client: PlaidClient | None = None, only: str | None = None) -> dict[str, dict]:
    client = client or PlaidClient(cfg)
    items = conn.execute("SELECT * FROM plaid_items ORDER BY institution").fetchall()
    if not items:
        raise RuntimeError("no Plaid items linked yet. Run `finance app` and link accounts.")
    results: dict[str, dict] = {}
    errors = []
    for item in items:
        if only and item["institution"].lower() != only.lower():
            continue
        try:
            results[item["institution"]] = sync_item(conn, client, cfg, item)
            inv = sync_investments(conn, client, cfg, item)
            if not inv.get("skipped"):
                results[item["institution"]]["investments"] = inv
            liab = sync_liabilities(conn, client, cfg, item)
            if not liab.get("skipped"):
                results[item["institution"]]["cards"] = liab
        except PlaidError as e:
            errors.append(f"{item['institution']}: {e}")
            results[item["institution"]] = {"error": str(e)}
    if errors:
        raise RuntimeError("Plaid sync had errors:\n  " + "\n  ".join(errors))
    return results
