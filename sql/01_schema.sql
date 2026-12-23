-- Everything lands in raw_transactions as text first, so one bad value
-- cannot stop the whole load. Validation then sorts rows into
-- transactions (clean) or rejected_transactions (with a reason).
DROP TABLE IF EXISTS case_reports, alerts, rejected_transactions, transactions, raw_transactions, customers CASCADE;

CREATE TABLE customers (
    customer_id   TEXT PRIMARY KEY,
    full_name     TEXT NOT NULL,
    home_country  TEXT NOT NULL,
    opened_on     DATE NOT NULL
);

CREATE TABLE raw_transactions (
    row_id          BIGSERIAL PRIMARY KEY,
    transaction_id  TEXT,
    customer_id     TEXT,
    occurred_at     TEXT,
    amount          TEXT,
    currency        TEXT,
    type            TEXT,
    country         TEXT
);

CREATE TABLE transactions (
    transaction_id  TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers,
    occurred_at     TIMESTAMP NOT NULL,
    amount          NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    currency        TEXT NOT NULL,
    type            TEXT NOT NULL,
    country         TEXT NOT NULL
);
CREATE INDEX ON transactions (customer_id, occurred_at);

CREATE TABLE rejected_transactions (
    row_id          BIGINT NOT NULL REFERENCES raw_transactions,
    transaction_id  TEXT,
    reason          TEXT NOT NULL,
    PRIMARY KEY (row_id, reason)
);
