"""Manual "Sync now" from the dashboard: `finance sync all` then `finance categorize run`, in a child process.

One run at a time. Each step has a hard timeout, so a hung network call is killed instead of blocking the
next run (the failure mode the launchd job hit). Read-only toward money like everything else.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

STEP_TIMEOUT_S = 600
_CLI = [sys.executable, "-c", "from finance.cli import main; main()"]
STEPS: list[tuple[str, list[str]]] = [
    ("sync", ["sync", "all"]),
    ("categorize", ["categorize", "run"]),
]


@dataclass
class SyncState:
    running: bool = False
    started: str | None = None
    finished: str | None = None
    ok: bool | None = None
    step: str | None = None
    error: str | None = None
    log_tail: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


_state = SyncState()
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def status() -> dict:
    with _lock:
        return _state.as_dict()


def start(cwd: Path, steps: list[tuple[str, list[str]]] | None = None, timeout_s: float = STEP_TIMEOUT_S,
          cli: list[str] | None = None) -> bool:
    """Start a run in a background thread. Returns False if one is already running."""
    global _state
    with _lock:
        if _state.running:
            return False
        _state = SyncState(running=True, started=_now())
    t = threading.Thread(target=_run, args=(cwd, steps or STEPS, timeout_s, cli or _CLI), daemon=True)
    t.start()
    return True


def _run(cwd: Path, steps: list[tuple[str, list[str]]], timeout_s: float, cli: list[str]) -> None:
    ok, error, tail = True, None, []
    for name, args in steps:
        with _lock:
            _state.step = name
        try:
            p = subprocess.run(cli + args, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            ok, error = False, f"{name} timed out after {int(timeout_s)}s (network hang?); stopped it"
            break
        out = (p.stdout + p.stderr).strip().splitlines()
        lines = [l for l in out if "access-" not in l and "secret" not in l.lower()][-12:]
        tail = lines if ok else (tail + lines)[-24:]
        if p.returncode != 0:
            # keep going, like the daily job: one bank being down must not leave the others' transactions unmatched
            ok, error = False, "; ".join(filter(None, [error, f"{name} failed (exit {p.returncode})"]))
    with _lock:
        _state.running, _state.finished, _state.ok, _state.error, _state.log_tail = False, _now(), ok, error, tail
        _state.step = None
