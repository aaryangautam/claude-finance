import sqlite3
from datetime import date

import pytest
import yaml
from fastapi.testclient import TestClient

from finance import assets
from finance.app import main
from finance.app.api import get_cfg
from finance.mcp_server import run_query
from finance.planner import retirement as R
from tests.conftest import add_fx, add_snapshot

TODAY = date(2031, 12, 7)


def write_plan(cfg, **over):
    fm = dict(birth_year=2004, retirement_age=50, life_expectancy=90, annual_spending=60000, real_return=0.05,
              real_return_retired=0.04, volatility=0.15, withdrawal_rate=0.04,
              accounts=[
                  {"id": "roth_401k", "source": "manual:roth_401k", "tax": "roth", "monthly": 300, "until_age": 42},
                  {"id": "roth_ira", "source": "roth_ira", "tax": "roth", "monthly_category": "investing_roth_ira"},
                  {"id": "brokerage", "source": "brokerage", "tax": "taxable", "monthly": 500},
              ],
              income=[{"name": "Service pension", "type": "military_pension", "years_of_service": 20, "separation_age": 42,
                       "high3_monthly": 8000, "multiplier": 0.02}])
    fm.update(over)
    (cfg.vault_finance / R.NOTE).write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n")


def robinhood(conn):
    add_snapshot(conn, "roth_ira", "2026-12-01", 15000)
    add_snapshot(conn, "brokerage", "2026-12-01", 10000)


@pytest.fixture
def client(cfg, conn):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


# --- manual assets ------------------------------------------------------------------------------------------

def test_manual_assets_in_net_worth(conn):
    add_snapshot(conn, "checking", "2026-11-01", 1000)
    add_snapshot(conn, "checking", "2026-12-01", 1200)
    assets.add(conn, "Car", "vehicle", 20000, on="2026-11-15")
    assets.add(conn, "Family loan", "loan", 3000, on="2026-11-15")
    assert assets.value_on(conn, "2026-11-01") == {}
    assert assets.value_on(conn, "2026-12-01") == {"car": 20000, "family_loan": -3000}
    from finance.planner.networth import history
    nw = history(conn, {"checking": "hub"})
    first, last = nw["points"][0], nw["points"][-1]
    assert first["net_worth_usd"] == 1000  # car valued after this date
    assert last["assets_usd"] == 21200 and last["liabilities_usd"] == -3000
    assert {a["id"] for a in nw["accounts"]} >= {"manual:car", "manual:family_loan"}


def test_asset_value_history_and_errors(conn):
    assets.add(conn, "Roth 401k", "retirement", 10000, asset_id="roth_401k", on="2026-10-01")
    assets.set_value(conn, "roth_401k", 11000, on="2026-12-01")
    a = assets.listing(conn)[0]
    assert a["balance_usd"] == 11000 and len(a["history"]) == 2
    with pytest.raises(assets.AssetError):
        assets.add(conn, "Roth 401k", "retirement", 1, asset_id="roth_401k")
    robinhood(conn)
    with pytest.raises(assets.AssetError):
        assets.add(conn, "Boat", "yacht", 1)
    with pytest.raises(assets.AssetError):
        assets.set_value(conn, "nope", 1)


def test_eur_asset_converts(conn):
    add_fx(conn, "2026-12", 1.10)
    assets.add(conn, "Bike", "vehicle", 1000, currency="EUR", on="2026-12-05")
    assert assets.listing(conn)[0]["balance_usd"] == pytest.approx(1100)


def test_assets_api(client):
    r = client.post("/api/assets", json={"name": "Car", "kind": "vehicle", "value": 15000})
    assert r.status_code == 200 and r.json()["id"] == "car"
    assert client.post("/api/assets/car/value", json={"value": 14000}).status_code == 200
    assert client.get("/api/assets").json()["assets"][0]["balance_usd"] == 14000
    assert client.post("/api/assets", json={"name": "Car", "kind": "vehicle", "value": 1}).status_code == 422
    assert client.patch("/api/assets/car", json={"archived": True}).json() == {"updated": 1}
    assert client.get("/api/assets").json()["assets"] == []


