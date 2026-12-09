from datetime import date

import pytest
from fastapi.testclient import TestClient

from finance.app import main
from finance.app.api import get_cfg
from finance.planner.recurring import detect, occurrences, project_balance
from tests.conftest import add_snapshot, add_tx

TODAY = date(2026, 12, 6)


@pytest.fixture
def client(cfg, conn):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def _monthly(conn, account, day, amount, merchant, months=("2026-08", "2026-09", "2026-10", "2026-11"), **kw):
    ids = []
    for m in months:
        ids.append(add_tx(conn, account, f"{m}-{day:02d}", amount, merchant, **kw))
    conn.execute("UPDATE transactions SET merchant_norm=merchant_raw WHERE merchant_norm IS NULL")
    conn.commit()
    return ids


def test_detects_monthly_bill_and_twice_monthly_pay(conn):
    _monthly(conn, "card_everyday", 15, -12.99, "Spotify", category="subscriptions", category_source="user")
    for d in ("2026-09-12", "2026-09-29", "2026-10-13", "2026-10-30", "2026-11-12", "2026-11-28"):
        add_tx(conn, "checking", d, 4300.0, "ACME PAYROLL", category="income_pay", category_source="rule")
    add_tx(conn, "card_everyday", "2026-11-02", -40.0, "One Off Shop")
    conn.execute("UPDATE transactions SET merchant_norm=merchant_raw WHERE merchant_norm IS NULL"); conn.commit()
    s = {x.merchant: x for x in detect(conn, TODAY, fixed_categories={"subscriptions"})}
    assert "One Off Shop" not in s
    sp = s["Spotify"]
    assert (sp.kind, sp.cadence, sp.amount_usd, sp.next_date, sp.active) == ("subscription", "monthly", -12.99, "2026-12-15", True)
    pay = s["ACME PAYROLL"]
    assert (pay.kind, pay.cadence) == ("income", "twice a month")


def test_stopped_series_is_inactive_and_irregular_is_ignored(conn):
    _monthly(conn, "card_everyday", 3, -9.99, "Old Gym", months=("2026-01", "2026-02", "2026-03", "2026-04"))
    for d in ("2026-08-01", "2026-08-04", "2026-10-20", "2026-11-30"):
        add_tx(conn, "card_everyday", d, -25.0, "Random Bar")
    conn.execute("UPDATE transactions SET merchant_norm=merchant_raw WHERE merchant_norm IS NULL"); conn.commit()
    s = {x.merchant: x for x in detect(conn, TODAY)}
    assert s["Old Gym"].active is False
    assert "Random Bar" not in s
    assert occurrences(s["Old Gym"], TODAY, date(2027, 2, 1)) == []


def test_transfers_group_by_destination_account(conn):
    # the bank renamed the description halfway; both legs pair with wise_eur, so it's one series
    for m, desc in (("2026-08", "WISE INC"), ("2026-09", "WISE INC"), ("2026-10", "WISE US INC"), ("2026-11", "WISE US INC")):
        a = add_tx(conn, "checking", f"{m}-02", -2700.0, desc, is_transfer=1, transfer_group_id=f"g{m}")
        add_tx(conn, "wise_eur", f"{m}-02", 2400.0, "Topped up", currency="EUR", usd=2700.0, is_transfer=1, transfer_group_id=f"g{m}")
    conn.execute("UPDATE transactions SET merchant_norm=merchant_raw WHERE merchant_norm IS NULL"); conn.commit()
    hub = [x for x in detect(conn, TODAY, accounts=["checking"], include_transfers=True)]
    assert [(x.merchant, x.kind, x.amount_usd) for x in hub] == [("To wise_eur", "transfer", -2700.0)]


def test_balance_projection_from_snapshot_and_series(conn):
    add_snapshot(conn, "checking", "2026-12-01", 5000.0)
    add_tx(conn, "checking", "2026-12-03", -100.0, "Coffee Run")  # posted after the snapshot
    _monthly(conn, "checking", 13, -78.40, "AUTO INSURER")
    _monthly(conn, "checking", 20, 4000.0, "Pay Day")
    p = project_balance(conn, "checking", days=30, today=TODAY)
    assert p["start_balance"] == 4900.0
    assert [(e["date"], e["amount_usd"]) for e in p["events"]] == [("2026-12-13", -78.40), ("2026-12-20", 4000.0)]
    assert p["points"][-1]["balance_usd"] == round(4900 - 78.40 + 4000, 2)
    assert p["low"]["balance_usd"] == 4821.6


def test_reviews_generate_list_and_refuse_overwrite(client, conn, cfg):
    from tests.conftest import add_fx, seed_month

    seed_month(conn, "2026-09")
    add_fx(conn, "2026-10", 1.1)
    add_snapshot(conn, "checking", "2026-09-30", 3000.0)
    add_snapshot(conn, "savings", "2026-09-30", 9000.0)
    r = client.post("/api/reviews", json={"month": "2026-09"})
    assert r.status_code == 200, r.text
    assert client.post("/api/reviews", json={"month": "2026-09"}).status_code == 409
    assert client.post("/api/reviews", json={"month": "2026-09", "force": True}).status_code == 200
    lst = client.get("/api/reviews").json()["reviews"]
    assert [x["month"] for x in lst] == ["2026-09"] and lst[0]["has_commentary"] is False
    one = client.get("/api/reviews/2026-09").json()
    assert "## Commentary" in one["markdown"]
    assert client.get("/api/reviews/2026-13").status_code == 422
    assert client.get("/api/reviews/2026-08").status_code == 404


def test_goals_endpoint(client, conn, goals):
    from tests.conftest import add_fx

    add_fx(conn, "2026-11", 1.10)
    add_fx(conn, "2026-12", 1.10)
    add_snapshot(conn, "checking", "2026-11-30", 3000)
    add_snapshot(conn, "savings", "2026-11-30", 9900)
    g = client.get("/api/goals").json()
    titles = {x["title"]: x for x in g["goals"]}
    assert titles["Emergency Fund"]["current_usd"] == 9900
    assert [w["step"] for w in g["waterfall"]] == [1, 2, 3] and len(g["months"]) == 12


def test_balance_before_first_snapshot_is_rebuilt(conn):
    from finance.planner.common import PlannerError, latest_balance

    add_snapshot(conn, "checking", "2026-11-05", 5000.0)
    add_tx(conn, "checking", "2026-11-02", -300.0, "RENT TOPUP")
    add_tx(conn, "checking", "2026-11-04", 1000.0, "ACME PAYROLL")
    add_tx(conn, "checking", "2026-10-20", -50.0, "BEFORE")  # before the date: not walked back
    assert latest_balance(conn, "checking", "2026-10-31") == (4300.0, "2026-10-31 (rebuilt)")
    assert latest_balance(conn, "checking", "2026-11-30") == (5000.0, "2026-11-05")
    with pytest.raises(PlannerError):
        latest_balance(conn, "savings", "2026-10-31")
