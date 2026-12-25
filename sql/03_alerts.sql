CREATE TABLE IF NOT EXISTS alerts (
    alert_id         SERIAL PRIMARY KEY,
    customer_id      TEXT NOT NULL REFERENCES customers,
    pattern          TEXT NOT NULL,
    window_start     TIMESTAMP NOT NULL,
    window_end       TIMESTAMP NOT NULL,
    total_amount     NUMERIC(14,2) NOT NULL,
    transaction_ids  TEXT[] NOT NULL,
    priority         DOUBLE PRECISION NOT NULL CHECK (priority BETWEEN 0 AND 1),
    score_source     TEXT NOT NULL,
    UNIQUE (customer_id, pattern, transaction_ids)
);

CREATE TABLE IF NOT EXISTS case_reports (
    alert_id         INT PRIMARY KEY REFERENCES alerts,
    summary          TEXT NOT NULL,
    recommendation   TEXT NOT NULL CHECK (recommendation IN ('escalate', 'dismiss', 'needs_more_info')),
    evidence_ids     TEXT[] NOT NULL,
    open_questions   TEXT[] NOT NULL,
    steps            JSONB NOT NULL,        -- which tools the investigator used
    written_by       TEXT NOT NULL,         -- model name, or 'offline template'
    decision         TEXT CHECK (decision IN ('escalated', 'dismissed')),
    decided_at       TIMESTAMPTZ,
    CHECK ((decision IS NULL) = (decided_at IS NULL))
);
