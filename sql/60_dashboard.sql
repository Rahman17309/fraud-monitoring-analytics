-- Tables for the investigation board (dashboard/jamun_investigation_board.html). Nothing here fits or refits a model.
-- Parameters: {start}, {end} (payment time, IST, end exclusive: the test and live windows, 1 Nov to 27 Dec),
--             {label_asof} (labels first reported before this moment), {hist_start} (first day of account history the board
--             needs: 30 days before {start}).
-- Needs two tables registered from Python (src/dashboard.py):
--   scored(txn_id, score, points, flag_bits)   the deployed scorecard (refitted on data to 10 Oct) applied to every payment
--   mule_board(asof, account_id, ...)           the weekly mule queue and the linked rule's leads, from the account snapshots

-- 1. Each day's review queue: the 25 payments with the highest scorecard rank, ties broken by txn_id (as models.daily_top).
CREATE OR REPLACE TABLE board_queue AS
WITH lab AS (
    SELECT txn_id, first_reported_ts FROM txn_labels
    WHERE outcome = 'CONFIRMED' AND first_reported_ts < TIMESTAMP '{label_asof}'),
alerted AS (                                  -- one row per alerted payment; a payment can trip several rules
    SELECT txn_id, bool_or(is_internal) AS on_qa, bool_or(decision <> 'CLOSED_UNREVIEWED') AS reviewed,
           string_agg(DISTINCT rule_code, ' ' ORDER BY rule_code) AS rules
    FROM alerts GROUP BY txn_id),
pay AS (
    SELECT f.txn_id, f.ts, f.txn_date, f.channel, f.account_id AS payer, f.counterparty_id AS payee, f.amount,
           s.score, s.points, s.flag_bits
    FROM payment_features f JOIN scored s USING (txn_id)
    WHERE f.ts >= TIMESTAMP '{start}' AND f.ts < TIMESTAMP '{end}')
SELECT p.txn_date,
       row_number() OVER (PARTITION BY p.txn_date ORDER BY p.score DESC, p.txn_id) AS rk,
       p.txn_id, p.ts, p.channel, p.payer, p.payee, p.amount, p.points, p.flag_bits,
       l.txn_id IS NOT NULL                    AS reported,
       l.first_reported_ts                     AS reported_ts,
       a.txn_id IS NOT NULL                    AS legacy_alert,
       coalesce(a.reviewed, false)             AS legacy_reviewed,
       coalesce(a.rules, '')                   AS legacy_rules
FROM pay p LEFT JOIN lab l USING (txn_id) LEFT JOIN alerted a USING (txn_id)
QUALIFY rk <= 25;

-- 2. One row per day: reported fraud money and what each queue caught, with running totals (window over days).
--    Same definitions as sql/40_baselines.sql, so the test window re-creates the published VDR@25 figures.
CREATE OR REPLACE TABLE board_days AS
WITH lab AS (
    SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < TIMESTAMP '{label_asof}'),
alerted AS (
    SELECT txn_id, bool_or(is_internal) AS on_qa, bool_or(decision <> 'CLOSED_UNREVIEWED') AS reviewed
    FROM alerts GROUP BY txn_id),
pay AS (
    SELECT f.txn_id, f.txn_date, f.amount, l.txn_id IS NOT NULL AS y
    FROM payment_features f LEFT JOIN lab l USING (txn_id)
    WHERE f.ts >= TIMESTAMP '{start}' AND f.ts < TIMESTAMP '{end}'),
cleaned AS (                                  -- legacy rules without QA accounts, each day's 25 largest alerts
    SELECT p.txn_id FROM pay p JOIN alerted a USING (txn_id) WHERE NOT a.on_qa
    QUALIFY row_number() OVER (PARTITION BY p.txn_date ORDER BY p.amount DESC, p.txn_id) <= 25),
d AS (
    SELECT p.txn_date,
           count(*)                                                                  AS payments,
           count(*) FILTER (WHERE p.y)                                               AS fraud_n,
           coalesce(sum(p.amount) FILTER (WHERE p.y), 0)                             AS fraud_money,
           coalesce(sum(p.amount) FILTER (WHERE p.y AND q.txn_id IS NOT NULL), 0)    AS caught_scorecard,
           count(*) FILTER (WHERE p.y AND q.txn_id IS NOT NULL)                      AS caught_scorecard_n,
           coalesce(sum(p.amount) FILTER (WHERE p.y AND a.reviewed), 0)              AS caught_operated,
           coalesce(sum(p.amount) FILTER (WHERE p.y AND c.txn_id IS NOT NULL), 0)    AS caught_cleaned,
           count(a.txn_id)                                                           AS legacy_alerts,
           count(a.txn_id) FILTER (WHERE NOT a.reviewed)                             AS legacy_unread
    FROM pay p
    LEFT JOIN board_queue q USING (txn_id)
    LEFT JOIN alerted a USING (txn_id)
    LEFT JOIN cleaned c USING (txn_id)
    GROUP BY p.txn_date)
