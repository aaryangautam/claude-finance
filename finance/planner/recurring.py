"""Recurring payments detected from history, and the checking-balance projection built on them.

A series is one merchant on one account, in one direction, seen at least 3 times at a steady interval (weekly,
twice a month, monthly, quarterly or yearly). Its next date continues that rhythm and its amount is the median
of the last 3. Nothing is stored: detection reruns on every request, so it follows new data and corrections.
"""

from __future__ import annotations

import calendar
import hashlib
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from statistics import median

# (name, typical days, low, high): an interval inside [low, high] counts as that cadence
CADENCES = [
    ("weekly", 7, 5, 9),
    ("twice a month", 15, 11, 19),
    ("monthly", 30, 25, 36),
    ("quarterly", 91, 80, 100),
    ("yearly", 365, 340, 390),
]
MIN_HITS = 3
REGULAR = 0.6  # share of intervals that must match the cadence
LOOKBACK_DAYS = 400


@dataclass
class Series:
    id: str
    merchant: str
    account_id: str
    category: str | None
    kind: str  # income | bill | subscription | transfer | recurring
    cadence: str
    interval_days: int
    amount_usd: float  # signed: < 0 money out
    varies: bool  # amount moves more than 15% between payments
    count: int
    last_date: str
    next_date: str
    active: bool

    def as_dict(self) -> dict:
        return asdict(self)


