"""SQLite access. One file, migrations applied in order, read-only mode for Q&A."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wal(conn: sqlite3.Connection) -> None:
    """WAL is stored in the file, so it's set once. Switching to it needs a moment of exclusive access and doesn't
    wait for the busy timeout: when several processes create the db at the same instant, retry briefly."""
    if conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
        return
    for _ in range(100):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError:
            time.sleep(0.05)
    conn.execute("PRAGMA journal_mode=WAL")  # one last try: raise loudly if it still can't


def connect(db_path: Path, ro: bool = False) -> sqlite3.Connection:
    if ro:
        if not db_path.exists():
            raise FileNotFoundError(f"database not found: {db_path}")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(db_path, timeout=30)
        _wal(conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _statements(sql: str) -> list[str]:
    """Split a migration into complete statements (views and strings may hold semicolons)."""
    out, buf = [], ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf)
            buf = ""
    if buf.strip():
        out.append(buf)
    return out


def migrate(conn: sqlite3.Connection) -> list[str]:
    """Apply any migrations/NNN_*.sql not yet recorded in schema_version. Returns names applied.

    Safe when several processes open the db at once (the web app's parallel requests, the daily job): each
    migration runs under a write lock and re-checks schema_version inside it, so a second opener waits and skips."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.commit()
    done = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version = int(path.name.split("_", 1)[0])
        if conn.execute("SELECT 1 FROM schema_version WHERE version=?", (version,)).fetchone():
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("SELECT 1 FROM schema_version WHERE version=?", (version,)).fetchone():
                conn.rollback()
                continue
            for stmt in _statements(path.read_text()):
                conn.execute(stmt)
            conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (?)", (version,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        done.append(path.name)
    return done


def open_db(db_path: Path, ro: bool = False) -> sqlite3.Connection:
    conn = connect(db_path, ro=ro)
    if not ro:
        migrate(conn)
    return conn


@contextmanager
def sync_run(conn: sqlite3.Connection, source: str):
    """Record a run in sync_runs. Usage: with sync_run(conn, 'plaid:mybank') as run: run['added'] += 1"""
    cur = conn.execute("INSERT INTO sync_runs (source, started) VALUES (?, ?)", (source, now_iso()))
    run_id = cur.lastrowid
    conn.commit()
    stats = {"added": 0, "modified": 0, "removed": 0}
    try:
        yield stats
    except Exception as e:
        conn.execute(
            "UPDATE sync_runs SET finished=?, added=?, modified=?, removed=?, error=? WHERE id=?",
            (now_iso(), stats["added"], stats["modified"], stats["removed"], f"{type(e).__name__}: {e}", run_id),
        )
        conn.commit()
        raise
    conn.execute(
        "UPDATE sync_runs SET finished=?, added=?, modified=?, removed=? WHERE id=?",
        (now_iso(), stats["added"], stats["modified"], stats["removed"], run_id),
    )
    conn.commit()


def upsert_account(conn: sqlite3.Connection, **row) -> None:
    cols = ", ".join(row)
    placeholders = ", ".join("?" for _ in row)
    updates = ", ".join(f"{k}=excluded.{k}" for k in row if k != "id")
    conn.execute(
        f"INSERT INTO accounts ({cols}) VALUES ({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}",
        tuple(row.values()),
    )