SELECT d.*,
       sum(fraud_money)      OVER run AS cum_fraud_money,
       sum(caught_scorecard) OVER run AS cum_scorecard,
       sum(caught_operated)  OVER run AS cum_operated,
       date_trunc('week', txn_date)   AS wk
FROM d
WINDOW run AS (ORDER BY txn_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
ORDER BY txn_date;

-- 3. The accounts the board can draw: everyone with a device, address or payout link, every payer and P2P payee in a daily queue,
--    and every account in a weekly mule queue.
CREATE OR REPLACE TABLE board_universe AS
SELECT a AS account_id FROM account_pairs UNION
SELECT b FROM account_pairs UNION
SELECT payer FROM board_queue UNION
SELECT payee FROM board_queue WHERE channel = 'P2P' UNION
SELECT account_id FROM mule_board;

CREATE OR REPLACE TABLE board_accounts AS
WITH ok AS (SELECT * FROM transactions WHERE status = 'SUCCESS' AND ts < TIMESTAMP '{end}'),
seen AS (                                     -- first seen: signup or first payment either way, whichever is earlier
    SELECT account_id, min(ts) AS first_ts FROM (
        SELECT account_id, signup_ts AS ts FROM accounts
        UNION ALL SELECT account_id, ts FROM ok
        UNION ALL SELECT counterparty_id, ts FROM ok WHERE channel = 'P2P') GROUP BY 1),
frz AS (
    SELECT account_id, arg_min(action_ts, action_ts) AS freeze_ts, arg_min(reason, action_ts) AS freeze_reason
    FROM account_actions WHERE action = 'FREEZE' AND action_ts < TIMESTAMP '{end}' GROUP BY 1)
SELECT u.account_id, s.first_ts, ac.city, ac.kyc_level, coalesce(ac.is_internal, false) AS is_internal,
       f.freeze_ts, f.freeze_reason
FROM board_universe u
LEFT JOIN seen s USING (account_id)
LEFT JOIN accounts ac USING (account_id)
LEFT JOIN frz f USING (account_id)
ORDER BY u.account_id;

-- 4. Links with the moment each became known (the board only draws links known before the selected day).
CREATE OR REPLACE TABLE board_links AS
SELECT a, b, valid_from, link_types FROM account_pairs WHERE valid_from < TIMESTAMP '{end}' ORDER BY a, b;

-- 5. Account events from {hist_start}: P2P money received (from anyone), P2P sent, and bank withdrawals, for the case file.
CREATE OR REPLACE TABLE board_events AS
SELECT t.counterparty_id AS account_id, t.ts, 'in' AS kind, t.amount, t.account_id AS other
FROM transactions t JOIN board_universe u ON u.account_id = t.counterparty_id
WHERE t.status = 'SUCCESS' AND t.channel = 'P2P' AND t.ts >= TIMESTAMP '{hist_start}' AND t.ts < TIMESTAMP '{end}'
UNION ALL
SELECT t.account_id, t.ts, CASE t.channel WHEN 'P2P' THEN 'out' ELSE 'wd' END, t.amount,
       CASE t.channel WHEN 'P2P' THEN t.counterparty_id END
FROM transactions t JOIN board_universe u ON u.account_id = t.account_id
WHERE t.status = 'SUCCESS' AND t.channel IN ('P2P', 'BANK_WITHDRAWAL')
  AND t.ts >= TIMESTAMP '{hist_start}' AND t.ts < TIMESTAMP '{end}'
ORDER BY account_id, ts;

-- 6. Complaints about money an account received (any outcome), with when the report arrived.
CREATE OR REPLACE TABLE board_complaints AS
SELECT t.counterparty_id AS account_id, l.first_reported_ts AS reported_ts, l.outcome
FROM txn_labels l JOIN transactions t USING (txn_id)
JOIN board_universe u ON u.account_id = t.counterparty_id
WHERE t.channel = 'P2P' AND l.first_reported_ts < TIMESTAMP '{end}'
ORDER BY 1, 2;
