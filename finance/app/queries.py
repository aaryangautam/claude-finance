"""Read and write helpers behind the JSON API. Plain functions over a connection so they're testable without HTTP.

Writes are limited to categorization, transfer marking and notes: nothing here can move money."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..pipeline import categorize
from ..vault import BudgetSchema

# The same "needs a look" rule as the old unclear queue: no category, a low-confidence guess, or flagged for review.
NEEDS_REVIEW = ("(t.category IS NULL OR (t.category_source IN ('llm','plaid') AND t.category_confidence < :threshold) "
                "OR t.needs_review=1)")

SORTS = {"date": "t.date", "amount": "t.amount_usd", "merchant": "t.merchant_norm", "category": "t.category"}
COLUMNS = """t.id, t.date, t.account_id, a.institution, a.name AS account_name, t.merchant_raw, t.merchant_norm,
             t.amount_usd, t.amount_native, t.currency, t.category, t.subcategory, t.category_source,
             t.category_confidence, t.is_transfer, t.is_reimbursement, t.needs_review, t.review_reason, t.note, t.pending"""


@dataclass
class TxnFilter:
    start: str | None = None  # YYYY-MM-DD inclusive
    end: str | None = None
    accounts: list[str] | None = None
    categories: list[str] | None = None  # "uncategorized" selects category IS NULL
    q: str | None = None  # merchant, raw description or note
    min_usd: float | None = None  # on the absolute amount
    max_usd: float | None = None
    direction: str | None = None  # "out" | "in"
    review: bool = False
    transfers: bool = False  # include internal transfers
    sort: str = "date"
    desc: bool = True
    limit: int = 100
    offset: int = 0


def _where(f: TxnFilter, threshold: float) -> tuple[str, dict]:
    w, p = ["t.pending=0"], {"threshold": threshold}
    if not f.transfers:
        w.append("t.is_transfer=0")
    if f.start:
        w.append("t.date >= :start"); p["start"] = f.start
    if f.end:
        w.append("t.date <= :end"); p["end"] = f.end
    if f.accounts:
        keys = [f"a{i}" for i in range(len(f.accounts))]
        w.append(f"t.account_id IN ({','.join(':' + k for k in keys)})"); p.update(zip(keys, f.accounts))
    if f.categories:
        named = [c for c in f.categories if c != "uncategorized"]
        parts = []
        if named:
            keys = [f"c{i}" for i in range(len(named))]
            parts.append(f"t.category IN ({','.join(':' + k for k in keys)})"); p.update(zip(keys, named))
        if "uncategorized" in f.categories:
            parts.append("t.category IS NULL")
        w.append("(" + " OR ".join(parts) + ")")
    if f.q:
        w.append("(t.merchant_norm LIKE :q OR t.merchant_raw LIKE :q OR COALESCE(t.note,'') LIKE :q)"); p["q"] = f"%{f.q}%"
    if f.min_usd is not None:
        w.append("ABS(t.amount_usd) >= :min"); p["min"] = f.min_usd
    if f.max_usd is not None:
        w.append("ABS(t.amount_usd) <= :max"); p["max"] = f.max_usd
    if f.direction == "out":
        w.append("t.amount_usd < 0")
    elif f.direction == "in":
        w.append("t.amount_usd > 0")
    if f.review:
        w.append(NEEDS_REVIEW)
    return " AND ".join(w), p


def list_transactions(conn: sqlite3.Connection, f: TxnFilter, threshold: float) -> dict:
    where, p = _where(f, threshold)
    order = SORTS.get(f.sort, "t.date") + (" DESC" if f.desc else " ASC") + ", t.id DESC"
    base = f"FROM transactions t LEFT JOIN accounts a ON a.id = t.account_id WHERE {where}"
    rows = conn.execute(f"SELECT {COLUMNS} {base} ORDER BY {order} LIMIT :limit OFFSET :offset",
                        {**p, "limit": max(1, min(f.limit, 500)), "offset": max(0, f.offset)}).fetchall()
    agg = conn.execute(f"SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN t.amount_usd<0 THEN -t.amount_usd END),0) out_usd, "
                       f"COALESCE(SUM(CASE WHEN t.amount_usd>0 THEN t.amount_usd END),0) in_usd {base}", p).fetchone()
    return dict(total=agg["n"], out_usd=round(agg["out_usd"], 2), in_usd=round(agg["in_usd"], 2),
                rows=[dict(r) for r in rows])


def review_count(conn: sqlite3.Connection, threshold: float) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM transactions t WHERE t.pending=0 AND t.is_transfer=0 AND {NEEDS_REVIEW}",
                        {"threshold": threshold}).fetchone()[0]


def get_transaction(conn: sqlite3.Connection, txn_id: int) -> dict:
    r = conn.execute(f"SELECT {COLUMNS} FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id WHERE t.id=?",
                     (txn_id,)).fetchone()
    if r is None:
        raise KeyError(txn_id)
    return dict(r)


def edit_transaction(conn: sqlite3.Connection, schema: BudgetSchema, txn_id: int, *, category: str | None = None,
                     subcategory: str | None = None, scope: str = "txn", transfer: bool = False,
                     note: str | None = None, per_txn_patterns: list[str] | None = None) -> dict:
    """One edit from the UI. scope='merchant' writes a permanent merchant rule (except for per-transaction
    merchants such as Zelle, which always stay per transaction). Returns the updated row and how many changed."""
    t = get_transaction(conn, txn_id)
    changed = 0
    if note is not None:
        conn.execute("UPDATE transactions SET note=?, updated_at=datetime('now') WHERE id=?", (note.strip() or None, txn_id))
        conn.commit()
        changed = 1
    if transfer:
        categorize.mark_transfer(conn, txn_id)
        changed = 1
    elif category is not None:
        role = conn.execute("SELECT role FROM accounts WHERE id=?", (t["account_id"],)).fetchone()
        per_txn = (role and role[0] == "p2p") or any(pat in (t["merchant_raw"] or "").upper() for pat in (per_txn_patterns or []))
        if scope == "merchant" and t["merchant_norm"] and not per_txn:
            changed = categorize.correct(conn, schema, t["merchant_norm"], category, subcategory)
        else:
            categorize.correct_txn(conn, schema, txn_id, category, subcategory)
            changed = 1
    return dict(row=get_transaction(conn, txn_id), changed=changed)


STALE_AFTER = timedelta(hours=26)  # the daily job runs at 06:30; a day plus slack means it has stopped


def last_sync(conn) -> dict:
    """Most recent finished run per source, and the newest posted transaction date."""
    rows = conn.execute(
        "SELECT source, MAX(finished) finished, (SELECT error FROM sync_runs s2 WHERE s2.source=s.source "
        "ORDER BY started DESC LIMIT 1) last_error FROM sync_runs s WHERE source LIKE 'plaid:%' OR source='wise' GROUP BY source"
    ).fetchall()
    newest = conn.execute("SELECT MAX(date) FROM transactions WHERE pending=0").fetchone()[0]
    oldest_ok = min((r["finished"] for r in rows if r["finished"]), default=None)
    stale = oldest_ok is None or (datetime.now(timezone.utc) - datetime.fromisoformat(oldest_ok.replace("Z", "+00:00"))) > STALE_AFTER
    return dict(oldest_source_sync=oldest_ok, newest_txn=newest, stale=stale,
                errors=[(r["source"], r["last_error"][:120]) for r in rows if r["last_error"]])
