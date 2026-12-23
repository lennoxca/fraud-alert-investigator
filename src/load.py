"""Load the JSON files into PostgreSQL, validate them, and score the rules."""
from collections import Counter

from db import connect, read_json, run_sql_file

COLUMNS = ["transaction_id", "customer_id", "occurred_at", "amount", "currency", "type", "country"]

with connect() as conn:
    run_sql_file(conn, "01_schema.sql")
    with conn.cursor() as cur:
        with cur.copy("COPY customers FROM STDIN") as copy:
            for c in read_json("customers"):
                copy.write_row([c["customer_id"], c["full_name"], c["home_country"], c["opened_on"]])
        with cur.copy(f"COPY raw_transactions ({', '.join(COLUMNS)}) FROM STDIN") as copy:
            for t in read_json("transactions"):
                copy.write_row([t[col] for col in COLUMNS])
    run_sql_file(conn, "02_validate.sql")

    raw = conn.execute("SELECT count(*) FROM raw_transactions").fetchone()[0]
    clean = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    found = set(conn.execute("SELECT transaction_id, reason FROM rejected_transactions").fetchall())

planted = set(read_json("planted_errors").items())
totals, caught = Counter(r for _, r in planted), Counter(r for _, r in planted & found)
print(f"Loaded {raw} rows: {clean} clean, {raw - clean} rejected.\n")
for reason, total in sorted(totals.items()):
    print(f"  {'OK    ' if caught[reason] == total else 'MISSED'}  {reason:<22}{caught[reason]}/{total} caught")
if found - planted:
    print(f"\n  {len(found - planted)} good rows were rejected by mistake. Check your rules.")
