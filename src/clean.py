"""Raw extracts -> validated transactions, accounts, labels and alerts, as DuckDB SQL.

Fraud data has two kinds of problems. The ordinary ones (retried rows, mixed time zones, a week of paise, status
codes from two systems) break totals. The dangerous ones break the fraud logic itself: a placeholder device id
makes thousands of strangers look like one ring, QA accounts look like the riskiest customers in the book, and a
duplicate report counts one scam twice. Each rule is logged with the rows it touched (data/clean/dq_log.csv), removed
rows go to quarantine.parquet, and the build stops if a validation check fails. This script never reads data/truth/.

Outputs: data/clean/*.parquet (row level, not committed), data/mart/*.csv (committed), dq_log.csv, validation.json
Run:  python src/clean.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
RAW, CLEAN, MART = DATA / "raw", DATA / "clean", DATA / "mart"
START, END, SNAPSHOT = "2026-06-01", "2026-12-27", "2026-12-28"
IST_OFFSET_MIN = 330                 # India has one time zone and no daylight saving, so UTC -> IST is a fixed +5:30
PAISE_RATIO = 50                     # a source-channel-day whose median is 50x its usual median was written in paise
PLACEHOLDERS = ("00000000-0000-0000-0000-000000000000", "unknown", "")
LEDGER_TOL = 1.00                    # Rs per day and channel
CATEGORIES = ["Grocery", "Food & Dining", "Recharge & Bills", "Fuel", "Fashion", "Pharmacy", "Electronics", "Travel", "Gaming", "Education"]

LOG, CHECKS = [], []


def q(con, sql):
    return con.execute(sql).fetchone()[0]


def log(rule, table, what, rows, action):
    LOG.append({"rule_id": rule, "table": table, "rule": what, "rows": int(rows), "action": action})
    print(f"  {rule:<4} {table:<15} {rows:>8,}  {action:<12} {what}")


def check(name, ok, detail):
    CHECKS.append({"check": name, "passed": bool(ok), "detail": detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> int:
    CLEAN.mkdir(parents=True, exist_ok=True); MART.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(); con.execute("SET threads = 1")
    for f in sorted(RAW.glob("*.csv")):
        con.execute(f"CREATE TABLE raw_{f.stem} AS SELECT row_number() OVER () AS _row, * FROM read_csv('{f.as_posix()}', header = true, all_varchar = true)")
    con.execute("CREATE TABLE quarantine (source_table VARCHAR, source_key VARCHAR, rule_id VARCHAR, detail VARCHAR)")
    ph = ", ".join(f"'{p}'" for p in PLACEHOLDERS)

    # ------------------------------------------------------------------ accounts
    print("accounts")
    con.execute(f"""CREATE TABLE accounts AS
        WITH p AS (SELECT *, regexp_replace(phone, '[^0-9]', '', 'g') AS digits FROM raw_accounts)
        SELECT account_id, CAST(signup_ts AS TIMESTAMP) AS signup_ts, city, address_hash,
               CASE WHEN length(digits) = 12 AND digits LIKE '91%' THEN substr(digits, 3)
                    WHEN length(digits) = 11 AND digits LIKE '0%' THEN substr(digits, 2)
                    WHEN length(digits) = 10 THEN digits END AS phone_n,
               upper(kyc_level) AS kyc_level, upper(kyc_level) = 'INTERNAL' AS is_internal
        FROM p""")
    con.execute("""CREATE OR REPLACE TABLE accounts AS SELECT * EXCLUDE (phone_n),
                   CASE WHEN regexp_full_match(phone_n, '[6-9][0-9]{9}') THEN phone_n END AS phone FROM accounts""")
    log("A1", "accounts", "phone written four ways (+91, 0-prefix, 91-xxxxx-xxxxx, bare): normalised to 10 digits",
        q(con, "SELECT count(*) FROM raw_accounts WHERE NOT regexp_full_match(phone, '[0-9]{10}')"), "fixed")
    log("A2", "accounts", "phone not a valid 10-digit mobile number after normalising", q(con, "SELECT count(*) FROM accounts WHERE phone IS NULL"), "set null")
    log("A3", "accounts", "KYC level in lower case", q(con, "SELECT count(*) FROM raw_accounts WHERE kyc_level <> upper(kyc_level)"), "fixed")
    log("A4", "accounts", "internal QA accounts (KYC level INTERNAL) flagged", q(con, "SELECT count(*) FROM accounts WHERE is_internal"), "flagged")

    # ------------------------------------------------------------------ merchants
    con.execute("""CREATE TABLE merchants AS SELECT merchant_id, merchant_name, city,
        CASE WHEN regexp_matches(lower(category), 'food') THEN 'Food & Dining'
             WHEN regexp_matches(lower(category), 'recharge') THEN 'Recharge & Bills'
             ELSE upper(substr(category, 1, 1)) || lower(substr(category, 2)) END AS category FROM raw_merchants""")
    con.execute("UPDATE merchants SET category = 'Food & Dining' WHERE category = 'Food & dining'")
    log("M1", "merchants", "category spelling standardised (AND / & / slash, capitals)",
        q(con, "SELECT count(*) FROM raw_merchants r JOIN merchants m USING (merchant_id) WHERE r.category <> m.category"), "fixed")

    # ------------------------------------------------------------------ transactions
    print("transactions")
    n_raw = q(con, "SELECT count(*) FROM raw_transactions")
    con.execute("""CREATE TABLE t0 AS SELECT * FROM raw_transactions
                   QUALIFY row_number() OVER (PARTITION BY txn_id ORDER BY ingested_at, _row) = 1""")
    log("T1", "transactions", "switch retry re-sent a row with the same txn_id (kept the first one ingested)", n_raw - q(con, "SELECT count(*) FROM t0"), "dropped")
    con.execute(f"""CREATE TABLE t1 AS SELECT *,
        CASE WHEN event_time LIKE '%Z' THEN CAST(replace(replace(event_time, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL {IST_OFFSET_MIN} MINUTE
             WHEN event_time LIKE '%+05:30' THEN CAST(replace(replace(event_time, 'T', ' '), '+05:30', '') AS TIMESTAMP)
             ELSE CAST(event_time AS TIMESTAMP) END AS ts,
        CASE WHEN event_time LIKE '%Z' THEN 'UTC' WHEN event_time LIKE '%+05:30' THEN 'IST offset' ELSE 'IST naive' END AS ts_format
        FROM t0""")
    log("T2", "transactions", "event time in UTC ('Z', switch feed before 5 Oct): converted to IST",
        q(con, "SELECT count(*) FROM t1 WHERE ts_format = 'UTC'"), "fixed")
    log("T3", "transactions", "UTC rows whose IST date differs from the date written",
        q(con, "SELECT count(*) FROM t1 WHERE ts_format = 'UTC' AND CAST(ts AS DATE) <> CAST(substr(event_time, 1, 10) AS DATE)"), "re-dated")
    con.execute("""CREATE TABLE t2 AS SELECT * EXCLUDE (status),
        CASE WHEN status IN ('00', 'SUCCESS', 'Success', 'S') THEN 'SUCCESS' ELSE 'FAILED' END AS status,
        CASE WHEN status = 'ZM' THEN 'WRONG_PIN' WHEN status = 'U16' THEN 'RISK_LIMIT' WHEN status = 'Z9' THEN 'INSUFFICIENT_FUNDS'
             WHEN status = 'U30' THEN 'DEBIT_FAILED' WHEN status = 'FAILED' THEN 'UNSPECIFIED' END AS fail_reason,
        status AS status_raw FROM t1""")
    log("T4", "transactions", "status codes from two systems ('00', 'S', 'Success', 'ZM', 'U16' ...) mapped to SUCCESS / FAILED with a reason",
        q(con, "SELECT count(*) FROM t2 WHERE status_raw NOT IN ('SUCCESS', 'FAILED')"), "mapped")

    # QA accounts: payer or payee
    con.execute("""INSERT INTO quarantine SELECT 'transactions', txn_id, 'T5', 'internal QA account' FROM t2
                   WHERE account_id IN (SELECT account_id FROM accounts WHERE is_internal) OR counterparty_id IN (SELECT account_id FROM accounts WHERE is_internal)""")
    log("T5", "transactions", "payer or payee is an internal QA account", q(con, "SELECT count(*) FROM quarantine WHERE rule_id = 'T5'"), "quarantined")
    con.execute("CREATE TABLE t3 AS SELECT * FROM t2 WHERE txn_id NOT IN (SELECT source_key FROM quarantine WHERE rule_id = 'T5')")

    # paise: source x channel x day whose median is far above that source-channel's usual median
    con.execute(f"""CREATE TABLE paise_days AS
        WITH d AS (SELECT source, channel, CAST(ts AS DATE) AS d, median(CAST(amount AS DOUBLE)) AS med, count(*) AS n
                   FROM t3 WHERE txn_type = 'PAYMENT' GROUP BY ALL),
             u AS (SELECT *, median(med) OVER (PARTITION BY source, channel) AS usual FROM d)
        SELECT source, channel, d, med, usual, n FROM u WHERE med >= {PAISE_RATIO} * usual""")
    con.execute("""CREATE TABLE t4 AS SELECT t.* EXCLUDE (amount),
        CASE WHEN p.d IS NOT NULL THEN CAST(t.amount AS DOUBLE) / 100 ELSE CAST(t.amount AS DOUBLE) END AS amount, p.d IS NOT NULL AS paise_fixed
        FROM t3 t LEFT JOIN paise_days p ON p.source = t.source AND p.channel = t.channel AND p.d = CAST(t.ts AS DATE) AND t.txn_type = 'PAYMENT'""")
    days_ = q(con, "SELECT string_agg(DISTINCT source || ' ' || channel, ', ') || ': ' || count(*) || ' days, ' || min(d) || ' to ' || max(d) FROM paise_days")
    log("T6", "transactions", f"amount written in paise ({days_}): divided by 100", q(con, "SELECT count(*) FROM t4 WHERE paise_fixed"), "fixed")

    # device placeholders
    log("T7", "transactions", "placeholder device id (all-zero UUID, 'unknown' or blank from an old app build)",
        q(con, f"SELECT count(*) FROM t4 WHERE coalesce(device_id, '') IN ({ph}) AND txn_type = 'PAYMENT'"), "set null")
    log("T8", "transactions", "  ... accounts affected",
        q(con, f"SELECT count(DISTINCT account_id) FROM t4 WHERE coalesce(device_id, '') IN ({ph}) AND txn_type = 'PAYMENT'"), "info")

    # reversals
    con.execute("""CREATE TABLE reversals AS SELECT txn_id AS reversal_id, ref_txn_id AS txn_id, ts AS reversed_ts, -amount AS reversed_amount FROM t4 WHERE txn_type = 'REVERSAL'""")
    log("T9", "transactions", "reversal rows moved to their own table and linked to the payment they undo", q(con, "SELECT count(*) FROM reversals"), "moved")
    con.execute(f"""CREATE TABLE transactions AS
        SELECT t.txn_id, t.ts, CAST(t.ts AS DATE) AS txn_date, t.account_id, t.counterparty_id,
               CASE WHEN t.channel = 'P2M' THEN 'merchant' WHEN t.channel = 'P2P' THEN 'account' WHEN t.channel = 'WALLET_LOAD' THEN 'bank_in' ELSE 'bank_out' END AS counterparty_type,
               t.channel, round(t.amount, 2) AS amount, t.status, t.fail_reason,
               CASE WHEN coalesce(t.device_id, '') IN ({ph}) THEN NULL ELSE t.device_id END AS device_id,
               t.source, CAST(t.ingested_at AS TIMESTAMP) AS ingested_at, r.reversed_ts, coalesce(r.reversed_amount, 0) AS reversed_amount
        FROM t4 t LEFT JOIN reversals r USING (txn_id) WHERE t.txn_type = 'PAYMENT' ORDER BY t.ts, t.txn_id""")
    con.execute(f"""INSERT INTO quarantine SELECT 'transactions', txn_id, 'T10', 'event time outside the extract period' FROM transactions
                    WHERE ts < TIMESTAMP '{START}' OR ts >= TIMESTAMP '{SNAPSHOT}'""")
    log("T10", "transactions", "event time outside 1 Jun to 27 Dec 2026", q(con, "SELECT count(*) FROM quarantine WHERE rule_id = 'T10'"), "quarantined")
    con.execute("DELETE FROM transactions WHERE txn_id IN (SELECT source_key FROM quarantine WHERE rule_id = 'T10')")

    # ------------------------------------------------------------------ logins
    print("logins")
    n_lg = q(con, "SELECT count(*) FROM raw_login_events")
    con.execute(f"""CREATE TABLE login_events AS SELECT event_id, CAST(replace(replace(event_time, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL {IST_OFFSET_MIN} MINUTE AS ts,
                    account_id, event, device_id FROM raw_login_events QUALIFY row_number() OVER (PARTITION BY event_id ORDER BY _row) = 1""")
    log("L1", "login_events", "same event delivered twice", n_lg - q(con, "SELECT count(*) FROM login_events"), "dropped")
    log("L2", "login_events", "event time in UTC: converted to IST", q(con, "SELECT count(*) FROM login_events"), "fixed")

    # ------------------------------------------------------------------ fraud reports -> one label per transaction
    print("labels")
    con.execute("""INSERT INTO quarantine SELECT 'fraud_reports', report_id, 'F1', 'txn_ref ' || txn_ref || ' not found' FROM raw_fraud_reports
                   WHERE txn_ref NOT IN (SELECT txn_id FROM transactions)""")
    log("F1", "fraud_reports", "report quotes a transaction reference that does not exist (typo)", q(con, "SELECT count(*) FROM quarantine WHERE rule_id = 'F1'"), "quarantined")
    con.execute("""CREATE TABLE reports AS SELECT report_id, txn_ref AS txn_id, account_id, CAST(reported_ts AS TIMESTAMP) AS reported_ts, channel, outcome
                   FROM raw_fraud_reports WHERE txn_ref IN (SELECT txn_id FROM transactions)""")
    con.execute("""CREATE TABLE txn_labels AS
        SELECT txn_id, min(reported_ts) AS first_reported_ts, count(*) AS n_reports, string_agg(DISTINCT channel, '+' ORDER BY channel) AS channels,
               CASE WHEN bool_or(outcome = 'CONFIRMED') THEN 'CONFIRMED' WHEN bool_or(outcome = 'PENDING') THEN 'PENDING' ELSE 'REJECTED' END AS outcome
        FROM reports GROUP BY txn_id""")
    log("F2", "fraud_reports", "second report of the same transaction (complaint and bank notification): one label kept, first report date",
        q(con, "SELECT count(*) FROM reports") - q(con, "SELECT count(*) FROM txn_labels"), "merged")
    log("F3", "fraud_reports", "dispute rejected on investigation: labelled not fraud", q(con, "SELECT count(*) FROM txn_labels WHERE outcome = 'REJECTED'"), "labelled")
    log("F4", "fraud_reports", "still under investigation at the snapshot: label unknown", q(con, "SELECT count(*) FROM txn_labels WHERE outcome = 'PENDING'"), "labelled")
    con.execute("""CREATE TABLE account_actions AS SELECT account_id, CAST(action_ts AS TIMESTAMP) AS action_ts, action, reason FROM raw_account_actions""")

    # ------------------------------------------------------------------ legacy alerts
    con.execute("""CREATE TABLE alerts AS SELECT a.alert_id, a.txn_id, a.rule_code, CAST(a.alert_ts AS TIMESTAMP) AS alert_ts, a.decision,
                   a.txn_id IN (SELECT source_key FROM quarantine WHERE rule_id = 'T5') AS is_internal
                   FROM raw_rule_alerts a""")
    log("R1", "rule_alerts", "alert raised on an internal QA account's transaction (kept, flagged: they used review capacity)",
        q(con, "SELECT count(*) FROM alerts WHERE is_internal"), "flagged")

    # ------------------------------------------------------------------ validation
    print("validation")
    check("txn_id unique", q(con, "SELECT count(*) = count(DISTINCT txn_id) FROM transactions"), f"{q(con, 'SELECT count(*) FROM transactions'):,} rows")
    con.execute("""CREATE TABLE tie AS
        SELECT l.txn_date, l.channel, CAST(l.success_count AS INT) AS ledger_n, CAST(l.gross_amount AS DOUBLE) AS ledger_amt,
               coalesce(c.n, 0) AS clean_n, coalesce(c.amt, 0) AS clean_amt
        FROM (SELECT CAST(txn_date AS DATE) AS txn_date, channel, success_count, gross_amount FROM raw_ledger_daily) l
        FULL JOIN (SELECT txn_date, channel, count(*) AS n, sum(amount) AS amt FROM transactions WHERE status = 'SUCCESS' GROUP BY ALL) c USING (txn_date, channel)""")
    bad = q(con, f"SELECT count(*) FROM tie WHERE ledger_n IS DISTINCT FROM clean_n OR abs(coalesce(ledger_amt, 0) - clean_amt) > {LEDGER_TOL}")
    check("every day and channel ties to the finance ledger", bad == 0, f"{q(con, 'SELECT count(*) FROM tie') - bad:,} of {q(con, 'SELECT count(*) FROM tie'):,} day-channels within Rs {LEDGER_TOL:.2f} and exact on count")
    check("no QA account in the clean table", q(con, "SELECT count(*) FROM transactions WHERE account_id IN (SELECT account_id FROM accounts WHERE is_internal) OR counterparty_id IN (SELECT account_id FROM accounts WHERE is_internal)") == 0, "payer and payee")
    check("no placeholder device ids", q(con, f"SELECT count(*) FROM transactions WHERE device_id IN ({ph})") == 0, "null instead")
    check("every event inside the period", q(con, f"SELECT count(*) FROM transactions WHERE ts < TIMESTAMP '{START}' OR ts >= TIMESTAMP '{SNAPSHOT}'") == 0, f"{START} to {END}")
    check("every reversal undoes one successful merchant payment, for no more than it", q(con, """SELECT count(*) FROM reversals r LEFT JOIN transactions t USING (txn_id)
          WHERE t.txn_id IS NULL OR t.status <> 'SUCCESS' OR t.channel <> 'P2M' OR r.reversed_amount > t.amount + 0.005 OR r.reversed_ts < t.ts""") == 0,
          f"{q(con, 'SELECT count(*) FROM reversals'):,} reversals")
    check("every label is reported after its transaction", q(con, "SELECT count(*) FROM txn_labels l JOIN transactions t USING (txn_id) WHERE l.first_reported_ts < t.ts") == 0,
          f"{q(con, 'SELECT count(*) FROM txn_labels'):,} labels")
    check("every report is visible at the snapshot", q(con, f"SELECT count(*) FROM reports WHERE reported_ts >= TIMESTAMP '{SNAPSHOT}'") == 0, "nothing from the future")
    check("every alert points to a transaction", q(con, "SELECT count(*) FROM alerts WHERE txn_id NOT IN (SELECT txn_id FROM t2)") == 0, f"{q(con, 'SELECT count(*) FROM alerts'):,} alerts")
    check("every payer and account payee exists in accounts", q(con, """SELECT count(*) FROM transactions WHERE account_id NOT IN (SELECT account_id FROM accounts)
          OR (counterparty_type = 'account' AND counterparty_id NOT IN (SELECT account_id FROM accounts))""") == 0, "no orphan accounts")
    check("every merchant payment has a known merchant with a standard category", q(con, f"""SELECT count(*) FROM transactions t LEFT JOIN merchants m ON m.merchant_id = t.counterparty_id
          WHERE t.channel = 'P2M' AND (m.merchant_id IS NULL OR m.category NOT IN ({', '.join(f"'{c}'" for c in CATEGORIES)}))""") == 0, f"{len(CATEGORIES)} categories")
    check("phone numbers unique among customer accounts", q(con, "SELECT count(*) - count(DISTINCT phone) FROM accounts WHERE phone IS NOT NULL AND NOT is_internal") == 0,
          f"QA accounts share {q(con, 'SELECT count(DISTINCT phone) FROM accounts WHERE is_internal')} number")
    check("no transaction after its account was frozen", q(con, """SELECT count(*) FROM transactions t JOIN account_actions a USING (account_id)
          WHERE a.reason = 'MULE_INVESTIGATION' AND t.ts > a.action_ts""") == 0, "freezes hold")

    # ------------------------------------------------------------------ write
    for t in ["transactions", "accounts", "merchants", "login_events", "reversals", "txn_labels", "reports", "account_actions", "alerts", "quarantine"]:
        con.execute(f"COPY (SELECT * FROM {t}) TO '{(CLEAN / f'{t}.parquet').as_posix()}' (FORMAT parquet)")
    con.execute(f"""COPY (SELECT txn_date, channel, count(*) AS txns, count(*) FILTER (WHERE status = 'SUCCESS') AS success,
                     round(sum(amount) FILTER (WHERE status = 'SUCCESS'), 2) AS success_amount, count(*) FILTER (WHERE fail_reason = 'WRONG_PIN') AS wrong_pin
                     FROM transactions GROUP BY ALL ORDER BY ALL) TO '{(MART / 'daily_channel.csv').as_posix()}' (HEADER)""")
    con.execute(f"COPY (SELECT * FROM tie ORDER BY txn_date, channel) TO '{(MART / 'ledger_tie.csv').as_posix()}' (HEADER)")
    import pandas as pd
    pd.DataFrame(LOG).to_csv(CLEAN / "dq_log.csv", index=False)
    passed = sum(c["passed"] for c in CHECKS)
    json.dump({"passed": passed, "total": len(CHECKS), "checks": CHECKS}, open(CLEAN / "validation.json", "w"), indent=2)
    print(f"{passed}/{len(CHECKS)} checks passed")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
