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
