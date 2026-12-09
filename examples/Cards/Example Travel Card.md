---
# Example card note. Copy to your vault as Finance/Cards/<Card name>.md, one note per card, and set `account` to the
# card's Budget Schema account id. Card terms change every year: every amount below is a placeholder marked
# verify: true until you confirm it from your issuer's current benefits page. (Ask Claude to draft one: it should
# keep verify: true on anything it can't confirm.)
account: card_everyday        # Budget Schema account id
name: Example Travel Card
annual_fee: 0                 # 0 shows "no annual fees" on the Cards page
anniversary: "2025-01"        # YYYY-MM the card year starts; used by cardmember_year credits
benefits:
  # period: monthly | quarterly | semiannual | annual | cardmember_year | every_4_years | one_time
  # match: substring(s) of the statement credit the issuer posts; usage is read from those credits.
  # No match (e.g. cash that lands in a partner app): mark it used by hand on the Cards page.
  - {id: streaming, name: Streaming credit, amount: 10, period: monthly, match: ["Streaming Credit"], verify: true}
  - {id: dining, name: Dining credit, amount: 50, period: semiannual, match: ["Dining Credit"], enroll: true, verify: true}
  - {id: ride, name: Rideshare cash, amount: 10, period: monthly, amounts: {12: 20}, verify: true, note: "larger in December"}
  - {id: trusted_traveler, name: Trusted traveler fee, amount: 120, period: every_4_years, match: ["Global Entry", "TSA Precheck"], verify: true}
---

# Example Travel Card

Benefit terms (with the date you checked them) and anything to remember about using them.
