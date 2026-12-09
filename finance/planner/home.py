"""Home page numbers: how much is left to spend this month, from the month plan.

left = planned net income - fixed bills - savings/investing - variable spending so far - uncategorized spending.
Bills and allocations count at whichever is larger, plan or actual: a bill not yet paid still has to be paid,
and one that came in higher than planned already did.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .month import MonthPlan


@dataclass
class LeftToSpend:
    month: str
    income_usd: float
    bills_usd: float
    savings_usd: float
    spent_usd: float  # variable categories + uncategorized outflows
    left_usd: float
    planned_variable_usd: float
    days_left: int | None  # current month only, today included
    per_day_usd: float | None
    over_plan: list[dict]  # categories over plan, worst first

    def as_dict(self) -> dict:
        return asdict(self)


FX_TOLERANCE = 0.02  # a euro bill paid through Wise lands a little off the ECB-converted plan: rate and fee


def over_tolerance(currency: str, planned_usd: float) -> float:
    """How far over plan a category may go before it counts as over: cents for USD, 2% for a foreign-currency bill."""
    return max(0.5, FX_TOLERANCE * planned_usd) if currency != "USD" else 0.5


def left_to_spend(plan: MonthPlan) -> LeftToSpend:
    expenses = [l for l in plan.lines if l.group == "expenses"]
    bills = sum(max(l.planned_usd, l.actual_usd) for l in expenses if l.type == "fixed")
    savings = sum(max(l.planned_usd, l.actual_usd) for l in plan.lines if l.type == "allocation")
    spent = sum(l.actual_usd for l in expenses if l.type == "variable") + plan.uncategorized_usd
    left = plan.planned_net_income - bills - savings - spent
    days_left = plan.days_in_month - plan.days_elapsed + 1 if plan.is_current else None
    over = sorted(
        (dict(id=l.id, planned_usd=l.planned_usd, actual_usd=l.actual_usd, over_usd=round(l.variance_usd, 2))
         for l in expenses if l.variance_usd > over_tolerance(l.currency, l.planned_usd)),
        key=lambda d: -d["over_usd"],
    )
    return LeftToSpend(
        month=plan.month, income_usd=round(plan.planned_net_income, 2), bills_usd=round(bills, 2),
        savings_usd=round(savings, 2), spent_usd=round(spent, 2), left_usd=round(left, 2),
        planned_variable_usd=round(sum(l.planned_usd for l in expenses if l.type == "variable"), 2),
        days_left=days_left, per_day_usd=round(left / days_left, 2) if days_left else None, over_plan=over,
    )
