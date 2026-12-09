"""Credit card dashboard: card status, benefit credits used vs available per period, and merchant offers.

The benefits catalog lives in the vault, one note per card (`Finance/Cards/<Card>.md`), like the Budget Schema:
card terms change every year, so they are kept as editable notes, not code. Usage is read from the statement
credits the issuer posts (e.g. "Digital Entertainment Credit"); credits that never appear as a statement credit
(rideshare cash in a partner app) are marked used by hand. Read-only toward money.
"""

from __future__ import annotations

import calendar
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import frontmatter

PERIODS = {"monthly", "quarterly", "semiannual", "annual", "cardmember_year", "every_4_years", "one_time"}
SOON_DAYS = 14


class CardNoteError(ValueError):
    pass


@dataclass
class Benefit:
    id: str
    name: str
    amount: float
    period: str
    match: list[str] = field(default_factory=list)  # substrings of the statement credit's description
    amounts: dict[int, float] = field(default_factory=dict)  # month -> amount, e.g. a credit that is larger in December {12: 35}
    expires: str | None = None  # one_time: last day it can be used
    enroll: bool = False
    verify: bool = False  # amount or terms not confirmed from the issuer
    note: str | None = None


@dataclass
class Card:
    account: str
    name: str
    annual_fee: float
    anniversary: str | None  # YYYY-MM the card year starts (annual fee month)
    benefits: list[Benefit]
    path: Path


def load_cards(cards_dir: Path) -> list[Card]:
    if not cards_dir.exists():
        return []
    out = []
    for p in sorted(cards_dir.glob("*.md")):
        fm = frontmatter.load(p).metadata
        if not fm or "account" not in fm:
            raise CardNoteError(f"{p.name}: missing 'account' (the Budget Schema account id)")
        bens = []
        for i, b in enumerate(fm.get("benefits") or []):
            ctx = f"{p.name} benefits[{i}]"
            for k in ("id", "name", "amount", "period"):
                if b.get(k) is None:
                    raise CardNoteError(f"{ctx}: missing '{k}'")
            if b["period"] not in PERIODS:
                raise CardNoteError(f"{ctx}: period '{b['period']}' not in {sorted(PERIODS)}")
            m = b.get("match") or []
            bens.append(Benefit(
                id=str(b["id"]), name=str(b["name"]), amount=float(b["amount"]), period=b["period"],
                match=[m] if isinstance(m, str) else [str(x) for x in m],
                amounts={int(k): float(v) for k, v in (b.get("amounts") or {}).items()},
                expires=str(b["expires"]) if b.get("expires") else None,
                enroll=bool(b.get("enroll")), verify=bool(b.get("verify")), note=b.get("note"),
            ))
        out.append(Card(account=str(fm["account"]), name=str(fm.get("name") or p.stem),
                        annual_fee=float(fm.get("annual_fee") or 0),
                        anniversary=str(fm["anniversary"]) if fm.get("anniversary") else None, benefits=bens, path=p))
    return out


