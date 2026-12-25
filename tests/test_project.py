"""Run with: pytest"""
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from detect import find_alerts
from investigate import check_report, investigate_with_ai

START = datetime(2026, 8, 1, 12)


def frame(*rows):
    return pd.DataFrame([{"transaction_id": f"T{i}", "occurred_at": START + timedelta(hours=h), "amount": a,
                          "type": k, "country": c} for i, (h, a, k, c) in enumerate(rows)])


def test_structuring_is_flagged():
    assert "structuring" in find_alerts(frame(*[(24 * d, 9500.0, "cash_deposit", "CA") for d in range(3)]))


def test_deposits_spread_over_months_are_not_flagged():
    assert find_alerts(frame(*[(24 * 30 * m, 9500.0, "cash_deposit", "CA") for m in range(3)])) == {}


def test_rapid_movement_is_flagged():
    assert "rapid_movement" in find_alerts(frame((0, 8000.0, "transfer_in", "CA"), (3, 7600.0, "transfer_out", "CA")))


def test_foreign_burst_is_flagged_but_local_burst_is_not():
    assert "account_takeover" in find_alerts(frame(*[(n / 4, 500.0, "card", "RO") for n in range(5)]))
    assert find_alerts(frame(*[(n / 4, 500.0, "card", "CA") for n in range(5)])) == {}


def good_report(**changes):
    return {"summary": "Text.", "recommendation": "escalate", "evidence_ids": ["T1"], "open_questions": [], **changes}


def test_report_cannot_cite_transactions_it_never_saw():
    assert check_report(good_report(), {"T1"}) is None
    assert "never looked up" in check_report(good_report(evidence_ids=["T1", "T999"]), {"T1"})


class FakeLookups:
    def __init__(self):
        self.alert = {"alert_id": 1, "pattern": "structuring", "window_start": START, "window_end": START, "total_amount": 1}
        self.seen = set()

    def call(self, name, arguments):
        self.seen.add("T1")
        return [{"transaction_id": "T1"}]


def fake_client(*turns):
    """Stands in for the AI service, so the tests are free and repeatable."""
    replies = iter(turns)

    def create(**kwargs):
        name, arguments = next(replies)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="x", name=name, input=arguments)])
    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_agent_must_fix_a_made_up_citation():
    client = fake_client(("get_alert_transactions", {}), ("submit_case", good_report(evidence_ids=["T999"])),
                         ("submit_case", good_report()))
    assert investigate_with_ai(client, FakeLookups())["evidence_ids"] == ["T1"]


def test_agent_stops_if_it_never_submits():
    with pytest.raises(RuntimeError):
        investigate_with_ai(fake_client(*[("get_alert_transactions", {})] * 8), FakeLookups())


def test_future_and_other_currency_do_not_change_features():
    from detect import describe
    tx = frame((-1, 100, "card", "CA"), (0, 8000, "transfer_in", "CA"), (4, 7500, "transfer_out", "CA"),
               (9, 50000, "card", "CA"), (-2, 9000, "card", "CA"))
    tx["currency"] = ["CAD", "CAD", "CAD", "CAD", "USD"]
    hit = find_alerts(tx)["rapid_movement"]
    data = describe(tx, "rapid_movement", hit)
    assert data == describe(tx.iloc[:3], "rapid_movement", hit)
    assert data["times_typical"] == 77.5


def test_cross_currency_transfer_is_not_a_match():
    tx = frame((0, 8000, "transfer_in", "CA"), (1, 7500, "transfer_out", "CA"))
    tx["currency"] = ["CAD", "EUR"]
    assert find_alerts(tx) == {}


def test_no_history_is_not_a_fake_one_dollar_baseline():
    from detect import describe
    tx = frame((0, 8000, "transfer_in", "CA"), (1, 7500, "transfer_out", "CA"))
    data = describe(tx, "rapid_movement", tx)
    assert data["no_history"] == 1 and data["times_typical"] == 0


def test_saved_model_matches_sklearn_without_labels(tmp_path, monkeypatch):
    import detect
    rows = pd.DataFrame([{"pattern": "account_takeover", "count": x, "log_total": 2, "times_typical": x,
                         "hours_long": 1, "similar_before": 0, "no_history": 0} for x in range(4, 10)])
    x = detect.features(rows)
    model = detect.pipeline().fit(x, [0, 0, 0, 1, 1, 1])
    file = tmp_path / "ranking.json"
    detect.save_model(model, file)
    monkeypatch.setattr(detect, "read_json", lambda *_: pytest.fail("Scoring read labels"))
    assert detect.score(rows, file) == pytest.approx(model.predict_proba(x)[:, 1], abs=1e-12)


@pytest.mark.parametrize("changes", [{"summary": None}, {"evidence_ids": ["T1", "T1"]},
                                      {"recommendation": ["escalate"]}])
def test_bad_report_rejected(changes):
    assert check_report(good_report(**changes), {"T1"}) is not None


def test_decisions_cannot_be_overwritten(monkeypatch):
    import sqlite3
    import app
    from fastapi.testclient import TestClient
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.execute("CREATE TABLE case_reports (alert_id INT, decision TEXT, decided_at TEXT)")
    db.execute("INSERT INTO case_reports VALUES (1, NULL, NULL)")
    db.create_function("now", 0, lambda: "2026-12-01")
    monkeypatch.setattr(app, "query", lambda sql, *args: db.execute(sql.replace("%s", "?"), args).fetchall())
    with TestClient(app.app) as c:
        url = "/api/alerts/1/decision"
        assert c.post(url, json={"decision": "escalated"}).status_code == 200
        assert c.post(url, json={"decision": "dismissed"}).status_code == 409
        assert c.post(url, json={"decision": "invalid"}).status_code == 422
    assert db.execute("SELECT decision FROM case_reports").fetchone()[0] == "escalated"
    db.close()


def test_no_destructive_schema_reset():
    root = Path(__file__).resolve().parents[1]
    schema = (root / "sql/03_alerts.sql").read_text().upper()
    assert "DROP TABLE" not in schema and "ON DELETE CASCADE" not in schema
    assert "UNIQUE (CUSTOMER_ID, PATTERN, TRANSACTION_IDS)" in schema
