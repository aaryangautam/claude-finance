"""JSON API for the React app. Read-only toward money: the only writes are categories, transfers marks and notes."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import config as cfgmod
from ..db import open_db
from ..planner import month as month_plan
from ..planner.common import PlannerError, month_of
from ..planner.home import left_to_spend
from ..vault import SchemaError, load_budget_schema
from . import queries, sync_job

router = APIRouter(prefix="/api")


def get_cfg():
    return cfgmod.load(require_env=False)


def web_build() -> str | None:
    """Which React build the server is serving (the hashed bundle name), so an open page can notice it's stale."""
    import re
    from pathlib import Path

    index = Path(__file__).parent / "web_dist" / "index.html"
    if not index.exists():
        return None
    m = re.search(r"assets/(index-[^\"']+\.js)", index.read_text())
    return m.group(1) if m else None


def _schema(c):
    try:
        return load_budget_schema(c.budget_schema_path)
    except SchemaError as e:
        raise HTTPException(500, f"Budget Schema: {e}")


@router.get("/meta")
def meta(c=Depends(get_cfg)):
    s = _schema(c)
    conn = open_db(c.db_path)
    known = set(s.account_ids)
    accounts = [dict(r) for r in conn.execute("SELECT id, institution, name, role, currency FROM accounts ORDER BY institution, id")
                if r["id"] in known]
    return dict(
        categories=[dict(id=x.id, group=x.group, type=x.type) for x in s.categories],
        accounts=accounts,
        review_count=queries.review_count(conn, c.unclear_threshold),
        per_transaction_patterns=c.per_transaction_patterns,
        accounts_attention=conn.execute("SELECT COUNT(*) FROM plaid_items WHERE status!='ok'").fetchone()[0],
        build=web_build(),
        sync=queries.last_sync(conn),
        sync_job=sync_job.status(),
    )


@router.get("/transactions")
def transactions(c=Depends(get_cfg), start: str | None = None, end: str | None = None,
                 account: list[str] | None = Query(None), category: list[str] | None = Query(None),
                 q: str | None = None, min: float | None = None, max: float | None = None,
                 direction: str | None = None, review: bool = False, transfers: bool = False,
                 sort: str = "date", desc: bool = True, limit: int = 100, offset: int = 0):
    conn = open_db(c.db_path)
    f = queries.TxnFilter(start=start, end=end, accounts=account, categories=category, q=q, min_usd=min, max_usd=max,
                          direction=direction, review=review, transfers=transfers, sort=sort, desc=desc,
                          limit=limit, offset=offset)
    return queries.list_transactions(conn, f, c.unclear_threshold)


class TxnEdit(BaseModel):
    category: str | None = None
    subcategory: str | None = None
    scope: str = "txn"  # "txn" | "merchant"
    transfer: bool = False
    note: str | None = None


@router.patch("/transactions/{txn_id}")
def edit_transaction(txn_id: int, body: TxnEdit, c=Depends(get_cfg)):
    s = _schema(c)
    if body.scope not in ("txn", "merchant"):
        raise HTTPException(422, "scope must be 'txn' or 'merchant'")
    conn = open_db(c.db_path)
    try:
        return queries.edit_transaction(conn, s, txn_id, category=body.category, subcategory=body.subcategory,
                                        scope=body.scope, transfer=body.transfer, note=body.note,
                                        per_txn_patterns=c.per_transaction_patterns)
    except KeyError:
        raise HTTPException(404, f"no transaction {txn_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/month-plan")
def get_month_plan(month: str | None = None, c=Depends(get_cfg)):
    s = _schema(c)
    conn = open_db(c.db_path)
    try:
        return month_plan.build(conn, s, month or month_of(date.today()), income_category=c.income_category).as_dict()
    except PlannerError as e:
        raise HTTPException(409, str(e))


@router.get("/home")
def home(month: str | None = None, c=Depends(get_cfg)):
    s = _schema(c)
    conn = open_db(c.db_path)
    m = month or month_of(date.today())
    out = dict(month=m, review_count=queries.review_count(conn, c.unclear_threshold), sync=queries.last_sync(conn))
    try:
        out["left"] = left_to_spend(month_plan.build(conn, s, m, income_category=c.income_category)).as_dict()
        out["plan_error"] = None
    except PlannerError as e:
        out["left"], out["plan_error"] = None, str(e)
    nw = conn.execute("SELECT date, net_worth_usd, assets_usd, liabilities_usd FROM v_net_worth ORDER BY date DESC LIMIT 2").fetchall()
    from ..assets import value_on

    out["net_worth"] = []
    for i, r in enumerate(nw):  # newest first; add manual assets (car, an unlinked 401k) current on each date
        p = dict(r)
        for v in value_on(conn, p["date"], latest_if_after=i == 0).values():
            p["liabilities_usd" if v < 0 else "assets_usd"] += v
            p["net_worth_usd"] += v
        out["net_worth"].append(p)
    return out


