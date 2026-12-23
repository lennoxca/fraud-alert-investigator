"""Flag suspicious activity with rules, then rank the alerts with a model.

Rules are easy to explain to a reviewer but also flag honest customers.
The model learns which alerts tend to be real, so reviewers see those first.
"""
import math

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from db import connect, read_json, run_sql_file

HOME_REGION = {"CA", "US"}
FEATURES = ["count", "log_total", "times_typical", "hours_long", "similar_before"]


def similar_activity(tx, pattern):
    """All of a customer's transactions of the kind that a pattern looks at."""
    if pattern == "structuring":
        return tx[(tx.type == "cash_deposit") & tx.amount.between(8000, 9999.99)]
    if pattern == "account_takeover":
        return tx[(tx.type == "card") & ~tx.country.isin(HOME_REGION)]
    return tx[(tx.type == "transfer_in") & (tx.amount >= 5000)]


def first_burst(tx, minimum, window):
    """Find the first group of at least `minimum` transactions inside `window`."""
    for start in tx.occurred_at:
        burst = tx[(tx.occurred_at >= start) & (tx.occurred_at <= start + window)]
        if len(burst) >= minimum:
            return burst
    return None


def rapid_movement(tx):
    """Find a large transfer in that mostly leaves again within 24 hours."""
    out = tx[tx.type == "transfer_out"]
    for _, incoming in similar_activity(tx, "rapid_movement").iterrows():
        gone = out[(out.occurred_at > incoming.occurred_at)
                   & (out.occurred_at <= incoming.occurred_at + pd.Timedelta(hours=24))
                   & (out.amount >= 0.8 * incoming.amount) & (out.amount <= incoming.amount)]
        if len(gone):
            return pd.concat([incoming.to_frame().T, gone.head(1)])
    return None


def find_alerts(tx):
    """Run every rule on one customer's transactions, sorted by time."""
    tx = tx.sort_values("occurred_at")
    found = {
        "structuring": first_burst(similar_activity(tx, "structuring"), 3, pd.Timedelta(days=7)),
        "rapid_movement": rapid_movement(tx),
        "account_takeover": first_burst(similar_activity(tx, "account_takeover"), 4, pd.Timedelta(hours=3)),
    }
    return {pattern: rows for pattern, rows in found.items() if rows is not None}


def describe(tx, pattern, rows):
    """Turn an alert into the numbers that the model learns from."""
    start, end = rows.occurred_at.min(), rows.occurred_at.max()
    others = tx[~tx.transaction_id.isin(rows.transaction_id)]
    total = float(rows.amount.sum())
    typical = float(others.amount.median()) if len(others) else 1.0
    return {
        "pattern": pattern,
        "window_start": start,
        "window_end": end,
        "transaction_ids": list(rows.transaction_id),
        "total": total,
        "count": len(rows),
        "log_total": math.log10(total),
        "times_typical": min(float(rows.amount.astype(float).mean()) / max(typical, 1.0), 500),
        "hours_long": (end - start).total_seconds() / 3600,
        "similar_before": int((similar_activity(others, pattern).occurred_at < start).sum()),
    }


def main():
    with connect() as conn:
        rows = conn.execute("SELECT transaction_id, customer_id, occurred_at, amount::float8, type, country "
                            "FROM transactions").fetchall()
        tx = pd.DataFrame(rows, columns=["transaction_id", "customer_id", "occurred_at", "amount", "type", "country"])

        found = []
        for customer_id, group in tx.groupby("customer_id"):
            for pattern, hit in find_alerts(group).items():
                found.append({"customer_id": customer_id, **describe(group, pattern, hit)})
        alerts = pd.DataFrame(found)

        # The labels are only used to train and score, never to raise an alert.
        labels = read_json("fraud_labels")
        alerts["is_fraud"] = [any(t in labels for t in ids) for ids in alerts.transaction_ids]

        # Each alert is scored by a model that never saw that alert in training.
        X = pd.concat([alerts[FEATURES], pd.get_dummies(alerts.pattern)], axis=1).astype(float)
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        folds = StratifiedKFold(5, shuffle=True, random_state=42)
        alerts["priority"] = cross_val_predict(model, X, alerts.is_fraud, cv=folds, method="predict_proba")[:, 1]

        run_sql_file(conn, "03_alerts.sql")
        for a in alerts.sort_values("priority", ascending=False).itertuples():
            conn.execute(
                "INSERT INTO alerts (customer_id, pattern, window_start, window_end, total_amount, "
                "transaction_ids, priority) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (a.customer_id, a.pattern, a.window_start.to_pydatetime(), a.window_end.to_pydatetime(),
                 round(a.total, 2), a.transaction_ids, float(a.priority)))

    owner = dict(zip(tx.transaction_id, tx.customer_id))
    fraudsters = {owner[t] for t in labels if t in owner}
    caught = set(alerts[alerts.is_fraud].customer_id)
    top = alerts.nlargest(50, "priority")
    print(f"Rules raised {len(alerts)} alerts from {len(tx)} transactions.")
    print(f"  Recall:    {len(caught)}/{len(fraudsters)} suspicious customers caught ({len(caught) / len(fraudsters):.0%})")
    print(f"  Precision: {alerts.is_fraud.sum()}/{len(alerts)} alerts were real ({alerts.is_fraud.mean():.0%})")
    print("Ranking model, scored on alerts it was not trained on:")
    print(f"  Precision in the top 50: {top.is_fraud.mean():.0%}")
    print(f"  Average precision:       {average_precision_score(alerts.is_fraud, alerts.priority):.2f}")


if __name__ == "__main__":
    main()
