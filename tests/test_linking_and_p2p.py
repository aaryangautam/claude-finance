"""Linking: one item per institution, tokens never overwritten, relinks keep history. Payment apps (role p2p): no double counting."""

import dataclasses
import json
from datetime import date

import pytest

from finance import config as cfgmod
from finance.db import open_db
from finance.ingest import plaid_sync
from finance.linking import LinkError, save_link
from finance.pipeline import categorize
from finance.plaid_client import PlaidError
from finance.vault import Account
from tests.conftest import add_tx


def _acct(aid, name="CHECKING", subtype="checking", typ="depository"):
    return {"account_id": aid, "name": name, "type": typ, "subtype": subtype, "balances": {"iso_currency_code": "USD", "current": 1.0}}


class Bank:
    """Fake Plaid: public token 'p:x' exchanges to access token 'tok-x' for item 'item-x'."""

    def __init__(self, items, pages=None):
        self.items, self.pages, self.removed = items, pages or {}, []

    def exchange_public_token(self, p):
        x = p.split(":")[1]
        return f"tok-{x}", f"item-{x}"

    def item(self, tok):
        x = tok.removeprefix("tok-")
        if x not in self.items:
            raise PlaidError("INVALID_ACCESS_TOKEN", "no")
        ins, name, _ = self.items[x]
        return {"item": {"item_id": f"item-{x}", "institution_id": ins, "institution_name": name, "products": ["transactions"]}}

    def balances(self, tok):
        return self.items[tok.removeprefix("tok-")][2]

    def remove_item(self, tok):
        self.removed.append(tok)

    def transactions_sync(self, tok, cursor):
        empty = dict(accounts=[], added=[], modified=[], removed=[], next_cursor="end", has_more=False)
        return self.pages[tok] if cursor is None else empty


def _env(cfg):
    return cfgmod.load(cfg.root).env


def _tx(tid, amount, name, d, acc, pending=False):
    return {"transaction_id": tid, "account_id": acc, "amount": amount, "date": date.fromisoformat(d), "name": name,
            "merchant_name": None, "iso_currency_code": "USD", "pending": pending}


def _page(acc, txs):
    return dict(accounts=[acc], added=txs, modified=[], removed=[], next_cursor="c1", has_more=False)


def test_second_institution_never_takes_the_first_ones_token(cfg, conn):
    bank = Bank({"u": ("ins_bank", "Example Bank", [_acct("a1")]), "v": ("ins_app", "Venmo - Personal", [_acct("v1", "Personal Profile")])})
    save_link(conn, cfg, bank, "p:u")
    cfg = cfgmod.load(cfg.root)
    assert save_link(conn, cfg, bank, "p:v")["institution"] == "Venmo"
    env = _env(cfg)
    assert (env["PLAID_TOKEN_EXAMPLEBANK"], env["PLAID_TOKEN_VENMO"]) == ("tok-u", "tok-v")
    assert (cfg.root / ".env").stat().st_mode & 0o777 == 0o600


def test_healthy_item_is_not_replaced_and_nothing_stays_locked(cfg, conn):
    bank = Bank({"u": ("ins_bank", "Example Bank", [_acct("a1")]), "w": ("ins_bank", "Example Bank", [_acct("a2")])})
    save_link(conn, cfg, bank, "p:u")
    cfg = cfgmod.load(cfg.root)
    with pytest.raises(LinkError, match="already linked"):
        save_link(conn, cfg, bank, "p:w")
    assert _env(cfg)["PLAID_TOKEN_EXAMPLEBANK"] == "tok-u" and bank.removed == ["tok-w"]
    other = open_db(cfg.db_path)
    other.execute("PRAGMA busy_timeout=100")
    other.execute("BEGIN IMMEDIATE")
    other.rollback()