# --- retirement ---------------------------------------------------------------------------------------------

def test_missing_fields_reported(cfg, conn, schema):
    write_plan(cfg, birth_year=None)
    plan = R.load(cfg.vault_finance / R.NOTE, conn, schema)
    out = R.project(plan, today=TODAY)
    assert not out["ready"]
    assert "birth_year" in out["missing"]
    assert any("roth_401k" in m for m in out["missing"])  # no manual asset yet


def test_projection(cfg, conn, schema):
    write_plan(cfg)
    assets.add(conn, "Roth 401k", "retirement", 20000, asset_id="roth_401k")
    robinhood(conn)
    plan = R.load(cfg.vault_finance / R.NOTE, conn, schema)
    out = R.project(plan, today=TODAY)
    assert out["ready"] and out["age"] == 27
    assert out["today_total"] == 45000
    # pension: 2% x 20 years x 8000 = 3200/mo from 42
    assert out["incomes"][0]["monthly"] == 3200
    assert out["guaranteed_at_retirement"] == 38400
    assert out["need_from_savings"] == 60000 - 38400
    assert out["fi_number"] == pytest.approx(21600 / 0.04)
    # 401k contributions stop at 42 (until_age): balance at 45 only grows by return
    y = {r["age"]: r for r in out["years"]}
    assert y[44]["balances"]["roth_401k"] == pytest.approx(y[43]["balances"]["roth_401k"] * 1.05, rel=1e-6)
    assert y[41]["balances"]["roth_401k"] == pytest.approx(y[40]["balances"]["roth_401k"] * 1.05 + 3600, rel=1e-6)
    assert 0 <= out["success_rate"] <= 1 and len(out["band"]) == 90 - 27 + 1
    assert out["contributions"]["by_tax"] == {"roth": 300 + 583, "taxable": 500}


def test_no_pension_before_20_years(cfg, conn, schema):
    write_plan(cfg, income=[{"name": "Service pension", "type": "military_pension", "years_of_service": 8, "separation_age": 30, "high3_monthly": 6000}])
    assets.add(conn, "Roth 401k", "retirement", 1, asset_id="roth_401k")
    robinhood(conn)
    out = R.project(R.load(cfg.vault_finance / R.NOTE, conn, schema), today=TODAY)
    assert out["incomes"][0]["monthly"] == 0 and out["guaranteed_at_retirement"] == 0


def test_gap_and_what_if(cfg, conn, schema):
    write_plan(cfg, annual_spending=200000, income=[])
    assets.add(conn, "Roth 401k", "retirement", 0, asset_id="roth_401k")
    robinhood(conn)
    plan = R.load(cfg.vault_finance / R.NOTE, conn, schema)
    out = R.project(plan, today=TODAY)
    assert out["funded_pct"] < 1 and out["extra_monthly_needed"] > 0
    closed = R.project(plan, today=TODAY, extra_monthly=out["extra_monthly_needed"] + 1)
    assert closed["at_retirement"] >= closed["fi_number"] - 1
    with pytest.raises(R.RetirementError):
        R.project(plan, today=TODAY, retirement_age=20)


def test_retirement_api(cfg, conn, client):
    write_plan(cfg)
    robinhood(conn)
    r = client.get("/api/retirement")
    assert r.status_code == 200 and r.json()["ready"] is False  # roth_401k not entered yet
    client.post("/api/assets", json={"name": "Roth 401k", "kind": "retirement", "value": 5000})
    j = client.get("/api/retirement?retirement_age=55&extra_monthly=100").json()
    assert j["ready"] and j["retirement_age"] == 55 and j["extra_monthly"] == 100
    assert "allocation" in j


