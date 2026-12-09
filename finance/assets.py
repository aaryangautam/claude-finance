"""Manual assets and liabilities (car, property, an unlinked 401k, collectibles): values the user enters by hand.

Values are dated; net worth uses the value current on each date. Liabilities are entered positive and counted
negative, like the bank feeds' liabilities.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

KINDS = ("vehicle", "real_estate", "retirement", "cash", "collectible", "other", "loan")


class AssetError(ValueError):
    pass


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not s:
        raise AssetError("name needs letters or digits")
    return s


def _usd(conn: sqlite3.Connection, currency: str, value: float, on: str) -> float:
    if currency == "USD":
        return value
    from .fx import to_usd_rate

    return value * to_usd_rate(conn, currency, on)


def add(conn: sqlite3.Connection, name: str, kind: str, value: float, currency: str = "USD", is_liability: bool | None = None,
        note: str | None = None, on: str | None = None, asset_id: str | None = None) -> str:
    if kind not in KINDS:
        raise AssetError(f"kind must be one of {', '.join(KINDS)}")
    if value < 0:
        raise AssetError("enter the value as a positive number (mark it a liability instead)")
    aid = asset_id or _slug(name)
    if conn.execute("SELECT 1 FROM manual_assets WHERE id=?", (aid,)).fetchone():
        raise AssetError(f"an asset with id '{aid}' already exists")
    liability = (kind == "loan") if is_liability is None else bool(is_liability)
    conn.execute("INSERT INTO manual_assets (id, name, kind, currency, is_liability, note) VALUES (?,?,?,?,?,?)",
                 (aid, name.strip(), kind, currency.upper(), int(liability), note))
    set_value(conn, aid, value, on)
    return aid


def set_value(conn: sqlite3.Connection, asset_id: str, value: float, on: str | None = None) -> None:
    row = conn.execute("SELECT currency FROM manual_assets WHERE id=?", (asset_id,)).fetchone()
    if not row:
        raise AssetError(f"no asset '{asset_id}'")
    if value < 0:
        raise AssetError("enter the value as a positive number")
    on = on or date.today().isoformat()
    conn.execute("INSERT OR REPLACE INTO manual_asset_values (asset_id, date, value_native, value_usd) VALUES (?,?,?,?)",
                 (asset_id, on, value, round(_usd(conn, row["currency"], value, on), 2)))
    conn.commit()


def update(conn: sqlite3.Connection, asset_id: str, **fields) -> int:
    allowed = {k: v for k, v in fields.items() if k in ("name", "kind", "note", "archived", "is_liability") and v is not None}
    if "kind" in allowed and allowed["kind"] not in KINDS:
        raise AssetError(f"kind must be one of {', '.join(KINDS)}")
    if not allowed:
        return 0
    sets = ", ".join(f"{k}=?" for k in allowed)
    n = conn.execute(f"UPDATE manual_assets SET {sets} WHERE id=?",
                     (*[int(v) if isinstance(v, bool) else v for v in allowed.values()], asset_id)).rowcount
    conn.commit()
    return n


def listing(conn: sqlite3.Connection, include_archived: bool = False) -> list[dict]:
    out = []
    for a in conn.execute("SELECT * FROM manual_assets" + ("" if include_archived else " WHERE archived=0") + " ORDER BY name"):
        hist = [dict(date=r["date"], value_native=r["value_native"], value_usd=r["value_usd"]) for r in conn.execute(
            "SELECT date, value_native, value_usd FROM manual_asset_values WHERE asset_id=? ORDER BY date", (a["id"],))]
        last = hist[-1] if hist else None
        sign = -1 if a["is_liability"] else 1
        out.append(dict(id=a["id"], name=a["name"], kind=a["kind"], currency=a["currency"], is_liability=bool(a["is_liability"]),
                        note=a["note"], archived=bool(a["archived"]),
                        value_native=last["value_native"] if last else None,
                        balance_usd=round(sign * last["value_usd"], 2) if last else None,
                        as_of=last["date"] if last else None, history=hist))
    return out


def value_on(conn: sqlite3.Connection, on: str, latest_if_after: bool = False) -> dict[str, float]:
    """Signed USD value of each live manual asset on a date (the latest value on or before it). Assets first valued
    after `on` are left out, unless latest_if_after (used for the newest net worth point)."""
    out = {}
    for a in conn.execute("SELECT id, is_liability FROM manual_assets WHERE archived=0"):
        r = conn.execute("SELECT value_usd FROM manual_asset_values WHERE asset_id=? AND date<=? ORDER BY date DESC LIMIT 1",
                         (a["id"], on)).fetchone()
        if not r and latest_if_after:
            r = conn.execute("SELECT value_usd FROM manual_asset_values WHERE asset_id=? ORDER BY date DESC LIMIT 1", (a["id"],)).fetchone()
        if r:
            out[a["id"]] = (-1 if a["is_liability"] else 1) * r["value_usd"]
    return out
