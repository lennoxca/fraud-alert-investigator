"""Flag suspicious activity with rules, then rank the alerts with a model.

Rules are easy to explain to a reviewer but also flag honest customers.
The model learns which alerts tend to be real, so reviewers see those first.
"""
import argparse
import json
import math

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from db import ROOT, connect, read_json, run_sql_file

HOME_REGION = {"CA", "US"}
PATTERNS = ["structuring", "rapid_movement", "account_takeover"]
FEATURES = ["count", "log_total", "times_typical", "hours_long", "similar_before", "no_history"] + PATTERNS
MODEL = ROOT / "models" / "ranking.json"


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
    if "currency" in tx:
        tx = tx[tx.currency == "CAD"]
    tx = tx.sort_values(["occurred_at", "transaction_id"])
    found = {
        "structuring": first_burst(similar_activity(tx, "structuring"), 3, pd.Timedelta(days=7)),
        "rapid_movement": rapid_movement(tx),
        "account_takeover": first_burst(similar_activity(tx, "account_takeover"), 4, pd.Timedelta(hours=3)),
    }
    return {pattern: rows for pattern, rows in found.items() if rows is not None}


def describe(tx, pattern, rows):
    """Turn an alert into the numbers that the model learns from."""
    start, end = rows.occurred_at.min(), rows.occurred_at.max()
    others = tx[tx.occurred_at < start]
    if "currency" in others:
        others = others[others.currency == "CAD"]
    total = round(float(rows.amount.sum()), 2)
    typical = float(others.amount.median()) if len(others) else None
    return {
        "pattern": pattern,
        "window_start": start,
        "window_end": end,
        "transaction_ids": list(rows.transaction_id),
        "total": total,
        "count": len(rows),
        "log_total": math.log10(total),
        "times_typical": min(total / len(rows) / typical, 500) if typical else 0.0,
        "no_history": int(typical is None),
        "hours_long": (end - start).total_seconds() / 3600,
        "similar_before": len(similar_activity(others, pattern)),
    }


def build_alerts(tx):
    found = []
    cad = tx[tx.currency == "CAD"] if "currency" in tx else tx
    for customer_id, group in cad.groupby("customer_id"):
        for pattern, hit in find_alerts(group).items():
            found.append({"customer_id": customer_id, **describe(group, pattern, hit)})
    return pd.DataFrame(found)


def features(alerts):
    x = alerts.copy()
    for pattern in PATTERNS:
        x[pattern] = (x.pattern == pattern).astype(int)
    return x[FEATURES].astype(float)


def pipeline():
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))


def save_model(model, path=MODEL):
    scaler, classifier = model.steps[0][1], model.steps[1][1]
    payload = {"version": 1, "features": FEATURES, "mean": scaler.mean_.tolist(),
               "scale": scaler.scale_.tolist(), "weights": classifier.coef_[0].tolist(),
               "intercept": float(classifier.intercept_[0])}
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, allow_nan=False))
    tmp.replace(path)


def score(alerts, path=MODEL):
    """Score new alerts from JSON parameters without loading the answer key."""
    data = json.loads(path.read_text())
    if data["version"] != 1 or data["features"] != FEATURES:
        raise ValueError("Model schema mismatch. Retrain the model.")
    x = (features(alerts) - data["mean"]) / data["scale"]
    logits = x.to_numpy() @ data["weights"] + data["intercept"]
    return [1 / (1 + math.exp(-max(-700, min(700, value)))) for value in logits]


def store(conn, alerts, source):
    run_sql_file(conn, "03_alerts.sql")
    for a in alerts.sort_values(["priority", "customer_id"], ascending=[False, True]).itertuples():
        conn.execute(
            "INSERT INTO alerts (customer_id, pattern, window_start, window_end, total_amount, "
            "transaction_ids, priority, score_source) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (customer_id, pattern, transaction_ids) DO UPDATE SET "
            "priority = EXCLUDED.priority, score_source = EXCLUDED.score_source "
            "WHERE NOT EXISTS (SELECT 1 FROM case_reports r WHERE r.alert_id = alerts.alert_id)",
            (a.customer_id, a.pattern, a.window_start.to_pydatetime(), a.window_end.to_pydatetime(),
             round(a.total, 2), a.transaction_ids, float(a.priority), source))


def evaluate(tx, alerts, labels):
    y = alerts.transaction_ids.map(lambda ids: any(t in labels for t in ids))
    x = features(alerts)
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    predictions = cross_val_predict(pipeline(), x, y, groups=alerts.customer_id,
                                    cv=cv, method="predict_proba")[:, 1]
    ranked = alerts.assign(priority=predictions, positive=y)
    owners = set(tx.loc[tx.transaction_id.isin(labels), "customer_id"])
    found = set(ranked.loc[y, "customer_id"])
    k = min(50, len(ranked))
    print(f"Customer recall: {len(found)}/{len(owners)}; alert precision: {y.sum()}/{len(y)}")
    for name, key in (("By total", "total"), ("By model", "priority")):
        top = ranked.sort_values([key, "customer_id"], ascending=[False, True]).head(k)
        print(f"{name}, top {k}: {top.positive.sum()}/{k}")
    print(f"Out-of-fold average precision: {average_precision_score(y, predictions):.4f}")
    cutoff = pd.Timestamp("2026-11-01")
    before = alerts.window_end < cutoff
    if y[before].nunique() == 2 and y[~before].nunique() == 2:
        later = pipeline().fit(x[before], y[before]).predict_proba(x[~before])[:, 1]
        print(f"November onward: {sum(~before)} alerts, {y[~before].sum()} positive, "
              f"average precision {average_precision_score(y[~before], later):.4f}")
    return ranked


def run(conn, mode):
    columns = ["transaction_id", "customer_id", "occurred_at", "amount", "type", "country", "currency"]
    rows = conn.execute("SELECT transaction_id, customer_id, occurred_at, amount::float8, type, country, "
                        "currency FROM transactions ORDER BY customer_id, occurred_at, transaction_id").fetchall()
    tx = pd.DataFrame(rows, columns=columns)
    alerts = build_alerts(tx)
    print(f"{len(tx)} clean rows, {(tx.currency == 'CAD').sum()} CAD, {len(alerts)} alerts.")
    if alerts.empty:
        run_sql_file(conn, "03_alerts.sql")
        return
    if mode == "score":
        alerts["priority"] = score(alerts)
        store(conn, alerts, "saved_model")
        return
    labels = read_json("fraud_labels")
    if mode == "train":
        y = alerts.transaction_ids.map(lambda ids: any(t in labels for t in ids))
        if y.nunique() < 2:
            raise ValueError("Training needs both positive and negative alerts.")
        save_model(pipeline().fit(features(alerts), y))
        print(f"Saved model to {MODEL}")
        return
    ranked = evaluate(tx, alerts, labels)
    if mode == "demo":
        store(conn, ranked, "out_of_fold")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["demo", "evaluate", "train", "score"], nargs="?", default="demo")
    args = parser.parse_args()
    with connect() as conn:
        run(conn, args.mode)


if __name__ == "__main__":
    main()