# --- MCP read-only SQL --------------------------------------------------------------------------------------

def test_mcp_query_is_read_only(cfg, conn):
    assets.add(conn, "Car", "vehicle", 1)
    ok = run_query(cfg.db_path, "SELECT id, name FROM manual_assets")
    assert ok["columns"] == ["id", "name"] and ok["rows"] == [["car", "Car"]]
    for bad in ("DELETE FROM manual_assets", "UPDATE manual_assets SET name='x'", "SELECT 1; DROP TABLE accounts",
                "ATTACH DATABASE ':memory:' AS x", "PRAGMA journal_mode=DELETE",
                "WITH x AS (SELECT 1) INSERT INTO manual_assets (id, name, kind) SELECT 'a','b','c' FROM x"):
        with pytest.raises((sqlite3.DatabaseError, ValueError)):
            run_query(cfg.db_path, bad)
    assert conn.execute("SELECT COUNT(*) FROM manual_assets").fetchone()[0] == 1


def test_mcp_row_cap(cfg, conn):
    out = run_query(cfg.db_path, "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i < 1000) SELECT i FROM n", limit=10)
    assert len(out["rows"]) == 10 and out["truncated"]


def test_pay_schedule_401k_gap_and_reserve_pension(cfg, conn, schema):
    write_plan(cfg, birth_year=2006, retirement_age=50, annual_spending=120000, life_expectancy=90,
               accounts=[
                   {"id": "roth_401k", "source": "manual:roth_401k", "tax": "roth", "until_age": 32,
                    "schedule": [{"from_age": 25, "monthly": 250.0}, {"from_age": 27, "monthly": 350.0}]},
                   {"id": "k401", "name": "Next job 401k", "tax": "traditional", "balance": 0, "from_age": 32, "solve": True},
               ],
               income=[{"name": "Reserve pension", "type": "reserve_pension", "include": False, "active_years": 10,
                        "reserve_years": 10, "points_per_reserve_year": 75, "high3_monthly": 8000.0, "start_age": 60}])
    assets.add(conn, "Roth 401k", "retirement", 5000, asset_id="roth_401k")
    plan = R.load(cfg.vault_finance / R.NOTE, conn, schema)
    out = R.project(plan, today=TODAY)
    assert out["age"] == 25
    y = {r["age"]: r for r in out["years"]}
    assert y[25]["balances"]["roth_401k"] == pytest.approx(5000 * 1.05 + 250.0 * 12)
    assert y[27]["balances"]["roth_401k"] == pytest.approx(y[26]["balances"]["roth_401k"] * 1.05 + 350.0 * 12)
    assert y[32]["balances"]["roth_401k"] == pytest.approx(y[31]["balances"]["roth_401k"] * 1.05)  # stops at 32
    assert y[31]["balances"]["k401"] == 0
    # reserve pension listed but not counted unless asked: 10*365 + 10*75 = 4400 points -> 2% x 12.22 x 8000.00
    rp = out["incomes"][0]
    assert rp["optional"] and not rp["counted"] and rp["monthly"] == pytest.approx(0.02 * 4400 / 360 * 8000.0, abs=0.01)
    assert out["guaranteed_at_retirement"] == 0
    assert out["extra_from_age"] == 32 and out["extra_account"] == "Next job 401k"
    # saving exactly the solved amount from 32 reaches the target at 50
    fixed = R.project(plan, today=TODAY, extra_monthly=out["extra_monthly_needed"])
    assert fixed["at_retirement"] == pytest.approx(fixed["fi_number"], rel=1e-6)
    assert fixed["years"][31 - 25]["balances"]["k401"] == 0  # extra starts at 32, not now
    with_reserve = R.project(plan, today=TODAY, include_optional=True, extra_monthly=out["extra_monthly_needed"])
    assert with_reserve["incomes"][0]["counted"]
    assert with_reserve["years"][-1]["total"] > fixed["years"][-1]["total"]