def test_failure_while_saving_rolls_back_and_releases_the_lock(cfg, conn, monkeypatch):
    bank = Bank({"u": ("ins_bank", "Example Bank", [_acct("a1")])})
    monkeypatch.setattr("finance.linking.write_env_token", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        save_link(conn, cfg, bank, "p:u")
    assert conn.execute("SELECT COUNT(*) FROM plaid_items").fetchone()[0] == 0 and not conn.in_transaction
    assert bank.removed == ["tok-u"]


def test_relink_after_lost_token_keeps_accounts_and_history(cfg, conn):
    old, new = _acct("old1"), _acct("new1")
    bank = Bank({"u": ("ins_bank", "Example Bank", [old])}, {"tok-u": _page(old, [
        _tx("o1", 10.0, "REWE", "2026-10-01", "old1"), _tx("o2", 10.0, "REWE", "2026-10-01", "old1"),
        _tx("o3", 25.0, "SHELL", "2026-10-05", "old1"), _tx("o4", 7.0, "KIOSK", "2026-10-09", "old1", pending=True)])})
    save_link(conn, cfg, bank, "p:u")
    cfg = cfgmod.load(cfg.root)
    item = lambda: conn.execute("SELECT * FROM plaid_items").fetchone()  # noqa: E731
    plaid_sync.sync_item(conn, bank, cfg, item())
    conn.execute("UPDATE transactions SET category='groceries', category_source='user', note='x' WHERE external_id IN ('o1','o3')")
    conn.commit()
    ids = {r[0] for r in conn.execute("SELECT id FROM transactions WHERE pending=0")}

    bank.items = {"n": ("ins_bank", "Example Bank", [new])}
    bank.pages = {"tok-n": _page(new, [
        _tx("n1", 10.0, "REWE", "2026-10-01", "new1"), _tx("n2", 10.0, "REWE", "2026-10-01", "new1"),
        _tx("n3", 25.0, "SHELL", "2026-10-06", "new1"), _tx("n4", 7.5, "KIOSK", "2026-10-10", "new1"),
        _tx("n5", 99.0, "NEW", "2026-11-01", "new1")])}
    assert save_link(conn, cfg, bank, "p:n")["relinked"] is True
    cfg = cfgmod.load(cfg.root)
    assert conn.execute("SELECT COUNT(*) FROM plaid_items").fetchone()[0] == 1
    stats = plaid_sync.sync_item(conn, bank, cfg, item())
    assert stats["relink"] == {"adopted": 3, "new": 2, "old_rows_not_found": 0}
    rows = conn.execute("SELECT * FROM transactions").fetchall()
    assert sorted(r["external_id"] for r in rows) == ["n1", "n2", "n3", "n4", "n5"]
    assert ids <= {r["id"] for r in rows}
    assert sum(r["category"] == "groceries" and r["note"] == "x" for r in rows) == 2
    assert {r["account_id"] for r in rows} == {"plaid:old1"}  # the account row is kept


def test_relink_waits_until_plaid_has_the_history(cfg, conn):
    old, new = _acct("old1"), _acct("new1")
    bank = Bank({"u": ("ins_bank", "Example Bank", [old])}, {"tok-u": _page(old, [_tx("o1", 10.0, "REWE", "2026-10-01", "old1")])})
    save_link(conn, cfg, bank, "p:u")
    plaid_sync.sync_item(conn, bank, cfgmod.load(cfg.root), conn.execute("SELECT * FROM plaid_items").fetchone())
    bank.items, bank.pages = {"n": ("ins_bank", "Example Bank", [new])}, {"tok-n": _page(new, [])}
    save_link(conn, cfgmod.load(cfg.root), bank, "p:n")
    with pytest.raises(PlaidError, match="isn't ready"):
        plaid_sync.sync_item(conn, bank, cfgmod.load(cfg.root), conn.execute("SELECT * FROM plaid_items").fetchone())
    assert conn.execute("SELECT cursor FROM plaid_items").fetchone()[0] is None


def test_missing_token_does_not_stop_other_sources(cfg, conn):
    conn.execute("INSERT INTO plaid_items (item_id,institution,token_env_key,products) VALUES ('i1','AAA','PLAID_TOKEN_AAA','[]'),"
                 "('i2','BBB','PLAID_TOKEN_BBB','[]')")
    conn.commit()
    cfg.env["PLAID_TOKEN_BBB"] = "tok-b"
    bank = Bank({}, {"tok-b": _page(_acct("b1"), [_tx("b", 1.0, "X", "2026-10-01", "b1")])})
    with pytest.raises(RuntimeError, match="AAA"):
        plaid_sync.sync_all(conn, cfg, bank)
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
    assert conn.execute("SELECT status FROM plaid_items WHERE item_id='i1'").fetchone()[0] == "login_required"


# --- Payment apps (p2p) ---------------------------------------------------------------------
@pytest.fixture
def venmo(conn, schema):
    like = schema.account("wise_usd")
    schema.accounts.append(dataclasses.replace(like, id="venmo", institution="Venmo", role="p2p"))
    conn.execute("INSERT INTO accounts (id, institution, name, type, currency, role) VALUES ('venmo','Venmo','Venmo','checking','USD','p2p')")
    conn.commit()
    add_tx(conn, "venmo", "2026-10-01", -1.0, 'Someone "early"')
    return schema


def _row(conn, tid):
    return conn.execute("SELECT * FROM transactions WHERE id=?", (tid,)).fetchone()


def _spend(conn, *ids):
    return conn.execute(f"SELECT ROUND(COALESCE(SUM(spend_usd),0),2) FROM v_spending WHERE id IN ({','.join('?' * len(ids))})", ids).fetchone()[0]


def test_funded_payment_counts_once_on_the_venmo_side(conn, venmo, cfg):
    pay = add_tx(conn, "venmo", "2026-10-12", -20.0, 'Pat "gift"')
    bank = add_tx(conn, "checking", "2026-10-13", -20.0, "VENMO PAYMENT 0000", category="other", category_source="llm", category_confidence=.9)
    categorize.run(conn, venmo, cfg)
    assert (_row(conn, bank)["is_transfer"], _row(conn, bank)["category"]) == (1, None)
    assert (_row(conn, pay)["is_transfer"], _row(conn, pay)["category"]) == (0, None)
    assert _spend(conn, pay, bank) == 20.0


def test_users_category_moves_to_the_payment(conn, venmo, cfg):
    pay = add_tx(conn, "venmo", "2026-10-20", -60.0, 'Robin "Dinner"')
    card = add_tx(conn, "card_travel", "2026-10-20", -60.0, "Amex Send: Add Money", category="dining", category_source="user", category_confidence=1.0)
    for rematch in (False, True, False):
        categorize.run(conn, venmo, cfg, rematch=rematch)
        assert (_row(conn, pay)["category"], _row(conn, card)["is_transfer"]) == ("dining", 1)
        assert _spend(conn, pay, card) == 60.0


def test_unmatched_funding_goes_to_review(conn, venmo, cfg):
    bank = add_tx(conn, "checking", "2026-10-13", -30.0, "VENMO PAYMENT")
    categorize.run(conn, venmo, cfg)
    assert (_row(conn, bank)["is_transfer"], _row(conn, bank)["needs_review"]) == (0, 1)


def test_cash_out_is_never_spending(conn, venmo, cfg):
    a = add_tx(conn, "venmo", "2026-10-25", -400.0, "Standard transfer")
    b = add_tx(conn, "venmo", "2026-10-05", -50.0, "Standard transfer")
    hub = add_tx(conn, "checking", "2026-10-07", 50.0, "VENMO CASHOUT")
    categorize.run(conn, venmo, cfg)
    assert [_row(conn, i)["is_transfer"] for i in (a, b, hub)] == [1, 1, 1]


def test_money_received_is_a_payback_and_never_a_merchant(conn, venmo, cfg):
    got = add_tx(conn, "venmo", "2026-10-28", 75.0, 'Pat "Trip"', plaid_category="TRAVEL/X")
    categorize.run(conn, venmo, cfg)
    r = _row(conn, got)
    assert (r["is_reimbursement"], r["needs_review"], r["category"]) == (1, 1, None)
    assert json.loads((cfg.work_dir / "uncategorized.json").read_text())["merchants"] == []
    assert got in [t["id"] for t in categorize.unclear_transactions(conn, cfg)]


def test_paybacks_from_a_listed_sender_get_their_category(conn, venmo, cfg):
    """The sender rule runs first; only what it doesn't cover waits for a pick."""
    got = add_tx(conn, "venmo", "2026-10-28", 25.0, 'Sam Lee "phone"')
    categorize.run(conn, venmo, cfg)
    r = _row(conn, got)
    assert (r["is_reimbursement"], r["needs_review"], r["category"]) == (1, 0, cfg.reimbursement_category)


def test_nothing_changes_without_a_p2p_account(conn, schema, cfg):
    bank = add_tx(conn, "checking", "2026-10-13", -20.0, "VENMO PAYMENT 0000")
    assert categorize.run(conn, schema, cfg)["matcher"]["p2p"] == 0
    assert (_row(conn, bank)["is_transfer"], _row(conn, bank)["needs_review"]) == (0, 0)


def test_history_ignores_payments_the_app_balance_never_paid_for(conn, venmo, cfg):
    """A payment funded by a bank didn't move the app's own balance, so walking that balance back skips it."""
    from finance.planner import networth
    from tests.conftest import add_snapshot

    add_tx(conn, "venmo", "2026-10-12", -20.0, 'Pat "gift"')
    add_tx(conn, "checking", "2026-10-13", -20.0, "VENMO PAYMENT 0000")
    add_tx(conn, "venmo", "2026-10-15", -5.0, 'Pat "coffee"')  # paid from the balance
    for i in range(10):
        add_tx(conn, "venmo", "2026-09-10", -0.01, f"old {i}")
    categorize.run(conn, venmo, cfg)
    add_snapshot(conn, "venmo", "2026-10-31", 100.0)
    points = {p["date"]: p for p in networth.history(conn, {"venmo": "p2p"})["points"]}
    assert points["2026-09-30"]["assets_usd"] == 106.0  # 100 + 5 + the 1.00 payment on 10-01, without the 20


# --- any other payment app -----------------------------------------------------
def _app(conn, schema, aid, institution):
    schema.accounts.append(dataclasses.replace(schema.account("wise_usd"), id=aid, institution=institution, role="p2p"))
    conn.execute("INSERT INTO accounts (id, institution, name, type, currency, role) VALUES (?,?,?,'checking','USD','p2p')", (aid, institution, institution))
    conn.commit()
    add_tx(conn, aid, "2026-10-01", -1.0, "early")


@pytest.mark.parametrize("institution,line", [("PayPal", "PAYPAL *EXAMPLESHOP"), ("Cash App (US)", "CASH APP*SAM"),
                                              ("Pocket Pay - Personal", "POCKETPAY INST XFER")])
def test_new_app_needs_no_setup(conn, schema, cfg, institution, line):
    _app(conn, schema, "newapp", institution)
    pay = add_tx(conn, "newapp", "2026-11-10", -42.5, "Concert tickets")
    card = add_tx(conn, "card_travel", "2026-11-11", -42.5, line, category="entertainment", category_source="user", category_confidence=1.0)
    for rematch in (False, True, False):
        categorize.run(conn, schema, cfg, rematch=rematch)
        assert (_row(conn, card)["is_transfer"], _row(conn, pay)["category"]) == (1, "entertainment")
        assert _spend(conn, pay, card) == 42.5


def test_lines_of_an_app_that_is_not_linked_stay_ordinary_spending(conn, venmo, cfg):
    card = add_tx(conn, "card_travel", "2026-11-11", -42.5, "PAYPAL *EXAMPLESHOP", category="entertainment", category_source="llm", category_confidence=.9)
    add_tx(conn, "venmo", "2026-11-11", -42.5, "Sam")
    categorize.run(conn, venmo, cfg)
    assert (_row(conn, card)["is_transfer"], _row(conn, card)["needs_review"]) == (0, 0)


def test_two_apps_same_amount_each_line_goes_to_its_own_app(conn, venmo, cfg):
    _app(conn, venmo, "paypal", "PayPal")
    v, p, a = (add_tx(conn, acc, "2026-11-10", -20.0, m) for acc, m in (("venmo", "Sam"), ("paypal", "Shop"), ("paypal", "Other shop")))
    lp = add_tx(conn, "checking", "2026-11-10", -20.0, "PAYPAL INST XFER")
    lv = add_tx(conn, "checking", "2026-11-10", -20.0, "VENMO PAYMENT")
    ls = add_tx(conn, "card_everyday", "2026-11-10", -20.0, "Amex Send: Add Money")
    categorize.run(conn, venmo, cfg)
    g = lambda i: _row(conn, i)["transfer_group_id"]  # noqa: E731
    assert g(lv) == g(v) and {g(lp), g(ls)} == {g(p), g(a)}
    assert _spend(conn, v, p, a, lp, lv, ls) == 60.0


def test_amount_must_match_to_the_cent(conn, schema, cfg):
    _app(conn, schema, "paypal", "PayPal")
    add_tx(conn, "paypal", "2026-11-10", -20.0, "Shop")
    line = add_tx(conn, "checking", "2026-11-10", -20.5, "PAYPAL INST XFER")
    categorize.run(conn, schema, cfg)
    assert (_row(conn, line)["is_transfer"], _row(conn, line)["needs_review"]) == (0, 1)


def test_bank_deposit_inside_the_app_is_not_a_payback(conn, schema, cfg):
    """PayPal style: bank line, deposit into the app, payment out of it. Three rows, one purchase."""
    _app(conn, schema, "paypal", "PayPal")
    line = add_tx(conn, "checking", "2026-11-11", -30.0, "PAYPAL INST XFER", category="gifts", category_source="user", category_confidence=1.0)
    dep = add_tx(conn, "paypal", "2026-11-10", 30.0, "Bank Deposit to PP Account")
    pay = add_tx(conn, "paypal", "2026-11-10", -30.0, "Shop")
    for rematch in (False, True):
        categorize.run(conn, schema, cfg, rematch=rematch)
        assert [_row(conn, i)["is_transfer"] for i in (line, dep, pay)] == [1, 1, 0]
        assert _row(conn, dep)["is_reimbursement"] == 0 and _row(conn, pay)["category"] == "gifts"
        assert _spend(conn, line, dep, pay) == 30.0


def test_plaid_label_alone_never_hides_a_payment(conn, schema, cfg):
    _app(conn, schema, "paypal", "PayPal")
    label = "TRANSFER_OUT/TRANSFER_OUT_ACCOUNT_TRANSFER"
    friend = add_tx(conn, "paypal", "2026-11-10", -75.0, "Sam", plaid_category=label)
    out = add_tx(conn, "paypal", "2026-11-12", -200.0, "Payout", plaid_category=label)
    bank = add_tx(conn, "checking", "2026-11-13", 200.0, "PAYPAL TRANSFER")
    other = add_tx(conn, "checking", "2026-11-10", 75.0, "SOMEONE ELSE")
    categorize.run(conn, schema, cfg)
    assert [_row(conn, i)["is_transfer"] for i in (friend, out, bank, other)] == [0, 1, 1, 0]


def test_old_config_pattern_never_pairs_a_line_with_another_app(conn, venmo, cfg):
    """Configs from before this rule list VENMO as a funding pattern."""
    cfg.raw["matcher"]["p2p_funding_patterns"] = ["VENMO", "AMEX SEND"]
    _app(conn, venmo, "paypal", "PayPal")
    pay = add_tx(conn, "paypal", "2026-11-10", -20.0, "Shop")
    line = add_tx(conn, "checking", "2026-11-10", -20.0, "VENMO PAYMENT")
    categorize.run(conn, venmo, cfg)
    assert _row(conn, pay)["transfer_group_id"] is None
    assert (_row(conn, line)["is_transfer"], _row(conn, line)["needs_review"]) == (0, 1)


# --- Items saved by the old dropdown page --------------------------------------
def _old_item(conn, item_id, label, key, ins="ins_bank"):
    conn.execute("INSERT INTO plaid_items (item_id,institution,institution_id,token_env_key,products) VALUES (?,?,?,?,'[]')", (item_id, label, ins, key))
    conn.commit()


def test_bank_whose_token_was_overwritten_by_another_can_be_linked_again(cfg, conn):
    """What the old page left behind: the first bank's key holds a second bank's token."""
    _old_item(conn, "item-gone", "Checking Bank", "PLAID_TOKEN_CHECKINGBANK")
    cfg.env["PLAID_TOKEN_CHECKINGBANK"] = "tok-v"
    bank = Bank({"v": ("ins_app", "Venmo", [_acct("v1")]), "n": ("ins_bank", "Example Bank", [_acct("a1")])})
    res = save_link(conn, cfg, bank, "p:n")
    assert res["relinked"] is True and res["institution"] == "Checking Bank"  # the label they know is kept
    assert _env(cfg)["PLAID_TOKEN_CHECKINGBANK"] == "tok-n"


def test_same_bank_under_two_labels_only_replaces_the_broken_one(cfg, conn):
    _old_item(conn, "item-ok", "Bank A", "PLAID_TOKEN_BANKA")
    _old_item(conn, "item-gone", "Bank B", "PLAID_TOKEN_BANKB")
    cfg.env.update(PLAID_TOKEN_BANKA="tok-ok", PLAID_TOKEN_BANKB="tok-gone")
    bank = Bank({"ok": ("ins_bank", "Example Bank", [_acct("a1")]), "n": ("ins_bank", "Example Bank", [_acct("a2")])})
    assert save_link(conn, cfg, bank, "p:n")["institution"] == "Bank B"
    assert {r[0] for r in conn.execute("SELECT item_id FROM plaid_items")} == {"item-ok", "item-n"}
    assert _env(cfg).get("PLAID_TOKEN_BANKA") is None and _env(cfg)["PLAID_TOKEN_BANKB"] == "tok-n"
