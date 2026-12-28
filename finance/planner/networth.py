"""Net worth history: real balance snapshots, plus month-end estimates rebuilt from transactions before them.

For each account, start from its earliest snapshot and walk back: the balance at an earlier date is the snapshot
minus every posted transaction between the two (amount > 0 = money into the account, so liabilities stay negative).
Cash, cards, the loan and Wise come out exact as long as their transaction history covers the period. Investment
accounts can only be walked back through deposits and withdrawals, not market moves, so those points are marked
approximate. Estimates start at the first month-end where every account with activity has history.
Manual assets (car, property, an unlinked 401k) add the value that was current on each date; the newest point uses their
latest value even when it was entered after the last snapshot.
"""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date

INVEST_ROLES = {"ira", "brokerage"}
DEBT_ROLES = {"credit", "liability"}
MIN_TXNS = 10  # an account with fewer transactions doesn't hold back the start date


def _month_ends(first: str, last: str) -> list[str]:
    y, m = int(first[:4]), int(first[5:7])
    out = []
    while True:
        d = date(y, m, calendar.monthrange(y, m)[1]).isoformat()
        if d >= last:
            return out
        if d >= first:
            out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _rate(conn: sqlite3.Connection, currency: str, on: str) -> float | None:
    if currency == "USD":
        return 1.0
    r = conn.execute("SELECT rate FROM fx_rates WHERE pair=? AND date<=? ORDER BY date DESC LIMIT 1", (f"{currency}USD", on)).fetchone()
    r = r or conn.execute("SELECT rate FROM fx_rates WHERE pair=? ORDER BY date LIMIT 1", (f"{currency}USD",)).fetchone()
    return r[0] if r else None


def history(conn: sqlite3.Connection, roles: dict[str, str]) -> dict:
    """roles: account id -> Budget Schema role (unmapped accounts count as assets)."""
    snaps = conn.execute("SELECT account_id, date, balance_native, currency, balance_usd FROM balance_snapshots ORDER BY date").fetchall()
    if not snaps:
        return dict(points=[], accounts=[], estimated_from=None)
    is_debt = lambda a: roles.get(a) in DEBT_ROLES  # noqa: E731

    real: dict[str, dict] = {}
    for s in snaps:
        p = real.setdefault(s["date"], {"date": s["date"], "assets_usd": 0.0, "liabilities_usd": 0.0, "estimated": False, "approximate": False})
        p["liabilities_usd" if is_debt(s["account_id"]) else "assets_usd"] += s["balance_usd"] or 0.0

    first_snap: dict[str, sqlite3.Row] = {}
    for s in snaps:
        first_snap.setdefault(s["account_id"], s)
    earliest = min(s["date"] for s in first_snap.values())

    # history start: the latest first-transaction date among accounts with real activity
    starts = []
    for acc in first_snap:
        if roles.get(acc) in INVEST_ROLES:
            continue
        r = conn.execute("SELECT MIN(date), COUNT(*) FROM transactions WHERE account_id=? AND pending=0", (acc,)).fetchone()
        if r[1] >= MIN_TXNS:
            starts.append(r[0])
    start = max(starts) if starts else earliest
    estimates = []
    for me in _month_ends(start, earliest):
        p = {"date": me, "assets_usd": 0.0, "liabilities_usd": 0.0, "estimated": True, "approximate": False}
        ok = True
        for acc, s in first_snap.items():
            if roles.get(acc) in INVEST_ROLES:
                moved = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd),0) FROM investment_transactions WHERE account_id=? AND date>? AND date<=? "
                    "AND type IN ('contribution','withdrawal')", (acc, me, s["date"])).fetchone()[0]
                usd = (s["balance_usd"] or 0.0) - moved
                p["approximate"] = True
            else:
                moved = conn.execute(
                    "SELECT COALESCE(SUM(amount_native),0) FROM transactions WHERE account_id=? AND pending=0 AND date>? AND date<=?"
                    # a Venmo payment funded by a bank or card never touched the Venmo balance
                    + (" AND NOT (is_transfer=0 AND transfer_group_id IS NOT NULL)" if roles.get(acc) == "p2p" else ""),
                    (acc, me, s["date"])).fetchone()[0]
                rate = _rate(conn, s["currency"], me)
                if rate is None:
                    ok = False
                    break
                usd = (s["balance_native"] - moved) * rate
            p["liabilities_usd" if is_debt(acc) else "assets_usd"] += usd
        if ok:
            estimates.append(p)

    from ..assets import listing as manual_listing, value_on

    points = []
    series = estimates + [real[d] for d in sorted(real)]
    for i, p in enumerate(series):
        p = dict(p)
        for v in value_on(conn, p["date"], latest_if_after=i == len(series) - 1).values():
            p["liabilities_usd" if v < 0 else "assets_usd"] += v
        p = {**p, "assets_usd": round(p["assets_usd"], 2), "liabilities_usd": round(p["liabilities_usd"], 2)}
        p["net_worth_usd"] = round(p["assets_usd"] + p["liabilities_usd"], 2)
        points.append(p)

    latest = conn.execute(
        "SELECT b.account_id, b.date, b.balance_usd, a.institution, a.name FROM balance_snapshots b JOIN accounts a ON a.id=b.account_id "
        "WHERE b.date = (SELECT MAX(date) FROM balance_snapshots b2 WHERE b2.account_id=b.account_id) ORDER BY b.balance_usd DESC").fetchall()
    accounts = [dict(id=r["account_id"], institution=r["institution"], name=r["name"], role=roles.get(r["account_id"]),
                     balance_usd=round(r["balance_usd"] or 0.0, 2), as_of=r["date"]) for r in latest]
    accounts += [dict(id=f"manual:{m['id']}", institution="Manual", name=m["name"], role="manual",
                      balance_usd=m["balance_usd"], as_of=m["as_of"]) for m in manual_listing(conn) if m["balance_usd"] is not None]
    accounts.sort(key=lambda a: -a["balance_usd"])
    return dict(points=points, accounts=accounts, estimated_from=estimates[0]["date"] if estimates else None)
