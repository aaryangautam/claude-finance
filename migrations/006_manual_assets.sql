-- 006: Manual assets and liabilities: things no bank feed reports (car, property, an unlinked 401k, collectibles, a private loan).
-- Each value update is a dated row, so net worth history uses the value that was current on each date.
CREATE TABLE IF NOT EXISTS manual_assets (
    id           TEXT PRIMARY KEY,                -- slug, e.g. 'car', 'workplace_401k'
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL,                   -- vehicle | real_estate | retirement | cash | collectible | other | loan
    currency     TEXT NOT NULL DEFAULT 'USD',
    is_liability INTEGER NOT NULL DEFAULT 0,
    note         TEXT,
    archived     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS manual_asset_values (
    asset_id     TEXT NOT NULL REFERENCES manual_assets(id),
    date         TEXT NOT NULL,
    value_native REAL NOT NULL,                   -- always entered positive; is_liability flips the sign in net worth
    value_usd    REAL NOT NULL,
    PRIMARY KEY (asset_id, date)
);

INSERT OR IGNORE INTO schema_version (version) VALUES (6);
