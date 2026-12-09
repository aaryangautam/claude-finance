"""Read-only MCP server: lets Claude (Desktop, claude.ai via the desktop app, Claude Code) answer ad hoc questions
over finance.db and the Finance vault notes.

Run with `finance mcp` (stdio). Nothing here can write: SQL goes through a read-only connection with an authorizer
that refuses every operation except reads, and the summary tools are the same read paths the web app uses.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import config as cfgmod
from .db import connect

MAX_ROWS = 500

INSTRUCTIONS = """Personal finance data for one person (read-only). Ground truth is a SQLite db; plans and goals are
Obsidian notes. Sign convention: amount > 0 = money INTO the account; liabilities are negative balances.
Spending questions: use the view v_spending (spend_usd positive = money out, transfers already excluded) and
GROUP BY first; never page through raw transactions or read raw_json. Categories are Budget Schema ids
(see the note 'Budget Schema'). Prefer the summary tools (month_plan, net_worth, cards, retirement, ...) when they
answer the question. Explain numbers; do not give investment advice or recommend specific securities."""


def _cfg():
    return cfgmod.load(require_env=False)


def instructions() -> str:
    """INSTRUCTIONS plus the user's optional context ([assistant] context in config.toml, vault note 'About Me')."""
    try:
        ctx = _cfg().assistant_context()
    except Exception:  # no config yet: the tools will say so when called
        ctx = ""
    return INSTRUCTIONS + (f"\nAbout the user: {ctx}" if ctx else "")


mcp = MCPServer("Finance", instructions=instructions())


_ALLOWED = {sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION}
_RECURSIVE = getattr(sqlite3, "SQLITE_RECURSIVE", None)
if _RECURSIVE is not None:
    _ALLOWED.add(_RECURSIVE)


def _authorizer(action, *_):
    return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY


def run_query(db_path: Path, sql: str, limit: int = MAX_ROWS) -> dict:
    """Run one read-only statement. Raises sqlite3.DatabaseError for anything that isn't a plain read."""
    if not sqlite3.complete_statement(sql.strip().rstrip(";") + ";") or ";" in sql.strip().rstrip(";"):
        raise ValueError("one statement only")
    conn = connect(db_path, ro=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.set_authorizer(_authorizer)
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        limit = max(1, min(int(limit), MAX_ROWS))
        rows = cur.fetchmany(limit + 1)
        return dict(columns=cols, rows=[list(r) for r in rows[:limit]], truncated=len(rows) > limit)
    finally:
        conn.close()


@mcp.tool()
def schema() -> str:
    """Tables and views in the finance db with their columns. Start here before writing SQL."""
    c = _cfg()
    conn = connect(c.db_path, ro=True)
    try:
        out = []
        for name, kind in conn.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name"):
            cols = [f"{r[1]} {r[2]}".strip() for r in conn.execute(f"PRAGMA table_info('{name}')")]
            out.append(f"{kind} {name}({', '.join(cols)})")
        return "\n".join(out)
    finally:
        conn.close()


@mcp.tool()
def query(sql: str, limit: int = 200) -> str:
    """Run one read-only SELECT (or WITH ... SELECT) against the finance db. Returns JSON {columns, rows, truncated}.
    Aggregate in SQL; at most 500 rows come back."""
    try:
        return json.dumps(run_query(_cfg().db_path, sql, limit), default=str)
    except (sqlite3.DatabaseError, ValueError) as e:
        return f"error: {e}"


def _api(fn, **kw):
    from fastapi import HTTPException

    try:
        return json.dumps(fn(**kw, c=_cfg()), default=str)
    except HTTPException as e:
        return f"error: {e.detail}"


@mcp.tool()
def month_plan(month: str | None = None) -> str:
    """Budget plan vs actual per category for a month (YYYY-MM, default this month): planned, actual, variance, pace."""
    from .app.api import get_month_plan
    return _api(get_month_plan, month=month)


@mcp.tool()
def cash_flow(start: str, end: str) -> str:
    """Income, spending by category and savings between two dates (YYYY-MM-DD), plus per-month totals."""
    from .app.api import get_cashflow
    return _api(get_cashflow, start=start, end=end)


@mcp.tool()
def net_worth() -> str:
    """Net worth history (assets, liabilities) and the latest balance of every account, manual assets included."""
    from .app.api import get_net_worth
    return _api(get_net_worth)


@mcp.tool()
def recurring() -> str:
    """Detected recurring charges and income (subscriptions, bills, paychecks) with cadence and next date."""
    from .app.api import get_recurring
    return _api(get_recurring)


@mcp.tool()
def goals() -> str:
    """Goal projections and the savings waterfall simulation."""
    from .app.api import get_goals
    return _api(get_goals)


@mcp.tool()
def investments() -> str:
    """Holdings, allocation by asset class, deposits and dividends."""
    from .app.api import get_investments
    return _api(get_investments)


@mcp.tool()
def cards() -> str:
    """Credit cards: statements, spend, benefit credits used/left with expiry, merchant offers, alerts."""
    from .app.api import get_cards
    return _api(get_cards)


@mcp.tool()
def retirement(retirement_age: int | None = None, annual_spending: float | None = None, extra_monthly: float = 0.0,
               real_return: float | None = None, include_optional: bool = False) -> str:
    """Retirement projection from the 'Retirement Plan' note: balances by age, pensions, target, gap, Monte Carlo.
    Optional what-ifs; include_optional counts incomes marked include: false (e.g. a reserve pension)."""
    from .app.api import get_retirement
    return _api(get_retirement, retirement_age=retirement_age, annual_spending=annual_spending, extra_monthly=extra_monthly,
                real_return=real_return, include_optional=include_optional)


def _notes_root() -> Path:
    return _cfg().vault_finance.resolve()


@mcp.tool()
def list_notes() -> str:
    """The Finance vault notes (Budget Schema, Goals, Cards, Reviews, Retirement Plan)."""
    root = _notes_root()
    return "\n".join(str(p.relative_to(root)) for p in sorted(root.rglob("*.md")))


@mcp.tool()
def read_note(path: str) -> str:
    """Read one Finance vault note by its path from list_notes, e.g. 'Budget Schema.md' or 'Reviews/2026-11.md'."""
    root = _notes_root()
    p = (root / path).resolve()
    if root not in p.parents or p.suffix != ".md" or not p.exists():
        return "error: not a Finance note (use list_notes)"
    return p.read_text()


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
