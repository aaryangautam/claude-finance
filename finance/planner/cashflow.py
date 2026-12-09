"""Cash flow over any date range: where income went (Sankey), income vs spending by month, category trends.

Everything comes from v_budget (spending + the allocation legs the plan counts) and v_spending (uncategorized
outflows). spend_usd > 0 is money out; income categories come in as negative spend.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict

from ..vault import BudgetSchema

BUCKETS = {"fixed": "Bills", "variable": "Spending", "allocation": "Savings & investing"}


def _cat_kind(schema: BudgetSchema) -> dict[str, tuple[str, str]]:
    """category id -> (group, bucket) where bucket is income | Bills | Spending | Savings & investing."""
    out = {}
    for c in schema.categories:
        out[c.id] = (c.group, "income" if c.group == "income" else BUCKETS.get(c.type, "Spending"))
    return out


def cashflow(conn: sqlite3.Connection, schema: BudgetSchema, start: str, end: str) -> dict:
    kinds = _cat_kind(schema)
    rows = conn.execute(
        "SELECT category, month, SUM(spend_usd) s FROM v_budget WHERE date BETWEEN ? AND ? AND category IS NOT NULL "
        "GROUP BY category, month", (start, end)).fetchall()
    unc = conn.execute(
        "SELECT month, SUM(spend_usd) s FROM v_spending WHERE date BETWEEN ? AND ? AND category IS NULL AND spend_usd > 0 "
        "GROUP BY month", (start, end)).fetchall()

    income, by_cat = defaultdict(float), defaultdict(float)
    months: dict[str, dict] = {}

    def month(m: str) -> dict:
        return months.setdefault(m, {"month": m, "income_usd": 0.0, "bills_usd": 0.0, "spending_usd": 0.0,
                                     "savings_usd": 0.0, "uncategorized_usd": 0.0})

    for r in rows:
        if r["category"] not in kinds:
            continue  # a category no longer in the schema
        group, bucket = kinds[r["category"]]
        mm = month(r["month"])
        if bucket == "income":
            income[r["category"]] += -r["s"]
            mm["income_usd"] += -r["s"]
        else:
            by_cat[r["category"]] += r["s"]
            mm[{"Bills": "bills_usd", "Spending": "spending_usd", "Savings & investing": "savings_usd"}[bucket]] += r["s"]
    for r in unc:
        month(r["month"])["uncategorized_usd"] += r["s"]

    series = []
    for m in sorted(months):
        mm = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in months[m].items()}
        out = mm["bills_usd"] + mm["spending_usd"] + mm["uncategorized_usd"]
        mm["net_usd"] = round(mm["income_usd"] - out - mm["savings_usd"], 2)
        mm["savings_rate"] = round((mm["savings_usd"] + max(mm["net_usd"], 0)) / mm["income_usd"], 4) if mm["income_usd"] > 0 else None
        series.append(mm)

    total_income = round(sum(income.values()), 2)
    cats = [dict(id=c, bucket=kinds[c][1], usd=round(v, 2)) for c, v in by_cat.items() if abs(v) >= 0.005]
    cats.sort(key=lambda d: -d["usd"])
    uncategorized = round(sum(r["s"] for r in unc), 2)
    bucket_tot = defaultdict(float)
    for c in cats:
        bucket_tot[c["bucket"]] += c["usd"]
    if uncategorized:
        bucket_tot["Spending"] += uncategorized
    spent = round(sum(bucket_tot.values()), 2)
    return dict(
        start=start, end=end,
        income=[dict(id=c, usd=round(v, 2)) for c, v in sorted(income.items(), key=lambda kv: -kv[1]) if abs(v) >= 0.005],
        income_usd=total_income, categories=cats, uncategorized_usd=uncategorized,
        buckets={k: round(v, 2) for k, v in bucket_tot.items()},
        left_over_usd=round(total_income - spent, 2), months=series,
    )


def trends(conn: sqlite3.Connection, schema: BudgetSchema, start_month: str, end_month: str) -> dict:
    """Monthly net spend per expense category (reimbursements netted), for line charts and period comparison."""
    kinds = _cat_kind(schema)
    rows = conn.execute(
        "SELECT month, category, SUM(spend_usd) s FROM v_budget WHERE month BETWEEN ? AND ? AND category IS NOT NULL "
        "GROUP BY month, category ORDER BY month", (start_month, end_month)).fetchall()
    months = sorted({r["month"] for r in rows})
    data: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        if kinds.get(r["category"], ("", ""))[1] in ("Bills", "Spending"):
            data[r["category"]][r["month"]] = round(r["s"], 2)
    return dict(months=months, series=[dict(id=c, values=[data[c].get(m, 0.0) for m in months]) for c in sorted(data)])
