import json

from finance import ask


def test_command_locks_claude_to_finance_connector(cfg, monkeypatch):
    monkeypatch.setattr(ask, "claude_bin", lambda: "/bin/claude")
    cmd = ask.command(cfg, "how much on dining?", session_id="abc")
    i = cmd.index("--tools")
    assert cmd[i + 1] == ""  # no built-in tools: no shell, no file edits, no web
    assert "--strict-mcp-config" in cmd  # ignore every other MCP server the user has
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__Finance"
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    mcp = json.loads(cmd[cmd.index("--mcp-config") + 1])
    assert list(mcp["mcpServers"]) == ["Finance"] and mcp["mcpServers"]["Finance"]["args"] == ["-m", "finance.mcp_server"]
    assert cmd[cmd.index("--resume") + 1] == "abc"


def test_api_key_never_reaches_the_cli(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    env = ask._env()
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_BASE_URL" not in env


def lines(*objs):
    return iter(json.dumps(o) for o in objs)


def test_events():
    evs = list(ask.events(lines(
        {"type": "system", "subtype": "init", "session_id": "s1", "model": "m"},
        {"type": "stream_event", "event": {"type": "message_start"}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__Finance__query", "input": {"sql": "SELECT 1"}}]}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "You spent "}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "$1,981."}}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "You spent $1,981.", "session_id": "s1", "num_turns": 2},
    )))
    assert [e["type"] for e in evs] == ["session", "turn", "tool", "text", "text", "done"]
    assert evs[2] == dict(type="tool", name="query", label="Queried the database", detail="SELECT 1")
    assert evs[-1]["error"] is None and evs[-1]["session_id"] == "s1"


def test_not_signed_in_is_explained():
    evs = list(ask.events(lines({"type": "result", "subtype": "success", "is_error": True,
                                 "result": "Failed to authenticate: OAuth session expired", "session_id": "s"})))
    assert "/login" in evs[0]["error"]


def test_ask_endpoint_streams(cfg, monkeypatch):
    from fastapi.testclient import TestClient

    from finance.app import main
    from finance.app.api import get_cfg

    monkeypatch.setattr(ask, "run", lambda c, q, sid=None, model=None: iter([dict(type="text", text="hi"), dict(type="done", error=None)]))
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    try:
        r = TestClient(main.app).post("/api/ask", json={"question": "hello"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        assert [json.loads(x[6:]) for x in r.text.strip().split("\n\n")] == [dict(type="text", text="hi"), dict(type="done", error=None)]
        assert TestClient(main.app).post("/api/ask", json={"question": "  "}).status_code == 422
    finally:
        main.app.dependency_overrides.clear()


def test_user_context_is_optional_and_comes_from_config_or_note(cfg, monkeypatch):
    monkeypatch.setattr(ask, "claude_bin", lambda: "/bin/claude")
    prompt = lambda: ask.command(cfg, "q")[ask.command(cfg, "q").index("--append-system-prompt") + 1]
    assert "About the user" not in prompt()
    cfg.raw["assistant"] = {"context": "Card annual fees are waived for me."}
    (cfg.vault_finance / "About Me.md").write_text("---\ntitle: About Me\n---\nRent is paid in EUR.\n")
    p = prompt()
    assert "Card annual fees are waived for me." in p and "Rent is paid in EUR." in p
