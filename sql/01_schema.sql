-- A database holds one immutable input snapshot. Never drop review records.
CREATE TABLE IF NOT EXISTS input_snapshot (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    digest TEXT NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS customers (
    customer_id   TEXT PRIMARY KEY,
    full_name     TEXT NOT NULL,
    home_country  TEXT NOT NULL,
    opened_on     DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_transactions (
    row_id          BIGSERIAL PRIMARY KEY,
    transaction_id  TEXT,
    customer_id     TEXT,
    occurred_at     TEXT,
    amount          TEXT,
    currency        TEXT,
    type            TEXT,
    country         TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id  TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers,
    occurred_at     TIMESTAMP NOT NULL,
    amount          NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    currency        TEXT NOT NULL,
    type            TEXT NOT NULL,
    country         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tx_customer_time ON transactions (customer_id, occurred_at);

CREATE TABLE IF NOT EXISTS rejected_transactions (
    row_id          BIGINT NOT NULL REFERENCES raw_transactions,
    transaction_id  TEXT,
    reason          TEXT NOT NULL,
    PRIMARY KEY (row_id, reason)
);
