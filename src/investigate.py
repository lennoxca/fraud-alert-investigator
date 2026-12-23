"""Investigate the highest priority alerts and draft a case report for each.

    python src/investigate.py --offline          free, fixed steps, no AI
    python src/investigate.py --limit 5          AI agent, needs ANTHROPIC_API_KEY

Safety choices:
- The agent can only call the four read-only lookups below. It never writes SQL.
- Lookups are locked to the customer in the alert.
- Every transaction it cites must be one it actually looked up.
- It only recommends. A person makes the decision in the dashboard.
"""
import argparse
import json
import os
from datetime import timedelta

from psycopg.rows import dict_row

from db import connect

MODEL = os.getenv("AGENT_MODEL", "claude-haiku-5-5")
MAX_TURNS = 8

SYSTEM = """You are a financial crime analyst's assistant. Investigate one alert and draft a case report.
Use the lookup tools before deciding. Look for innocent explanations as carefully as suspicious ones:
a cash business, travel, or a one-off large payment can all trigger these rules.
Only state facts that came from a tool. Never count or compare amounts yourself: use get_amount_comparison. Do not guess at identity, motive or guilt.
Finish by calling submit_case. A human reviewer makes the final decision."""

NO_INPUT = {"type": "object", "properties": {}}
TOOLS = [
    {"name": "get_customer_profile", "description": "Account age, home country and overall activity.",
     "input_schema": NO_INPUT},
    {"name": "get_alert_transactions", "description": "The transactions that triggered this alert.",
     "input_schema": NO_INPUT},
    {"name": "get_nearby_transactions",
     "description": "Other transactions just before and after the alert, up to 60 rows.",
     "input_schema": {"type": "object", "required": ["days"],
                      "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 30}}}},
    {"name": "get_normal_behaviour",
     "description": "Count, median and largest amount by transaction type and country, excluding the alert.",
     "input_schema": NO_INPUT},
    {"name": "get_amount_comparison", "description": "Compare the alert amount to the customer's normal behaviour.",
     "input_schema": NO_INPUT},
    {"name": "submit_case", "description": "Submit the finished case report.",
     "input_schema": {
         "type": "object",
         "required": ["summary", "recommendation", "evidence_ids", "open_questions"],
         "properties": {
             "summary": {"type": "string", "description": "3 to 5 plain sentences for a reviewer."},
             "recommendation": {"type": "string", "enum": ["escalate", "dismiss", "needs_more_info"]},
             "evidence_ids": {"type": "array", "items": {"type": "string"},
                              "description": "transaction_ids that support the summary."},
             "open_questions": {"type": "array", "items": {"type": "string"},
                                "description": "What the reviewer should check next."}}}},
]


class Lookups:
    """Read-only lookups for one alert. Remembers what was seen and used."""

    def __init__(self, conn, alert):
        self.conn, self.alert = conn, alert
        self.seen, self.steps = set(), []

    def query(self, sql, *params):
        with self.conn.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(sql, params).fetchall()
        self.seen.update(r["transaction_id"] for r in rows if "transaction_id" in r)
        return rows

    def get_customer_profile(self):
        return self.query(
            "SELECT c.customer_id, c.home_country, c.opened_on, count(*) AS transactions, "
            "min(t.occurred_at) AS first_seen FROM customers c JOIN transactions t USING (customer_id) "
            "WHERE c.customer_id = %s GROUP BY c.customer_id", self.alert["customer_id"])

    def get_alert_transactions(self):
        return self.query(
            "SELECT transaction_id, occurred_at, amount, currency, type, country FROM transactions "
            "WHERE customer_id = %s AND transaction_id = ANY(%s) ORDER BY occurred_at",
            self.alert["customer_id"], self.alert["transaction_ids"])
    
    def get_amount_comparison(self):
        return self.query(
            "WITH normal AS (SELECT type, percentile_cont(0.5) WITHIN GROUP (ORDER BY amount)::numeric(12,2) AS typical, "
            "max(amount) AS largest FROM transactions "
            "WHERE customer_id = %s AND transaction_id <> ALL(%s) GROUP BY type) "
            "SELECT t.type, count(*) AS flagged, n.typical, n.largest, "
            "count(*) FILTER (WHERE t.amount > n.typical) AS above_typical, "
            "count(*) FILTER (WHERE t.amount > n.largest) AS above_largest "
            "FROM transactions t LEFT JOIN normal n USING (type) "
            "WHERE t.customer_id = %s AND t.transaction_id = ANY(%s) GROUP BY t.type, n.typical, n.largest",
            self.alert["customer_id"], self.alert["transaction_ids"],
            self.alert["customer_id"], self.alert["transaction_ids"])

    def get_nearby_transactions(self, days):
        gap = timedelta(days=max(1, min(int(days), 30)))
        return self.query(
            "SELECT transaction_id, occurred_at, amount, currency, type, country FROM transactions "
            "WHERE customer_id = %s AND occurred_at BETWEEN %s AND %s AND transaction_id <> ALL(%s) "
            "ORDER BY occurred_at LIMIT 60",
            self.alert["customer_id"], self.alert["window_start"] - gap, self.alert["window_end"] + gap,
            self.alert["transaction_ids"])

    def get_normal_behaviour(self):
        return self.query(
            "SELECT type, country, count(*) AS transactions, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY amount)::numeric(12,2) AS median_amount, "
            "max(amount) AS largest_amount FROM transactions "
            "WHERE customer_id = %s AND transaction_id <> ALL(%s) GROUP BY type, country ORDER BY 3 DESC",
            self.alert["customer_id"], self.alert["transaction_ids"])

    def call(self, name, arguments):
        if name not in {t["name"] for t in TOOLS} - {"submit_case"}:
            raise ValueError(f"Unknown tool: {name}")
        result = getattr(self, name)(**arguments)
        self.steps.append({"tool": name, "input": arguments, "rows": len(result)})
        return result


def check_report(report, seen):
    """Return a problem with the report, or None if it is acceptable."""
    if report.get("recommendation") not in {"escalate", "dismiss", "needs_more_info"}:
        return "recommendation must be escalate, dismiss or needs_more_info."
    if not str(report.get("summary", "")).strip():
        return "summary is empty."
    for field in ("evidence_ids", "open_questions"):
        value = report.get(field)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return f"{field} must be a list of text values."
    if not report["evidence_ids"]:
        return "Cite at least one transaction_id."
    unknown = sorted(set(report["evidence_ids"]) - seen)
    if unknown:
        return f"These transaction_ids were never looked up: {unknown}. Cite only what you have seen."
    return None


def investigate_with_ai(client, lookups):
    """Let the model choose lookups until it submits a report that passes the checks."""
    alert = lookups.alert
    messages = [{"role": "user", "content":
                 f"Alert {alert['alert_id']}: possible {alert['pattern'].replace('_', ' ')} between "
                 f"{alert['window_start']} and {alert['window_end']}, total {alert['total_amount']}."}]
    for _ in range(MAX_TURNS):
        reply = client.messages.create(model=MODEL, max_tokens=4000, system=SYSTEM, tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": reply.content})
        calls = [block for block in reply.content if block.type == "tool_use"]
        if not calls:
            messages.append({"role": "user", "content": "Finish by calling submit_case."})
            continue
        results = []
        for call in calls:
            result = {"type": "tool_result", "tool_use_id": call.id}
            if call.name == "submit_case":
                problem = check_report(call.input, lookups.seen)
                if problem is None:
                    return call.input
                result.update(content=problem, is_error=True)
            else:
                try:
                    result["content"] = json.dumps(lookups.call(call.name, call.input), default=str)
                except (TypeError, ValueError) as error:
                    result.update(content=str(error), is_error=True)
            results.append(result)
        messages.append({"role": "user", "content": results})
    raise RuntimeError(f"No valid report after {MAX_TURNS} turns.")


def investigate_offline(lookups):
    """The same lookups in a fixed order with a template. This is not AI."""
    pattern = lookups.alert["pattern"]
    profile = lookups.call("get_customer_profile", {})[0]
    flagged = lookups.call("get_alert_transactions", {})
    normal = lookups.call("get_normal_behaviour", {})
    total = sum(t["amount"] for t in flagged)

    if pattern == "structuring":
        similar = [n for n in normal if n["type"] == "cash_deposit" and n["largest_amount"] >= 6500]
        what = f"{len(flagged)} cash deposits between $8,000 and $10,000 within a week"
        question = "Does the customer run a business that handles cash?"
    elif pattern == "account_takeover":
        similar = [n for n in normal if n["type"] == "card" and n["country"] not in ("CA", "US")]
        places = ", ".join(sorted({t["country"] for t in flagged}))
        what = f"{len(flagged)} card payments outside Canada and the US ({places}) within three hours"
        question = "Can the customer confirm they were travelling?"
    else:
        similar = [n for n in normal if n["type"] == "transfer_in" and n["largest_amount"] >= 5000]
        what = "a large transfer in that mostly left the account within 24 hours"
        question = "Who sent the money, and who received it?"

    history = sum(n["transactions"] for n in similar)
    if history >= 5:
        context, advice = f"The account has {history} other transactions of a similar kind, so this may be routine.", "dismiss"
    elif history or pattern == "rapid_movement":
        context, advice = f"The account has {history} similar transactions, which is not enough to explain it.", "needs_more_info"
    else:
        context, advice = "Nothing else on the account looks like this.", "escalate"
    return {
        "summary": f"This alert covers {what}, totalling ${total:,.2f}. {context} "
                   f"The account was opened on {profile['opened_on']} and has {profile['transactions']} transactions on file.",
        "recommendation": advice,
        "evidence_ids": [t["transaction_id"] for t in flagged],
        "open_questions": [question],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=5, help="how many alerts to investigate")
    parser.add_argument("--offline", action="store_true", help="use the free template instead of AI")
    args = parser.parse_args()

    client = None
    if not args.offline:
        import anthropic
        client = anthropic.Anthropic()

    with connect(autocommit=True) as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # Skip anything a reviewer has already decided.
            alerts = cur.execute(
                "SELECT a.* FROM alerts a LEFT JOIN case_reports r USING (alert_id) "
                "WHERE r.decision IS NULL ORDER BY a.priority DESC LIMIT %s", (args.limit,)).fetchall()
        for alert in alerts:
            lookups = Lookups(conn, alert)
            try:
                report = investigate_offline(lookups) if args.offline else investigate_with_ai(client, lookups)
            except RuntimeError as error:
                print(f"Alert {alert['alert_id']}: skipped. {error}")
                continue
            conn.execute(
                "INSERT INTO case_reports (alert_id, summary, recommendation, evidence_ids, open_questions, steps, written_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (alert_id) DO UPDATE SET "
                "(summary, recommendation, evidence_ids, open_questions, steps, written_by) = "
                "(EXCLUDED.summary, EXCLUDED.recommendation, EXCLUDED.evidence_ids, EXCLUDED.open_questions, "
                "EXCLUDED.steps, EXCLUDED.written_by)",
                (alert["alert_id"], report["summary"], report["recommendation"], report["evidence_ids"],
                 report["open_questions"], json.dumps(lookups.steps), "offline template" if args.offline else MODEL))
            print(f"Alert {alert['alert_id']} ({alert['pattern']}): {report['recommendation']}")


if __name__ == "__main__":
    main()
