"""Map provisional Plaid accounts ('plaid:<id>') to Budget Schema account ids. Done once per account."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from .vault import Account, BudgetSchema, load_budget_schema

CHILD_TABLES = ("transactions", "balance_snapshots", "holdings_snapshots", "investment_transactions")

# What the Accounts page offers for an account the plan doesn't have yet. The hub isn't offered: there is exactly one, and it
# is already in the note, so it's picked from the plan's own accounts instead (see open_accounts).
ROLE_CHOICES = {
    "credit": ("Credit card", "Purchases count as spending. Payments to it from checking are hidden, so nothing counts twice."),
    "savings": ("Savings", "Money moved here from checking is a transfer, not spending."),
    "p2p": ("Payment app (Venmo, PayPal)", "Each payment is spending. The bank or card line that funded it is hidden. Money friends send you is a payback, not income."),
    "fx_hub": ("Travel or foreign debit", "You top it up from checking (hidden) and spend from it (counted). Wise works this way."),
    "brokerage": ("Investments", "Deposits count toward your investing plan."),
    "ira": ("Retirement (IRA)", "Deposits count toward your retirement plan."),
    "liability": ("Loan", "Its balance counts as debt. Payments from checking are the expense."),
}
_P2P = re.compile(r"venmo|paypal|cash ?app|zelle", re.I)
_ID = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def suggest_role(institution: str | None, type_: str | None) -> str:
    if _P2P.search(institution or ""):
        return "p2p"
    return {"credit": "credit", "savings": "savings", "loan": "liability", "ira": "ira", "brokerage": "brokerage"}.get(type_ or "", "fx_hub")


def open_accounts(conn: sqlite3.Connection, schema: BudgetSchema) -> list[Account]:
    """Accounts the plan already lists that no bank account has been matched to yet (e.g. the starter note's `checking`)."""
    used = {r[0] for r in conn.execute("SELECT id FROM accounts")}
    return [a for a in schema.accounts if a.id not in used]


def suggest_existing(open_: list[Account], institution: str | None, type_: str | None) -> str | None:
    """The plan's account this one most likely is: same kind, and the same bank when that settles it. None if unsure."""
    if type_ == "checking" and not _P2P.search(institution or ""):
        roles = {"hub"}
    else:
        roles = {suggest_role(institution, type_)}
    fits = [a for a in open_ if a.role in roles]
    same_bank = [a for a in fits if a.institution.lower() == (institution or "").lower()]
    hits = same_bank or fits
    return hits[0].id if len(hits) == 1 else None


def suggest_id(institution: str | None, name: str | None, taken: set[str]) -> str:
    slug = lambda s: re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")  # noqa: E731
    inst = slug(institution) or "account"
    if _P2P.search(institution or "") and inst not in taken:
        return inst
    base = f"{inst}_{slug(name)}"[:36].strip("_")
    base = base if base[0].isalpha() else f"a_{base}"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    return out


def add_to_schema(path: Path, account_id: str, institution: str, role: str, currency: str) -> None:
    """Add one line to the note's `accounts:` list and leave every other character alone. The result has to load as a
    valid schema before it replaces the note."""
    text = path.read_text()
    lines = text.splitlines(keepends=True)
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    start = next((i for i in range(1, end or 0) if re.match(r"accounts:\s*(#.*)?$", lines[i])), None)
    if start is None:
        raise ValueError(f"{path.name}: couldn't find the accounts list")
    last, indent = start, "  "
    for i in range(start + 1, end):
        if re.match(r"[^\s#-]", lines[i]):
            break  # next top-level key
        if m := re.match(r"(\s*)- ", lines[i]):
            if last == start:
                indent = m.group(1)
        if lines[i].strip() and not lines[i].lstrip().startswith("#"):
            last = i
    inst = institution.replace('"', "'")
    lines.insert(last + 1, f'{indent}- {{id: {account_id}, institution: "{inst}", role: {role}, currency: {currency}}}\n')
    tmp = path.with_name(f".{path.stem}.tmp.md")
    try:
        tmp.write_text("".join(lines))
        if account_id not in load_budget_schema(tmp).account_ids:
            raise ValueError(f"{path.name}: the account wasn't added; nothing was changed")
        if path.read_text() != text:
            raise ValueError(f"{path.name} changed while saving; try again")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def setup_account(conn: sqlite3.Connection, schema_path: Path, old_id: str, new_id: str, role: str) -> None:
    """Match a provisional account to one the plan already has, or add it to the plan first."""
    old = conn.execute("SELECT * FROM accounts WHERE id=?", (old_id,)).fetchone()
    if not old or not is_provisional(old_id):
        raise ValueError("this account is already set up")
    if conn.execute("SELECT 1 FROM accounts WHERE id=?", (new_id,)).fetchone():
        raise ValueError(f"{new_id} is already used by another account; pick another short name")
    schema = load_budget_schema(schema_path)
    if new_id in schema.account_ids:
        if schema.account(new_id).role != role:
            raise ValueError(f"{new_id} is in the Budget Schema with a different use ({schema.account(new_id).role})")
    else:
        if role not in ROLE_CHOICES:
            raise ValueError(f"unknown account use {role!r}")
        if not _ID.match(new_id):
            raise ValueError("Short name: use lowercase letters, numbers and _ (start with a letter)")
        add_to_schema(schema_path, new_id, old["institution"] or "Unknown", role, old["currency"] or "USD")
        schema = load_budget_schema(schema_path)
    map_account(conn, schema, old_id, new_id)


def map_account(conn: sqlite3.Connection, schema: BudgetSchema, old_id: str, new_id: str) -> None:
    if new_id not in schema.account_ids:
        raise ValueError(f"{new_id!r} is not in the Budget Schema accounts: {schema.account_ids}")
    old = conn.execute("SELECT * FROM accounts WHERE id=?", (old_id,)).fetchone()
    if not old:
        raise ValueError(f"no account {old_id!r}")
    if conn.execute("SELECT 1 FROM accounts WHERE id=?", (new_id,)).fetchone():
        raise ValueError(f"{new_id!r} already exists; unmap it first")
    sa = schema.account(new_id)
    row = dict(old)
    row["id"] = new_id
    row["role"] = sa.role
    conn.execute("BEGIN")
    try:
        # free the UNIQUE provider ids on the old row, insert the new row so FK-referencing children can move, drop the old one
        conn.execute("UPDATE accounts SET plaid_account_id=NULL, wise_balance_id=NULL, provider_account_id=NULL WHERE id=?", (old_id,))
        cols = ", ".join(row)
        conn.execute(f"INSERT INTO accounts ({cols}) VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))
        for t in CHILD_TABLES:
            conn.execute(f"UPDATE {t} SET account_id=? WHERE account_id=?", (new_id, old_id))
        conn.execute("DELETE FROM accounts WHERE id=?", (old_id,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def apply_roles(conn: sqlite3.Connection, schema: BudgetSchema) -> None:
    """Copy roles from the schema onto any mapped account rows missing them."""
    for a in schema.accounts:
        conn.execute("UPDATE accounts SET role=? WHERE id=? AND (role IS NULL OR role != ?)", (a.role, a.id, a.role))
    conn.commit()


def is_provisional(account_id: str) -> bool:
    """'plaid:<id>' or '<provider>:<id>': not yet mapped to a Budget Schema id (schema ids never contain ':')."""
    return ":" in account_id


def unmapped(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return [r for r in conn.execute("SELECT * FROM accounts ORDER BY institution").fetchall() if is_provisional(r["id"])]