@router.post("/sync")
def sync(c=Depends(get_cfg)):
    started = sync_job.start(c.root)
    return dict(started=started, status=sync_job.status())


@router.get("/sync-status")
def sync_status():
    return sync_job.status()


@router.get("/cashflow")
def get_cashflow(start: str, end: str, c=Depends(get_cfg)):
    from ..planner.cashflow import cashflow

    return cashflow(open_db(c.db_path), _schema(c), start, end)


@router.get("/trends")
def get_trends(start: str, end: str, c=Depends(get_cfg)):
    """start/end are months (YYYY-MM)."""
    from ..planner.cashflow import trends

    return trends(open_db(c.db_path), _schema(c), start, end)


@router.get("/net-worth")
def get_net_worth(c=Depends(get_cfg)):
    from ..planner.networth import history

    s = _schema(c)
    return history(open_db(c.db_path), {a.id: a.role for a in s.accounts})


def _fixed(s) -> set[str]:
    return {x.id for x in s.categories if x.type == "fixed"}


@router.get("/recurring")
def get_recurring(c=Depends(get_cfg)):
    from ..planner.recurring import detect

    s = _schema(c)
    return dict(series=[x.as_dict() for x in detect(open_db(c.db_path), fixed_categories=_fixed(s))])


@router.get("/upcoming")
def get_upcoming(days: int = 14, c=Depends(get_cfg)):
    """Expected payments in the next `days` across all accounts (internal transfers left out)."""
    from datetime import timedelta

    from ..planner.recurring import detect, occurrences

    s = _schema(c)
    today = date.today()
    items = []
    for x in detect(open_db(c.db_path), today, fixed_categories=_fixed(s)):
        for d in occurrences(x, today + timedelta(days=1), today + timedelta(days=days)):
            items.append(dict(date=d.isoformat(), merchant=x.merchant, amount_usd=x.amount_usd, kind=x.kind,
                              varies=x.varies, category=x.category, account_id=x.account_id))
    return dict(days=days, items=sorted(items, key=lambda i: i["date"]))


@router.get("/projection")
def get_projection(days: int = 60, c=Depends(get_cfg)):
    from ..planner.recurring import project_balance

    s = _schema(c)
    hub = s.accounts_by_role("hub")[0].id
    return project_balance(open_db(c.db_path), hub, days=days, fixed_categories=_fixed(s))


@router.get("/goals")
def get_goals(c=Depends(get_cfg)):
    from ..planner import forecast as fc_mod, goals as goals_mod
    from ..vault import load_goals

    s = _schema(c)
    conn = open_db(c.db_path)
    try:
        fc = fc_mod.build(conn, s, months=12)
        wf = goals_mod.simulate(conn, s, fc)
        gps = goals_mod.project_goals(conn, s, load_goals(c.goals_dir), fc, wf=wf)
    except (PlannerError, SchemaError) as e:
        raise HTTPException(409, str(e))
    return dict(
        goals=[g.as_dict() for g in gps],
        waterfall=[dict(step=r.step, kind=r.kind, rule=r.rule, account=r.account, target=r.target, goal=r.goal)
                   for r in goals_mod.parse_waterfall(s)],
        months=[dict(month=w.month, surplus_usd=round(w.surplus_usd, 2), moves=w.moves, balances=w.balances,
                     unallocated_usd=round(w.unallocated_usd, 2)) for w in wf],
    )


def _review_meta(path) -> dict:
    import frontmatter

    post = frontmatter.load(path)
    body = post.content
    tail = body.split("## Commentary", 1)[1].strip() if "## Commentary" in body else ""
    return dict(month=path.stem, generated_at=str(post.metadata.get("generated_at", "")),
                totals=post.metadata.get("totals", {}), has_commentary=bool(tail))


@router.get("/reviews")
def list_reviews(c=Depends(get_cfg)):
    d = c.reviews_dir
    files = sorted(d.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].md"), reverse=True) if d.exists() else []
    return dict(reviews=[_review_meta(p) for p in files])


@router.get("/reviews/{month}")
def get_review(month: str, c=Depends(get_cfg)):
    import frontmatter

    from ..planner.common import check_month

    try:
        check_month(month)
    except PlannerError as e:
        raise HTTPException(422, str(e))
    p = c.reviews_dir / f"{month}.md"
    if not p.exists():
        raise HTTPException(404, f"no review for {month}")
    return dict(**_review_meta(p), markdown=frontmatter.load(p).content)


