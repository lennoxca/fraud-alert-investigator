"""Shared database connection and file helpers."""
import json
import os
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://localhost/fraud_review")


def connect(**kwargs):
    return psycopg.connect(DATABASE_URL, **kwargs)


def read_json(name):
    return json.loads((ROOT / "data" / f"{name}.json").read_text())


def run_sql_file(conn, name):
    conn.execute((ROOT / "sql" / name).read_text())
