DROP TABLE IF EXISTS case_reports, alerts;

CREATE TABLE alerts (
    alert_id         SERIAL PRIMARY KEY,
    customer_id      TEXT NOT NULL REFERENCES customers,
    pattern          TEXT NOT NULL,
    window_start     TIMESTAMP NOT NULL,
    window_end       TIMESTAMP NOT NULL,
    total_amount     NUMERIC(14,2) NOT NULL,
    transaction_ids  TEXT[] NOT NULL,
    priority         REAL NOT NULL          -- 0 to 1, from the ranking model
);

CREATE TABLE case_reports (
    alert_id         INT PRIMARY KEY REFERENCES alerts ON DELETE CASCADE,
    summary          TEXT NOT NULL,
    recommendation   TEXT NOT NULL CHECK (recommendation IN ('escalate', 'dismiss', 'needs_more_info')),
    evidence_ids     TEXT[] NOT NULL,
    open_questions   TEXT[] NOT NULL,
    steps            JSONB NOT NULL,        -- which tools the investigator used
    written_by       TEXT NOT NULL,         -- model name, or 'offline template'
    decision         TEXT CHECK (decision IN ('escalated', 'dismissed')),
    decided_at       TIMESTAMP
);
