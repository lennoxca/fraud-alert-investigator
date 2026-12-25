"""Reviewer dashboard. Run with: python src/app.py, then open http://localhost:8000"""
from datetime import timedelta
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from pydantic import BaseModel

from db import ROOT, connect

app = FastAPI(title="Fraud Alert Investigator")


class Decision(BaseModel):
    decision: Literal["escalated", "dismissed"]


def query(sql, *params):
    with connect(row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


@app.get("/api/alerts")
def list_alerts():
    return query("SELECT a.alert_id, a.customer_id, a.pattern, a.window_start, a.total_amount::float8, a.priority, a.score_source, "
                 "r.recommendation, r.decision FROM alerts a LEFT JOIN case_reports r USING (alert_id) "
                 "ORDER BY a.priority DESC, a.alert_id")


@app.get("/api/alerts/{alert_id}")
def get_alert(alert_id: int):
    rows = query("SELECT a.*, a.total_amount::float8 AS total_amount, c.home_country, c.opened_on, r.summary, "
                 "r.recommendation, r.evidence_ids, r.open_questions, r.steps, r.written_by, r.decision, r.decided_at "
                 "FROM alerts a JOIN customers c USING (customer_id) LEFT JOIN case_reports r USING (alert_id) "
                 "WHERE a.alert_id = %s", alert_id)
    if not rows:
        raise HTTPException(404, "Alert not found")
    alert = rows[0]
    alert["transactions"] = query(
        "SELECT transaction_id, occurred_at, amount::float8, currency, type, country, transaction_id = ANY(%s) AS flagged "
        "FROM transactions WHERE customer_id = %s AND occurred_at BETWEEN %s AND %s ORDER BY occurred_at",
        alert["transaction_ids"], alert["customer_id"],
        alert["window_start"] - timedelta(days=30), alert["window_end"] + timedelta(days=30))
    alert["evidence"] = query(
        "SELECT transaction_id, occurred_at, amount::float8, currency, type, country "
        "FROM transactions WHERE customer_id = %s AND transaction_id = ANY(%s) ORDER BY occurred_at",
        alert["customer_id"], alert["evidence_ids"] or [])
    return alert


@app.post("/api/alerts/{alert_id}/decision")
def decide(alert_id: int, body: Decision):
    rows = query("UPDATE case_reports SET decision = %s, decided_at = now() WHERE alert_id = %s AND decision IS NULL RETURNING alert_id",
                 body.decision, alert_id)
    if not rows:
        raise HTTPException(409, "This alert has no report or already has a recorded decision.")
    return {"decision": body.decision}


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
