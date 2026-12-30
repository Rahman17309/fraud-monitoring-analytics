"""Build the point-in-time feature mart from the clean tables by running the SQL files in sql/.

    python src/features.py            # full extract  -> data/mart/payment_features.parquet, account_pairs.parquet
    connect(cutoff="2026-10-01")      # the same tables as they would have looked at that moment (used by the leakage test)

A cut-off hides every row that did not exist yet: payments and logins after it, complaints filed after it, accounts opened after
it, freezes made after it. If a feature of a payment made before the cut-off changes between the full and the cut extract, it was
using the future.
"""
from __future__ import annotations

import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
CLEAN, MART, SQL = ROOT / "data/clean", ROOT / "data/mart", ROOT / "sql"

# the column that says when each row came into existence
BIRTH = {"transactions": "ts", "login_events": "ts", "reports": "reported_ts", "accounts": "signup_ts",
         "account_actions": "action_ts", "txn_labels": "first_reported_ts", "alerts": "alert_ts"}


def connect(cutoff: str | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET threads = 4")
    for f in sorted(CLEAN.glob("*.parquet")):
        where = f" WHERE {BIRTH[f.stem]} < TIMESTAMP '{cutoff}'" if cutoff and f.stem in BIRTH else ""
        con.execute(f"CREATE VIEW {f.stem} AS SELECT * FROM '{f.as_posix()}'{where}")
    return con


def run_sql(con, name: str, **params) -> float:
    t0 = time.perf_counter()
    con.execute((SQL / name).read_text().format(**params))
    return time.perf_counter() - t0


def build(con) -> dict:
    return {name: run_sql(con, name) for name in ("10_account_links.sql", "20_payment_features.sql")}


def main() -> None:
    MART.mkdir(exist_ok=True)
    con = connect()
    secs = build(con)
    for t in ("payment_features", "account_pairs"):
        con.execute(f"COPY (SELECT * FROM {t} ORDER BY ALL) TO '{(MART / t).as_posix()}.parquet' (FORMAT parquet)")
        n = con.sql(f"SELECT count(*) FROM {t}").fetchall()[0][0]
        print(f"{t:18s} {n:>9,} rows")
    print("built in", ", ".join(f"{k} {v:.1f}s" for k, v in secs.items()))


if __name__ == "__main__":
    main()
