---
# Example Retirement Plan. Copy to your vault Finance folder as "Retirement Plan.md" and replace every value.
# Everything is in today's dollars (real returns). The Retirement tab lists what's still missing.
# This projects YOUR assumptions; it is not financial advice and does not model taxes.
birth_year: null            # required, e.g. 1990
retirement_age: null        # required, e.g. 60
life_expectancy: 90
annual_spending: null       # in retirement, today's dollars; leave null to use the Budget Schema's expense total
real_return: 0.05           # yearly return after inflation while saving (your assumption)
real_return_retired: 0.04   # ...and after retiring
volatility: 0.15            # yearly standard deviation used by the Monte Carlo run
withdrawal_rate: 0.04       # sets the target: annual_spending / withdrawal_rate
target_allocation:          # optional, your own rule; shares of linked holdings by class
  "Funds & ETFs": 0.9
  "Individual stocks": 0.1
accounts:
  # source: a Budget Schema account id (balance from the latest snapshot), or manual:<id> (a manual asset from the
  # Net worth page), or omit it and give `balance` here. tax: roth | traditional | taxable | hsa | cash
  - {id: roth_ira, source: roth_ira, tax: roth, monthly_category: investing_roth_ira}   # monthly from the Budget Schema
  - {id: brokerage, source: brokerage, tax: taxable, monthly: 300}
  - id: workplace_401k
    name: Workplace 401k
    source: manual:workplace_401k
    tax: traditional
    until_age: null           # contributions stop at this age (leaving the job); null = until retirement
    schedule:                 # optional raises: (from this age, you/month, employer/month)
      - {from_age: 35, monthly: 500, employer_monthly: 250}
  # A future job's plan: starts at from_age; `solve: true` makes it the account the page solves the savings gap for.
  # - {id: next_401k, name: Next job 401k, tax: traditional, balance: 0, from_age: 45, solve: true}
income:
  # Guaranteed income in retirement, today's dollars per month. type: other (default) | military_pension | reserve_pension
  - {name: Social Security, monthly: null, start_age: 67}
  # Optional pension types, only if they apply to you (include: false shows it as a what-if without counting it):
  # - {name: Pension, type: military_pension, years_of_service: 20, separation_age: 42, high3_monthly: 0, multiplier: 0.02}
  # - {name: Reserve pension, type: reserve_pension, include: false, active_years: 0, reserve_years: 0, high3_monthly: 0, start_age: 60}
---

# Retirement Plan

Assumptions for the Retirement tab. Write down why you chose each number; the projection is only as good as they are.
