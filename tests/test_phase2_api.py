import pytest
from fastapi.testclient import TestClient

from finance.app import main
from finance.app.api import get_cfg
from tests.conftest import add_snapshot, add_tx


@pytest.fixture
def client(cfg, conn):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_cashflow_buckets_and_monthly_series(client, conn):
    add_tx(conn, "checking", "2026-10-01", 5000.0, "ACME PAYROLL", category="income_pay", category_source="rule")
    add_tx(conn, "checking", "2026-10-02", -1000.0, "RENT", category="insurance_car", category_source="user")
    add_tx(conn, "card_everyday", "2026-10-05", -300.0, "REWE", category="groceries", category_source="user")
    add_tx(conn, "card_everyday", "2026-10-06", 50.0, "REWE REFUND", category="groceries", category_source="user")
    add_tx(conn, "card_everyday", "2026-10-07", -40.0, "MYSTERY")
    add_tx(conn, "checking", "2026-10-03", -625.0, "ROBINHOOD", category="investing_roth_ira", category_source="rule", is_transfer=1)
    add_tx(conn, "checking", "2026-11-01", 5000.0, "ACME PAYROLL", category="income_pay", category_source="rule")
    cf = client.get("/api/cashflow", params={"start": "2026-10-01", "end": "2026-10-31"}).json()
    assert cf["income_usd"] == 5000.0
    assert cf["buckets"] == {"Bills": 1000.0, "Spending": 290.0, "Savings & investing": 625.0}  # 250 groceries + 40 uncategorized
    assert cf["left_over_usd"] == 5000 - 1000 - 290 - 625
    groceries = next(c for c in cf["categories"] if c["id"] == "groceries")
    assert groceries["usd"] == 250.0  # refund netted
    oct_ = cf["months"][0]
    assert (oct_["month"], oct_["net_usd"]) == ("2026-10", 3085.0)
    assert oct_["savings_rate"] == round((625 + 3085) / 5000, 4)


def test_trends_only_expense_categories(client, conn):
    add_tx(conn, "card_everyday", "2026-09-05", -100.0, "REWE", category="groceries", category_source="user")
    add_tx(conn, "card_everyday", "2026-10-05", -150.0, "REWE", category="groceries", category_source="user")
    add_tx(conn, "checking", "2026-10-01", 5000.0, "ACME PAYROLL", category="income_pay", category_source="rule")
    t = client.get("/api/trends", params={"start": "2026-09", "end": "2026-10"}).json()
    assert t["months"] == ["2026-09", "2026-10"]
    assert t["series"] == [{"id": "groceries", "values": [100.0, 150.0]}]


def test_net_worth_rebuilds_history_from_transactions(client, conn):
    # checking: 10 txns from Aug so the history starts at Aug 31; snapshot on Nov 5
    for d in range(10):
        add_tx(conn, "checking", f"2026-08-{10 + d:02d}", -10.0, f"SHOP {d}")
    add_tx(conn, "checking", "2026-10-15", 1000.0, "ACME PAYROLL")
    add_snapshot(conn, "checking", "2026-11-05", 5000.0)
    add_snapshot(conn, "card_everyday", "2026-11-05", -800.0)
    add_tx(conn, "card_everyday", "2026-10-20", -200.0, "REWE")
    add_snapshot(conn, "brokerage", "2026-11-05", 10000.0)
    conn.execute("INSERT INTO investment_transactions (account_id, date, type, amount_usd, source, external_id) "
                 "VALUES ('brokerage','2026-10-30','contribution',2000,'test','c1')")
    conn.commit()
    nw = client.get("/api/net-worth").json()
    assert nw["estimated_from"] == "2026-08-31"
    pts = {p["date"]: p for p in nw["points"]}
    sep = pts["2026-09-30"]
    assert sep["estimated"] and sep["approximate"]
    assert sep["assets_usd"] == 4000.0 + 8000.0  # checking before the 1000 deposit, brokerage before the 2000 deposit
    assert sep["liabilities_usd"] == -600.0  # card before the 200 charge
    real = pts["2026-11-05"]
    assert not real["estimated"] and real["net_worth_usd"] == 5000 - 800 + 10000
    assert nw["accounts"][0]["id"] == "brokerage"


def test_net_worth_empty_without_snapshots(client):
    assert client.get("/api/net-worth").json() == {"points": [], "accounts": [], "estimated_from": None}


def test_euro_bill_within_two_percent_is_not_over_plan(conn, schema):
    from datetime import date

    from finance.planner import month as month_plan
    from finance.planner.home import left_to_spend
    from tests.conftest import add_fx

    add_fx(conn, "2026-11", 1.10)  # rent plan EUR 1500 -> $1650
    add_tx(conn, "wise_eur", "2026-11-01", -1500.0, "RENT", currency="EUR", usd=-1680.0, category="housing_rent", category_source="user")
    add_tx(conn, "card_everyday", "2026-11-03", -60.0, "GIFT SHOP", category="gifts", category_source="user")  # gifts plan $50
    over = [o["id"] for o in left_to_spend(month_plan.build(conn, schema, "2026-11", today=date(2026, 11, 10))).over_plan]
    assert over == ["gifts"]  # rent is 1.8% over its converted plan: rate and fee, not overspending