def _add_months(d: date, n: int, day: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def _next(last: date, cadence: str, interval: int, anchor_day: int) -> date:
    if cadence == "monthly":
        return _add_months(last, 1, anchor_day)
    if cadence == "quarterly":
        return _add_months(last, 3, anchor_day)
    if cadence == "yearly":
        return _add_months(last, 12, anchor_day)
    return last + timedelta(days=interval)


def detect(conn: sqlite3.Connection, today: date | None = None, accounts: list[str] | None = None,
           include_transfers: bool = False, fixed_categories: set[str] | None = None) -> list[Series]:
    today = today or date.today()
    since = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    where = ["pending=0", "date>=?", "COALESCE(merchant_norm,'') != ''", "amount_usd IS NOT NULL"]
    params: list = [since]
    if not include_transfers:
        where.append("is_transfer=0")
    if accounts:
        where.append(f"account_id IN ({','.join('?' * len(accounts))})")
        params += accounts
    rows = conn.execute(
        f"SELECT id, date, account_id, merchant_norm, amount_usd, category, is_transfer, transfer_group_id FROM transactions "
        f"WHERE {' AND '.join(where)} ORDER BY date", params).fetchall()
    names = {r["id"]: r["name"] or r["id"] for r in conn.execute("SELECT id, name FROM accounts")}

    def key_name(r: sqlite3.Row) -> str:
        """Transfers group by where the money went, not the bank's description: banks rename transfer descriptors,
        and two cards from one issuer often share one autopay description."""
        g = r["transfer_group_id"]
        if not r["is_transfer"] or not g or g in ("manual", "prehistory"):
            return r["merchant_norm"]
        if g.startswith("inv:"):
            other = g.split(":")[1]
        else:
            o = conn.execute("SELECT account_id FROM transactions WHERE transfer_group_id=? AND id!=? LIMIT 1", (g, r["id"])).fetchone()
            if not o:
                return r["merchant_norm"]
            other = o[0]
        return f"{'From' if r['amount_usd'] > 0 else 'To'} {names.get(other, other)}"

    groups: dict[tuple, list] = {}
    for r in rows:
        if abs(r["amount_usd"]) < 1:
            continue  # interest pennies and similar: not worth a series
        groups.setdefault((key_name(r), r["account_id"], r["amount_usd"] > 0), []).append(r)

    out: list[Series] = []
    for (merchant, account, inflow), txns in groups.items():
        by_day: dict[str, float] = {}
        for t in txns:
            by_day[t["date"]] = by_day.get(t["date"], 0.0) + t["amount_usd"]
        days = sorted(by_day)
        if len(days) < MIN_HITS:
            continue
        ds = [date.fromisoformat(d) for d in days]
        gaps = [(b - a).days for a, b in zip(ds, ds[1:])]
        med = median(gaps)
        cad = next((c for c in CADENCES if c[2] <= med <= c[3]), None)
        if cad is None:
            continue
        name, typical, lo, hi = cad
        if sum(lo <= g <= hi for g in gaps) / len(gaps) < REGULAR:
            continue
        amounts = [by_day[d] for d in days[-3:]]
        amt = median(amounts)
        varies = (max(amounts) - min(amounts)) > 0.15 * abs(amt)
        last = ds[-1]
        interval = round(med)
        nxt = _next(last, name, interval, ds[-1].day)
        active = (today - last).days <= hi * 2 + 5
        cats = [t["category"] for t in txns if t["category"]]
        category = max(set(cats), key=cats.count) if cats else None
        transfer = sum(t["is_transfer"] for t in txns) > len(txns) / 2
        if inflow and not transfer:
            kind = "income"
        elif transfer:
            kind = "transfer"
        elif category == "subscriptions":
            kind = "subscription"
        elif category and fixed_categories and category in fixed_categories:
            kind = "bill"
        else:
            kind = "recurring"
        sid = hashlib.sha1(f"{merchant}|{account}|{inflow}".encode()).hexdigest()[:10]
        out.append(Series(sid, merchant, account, category, kind, name, interval, round(amt, 2), varies, len(days),
                          last.isoformat(), nxt.isoformat(), active))
    out.sort(key=lambda s: (not s.active, s.next_date))
    return out


def occurrences(s: Series, start: date, end: date) -> list[date]:
    """Expected dates of an active series in [start, end]. A payment a few days late still counts as due today;
    one long overdue is treated as skipped and the rhythm continues."""
    if not s.active:
        return []
    d, last = date.fromisoformat(s.next_date), date.fromisoformat(s.last_date)
    anchor = last.day
    while d < start - timedelta(days=5):
        d = _next(d, s.cadence, s.interval_days, anchor)
    d = max(d, start)
    out = []
    while d <= end:
        out.append(d)
        d = _next(d, s.cadence, s.interval_days, anchor)
    return out


def project_balance(conn: sqlite3.Connection, account: str, days: int = 60, today: date | None = None,
                    fixed_categories: set[str] | None = None) -> dict:
    """Daily balance of one account (the checking hub) for the next `days`, from its latest snapshot plus everything
    posted since, then the expected recurring payments in and out (card autopays and transfers included)."""
    today = today or date.today()
    snap = conn.execute("SELECT date, balance_usd FROM balance_snapshots WHERE account_id=? ORDER BY date DESC LIMIT 1",
                        (account,)).fetchone()
    if not snap:
        return dict(account=account, start_balance=None, points=[], events=[], low=None)
    since = conn.execute("SELECT COALESCE(SUM(amount_usd),0) FROM transactions WHERE account_id=? AND pending=0 AND date>?",
                         (account, snap["date"])).fetchone()[0]
    balance = round(snap["balance_usd"] + since, 2)
    series = [s for s in detect(conn, today, accounts=[account], include_transfers=True, fixed_categories=fixed_categories)
              if s.active]
    end = today + timedelta(days=days)
    events = []
    for s in series:
        for d in occurrences(s, today + timedelta(days=1), end):
            events.append(dict(date=d.isoformat(), merchant=s.merchant, amount_usd=s.amount_usd, kind=s.kind,
                               varies=s.varies, series_id=s.id))
    events.sort(key=lambda e: e["date"])
    points, bal, i = [], balance, 0
    for n in range(days + 1):
        d = (today + timedelta(days=n)).isoformat()
        while i < len(events) and events[i]["date"] == d:
            bal += events[i]["amount_usd"]
            i += 1
        points.append(dict(date=d, balance_usd=round(bal, 2)))
    low = min(points, key=lambda p: p["balance_usd"])
    return dict(account=account, start_balance=balance, start_date=today.isoformat(), snapshot_date=snap["date"],
                points=points, events=events, low=low)
