"""Accounts page API: states a user can act on, and one-step account setup that edits the note safely."""

import pytest
from fastapi.testclient import TestClient

from finance import accounts
from finance.vault import load_budget_schema


@pytest.fixture
def client(cfg, conn, monkeypatch):
    from finance.app import main
    from finance.app.api import get_cfg
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def _bank(conn, inst, status="ok", err=None):
    conn.execute("INSERT INTO plaid_items (item_id,institution,token_env_key,products,status,last_error) VALUES (?,?,?,'[\"transactions\"]',?,?)",
                 (f"i-{inst}", inst, f"PLAID_TOKEN_{inst.upper()}", status, err))
    conn.execute("INSERT INTO accounts (id,institution,name,type,currency,plaid_item_id,plaid_account_id) VALUES (?,?,?,'checking','USD',?,?)",
                 (f"plaid:{inst}", inst, "Personal Profile", f"i-{inst}", inst))
    conn.commit()


def test_states(client, cfg, conn):
    for inst, status, err in [("Good", "ok", None), ("Login", "login_required", "x"), ("Lost", "ok", None), ("Dead", "error", "ITEM_NOT_FOUND: x"), ("Flaky", "error", "NETWORK: x")]:
        _bank(conn, inst, status, err)
        if inst != "Lost":
            cfg.env[f"PLAID_TOKEN_{inst.upper()}"] = "access-secret"
    r = client.get("/api/connections")
    assert {b["institution"]: b["state"] for b in r.json()["banks"] if b["item_id"]} == {"Good": "ok", "Login": "reconnect", "Lost": "relink", "Dead": "relink", "Flaky": "error"}
    assert "access-secret" not in r.text and "TOKEN" not in r.text
    assert client.post("/api/connections/reconnected", json={"item_id": "i-Login"}).status_code == 200
    assert client.post("/api/connections/reconnected", json={"item_id": "nope"}).status_code == 404
    assert client.post("/api/connections/link-token", json={"item_id": "nope"}).status_code == 404
    assert client.post("/api/connections/link-token", json={"item_id": "i-Lost"}).status_code == 409


def test_setup_adds_one_line_to_the_note_and_maps(client, cfg, conn):
    _bank(conn, "Venmo")
    before = cfg.budget_schema_path.read_text()
    a = next(b for b in client.get("/api/connections").json()["banks"] if b["institution"] == "Venmo")["accounts"][0]
    assert a["suggested"] == {"role": "p2p", "id": "venmo", "existing": None}
    r = client.post("/api/accounts/setup", json={"account_id": a["id"], "new_id": "venmo", "role": "p2p"})
    assert r.status_code == 200, r.text
    after = cfg.budget_schema_path.read_text()
    added = [l for l in after.splitlines() if l not in before.splitlines()]
    assert added == ['  - {id: venmo, institution: "Venmo", role: p2p, currency: USD}']
    assert after.replace(added[0] + "\n", "") == before
    assert load_budget_schema(cfg.budget_schema_path).account("venmo").role == "p2p"
    assert conn.execute("SELECT role FROM accounts WHERE id='venmo'").fetchone()[0] == "p2p"
    assert client.post("/api/accounts/setup", json={"account_id": a["id"], "new_id": "venmo2", "role": "p2p"}).status_code == 422


@pytest.mark.parametrize("new_id,role", [("Bad Name", "p2p"), ("card_travel", "p2p"), ("venmo", "hub"), ("x: }", "p2p")])
def test_setup_rejects_bad_input_and_leaves_the_note(client, cfg, conn, new_id, role):
    _bank(conn, "Venmo")
    before = cfg.budget_schema_path.read_text()
    r = client.post("/api/accounts/setup", json={"account_id": "plaid:Venmo", "new_id": new_id, "role": role})
    assert r.status_code == 422 and cfg.budget_schema_path.read_text() == before
    assert not list(cfg.budget_schema_path.parent.glob(".*tmp*"))


def test_add_works_on_a_note_obsidian_reformatted(cfg):
    p = cfg.budget_schema_path
    text = p.read_text()
    i = text.index("accounts:")
    block = 'accounts:\n  - id: checking\n    institution: Example Bank\n    role: hub\n    currency: USD\n'
    end = text.index("waterfall:", i)
    keep = "".join(l + "\n" for l in text[i:end].splitlines()[2:])
    p.write_text(text[:i] + block + keep + text[end:])
    accounts.add_to_schema(p, "venmo", "Venmo", "p2p", "USD")
    s = load_budget_schema(p)
    assert s.account_ids[-1] == "venmo" and s.account("checking").role == "hub"


def test_account_the_plan_already_lists_is_matched_without_touching_the_note(client, cfg, conn):
    """A new setup: the note lists `checking`, nothing is matched yet, and the hub can only come from the note."""
    conn.execute("DELETE FROM accounts")
    _bank(conn, "Example Bank")
    before = cfg.budget_schema_path.read_text()
    r = client.get("/api/connections").json()
    assert {"id": "checking", "institution": "Example Bank", "role": "hub"} in r["open_accounts"]
    a = r["banks"][0]["accounts"][0]
    assert a["suggested"]["existing"] == "checking"
    assert client.post("/api/accounts/setup", json={"account_id": a["id"], "new_id": "checking", "role": "hub"}).status_code == 200
    assert cfg.budget_schema_path.read_text() == before
    assert conn.execute("SELECT role, plaid_account_id FROM accounts WHERE id='checking'").fetchone()[:] == ("hub", "Example Bank")
    assert "checking" not in [o["id"] for o in client.get("/api/connections").json()["open_accounts"]]


def test_providers_are_listed_and_their_accounts_can_be_set_up(client, cfg, conn):
    from finance import providers
    from finance.providers import sync as provider_sync

    cfg.raw["providers"] = {"neo": {"module": "tests.fake_provider:FakeProvider"}}
    provider_sync.sync(conn, providers.get(cfg, "neo"), schema_ids={"wise_eur"})
    neo = lambda: next(b for b in client.get("/api/connections").json()["banks"] if b["item_id"] is None)  # noqa: E731
    b = neo()
    assert (b["institution"], b["state"]) == ("Fake Neobank", "ok") and b["last_synced"]
    assert {a["id"]: a["ready"] for a in b["accounts"]} == {"wise_eur": True, "neo:acc-x": False}
    r = client.post("/api/accounts/setup", json={"account_id": "neo:acc-x", "new_id": "neo_broker", "role": "brokerage"})
    assert r.status_code == 200, r.text
    assert all(a["ready"] for a in neo()["accounts"])
    conn.execute("INSERT INTO sync_runs (source, started, finished, error) VALUES ('provider:neo','2999-01-01','2999-01-01','down')")
    conn.commit()
    assert (neo()["state"], neo()["error"]) == ("error", "down")


def test_old_server_rendered_routes_are_gone(client):
    assert client.post("/link/exchange", data={"public_token": "x", "institution": "Bank"}).status_code == 405
    assert client.get("/accounts").status_code == 200  # a page of the React app
