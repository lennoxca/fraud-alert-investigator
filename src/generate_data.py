"""Create synthetic bank data with planted fraud and planted data errors.

Nothing here is real. The answer keys (fraud_labels.json, planted_errors.json)
are kept apart from the transactions so later stages can be scored honestly.
"""
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)
DATA = Path(__file__).resolve().parent.parent / "data"
START = datetime(2026, 7, 1)
FIRST = ["Amina", "Liam", "Tariro", "Noah", "Mei", "Sofia", "Omar", "Chloe", "Raj", "Emma"]
LAST = ["Power", "Moyo", "Chen", "Walsh", "Patel", "Murphy", "Khan", "Silva", "Ryan", "Brown"]

customers = [
    {
        "customer_id": f"C{i:04d}",
        "full_name": f"{random.choice(FIRST)} {random.choice(LAST)}",
        "home_country": "CA",
        "opened_on": f"{random.randint(2010, 2025)}-{random.randint(1, 12):02d}-01",
    }
    for i in range(1, 1501)
]
transactions, fraud_labels, planted_errors = [], {}, {}


def add(customer_id, when, amount, kind, country="CA", currency="CAD", fraud=None):
    tid = f"T{len(transactions) + 1:06d}"
    transactions.append({
        "transaction_id": tid,
        "customer_id": customer_id,
        "occurred_at": when.strftime("%Y-%m-%dT%H:%M:%S"),
        "amount": f"{amount:.2f}",
        "currency": currency,
        "type": kind,
        "country": country,
    })
    if fraud:
        fraud_labels[tid] = fraud


def moment():
    return START + timedelta(days=random.randint(0, 165), hours=random.randint(7, 22),
                             minutes=random.randint(0, 59))


# Normal activity: each customer has their own typical spending size.
for c in customers:
    typical = random.uniform(20, 200)
    for _ in range(random.randint(20, 45)):
        add(c["customer_id"], moment(), max(1, random.lognormvariate(0, 0.7) * typical),
            random.choices(["card", "transfer_out", "transfer_in", "cash_deposit"], [70, 12, 12, 6])[0],
            country=random.choices(["CA", "US"], [96, 4])[0],
            currency=random.choices(["CAD", "USD", "EUR"], [94, 4, 2])[0])

chosen = random.sample([c["customer_id"] for c in customers], 210)
suspects, lookalikes = chosen[:90], chosen[90:]

for cid in suspects[:30]:      # Structuring: repeated cash deposits just under $10,000
    t = moment()
    for n in range(random.randint(2, 6)):
        add(cid, t + timedelta(days=n), random.uniform(7600, 9900), "cash_deposit", fraud="structuring")
for cid in suspects[30:60]:    # Rapid movement: money arrives and leaves within hours
    t, amount = moment(), random.uniform(4000, 20000)
    add(cid, t, amount, "transfer_in", fraud="rapid_movement")
    add(cid, t + timedelta(hours=random.randint(1, 20)), amount * random.uniform(0.85, 0.99),
        "transfer_out", fraud="rapid_movement")
for cid in suspects[60:]:      # Account takeover: burst of foreign card spending
    t = moment()
    for n in range(random.randint(3, 8)):
        add(cid, t + timedelta(minutes=random.randint(8, 25) * n), random.uniform(200, 1500), "card",
            country=random.choice(["RO", "BR", "TH"]), fraud="account_takeover")

# Honest customers who look suspicious, so the detector has to work for it.
for cid in lookalikes[:40]:    # Cash businesses that bank their takings every week
    for week in range(24):
        for n in range(random.randint(1, 4)):
            add(cid, START + timedelta(days=7 * week + n, hours=17), random.uniform(6500, 9900), "cash_deposit")
for cid in lookalikes[40:80]:  # Large one-off payments, such as a house deposit
    t, amount = moment(), random.uniform(5000, 30000)
    add(cid, t, amount, "transfer_in")
    add(cid, t + timedelta(hours=random.randint(2, 40)), amount * random.uniform(0.7, 1), "transfer_out")
for cid in lookalikes[80:]:    # Travellers using their card abroad
    t, country = moment(), random.choice(["RO", "BR", "TH", "FR"])
    for n in range(random.randint(15, 35)):
        add(cid, t + timedelta(hours=random.uniform(0, 160)), random.uniform(10, 350), "card", country=country)

# Planted data errors, only on normal rows.
normal = [t for t in transactions if t["transaction_id"] not in fraud_labels]
broken = random.sample(normal, 625)
errors = [
    ("invalid_amount", {"amount": "N/A"}),
    ("non_positive_amount", {"amount": "-50.00"}),
    ("invalid_date", {"occurred_at": "13/45/2026"}),
    ("unknown_customer", {"customer_id": "C9999"}),
    ("unsupported_currency", {"currency": "XXX"}),
    ("future_date", {"occurred_at": "2031-01-01T09:00:00"}),
]
for i, row in enumerate(broken[:600]):
    reason, change = errors[i % len(errors)]
    row.update(change)
    planted_errors[row["transaction_id"]] = reason
random.shuffle(transactions)
for row in broken[600:]:
    transactions.append(dict(row))
    planted_errors[row["transaction_id"]] = "duplicate_id"

DATA.mkdir(exist_ok=True)
for name, content in {"customers": customers, "transactions": transactions,
                      "fraud_labels": fraud_labels, "planted_errors": planted_errors}.items():
    (DATA / f"{name}.json").write_text(json.dumps(content, indent=1))
print(f"Created {len(customers)} customers and {len(transactions)} transactions "
      f"({len(fraud_labels)} suspicious, {len(planted_errors)} with data errors).")
