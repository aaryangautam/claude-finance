"""Ask Claude from the web app, billed to the user's Claude plan.

Runs the official Claude Code CLI in print mode (`claude -p`) with only the read-only Finance MCP server attached
and every built-in tool turned off, so it can read finance data and nothing else. It authenticates with the
user's own `claude` login (their Claude subscription); ANTHROPIC_API_KEY and similar variables are removed from
its environment so a stray API key can never switch billing to the API.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from .config import Config

# variables that would make the CLI bill an API account instead of the user's subscription
API_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
TIMEOUT_S = 300

SYSTEM = """You are answering questions about the user's personal finances inside their finance app.
Use the Finance tools (schema, query, month_plan, cash_flow, net_worth, recurring, goals, investments, cards,
retirement, list_notes, read_note). You can read data only; you cannot change anything, and you must not claim
to have changed anything. Aggregate in SQL instead of listing raw rows. Answer concisely in Markdown: lead with
the answer, then a short table or bullets with the numbers behind it, and say which period and accounts you
used. Amounts are USD unless stated. Do not give investment advice or recommend specific securities."""


def system_prompt(cfg: Config) -> str:
    ctx = cfg.assistant_context()
    return SYSTEM + (f"\n\nAbout the user (from their own config):\n{ctx}" if ctx else "")


class AskError(RuntimeError):
    pass


def claude_bin() -> str:
    found = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
    if not Path(found).exists():
        raise AskError("Claude Code CLI not found. Install it from claude.com/claude-code, then run `claude` and /login.")
    return found


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in API_ENV}
    env["PATH"] = f"{Path.home() / '.local/bin'}:/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "")
    return env


def auth_status() -> dict:
    """{logged_in, method, ...} from `claude auth status`. Never returns or prints tokens."""
    try:
        out = subprocess.run([claude_bin(), "auth", "status"], capture_output=True, text=True, timeout=20, env=_env())
        d = json.loads(out.stdout or "{}")
    except AskError as e:
        return dict(logged_in=False, method=None, error=str(e))
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        return dict(logged_in=False, method=None, error=f"couldn't read `claude auth status`: {e}")
    return dict(logged_in=bool(d.get("loggedIn")), method=d.get("authMethod"), subscription=d.get("subscriptionType"),
                email_known=bool(d.get("email")))


def command(cfg: Config, question: str, session_id: str | None = None, model: str | None = None) -> list[str]:
    mcp = {"mcpServers": {"Finance": {"command": sys.executable, "args": ["-m", "finance.mcp_server"]}}}
    cmd = [claude_bin(), "-p", question, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--mcp-config", json.dumps(mcp), "--strict-mcp-config", "--tools", "", "--allowedTools", "mcp__Finance",
           "--permission-mode", "dontAsk", "--append-system-prompt", system_prompt(cfg)]
    if session_id:
        cmd += ["--resume", session_id]
    if model:
        cmd += ["--model", model]
    return cmd


def _workdir(cfg: Config) -> Path:
    d = cfg.work_dir / "ask"
    d.mkdir(parents=True, exist_ok=True)
    return d


TOOL_LABEL = {
    "schema": "Looked at the database layout", "query": "Queried the database", "month_plan": "Read the month plan",
    "cash_flow": "Read cash flow", "net_worth": "Read net worth", "recurring": "Read recurring payments",
    "goals": "Read goals", "investments": "Read investments", "cards": "Read cards", "retirement": "Read the retirement plan",
    "list_notes": "Listed vault notes", "read_note": "Read a vault note",
}


def events(lines: Iterator[str]) -> Iterator[dict]:
    """Turn the CLI's stream-json lines into the few events the page needs."""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = m.get("type")
        if t == "system" and m.get("subtype") == "init":
            yield dict(type="session", session_id=m.get("session_id"), model=m.get("model"))
        elif t == "stream_event":
            ev = m.get("event") or {}
            d = ev.get("delta") or {}
            if ev.get("type") == "content_block_delta" and d.get("type") == "text_delta":
                yield dict(type="text", text=d.get("text", ""))
            elif ev.get("type") == "message_start":
                yield dict(type="turn")
        elif t == "assistant":
            for b in (m.get("message") or {}).get("content") or []:
                if b.get("type") == "tool_use":
                    name = str(b.get("name", "")).removeprefix("mcp__Finance__")
                    inp = b.get("input") or {}
                    detail = inp.get("sql") or inp.get("path") or inp.get("month") or None
                    yield dict(type="tool", name=name, label=TOOL_LABEL.get(name, name), detail=detail)
        elif t == "result":
            err = m.get("is_error") or m.get("subtype") not in (None, "success")
            text = m.get("result") or ""
            yield dict(type="done", session_id=m.get("session_id"), error=_explain(text) if err else None,
                       final=text, duration_ms=m.get("duration_ms"), turns=m.get("num_turns"))


def _explain(text: str) -> str:
    low = text.lower()
    if "login" in low or "api key" in low or "auth" in low or "credit balance" in low:
        return "Claude Code isn't signed in. Open Terminal, run `claude`, type /login and sign in with your Claude account."
    if "rate" in low and "limit" in low or "usage limit" in low:
        return f"Your Claude plan's usage limit was reached: {text}"
    return text or "Claude stopped without an answer."


def run(cfg: Config, question: str, session_id: str | None = None, model: str | None = None) -> Iterator[dict]:
    """Start the CLI and yield events as they arrive. The process is killed if the caller stops reading."""
    if not question.strip():
        raise AskError("empty question")
    proc = subprocess.Popen(command(cfg, question, session_id, model), cwd=_workdir(cfg), env=_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, bufsize=1)
    done = False
    try:
        for ev in events(iter(proc.stdout.readline, "")):
            done = done or ev["type"] == "done"
            yield ev
        proc.wait(timeout=TIMEOUT_S)
        if not done:
            err = (proc.stderr.read() or "").strip()
            yield dict(type="done", session_id=session_id, error=_explain(err) if err else f"Claude exited with code {proc.returncode}")
    finally:
        if proc.poll() is None:
            proc.kill()
