-- 005: credit card dashboard. Statement details from Plaid liabilities, card offers you add, and manual credit usage.

CREATE TABLE IF NOT EXISTS card_status (
    account_id          TEXT PRIMARY KEY REFERENCES accounts(id),
    as_of               TEXT NOT NULL,
    current_balance     REAL,       -- what Plaid reports as owed now (positive)
    credit_limit        REAL,
    statement_balance   REAL,
    statement_date      TEXT,
    due_date            TEXT,
    minimum_payment     REAL,
    last_payment_amount REAL,
    last_payment_date   TEXT,
    purchase_apr        REAL,
    is_overdue          INTEGER
);

-- Merchant offers (the card-linked offers many issuers run): typed in by you; nothing reads them from the banks.
CREATE TABLE IF NOT EXISTS card_offers (
    id          INTEGER PRIMARY KEY,
    account_id  TEXT NOT NULL REFERENCES accounts(id),
    merchant    TEXT NOT NULL,
    description TEXT,
    spend_min   REAL,           -- spend this much...
    reward_usd  REAL,           -- ...get this back (or its dollar value)
    match       TEXT,           -- substring of the charge description; defaults to merchant
    added       TEXT NOT NULL DEFAULT (date('now')),
    expires     TEXT,
    status      TEXT NOT NULL DEFAULT 'active'  -- active | done | dismissed
);

-- Credits that can't be seen as a statement credit (e.g. cash that lands in a partner app): marked used by hand.
CREATE TABLE IF NOT EXISTS benefit_usage (
    id           INTEGER PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES accounts(id),
    benefit_id   TEXT NOT NULL,
    period_start TEXT NOT NULL,
    amount_usd   REAL NOT NULL,
    note         TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT OR IGNORE INTO schema_version (version) VALUES (5);
