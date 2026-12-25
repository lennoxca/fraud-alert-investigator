"""Optional PostgreSQL checks in a temporary schema, rolled back after each test."""
import os
from pathlib import Path
import sys
from datetime import datetime
from uuid import uuid4

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import detect
import load
from db import run_sql_file

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL for PostgreSQL tests")


@pytest.fixture
def db():
    import psycopg
    with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn:
        schema = "test_" + uuid4().hex
        conn.execute(f"CREATE SCHEMA {schema}")
        conn.execute(f"SET LOCAL search_path = {schema}, pg_catalog")
        run_sql_file(conn, "01_schema.sql")
        conn.execute("INSERT INTO customers VALUES ('C1','Demo','CA','2020-01-01')")
        try:
            yield conn
        finally:
            conn.rollback()


def test_sql_rejects_real_calendar_error_without_losing_valid_row(db):
    db.execute("""INSERT INTO raw_transactions
        (transaction_id, customer_id, occurred_at, amount, currency, type, country) VALUES
        ('bad','C1','2026-02-30T12:00:00','10','CAD','card','CA'),
        ('big','C1','2026-02-28T12:00:00','999999999999','CAD','card','CA'),
        ('ok','C1','2026-02-28T12:00:00','10','CAD','card','CA')""")
    run_sql_file(db, "02_validate.sql")
    assert db.execute("SELECT transaction_id FROM transactions").fetchall() == [("ok",)]
    assert set(db.execute("SELECT transaction_id, reason FROM rejected_transactions").fetchall()) == {
        ("bad", "invalid_date"), ("big", "invalid_amount")}


def test_review_survives_reranking_and_reload(db, monkeypatch):
    db.execute("INSERT INTO input_snapshot (digest) VALUES ('same')")
    monkeypatch.setattr(load, "snapshot_hash", lambda: "same")
    a = pd.DataFrame([dict(customer_id="C1", pattern="structuring", window_start=datetime(2026, 8, 1),
                           window_end=datetime(2026, 8, 2), total=27000, transaction_ids=["A", "B", "C"],
                           priority=0.9)])
    detect.store(db, a, "out_of_fold")
    db.execute("""INSERT INTO case_reports
        (alert_id, summary, recommendation, evidence_ids, open_questions, steps, written_by, decision, decided_at)
        VALUES (1, 'Example', 'escalate', ARRAY['A'], ARRAY[]::text[], '[]', 'template', 'escalated', now())""")
    load.load(db)
    detect.store(db, a.assign(priority=0.1), "saved_model")
    assert db.execute("SELECT priority, decision FROM alerts JOIN case_reports USING (alert_id)").fetchall() == [
        (0.9, "escalated")]
    monkeypatch.setattr(load, "snapshot_hash", lambda: "changed")
    with pytest.raises(ValueError, match="Inputs changed"):
        load.load(db)