class ReviewRequest(BaseModel):
    month: str
    force: bool = False


@router.post("/reviews")
def generate_review(body: ReviewRequest, c=Depends(get_cfg)):
    from ..planner import review
    from ..vault import load_goals

    s = _schema(c)
    try:
        path = review.write(open_db(c.db_path), s, load_goals(c.goals_dir), body.month, c.reviews_dir, force=body.force,
                            income_category=c.income_category, unclear_threshold=c.unclear_threshold)
    except FileExistsError as e:
        raise HTTPException(409, str(e))
    except (PlannerError, ValueError) as e:
        raise HTTPException(422, str(e))
    return _review_meta(path)


@router.get("/investments")
def get_investments(c=Depends(get_cfg)):
    from ..planner.investments import summary

    conn = open_db(c.db_path)
    names = {r["id"]: r["name"] or r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    return summary(conn, names)


# --- credit cards -------------------------------------------------------------------------------------------

def _cards(c):
    from ..cards import CardNoteError, load_cards

    try:
        return load_cards(c.vault_finance / "Cards")
    except CardNoteError as e:
        raise HTTPException(500, f"Card note: {e}")


@router.get("/cards")
def get_cards(c=Depends(get_cfg)):
    from ..cards import summary

    s = _schema(c)
    conn = open_db(c.db_path)
    names = {r["id"]: r["name"] or r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    credit = [a.id for a in s.accounts if a.role == "credit"]
    return summary(conn, _cards(c), names=names, credit_accounts=credit)


class UsageIn(BaseModel):
    account_id: str
    benefit_id: str
    amount_usd: float
    note: str | None = None


@router.post("/cards/usage")
def mark_benefit_used(body: UsageIn, c=Depends(get_cfg)):
    """For a credit that never shows up as a statement credit (e.g. partner-app cash): record what you used this period."""
    from ..cards import window

    card = next((x for x in _cards(c) if x.account == body.account_id), None)
    b = next((x for x in card.benefits if x.id == body.benefit_id), None) if card else None
    if not b:
        raise HTTPException(404, f"no benefit {body.benefit_id} on {body.account_id}")
    w = window(b, date.today(), card.anniversary)
    if not w:
        raise HTTPException(422, "that credit has expired")
    conn = open_db(c.db_path)
    conn.execute("INSERT INTO benefit_usage (account_id, benefit_id, period_start, amount_usd, note) VALUES (?,?,?,?,?)",
                 (body.account_id, body.benefit_id, w[0].isoformat(), body.amount_usd, body.note))
    conn.commit()
    return dict(ok=True, period_start=w[0].isoformat())


@router.delete("/cards/usage")
def clear_benefit_usage(account_id: str, benefit_id: str, c=Depends(get_cfg)):
    """Undo manual marks for a benefit in its current period."""
    from ..cards import window

    card = next((x for x in _cards(c) if x.account == account_id), None)
    b = next((x for x in card.benefits if x.id == benefit_id), None) if card else None
    if not b or not (w := window(b, date.today(), card.anniversary)):
        raise HTTPException(404, "no such benefit period")
    conn = open_db(c.db_path)
    n = conn.execute("DELETE FROM benefit_usage WHERE account_id=? AND benefit_id=? AND period_start=?",
                     (account_id, benefit_id, w[0].isoformat())).rowcount
    conn.commit()
    return dict(removed=n)


class OfferIn(BaseModel):
    account_id: str
    merchant: str
    description: str | None = None
    spend_min: float | None = None
    reward_usd: float | None = None
    match: str | None = None
    expires: str | None = None


@router.post("/cards/offers")
def add_offer(body: OfferIn, c=Depends(get_cfg)):
    s = _schema(c)
    if body.account_id not in s.account_ids:
        raise HTTPException(422, f"unknown account {body.account_id}")
    if not body.merchant.strip():
        raise HTTPException(422, "merchant is required")
    conn = open_db(c.db_path)
    cur = conn.execute(
        "INSERT INTO card_offers (account_id, merchant, description, spend_min, reward_usd, match, expires) VALUES (?,?,?,?,?,?,?)",
        (body.account_id, body.merchant.strip(), body.description, body.spend_min, body.reward_usd, body.match or None, body.expires))
    conn.commit()
    return dict(id=cur.lastrowid)


class OfferPatch(BaseModel):
    merchant: str | None = None
    description: str | None = None
    spend_min: float | None = None
    reward_usd: float | None = None
    match: str | None = None
    expires: str | None = None
    status: str | None = None


@router.patch("/cards/offers/{offer_id}")
def update_offer(offer_id: int, body: OfferPatch, c=Depends(get_cfg)):
    if body.status and body.status not in ("active", "done", "dismissed"):
        raise HTTPException(422, "status must be active, done or dismissed")
    conn = open_db(c.db_path)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        return dict(updated=0)
    sets = ", ".join(f"{k}=?" for k in fields)
    n = conn.execute(f"UPDATE card_offers SET {sets} WHERE id=?", (*fields.values(), offer_id)).rowcount
    conn.commit()
    if not n:
        raise HTTPException(404, f"no offer {offer_id}")
    return dict(updated=n)


@router.delete("/cards/offers/{offer_id}")
def delete_offer(offer_id: int, c=Depends(get_cfg)):
    conn = open_db(c.db_path)
    n = conn.execute("DELETE FROM card_offers WHERE id=?", (offer_id,)).rowcount
    conn.commit()
    return dict(removed=n)


# --- manual assets ------------------------------------------------------------------------------------------

class AssetIn(BaseModel):
    name: str
    kind: str
    value: float
    currency: str = "USD"
    is_liability: bool | None = None
    note: str | None = None
    date: str | None = None


class AssetPatch(BaseModel):
    name: str | None = None
    kind: str | None = None
    note: str | None = None
    archived: bool | None = None
    is_liability: bool | None = None


class AssetValue(BaseModel):
    value: float
    date: str | None = None


def _asset_call(fn, *a, **kw):
    from ..assets import AssetError

    try:
        return fn(*a, **kw)
    except AssetError as e:
        raise HTTPException(422, str(e))


@router.get("/assets")
def get_assets(c=Depends(get_cfg)):
    from ..assets import KINDS, listing

    return dict(kinds=list(KINDS), assets=listing(open_db(c.db_path)))


@router.post("/assets")
def post_asset(body: AssetIn, c=Depends(get_cfg)):
    from ..assets import add

    aid = _asset_call(add, open_db(c.db_path), body.name, body.kind, body.value, body.currency, body.is_liability, body.note, body.date)
    return dict(id=aid)


@router.post("/assets/{asset_id}/value")
def post_asset_value(asset_id: str, body: AssetValue, c=Depends(get_cfg)):
    from ..assets import set_value

    _asset_call(set_value, open_db(c.db_path), asset_id, body.value, body.date)
    return dict(ok=True)


@router.patch("/assets/{asset_id}")
def patch_asset(asset_id: str, body: AssetPatch, c=Depends(get_cfg)):
    from ..assets import update

    n = _asset_call(update, open_db(c.db_path), asset_id, **body.model_dump())
    if not n and any(v is not None for v in body.model_dump().values()):
        raise HTTPException(404, f"no asset {asset_id}")
    return dict(updated=n)


# --- retirement ---------------------------------------------------------------------------------------------

@router.get("/retirement")
def get_retirement(retirement_age: int | None = None, annual_spending: float | None = None, extra_monthly: float = 0.0,
                   real_return: float | None = None, include_optional: bool = False, c=Depends(get_cfg)):
    from ..planner.investments import summary as inv_summary
    from ..planner.retirement import NOTE, RetirementError, load, project

    s = _schema(c)
    conn = open_db(c.db_path)
    try:
        plan = load(c.vault_finance / NOTE, conn, s)
        out = project(plan, retirement_age=retirement_age, annual_spending=annual_spending, extra_monthly=extra_monthly,
                      real_return=real_return, include_optional=include_optional)
    except RetirementError as e:
        raise HTTPException(422, str(e))
    inv = inv_summary(conn)
    out["allocation"] = [dict(name=x["name"], share=x["share"], value_usd=x["value_usd"]) for x in inv["classes"]]
    out["note_path"] = str(c.vault_finance / NOTE)
    return out


# --- ask Claude (runs the user's own Claude Code CLI; billed to their Claude plan) --------------------------

class AskIn(BaseModel):
    question: str
    session_id: str | None = None


@router.get("/ask/status")
def get_ask_status():
    from ..ask import auth_status

    return auth_status()


@router.post("/ask")
def post_ask(body: AskIn, c=Depends(get_cfg)):
    import json as _json

    from fastapi.responses import StreamingResponse

    from ..ask import AskError, run

    if not body.question.strip():
        raise HTTPException(422, "ask a question")

    def stream():
        try:
            for ev in run(c, body.question, body.session_id):
                yield f"data: {_json.dumps(ev)}\n\n"
        except AskError as e:
            yield f"data: {_json.dumps(dict(type='done', error=str(e)))}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
