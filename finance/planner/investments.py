"""Investments view: latest holdings, allocation, money in vs value over time, dividends.

Read-only summaries of holdings_snapshots and investment_transactions. Plaid gives no cost basis per position
here, so progress is value against net deposits (contributions minus withdrawals), not per-holding gains.
This describes the portfolio; it never says what to buy or sell.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict

FUND_WORDS = ("ETF", "TRUST", "INDEX FUNDS", "STAR FUNDS", "ISHARES", "INVESCO", "VANGUARD", "SPDR", "FUND")


def asset_class(ticker: str, name: str | None, account_id: str) -> str:
    """Rough class from what Plaid gives us (no security type is stored): cash, crypto, fund, or single stock."""
    if ticker.upper().startswith("CUR:"):
        return "Cash"
    if "crypto" in account_id:
        return "Crypto"
    up = (name or "").upper()
    if any(w in up for w in FUND_WORDS):
        return "Funds & ETFs"
    return "Individual stocks"


def summary(conn: sqlite3.Connection, names: dict[str, str] | None = None, months: int = 24) -> dict:
    names = names or {}
    as_of = conn.execute("SELECT MAX(date) FROM holdings_snapshots").fetchone()[0]
    holdings, by_class, by_account = [], defaultdict(float), defaultdict(lambda: {"value_usd": 0.0, "cash_usd": 0.0})
    total = 0.0
    if as_of:
        rows = conn.execute(
            "SELECT account_id, ticker, name, quantity, price, value_usd FROM holdings_snapshots WHERE date=? AND value_usd IS NOT NULL",
            (as_of,)).fetchall()
        total = sum(r["value_usd"] for r in rows)
        for r in rows:
            if abs(r["value_usd"]) < 0.5:
                continue
            cls = asset_class(r["ticker"], r["name"], r["account_id"])
            by_class[cls] += r["value_usd"]
            acc = by_account[r["account_id"]]
            acc["value_usd"] += r["value_usd"]
            if cls == "Cash":
                acc["cash_usd"] += r["value_usd"]
            holdings.append(dict(account_id=r["account_id"], account=names.get(r["account_id"], r["account_id"]),
                                 ticker=r["ticker"], name=r["name"], asset_class=cls, quantity=r["quantity"],
                                 price=r["price"], value_usd=round(r["value_usd"], 2),
                                 share=round(r["value_usd"] / total, 4) if total else None))
    holdings.sort(key=lambda h: -h["value_usd"])

    flows = conn.execute(
        "SELECT substr(date,1,7) month, type, SUM(amount_usd) s FROM investment_transactions "
        "WHERE type IN ('contribution','withdrawal','dividend','fee') GROUP BY 1, 2 ORDER BY 1").fetchall()
    monthly: dict[str, dict] = {}
    for r in flows:
        m = monthly.setdefault(r["month"], {"month": r["month"], "deposits_usd": 0.0, "withdrawals_usd": 0.0, "dividends_usd": 0.0, "fees_usd": 0.0})
        key = {"contribution": "deposits_usd", "withdrawal": "withdrawals_usd", "dividend": "dividends_usd", "fee": "fees_usd"}[r["type"]]
        m[key] += abs(r["s"]) if key != "dividends_usd" else r["s"]
    series, running = [], 0.0
    for m in sorted(monthly):
        x = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in monthly[m].items()}
        running += x["deposits_usd"] - x["withdrawals_usd"]
        x["net_deposits_cum_usd"] = round(running, 2)
        series.append(x)
    series = series[-months:]

    values = [dict(date=r["date"], value_usd=round(r["v"], 2)) for r in conn.execute(
        "SELECT date, SUM(value_usd) v FROM holdings_snapshots GROUP BY date ORDER BY date")]
    last12 = series[-12:]
    top = holdings[0] if holdings else None
    non_cash = [h for h in holdings if h["asset_class"] != "Cash"]
    return dict(
        as_of=as_of, total_usd=round(total, 2),
        accounts=[dict(id=a, name=names.get(a, a), value_usd=round(v["value_usd"], 2), cash_usd=round(v["cash_usd"], 2))
                  for a, v in sorted(by_account.items(), key=lambda kv: -kv[1]["value_usd"])],
        classes=[dict(name=k, value_usd=round(v, 2), share=round(v / total, 4) if total else None)
                 for k, v in sorted(by_class.items(), key=lambda kv: -kv[1])],
        holdings=holdings, months=series, values=values,
        dividends_12m_usd=round(sum(m["dividends_usd"] for m in last12), 2),
        deposits_12m_usd=round(sum(m["deposits_usd"] - m["withdrawals_usd"] for m in last12), 2),
        largest=dict(ticker=non_cash[0]["ticker"], share=non_cash[0]["share"]) if non_cash else None,
        top_holding=top["ticker"] if top else None,
    )
