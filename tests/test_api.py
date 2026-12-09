from datetime import date

import pytest
from fastapi.testclient import TestClient

from finance.app import main
from finance.app.api import get_cfg
from finance.planner import month as month_plan
from finance.planner.home import left_to_spend
from tests.conftest import add_fx, add_tx


@pytest.fixture
def client(cfg, conn):
    main.app.dependency_overrides[get_cfg] = lambda: cfg
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_meta_lists_schema_categories_and_mapped_accounts(client):
    m = client.get("/api/meta").json()
    assert "groceries" in [c["id"] for c in m["categories"]]
    assert "checking" in [a["id"] for a in m["accounts"]]
    assert m["review_count"] == 0 and "stale" in m["sync"]


def test_transactions_filters_sort_and_totals(client, conn):
    add_tx(conn, "card_everyday", "2026-11-03", -42.10, "REWE BERLIN", category="groceries", category_source="user")
    add_tx(conn, "card_everyday", "2026-11-05", -18.00, "LIDL", category="groceries", category_source="user")
    add_tx(conn, "card_dining", "2026-10-20", -60.00, "ITALIAN PLACE", category="dining", category_source="user")
    add_tx(conn, "checking", "2026-11-04", -500.00, "CHASE AUTOPAY", is_transfer=1)
    r = client.get("/api/transactions", params={"category": "groceries", "start": "2026-11-01"}).json()
    assert r["total"] == 2 and r["out_usd"] == 60.10
    assert [x["merchant_raw"] for x in r["rows"]] == ["LIDL", "REWE BERLIN"]  # newest first
    assert client.get("/api/transactions").json()["total"] == 3  # transfers hidden by default
    assert client.get("/api/transactions", params={"transfers": True}).json()["total"] == 4
    assert client.get("/api/transactions", params={"q": "ital"}).json()["rows"][0]["category"] == "dining"
    asc = client.get("/api/transactions", params={"sort": "amount", "desc": False}).json()["rows"]
    assert asc[0]["amount_usd"] == -60.00


def test_review_view_and_edit_scopes(client, conn):
    a = add_tx(conn, "card_everyday", "2026-11-03", -12.0, "MYSTERY SHOP")
    b = add_tx(conn, "card_everyday", "2026-11-09", -8.0, "MYSTERY SHOP")
    z = add_tx(conn, "checking", "2026-11-02", -40.0, "Zelle: Sam Lee")
    conn.execute("UPDATE transactions SET merchant_norm='Mystery Shop' WHERE id IN (?,?)", (a, b)); conn.commit()
    assert client.get("/api/transactions", params={"review": True}).json()["total"] == 3
    # merchant scope: one click categorizes every Mystery Shop row
    r = client.patch(f"/api/transactions/{a}", json={"category": "gifts", "scope": "merchant"}).json()
    assert r["changed"] == 2 and r["row"]["category"] == "gifts"
    # Zelle stays per transaction even when asked for merchant scope
    client.patch(f"/api/transactions/{z}", json={"category": "dining", "scope": "merchant"})
    assert conn.execute("SELECT COUNT(*) FROM merchant_map WHERE merchant_norm LIKE 'Zelle%'").fetchone()[0] == 0
    assert client.get("/api/transactions", params={"review": True}).json()["total"] == 0
    # note and transfer
    client.patch(f"/api/transactions/{b}", json={"note": "birthday card"})
    assert client.get("/api/transactions", params={"q": "birthday"}).json()["total"] == 1
    client.patch(f"/api/transactions/{b}", json={"transfer": True})
    assert client.get("/api/transactions", params={"q": "birthday"}).json()["total"] == 0


def test_edit_rejects_bad_input(client, conn):
    t = add_tx(conn, "card_everyday", "2026-11-03", -12.0, "X")
    assert client.patch(f"/api/transactions/{t}", json={"category": "not_a_category"}).status_code == 422
    assert client.patch(f"/api/transactions/{t}", json={"category": "gifts", "scope": "all"}).status_code == 422
    assert client.patch("/api/transactions/999999", json={"note": "x"}).status_code == 404


def test_left_to_spend(conn, schema):
    add_fx(conn, "2026-11", 1.10)
    add_tx(conn, "card_everyday", "2026-11-03", -100.0, "REWE", category="groceries", category_source="user")
    add_tx(conn, "card_everyday", "2026-11-04", -30.0, "MYSTERY")  # uncategorized counts as spent
    plan = month_plan.build(conn, schema, "2026-11", today=date(2026, 11, 10))
    lts = left_to_spend(plan)
    assert lts.spent_usd == 130.0
    assert lts.days_left == 21 and lts.per_day_usd == round(lts.left_usd / 21, 2)
    assert lts.left_usd == round(lts.income_usd - lts.bills_usd - lts.savings_usd - 130.0, 2)


def test_home_reports_plan_error_without_fx(client):
    h = client.get("/api/home", params={"month": "2026-11"}).json()
    assert h["left"] is None and "EUR" in h["plan_error"]


def test_month_plan_endpoint(client, conn):
    from tests.conftest import seed_month

    seed_month(conn, "2026-09")
    p = client.get("/api/month-plan", params={"month": "2026-09"}).json()
    rent = next(l for l in p["lines"] if l["id"] == "housing_rent")
    assert rent["actual_usd"] == 1650.0 and rent["pct_used"] == 100.0
    assert client.get("/api/month-plan", params={"month": "2026-10"}).status_code == 409  # no EUR rate yet


def test_old_pages_redirect_and_app_routes_serve_the_react_build(client):
    assert client.get("/dashboard", follow_redirects=False).headers["location"] == "/"
    assert client.get("/unclear", follow_redirects=False).headers["location"] == "/review"
    for path in ("/", "/transactions", "/review?x=1"):
        r = client.get(path)
        assert r.status_code == 200 and '<div id="root">' in r.text
    assert client.get("/api/nope").status_code == 404


def test_concurrent_first_open_migrates_once(tmp_path):
    import threading

    from finance.db import open_db

    db = tmp_path / "race.db"
    errors = []

    def opener():
        try:
            open_db(db).close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=opener) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    conn = open_db(db)
    assert "note" in [r[1] for r in conn.execute("PRAGMA table_info(transactions)")]


def test_meta_reports_the_build_and_index_is_not_cached(client):
    m = client.get("/api/meta").json()
    assert m["build"] is None or m["build"].startswith("index-")
    r = client.get("/")
    assert r.headers.get("cache-control") == "no-cache"
