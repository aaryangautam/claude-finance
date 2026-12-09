"""Retirement projection from the vault note `Finance/Retirement Plan.md`.

Everything is in today's dollars: returns are real (after inflation), pensions are assumed CPI-adjusted, so a
flat real amount is right. Yearly steps. Before retirement each account grows and receives its contributions;
after, spending minus guaranteed income (pension, Social Security) is withdrawn. Taxes are not modeled; accounts
carry their tax treatment so the page can show the Roth / taxable split. A Monte Carlo run (normal annual returns)
gives a success rate and a band. This explains the user's own plan; it does not recommend investments.
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import frontmatter

from ..vault import BudgetSchema

NOTE = "Retirement Plan.md"
TAX = {"roth", "traditional", "taxable", "hsa", "cash"}
REQUIRED = ("birth_year", "retirement_age")
RUNS = 1000


class RetirementError(ValueError):
    pass


@dataclass
class Bucket:
    id: str
    name: str
    source: str | None  # account id, "manual:<id>", or None (balance given in the note)
    tax: str
    monthly: float
    employer_monthly: float
    until_age: int | None
    balance: float | None = None
    balance_as_of: str | None = None
    from_age: int | None = None  # contributions start at this age (a future job's 401k)
    schedule: list[tuple[int, float, float]] = field(default_factory=list)  # (from age, you/mo, employer/mo), e.g. promotions
    solve: bool = False  # the account that receives "extra" saving and whose gap the page solves for

    def contrib(self, age: int) -> tuple[float, float]:
        """(you, employer) per month at an age; 0 outside from_age..until_age."""
        if (self.from_age is not None and age < self.from_age) or (self.until_age is not None and age >= self.until_age):
            return 0.0, 0.0
        you, emp = self.monthly, self.employer_monthly
        for a, m, e in self.schedule:
            if age >= a:
                you, emp = m, e
        return you, emp


@dataclass
class Income:
    name: str
    monthly: float
    start_age: int
    kind: str = "other"
    detail: dict = field(default_factory=dict)
    optional: bool = False  # include: false in the note: shown, counted only when the what-if turns it on


def _num(v, ctx: str, default=None):
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        raise RetirementError(f"{ctx}: expected a number, got {v!r}")


def default_spending(conn: sqlite3.Connection, schema: BudgetSchema) -> float:
    """Annual spending today from the Budget Schema: every expense category except debt payments (gone by then)."""
    eur = conn.execute("SELECT rate FROM fx_rates WHERE pair='EURUSD' ORDER BY date DESC LIMIT 1").fetchone()
    total = 0.0
    for c in schema.categories:
        if c.group != "expenses" or c.id.startswith("debt_"):
            continue
        rate = 1.0 if c.currency == "USD" else (eur[0] if eur and c.currency == "EUR" else None)
        if rate is None:
            raise RetirementError(f"no FX rate for {c.currency} (category {c.id})")
        total += c.planned * rate
    return round(total * 12, 2)


def _balance(conn: sqlite3.Connection, source: str) -> tuple[float | None, str | None]:
    if source.startswith("manual:"):
        r = conn.execute("SELECT value_usd, date FROM manual_asset_values WHERE asset_id=? ORDER BY date DESC LIMIT 1",
                         (source[7:],)).fetchone()
    else:
        r = conn.execute("SELECT balance_usd, date FROM balance_snapshots WHERE account_id=? AND balance_usd IS NOT NULL "
                         "ORDER BY date DESC LIMIT 1", (source,)).fetchone()
    return (float(r[0]), r[1]) if r else (None, None)


def load(path: Path, conn: sqlite3.Connection, schema: BudgetSchema) -> dict:
    if not path.exists():
        raise RetirementError(f"missing note {path.name}: copy examples/Retirement Plan.md into your vault Finance folder and fill it in")
    fm = frontmatter.load(path).metadata or {}
    planned = schema.planned_by_category()
    buckets = []
    for i, a in enumerate(fm.get("accounts") or []):
        ctx = f"accounts[{i}]"
        if not a.get("id"):
            raise RetirementError(f"{ctx}: missing 'id'")
        tax = a.get("tax", "taxable")
        if tax not in TAX:
            raise RetirementError(f"{ctx}: tax '{tax}' not in {sorted(TAX)}")
        monthly = _num(a.get("monthly"), ctx)
        if monthly is None and a.get("monthly_category"):
            if a["monthly_category"] not in planned:
                raise RetirementError(f"{ctx}: monthly_category '{a['monthly_category']}' is not in the Budget Schema")
            monthly = planned[a["monthly_category"]]
        sched = []
        for j, st in enumerate(a.get("schedule") or []):
            if st.get("from_age") is None:
                raise RetirementError(f"{ctx}.schedule[{j}]: missing 'from_age'")
            sched.append((int(st["from_age"]), _num(st.get("monthly"), ctx, 0.0), _num(st.get("employer_monthly"), ctx, 0.0)))
        b = Bucket(id=str(a["id"]), name=str(a.get("name") or a["id"]), source=a.get("source"), tax=tax,
                   monthly=monthly or 0.0, employer_monthly=_num(a.get("employer_monthly"), ctx, 0.0),
                   until_age=int(a["until_age"]) if a.get("until_age") is not None else None,
                   from_age=int(a["from_age"]) if a.get("from_age") is not None else None,
                   schedule=sorted(sched), solve=bool(a.get("solve")))
        if b.source:
            b.balance, b.balance_as_of = _balance(conn, b.source)
        if a.get("balance") is not None:
            b.balance, b.balance_as_of = _num(a["balance"], ctx), "note"
        buckets.append(b)

    incomes, missing = [], [k for k in REQUIRED if fm.get(k) is None]
    for i, s in enumerate(fm.get("income") or []):
        ctx = f"income[{i}]"
        kind = s.get("type", "other")
        optional = s.get("include") is False
        if kind == "reserve_pension":
            need = ("active_years", "reserve_years", "high3_monthly")
            miss = [k for k in need if s.get(k) is None]
            if miss:
                missing += [f"income.{s.get('name', 'reserve pension')}.{k}" for k in miss]
                continue
            act, res, high3 = float(s["active_years"]), float(s["reserve_years"]), float(s["high3_monthly"])
            ppy = _num(s.get("points_per_reserve_year"), ctx, 75.0)
            mult = _num(s.get("multiplier"), ctx, 0.02)
            points = act * 365 + res * ppy
            vested = act + res >= 20
            monthly = mult * points / 360 * high3 if vested else 0.0
            incomes.append(Income(str(s.get("name") or "Reserve pension"), round(monthly, 2), int(s.get("start_age") or 60), kind,
                                  dict(active_years=act, reserve_years=res, points=round(points), high3_monthly=high3,
                                       multiplier=mult, vested=vested), optional))
            continue
        if kind == "military_pension":
            yos, sep, high3 = s.get("years_of_service"), s.get("separation_age"), s.get("high3_monthly")
            for k, v in (("years_of_service", yos), ("separation_age", sep), ("high3_monthly", high3)):
                if v is None:
                    missing.append(f"income.{s.get('name', 'pension')}.{k}")
            if None in (yos, sep, high3):
                continue
            mult = _num(s.get("multiplier"), ctx, 0.02)
            monthly = mult * float(yos) * float(high3) if float(yos) >= 20 else 0.0
            incomes.append(Income(str(s.get("name") or "Military pension"), round(monthly, 2), int(s.get("start_age") or sep),
                                  kind, dict(years_of_service=yos, separation_age=sep, high3_monthly=high3, multiplier=mult,
                                             vested=float(yos) >= 20), optional))
        else:
            if s.get("monthly") is None:
                missing.append(f"income.{s.get('name', i)}.monthly")
                continue
            incomes.append(Income(str(s.get("name") or f"income {i}"), _num(s["monthly"], ctx), int(s.get("start_age") or 67), kind,
                                  optional=optional))
    for b in buckets:
        if b.balance is None:
            missing.append(f"accounts.{b.id}.balance" + (f" (add a manual asset '{b.source[7:]}')" if b.source and b.source.startswith("manual:") else ""))

    spending = _num(fm.get("annual_spending"), "annual_spending")
    try:
        from_budget = default_spending(conn, schema)
    except RetirementError:
        if spending is None:  # the default is the only spending figure: fail loudly
            raise
        from_budget = None
    return dict(
        birth_year=fm.get("birth_year"), retirement_age=fm.get("retirement_age"),
        life_expectancy=int(fm.get("life_expectancy") or 95),
        annual_spending=spending, spending_from_budget=from_budget, spending_is_default=spending is None,
        real_return=_num(fm.get("real_return"), "real_return", 0.05),
        real_return_retired=_num(fm.get("real_return_retired"), "real_return_retired", 0.04),
        volatility=_num(fm.get("volatility"), "volatility", 0.15),
        withdrawal_rate=_num(fm.get("withdrawal_rate"), "withdrawal_rate", 0.04),
        target_allocation=fm.get("target_allocation") or None,
        buckets=buckets, incomes=incomes, missing=missing,
    )


def _extra_bucket(buckets: list[Bucket]) -> str | None:
    return next((b.id for b in buckets if b.solve), next((b.id for b in buckets if b.tax == "taxable"), buckets[0].id if buckets else None))


def _guaranteed(incomes: list[Income], age: int) -> float:
    return sum(i.monthly * 12 for i in incomes if age >= i.start_age)


def _simulate(buckets: list[Bucket], incomes: list[Income], age0: int, ret_age: int, end_age: int, spending: float,
              extra_monthly: float, returns: list[float]) -> tuple[list[dict], int | None]:
    """returns[k] = real return in year k. Extra monthly saving goes to the `solve` account (else the first taxable one)."""
    bal = {b.id: b.balance or 0.0 for b in buckets}
    extra_to = _extra_bucket(buckets)
    rows, depleted = [], None
    for k, age in enumerate(range(age0, end_age + 1)):
        r = returns[k]
        income = _guaranteed(incomes, age)
        withdrawal = 0.0
        if age < ret_age:
            for b in buckets:
                you, emp = b.contrib(age)
                add = (you + emp) * 12
                if b.id == extra_to and (b.from_age is None or age >= b.from_age):
                    add += extra_monthly * 12
                bal[b.id] = bal[b.id] * (1 + r) + add
        else:
            need = max(spending - income, 0.0)
            total = sum(bal.values())
            withdrawal = min(need, max(total, 0.0))
            # draw taxable first, then traditional, then Roth (Roth grows tax-free the longest)
            left = withdrawal
            for tax in ("cash", "taxable", "traditional", "hsa", "roth"):
                for b in buckets:
                    if b.tax == tax and left > 0:
                        take = min(bal[b.id], left)
                        bal[b.id] -= take
                        left -= take
            for b in buckets:
                bal[b.id] *= (1 + r)
            if need > withdrawal + 0.5 and depleted is None:
                depleted = age
        rows.append(dict(age=age, total=round(sum(bal.values()), 2), income=round(income, 2), withdrawal=round(withdrawal, 2),
                         balances={k2: round(v, 2) for k2, v in bal.items()}))
    return rows, depleted


def project(plan: dict, today: date | None = None, retirement_age: int | None = None, annual_spending: float | None = None,
            extra_monthly: float = 0.0, real_return: float | None = None, include_optional: bool = False) -> dict:
    today = today or date.today()
    buckets: list[Bucket] = plan["buckets"]
    all_incomes: list[Income] = plan["incomes"]
    incomes = [i for i in all_incomes if include_optional or not i.optional]
    age_now = today.year - int(plan["birth_year"]) if plan.get("birth_year") else None

    def acc(b: Bucket) -> dict:
        you, emp = b.contrib(age_now) if age_now is not None else (b.monthly, b.employer_monthly)
        return dict(id=b.id, name=b.name, source=b.source, tax=b.tax, balance=b.balance, balance_as_of=b.balance_as_of,
                    monthly=you, employer_monthly=emp, until_age=b.until_age, from_age=b.from_age, solve=b.solve,
                    schedule=[dict(from_age=a, monthly=m, employer_monthly=e) for a, m, e in b.schedule])

    base = dict(
        missing=plan["missing"], spending_from_budget=plan["spending_from_budget"],
        accounts=[acc(b) for b in buckets],
        incomes=[dict(name=i.name, kind=i.kind, monthly=i.monthly, start_age=i.start_age, optional=i.optional,
                      counted=i in incomes, **i.detail) for i in all_incomes],
        include_optional=include_optional,
        target_allocation=plan["target_allocation"],
    )
    if plan["missing"]:
        return {**base, "ready": False}

    age0 = today.year - int(plan["birth_year"])
    ret_age = int(retirement_age or plan["retirement_age"])
    end_age = plan["life_expectancy"]
    if ret_age <= age0:
        raise RetirementError(f"retirement age {ret_age} is not after your current age {age0}")
    if ret_age >= end_age:
        raise RetirementError(f"retirement age {ret_age} must be before life_expectancy {end_age}")
    spending = annual_spending if annual_spending is not None else (plan["annual_spending"] or plan["spending_from_budget"])
    r_pre = plan["real_return"] if real_return is None else real_return
    r_post = plan["real_return_retired"] if real_return is None else min(real_return, plan["real_return_retired"])
    years = end_age - age0 + 1
    flat = [r_pre if age0 + k < ret_age else r_post for k in range(years)]
    rows, depleted = _simulate(buckets, incomes, age0, ret_age, end_age, spending, extra_monthly, flat)

    start_total = rows[ret_age - age0 - 1]["total"]
    need_at_ret = max(spending - _guaranteed(incomes, ret_age), 0.0)
    fi_number = need_at_ret / plan["withdrawal_rate"]
    solve = next((b for b in buckets if b.id == _extra_bucket(buckets)), None)
    extra_from = max(age0, solve.from_age) if solve and solve.from_age is not None else age0
    n = max(ret_age - extra_from, 1)
    gap = max(fi_number - start_total, 0.0)
    extra_needed = gap * r_pre / ((1 + r_pre) ** n - 1) / 12 if gap and r_pre > 0 else (gap / max(n, 1) / 12)

    earliest = None
    for age in range(age0 + 1, end_age):
        _, dep = _simulate(buckets, incomes, age0, age, end_age, spending, extra_monthly,
                           [r_pre if age0 + k < age else r_post for k in range(years)])
        if dep is None:
            earliest = age
            break

    rng = random.Random(42)
    finals, ok = [], 0
    for _ in range(RUNS):
        rets = [rng.gauss(r_pre if age0 + k < ret_age else r_post, plan["volatility"]) for k in range(years)]
        sim, dep = _simulate(buckets, incomes, age0, ret_age, end_age, spending, extra_monthly, rets)
        ok += dep is None
        finals.append([x["total"] for x in sim])
    band = []
    for k in range(years):
        col = sorted(f[k] for f in finals)
        band.append(dict(age=age0 + k, p10=round(col[RUNS // 10], 2), p50=round(col[RUNS // 2], 2), p90=round(col[RUNS * 9 // 10], 2)))

    contrib = [(b.tax, sum(b.contrib(age0))) for b in buckets if sum(b.contrib(age0))]
    total_contrib = sum(v for _, v in contrib) + extra_monthly
    by_tax: dict[str, float] = {}
    for tax, v in contrib:
        by_tax[tax] = by_tax.get(tax, 0.0) + v
    if extra_monthly and solve and extra_from == age0:  # extra saving that starts later isn't part of today's split
        by_tax[solve.tax] = by_tax.get(solve.tax, 0.0) + extra_monthly
    elif extra_monthly:
        total_contrib -= extra_monthly

    return {**base, "ready": True, "age": age0, "retirement_age": ret_age, "life_expectancy": end_age,
            "annual_spending": round(spending, 2), "spending_is_default": plan["annual_spending"] is None and annual_spending is None,
            "real_return": r_pre, "real_return_retired": r_post, "withdrawal_rate": plan["withdrawal_rate"],
            "extra_monthly": extra_monthly, "today_total": round(sum(b.balance or 0 for b in buckets), 2),
            "at_retirement": round(start_total, 2), "guaranteed_at_retirement": round(_guaranteed(incomes, ret_age), 2),
            "need_from_savings": round(need_at_ret, 2), "fi_number": round(fi_number, 2),
            "funded_pct": round(start_total / fi_number, 4) if fi_number else None,
            "extra_monthly_needed": round(extra_needed, 2), "extra_from_age": extra_from,
            "extra_account": solve.name if solve else None, "earliest_age": earliest, "depleted_at": depleted,
            "success_rate": round(ok / RUNS, 3), "runs": RUNS, "years": rows, "band": band,
            "contributions": dict(total_monthly=round(total_contrib, 2), by_tax={k: round(v, 2) for k, v in by_tax.items()})}