def _month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def window(b: Benefit, today: date, anniversary: str | None) -> tuple[date, date] | None:
    """The current period [start, end] for a benefit, or None when there's nothing to use (expired one-off)."""
    y, m = today.year, today.month
    if b.period == "monthly":
        return date(y, m, 1), _month_end(y, m)
    if b.period == "quarterly":
        q0 = 3 * ((m - 1) // 3) + 1
        return date(y, q0, 1), _month_end(y, q0 + 2)
    if b.period == "semiannual":
        return (date(y, 1, 1), date(y, 6, 30)) if m <= 6 else (date(y, 7, 1), date(y, 12, 31))
    if b.period == "annual":
        return date(y, 1, 1), date(y, 12, 31)
    if b.period == "cardmember_year":
        am = int(anniversary[5:7]) if anniversary else 1
        start = date(y if m >= am else y - 1, am, 1)
        end_y, end_m = (start.year + 1, am - 1) if am > 1 else (start.year, 12)
        return start, _month_end(end_y, end_m)
    if b.period == "one_time":
        end = date.fromisoformat(b.expires) if b.expires else date(y, 12, 31)
        return (date(y, 1, 1), end) if today <= end else None
    if b.period == "every_4_years":
        return today - timedelta(days=4 * 365), today + timedelta(days=4 * 365)  # narrowed by usage below
    raise CardNoteError(b.period)


def _like(patterns: list[str]) -> tuple[str, list[str]]:
    return " OR ".join("upper(merchant_raw) LIKE ?" for _ in patterns), [f"%{p.upper()}%" for p in patterns]


def benefit_status(conn: sqlite3.Connection, card: Card, b: Benefit, today: date) -> dict:
    w = window(b, today, card.anniversary)
    base = dict(id=b.id, name=b.name, period=b.period, enroll=b.enroll, verify=b.verify, note=b.note,
                tracked=bool(b.match))
    if w is None:
        return {**base, "amount": b.amount, "used": 0.0, "remaining": 0.0, "start": None, "end": b.expires,
                "days_left": None, "expired": True}
    start, end = w
    amount = b.amounts.get(today.month, b.amount) if b.period == "monthly" else b.amount
    used = 0.0
    last_hit = None
    if b.match:
        cond, params = _like(b.match)
        r = conn.execute(
            f"SELECT COALESCE(SUM(amount_usd),0), MAX(date) FROM transactions WHERE account_id=? AND amount_usd>0 AND pending=0 "
            f"AND date BETWEEN ? AND ? AND ({cond})", (card.account, start.isoformat(), end.isoformat(), *params)).fetchone()
        used, last_hit = float(r[0]), r[1]
    manual = conn.execute(
        "SELECT COALESCE(SUM(amount_usd),0) FROM benefit_usage WHERE account_id=? AND benefit_id=? AND period_start=?",
        (card.account, b.id, start.isoformat())).fetchone()[0]
    used += float(manual)
    if b.period == "every_4_years":
        # one use every four years: if used, it's back four years after that use; otherwise available now
        if used > 0 and last_hit:
            nxt = date.fromisoformat(last_hit) + timedelta(days=4 * 365)
            return {**base, "amount": amount, "used": round(min(used, amount), 2), "remaining": 0.0,
                    "start": last_hit, "end": nxt.isoformat(), "days_left": (nxt - today).days, "expired": False,
                    "available_again": nxt.isoformat()}
        return {**base, "amount": amount, "used": 0.0, "remaining": amount, "start": None, "end": None,
                "days_left": None, "expired": False}
    return {**base, "amount": amount, "used": round(used, 2), "remaining": round(max(amount - used, 0.0), 2),
            "start": start.isoformat(), "end": end.isoformat(), "days_left": (end - today).days, "expired": False}


def _offer_rows(conn: sqlite3.Connection, today: date, account: str | None = None) -> list[dict]:
    sql = "SELECT * FROM card_offers" + (" WHERE account_id=?" if account else "") + " ORDER BY COALESCE(expires,'9999'), id"
    out = []
    for o in conn.execute(sql, (account,) if account else ()):
        o = dict(o)
        pat = (o["match"] or o["merchant"]).upper()
        spent = conn.execute(
            "SELECT COALESCE(SUM(-amount_usd),0) FROM transactions WHERE account_id=? AND amount_usd<0 AND pending=0 "
            "AND date>=? AND (? IS NULL OR date<=?) AND upper(merchant_raw) LIKE ?",
            (o["account_id"], o["added"], o["expires"], o["expires"], f"%{pat}%")).fetchone()[0]
        o["spent_usd"] = round(float(spent), 2)
        o["met"] = bool(o["spend_min"]) and spent >= o["spend_min"] - 0.005
        o["days_left"] = (date.fromisoformat(o["expires"]) - today).days if o["expires"] else None
        if o["status"] == "active" and o["days_left"] is not None and o["days_left"] < 0:
            o["status"] = "expired"
        out.append(o)
    return out


def summary(conn: sqlite3.Connection, cards: list[Card], today: date | None = None, names: dict[str, str] | None = None,
            credit_accounts: list[str] | None = None) -> dict:
    """Every credit-role account gets a tile, with or without a catalog note (a new card shows up before its note)."""
    today = today or date.today()
    names = names or {}
    by_acc = {c.account: c for c in cards}
    accounts = list(dict.fromkeys((credit_accounts or []) + [c.account for c in cards]))
    out, alerts = [], []
    month0, year0 = today.replace(day=1).isoformat(), today.replace(month=1, day=1).isoformat()
    for acc in accounts:
        card = by_acc.get(acc)
        st = conn.execute("SELECT * FROM card_status WHERE account_id=?", (acc,)).fetchone()
        snap = conn.execute("SELECT balance_usd, date FROM balance_snapshots WHERE account_id=? ORDER BY date DESC LIMIT 1", (acc,)).fetchone()
        spend = lambda since: round(float(conn.execute(  # noqa: E731
            "SELECT COALESCE(SUM(-amount_usd),0) FROM transactions WHERE account_id=? AND amount_usd<0 AND is_transfer=0 AND pending=0 AND date>=?",
            (acc, since)).fetchone()[0]), 2)
        benefits = [benefit_status(conn, card, b, today) for b in card.benefits] if card else []
        captured_ytd = 0.0
        if card:
            pats = [p for b in card.benefits for p in b.match]
            if pats:
                cond, params = _like(pats)
                captured_ytd = float(conn.execute(
                    f"SELECT COALESCE(SUM(amount_usd),0) FROM transactions WHERE account_id=? AND amount_usd>0 AND pending=0 AND date>=? AND ({cond})",
                    (acc, year0, *params)).fetchone()[0])
            captured_ytd += float(conn.execute(
                "SELECT COALESCE(SUM(amount_usd),0) FROM benefit_usage WHERE account_id=? AND period_start>=?", (acc, year0)).fetchone()[0])
        name = card.name if card else names.get(acc, acc)
        for b in benefits:
            if b["remaining"] > 0 and b["days_left"] is not None and 0 <= b["days_left"] <= SOON_DAYS:
                alerts.append(dict(kind="benefit", card=name, account_id=acc, id=b["id"], name=b["name"], remaining=b["remaining"],
                                   expires=b["end"], days_left=b["days_left"]))
        out.append(dict(
            account_id=acc, name=name, has_catalog=card is not None, annual_fee=card.annual_fee if card else None,
            anniversary=card.anniversary if card else None,
            balance=round(-snap["balance_usd"], 2) if snap and snap["balance_usd"] is not None else None,
            balance_as_of=snap["date"] if snap else None,
            status=dict(st) if st else None,
            spend_month=spend(month0), spend_ytd=spend(year0), credits_ytd=round(captured_ytd, 2),
            benefits=benefits,
            available_now=round(sum(b["remaining"] for b in benefits if not b["expired"] and b["start"]), 2),
        ))
    offers = _offer_rows(conn, today)
    for o in offers:
        if o["status"] == "active" and o["days_left"] is not None and 0 <= o["days_left"] <= SOON_DAYS and not o["met"]:
            alerts.append(dict(kind="offer", card=next((c["name"] for c in out if c["account_id"] == o["account_id"]), o["account_id"]),
                               account_id=o["account_id"], id=o["id"], name=f"{o['merchant']}: {o['description'] or ''}".strip(": "),
                               remaining=o["reward_usd"], expires=o["expires"], days_left=o["days_left"]))
    alerts.sort(key=lambda a: a["days_left"])
    return dict(today=today.isoformat(), cards=out, offers=offers, alerts=alerts)
