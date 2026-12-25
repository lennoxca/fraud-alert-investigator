"""Import one snapshot exactly once. A changed input needs a new database."""
from hashlib import sha256

from db import ROOT, connect, read_json, run_sql_file

COLUMNS = ["transaction_id", "customer_id", "occurred_at", "amount", "currency", "type", "country"]


def snapshot_hash():
    digest = sha256()
    for name in ("customers", "transactions"):
        digest.update(sha256((ROOT / "data" / f"{name}.json").read_bytes()).digest())
    return digest.hexdigest()


def load(conn):
    run_sql_file(conn, "01_schema.sql")
    conn.execute("LOCK TABLE input_snapshot IN EXCLUSIVE MODE")
    digest = snapshot_hash()
    current = conn.execute("SELECT digest FROM input_snapshot").fetchone()
    if current:
        if current[0] != digest:
            raise ValueError("Inputs changed. Use a new database to preserve existing decisions.")
        print("Snapshot already loaded. Keeping existing reviews.")
        return
    if conn.execute("SELECT EXISTS (SELECT 1 FROM raw_transactions)").fetchone()[0]:
        raise ValueError("Existing database has no snapshot ID. Use a fresh database.")
    with conn.cursor() as cur:
        with cur.copy("COPY customers FROM STDIN") as copy:
            for c in read_json("customers"):
                copy.write_row([c["customer_id"], c["full_name"], c["home_country"], c["opened_on"]])
        with cur.copy(f"COPY raw_transactions ({', '.join(COLUMNS)}) FROM STDIN") as copy:
            for t in read_json("transactions"):
                copy.write_row([t.get(col) for col in COLUMNS])
    run_sql_file(conn, "02_validate.sql")
    conn.execute("INSERT INTO input_snapshot (digest) VALUES (%s)", (digest,))


def main():
    with connect() as conn:
        load(conn)
        raw = conn.execute("SELECT count(*) FROM raw_transactions").fetchone()[0]
        clean = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
        print(f"Loaded {raw} rows: {clean} clean, {raw - clean} rejected.")
        if (ROOT / "data" / "planted_errors.json").exists():
            found = set(conn.execute("SELECT transaction_id, reason FROM rejected_transactions").fetchall())
            expected = set(read_json("planted_errors").items())
            print(f"Matched {len(found & expected)}/{len(expected)} planted errors; "
                  f"{len(found - expected)} unexpected ID/reason pairs.")


if __name__ == "__main__":
    main()
