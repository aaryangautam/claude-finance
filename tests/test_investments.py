import pytest
from fastapi.testclient import TestClient

from finance.app import main
from finance.app.api import get_cfg
from finance.planner.investments import asset_class


@pytest.fixture
def client(cfg, conn):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def _hold(conn, date, account, ticker, name, qty, price):
    conn.execute("INSERT INTO holdings_snapshots (account_id, date, ticker, name, quantity, price, value_usd) VALUES (?,?,?,?,?,?,?)",
                 (account, date, ticker, name, qty, price, qty * price))


def _inv(conn, date, account, typ, amount, ext):
    conn.execute("INSERT INTO investment_transactions (account_id, date, type, amount_usd, source, external_id) VALUES (?,?,?,?,?,?)",
                 (account, date, typ, amount, "test", ext))


def test_asset_classes():
    assert asset_class("CUR:USD", "U S Dollar", "roth_ira") == "Cash"
    assert asset_class("VTI", "Vanguard Index Funds - Vanguard Total Stock Market ETF", "roth_ira") == "Funds & ETFs"
    assert asset_class("NVDA", "NVIDIA Corp", "brokerage") == "Individual stocks"
    assert asset_class("ADA", "Cardano", "crypto") == "Crypto"


def test_investments_summary(client, conn):
    _hold(conn, "2026-11-05", "roth_ira", "VTI", "Vanguard Total Stock Market ETF", 10, 300)
    _hold(conn, "2026-12-06", "roth_ira", "VTI", "Vanguard Total Stock Market ETF", 10, 360)
    _hold(conn, "2026-12-06", "roth_ira", "CUR:USD", "U S Dollar", 400, 1)
    _hold(conn, "2026-12-06", "brokerage", "NVDA", "NVIDIA Corp", 5, 140)
    _inv(conn, "2026-10-07", "roth_ira", "contribution", 625, "a")
    _inv(conn, "2026-11-07", "roth_ira", "contribution", 625, "b")
    _inv(conn, "2026-11-10", "brokerage", "withdrawal", -200, "c")
    _inv(conn, "2026-11-20", "roth_ira", "dividend", 4.5, "d")
    conn.commit()
    s = client.get("/api/investments").json()
    assert s["as_of"] == "2026-12-06" and s["total_usd"] == 3600 + 400 + 700
    assert [h["ticker"] for h in s["holdings"]] == ["VTI", "NVDA", "CUR:USD"]
    assert {c["name"]: c["value_usd"] for c in s["classes"]} == {"Funds & ETFs": 3600, "Individual stocks": 700, "Cash": 400}
    roth = next(a for a in s["accounts"] if a["id"] == "roth_ira")
    assert (roth["value_usd"], roth["cash_usd"]) == (4000, 400)
    nov = next(m for m in s["months"] if m["month"] == "2026-11")
    assert (nov["deposits_usd"], nov["withdrawals_usd"], nov["dividends_usd"], nov["net_deposits_cum_usd"]) == (625, 200, 4.5, 1050)
    assert s["dividends_12m_usd"] == 4.5 and s["deposits_12m_usd"] == 1050
    assert s["largest"] == {"ticker": "VTI", "share": round(3600 / 4700, 4)}
    assert [v["date"] for v in s["values"]] == ["2026-11-05", "2026-12-06"]


def test_investments_empty(client):
    s = client.get("/api/investments").json()
    assert s["holdings"] == [] and s["total_usd"] == 0 and s["largest"] is None
