from datetime import date

import pytest
import yaml
from fastapi.testclient import TestClient

from finance.app import main
from finance.app.api import get_cfg
from finance.cards import Benefit, load_cards, summary, window
from tests.conftest import add_snapshot, add_tx

TODAY = date(2026, 12, 7)


def write_card(cfg, filename, **fm):
    d = cfg.vault_finance / "Cards"
    d.mkdir(exist_ok=True)
    (d / f"{filename}.md").write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# " + filename + "\n")


@pytest.fixture
def plat(cfg):
    write_card(cfg, "Travel Card", account="card_travel", name="Travel Card", annual_fee=550, anniversary="2024-11", benefits=[
        {"id": "digital", "name": "Digital entertainment", "amount": 25, "period": "monthly", "match": ["Digital Entertainment Credit"]},
        {"id": "ride", "name": "Rideshare cash", "amount": 15, "period": "monthly", "amounts": {12: 35}},
        {"id": "shop", "name": "Retail partner", "amount": 75, "period": "quarterly", "match": "Retail Partner Credit"},
        {"id": "hotel", "name": "Hotel", "amount": 300, "period": "semiannual", "match": ["Hotel Credit"]},
        {"id": "ge", "name": "Global Entry", "amount": 120, "period": "every_4_years", "match": ["Global Entry"]},
        {"id": "travel", "name": "Travel", "amount": 300, "period": "cardmember_year", "match": ["TRAVEL CREDIT"]},
        {"id": "promo26", "name": "Promo hotel 2026", "amount": 250, "period": "one_time", "expires": "2026-12-31", "verify": True},
    ])
    return load_cards(cfg.vault_finance / "Cards")


def test_windows():
    b = lambda p, **k: Benefit(id="x", name="x", amount=1, period=p, **k)  # noqa: E731
    assert window(b("monthly"), TODAY, None) == (date(2026, 12, 1), date(2026, 12, 31))
    assert window(b("quarterly"), TODAY, None) == (date(2026, 10, 1), date(2026, 12, 31))
    assert window(b("semiannual"), date(2026, 3, 1), None) == (date(2026, 1, 1), date(2026, 6, 30))
    assert window(b("cardmember_year"), TODAY, "2025-07") == (date(2026, 7, 1), date(2027, 6, 30))
    assert window(b("cardmember_year"), date(2026, 3, 1), "2025-07") == (date(2025, 7, 1), date(2026, 6, 30))
    assert window(b("one_time", expires="2026-12-31"), TODAY, None) == (date(2026, 1, 1), date(2026, 12, 31))
    assert window(b("one_time", expires="2026-06-30"), TODAY, None) is None


def test_usage_from_statement_credits_and_manual(conn, plat):
    add_tx(conn, "card_travel", "2026-12-02", 25.0, "Digital Entertainment Credit")
    add_tx(conn, "card_travel", "2026-11-05", 75.0, "Retail Partner Credit")
    add_tx(conn, "card_travel", "2026-07-22", 120.0, "Global Entry or TSA Precheck Credit")
    conn.execute("INSERT INTO benefit_usage (account_id, benefit_id, period_start, amount_usd) VALUES ('card_travel','ride','2026-12-01',15)")
    conn.commit()
    s = summary(conn, plat, TODAY)
    b = {x["id"]: x for x in s["cards"][0]["benefits"]}
    assert (b["digital"]["used"], b["digital"]["remaining"], b["digital"]["days_left"]) == (25.0, 0.0, 24)
    assert (b["ride"]["amount"], b["ride"]["used"], b["ride"]["remaining"]) == (35.0, 15.0, 20.0)  # December bonus
    assert b["shop"]["remaining"] == 0.0 and b["hotel"]["remaining"] == 300.0
    assert b["ge"]["remaining"] == 0.0 and b["ge"]["available_again"].startswith("2030-07")
    # alerts: unused credits whose period ends within 14 days
    soon = {a["id"] for a in s["alerts"]}
    assert soon == set()  # Dec 31 is 24 days away
    s2 = summary(conn, plat, date(2026, 12, 20))
    assert {"ride", "hotel", "promo26"} <= {a["id"] for a in s2["alerts"]}
    assert s["cards"][0]["credits_ytd"] == 25 + 75 + 120 + 15


def test_card_without_note_still_shows(conn, plat):
    add_snapshot(conn, "card_dining", "2026-12-06", -1200.0)
    add_tx(conn, "card_dining", "2026-12-03", -40.0, "GROCER")
    s = summary(conn, plat, TODAY, credit_accounts=["card_travel", "card_dining"])
    other = next(c for c in s["cards"] if c["account_id"] == "card_dining")
    assert other["has_catalog"] is False and other["balance"] == 1200.0 and other["spend_month"] == 40.0


@pytest.fixture
def client(cfg, conn, plat):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_offers_api_and_progress(client, conn):
    r = client.post("/api/cards/offers", json={"account_id": "card_everyday", "merchant": "Example Store", "description": "Spend $100, get $20",
                                               "spend_min": 100, "reward_usd": 20, "expires": "2099-01-31"})
    oid = r.json()["id"]
    conn.execute("UPDATE card_offers SET added='2026-11-01' WHERE id=?", (oid,)); conn.commit()
    add_tx(conn, "card_everyday", "2026-11-10", -120.0, "EXAMPLE STORE.COM")
    add_tx(conn, "card_everyday", "2026-10-10", -500.0, "EXAMPLE STORE.COM")  # before the offer was added
    o = next(x for x in client.get("/api/cards").json()["offers"] if x["id"] == oid)
    assert (o["spent_usd"], o["met"], o["status"]) == (120.0, True, "active")
    assert client.patch(f"/api/cards/offers/{oid}", json={"status": "done"}).json()["updated"] == 1
    assert client.patch(f"/api/cards/offers/{oid}", json={"status": "bogus"}).status_code == 422
    assert client.post("/api/cards/offers", json={"account_id": "nope", "merchant": "X"}).status_code == 422
    assert client.delete(f"/api/cards/offers/{oid}").json()["removed"] == 1


def test_manual_usage_api(client):
    assert client.post("/api/cards/usage", json={"account_id": "card_travel", "benefit_id": "ride", "amount_usd": 15}).status_code == 200
    card = next(c for c in client.get("/api/cards").json()["cards"] if c["account_id"] == "card_travel")
    assert next(b for b in card["benefits"] if b["id"] == "ride")["used"] == 15
    assert client.delete("/api/cards/usage", params={"account_id": "card_travel", "benefit_id": "ride"}).json()["removed"] == 1
    assert client.post("/api/cards/usage", json={"account_id": "card_travel", "benefit_id": "nope", "amount_usd": 1}).status_code == 404
