-- The two baselines from docs/monitoring_plan.md, and the capacity ceiling, scored as VDR@25 for one window.
-- Parameters: {start}, {end} (payment time, IST, end exclusive) and {label_asof} (labels first reported before this moment).
--   legacy_as_operated : the alerts analysts actually reviewed (first come, first served, QA accounts included)
--   legacy_cleaned     : the same five rules' alerts, QA accounts removed, each day's top 25 by amount
--   ceiling            : each day's 25 largest labelled-fraud payments, i.e. a perfect ranker at this capacity
-- A queue "catches" a payment if the payment is in that day's reviewed set. Money = confirmed-fraud money, labels as of {label_asof}.

CREATE OR REPLACE TABLE queue_scores AS
WITH lab AS (
    SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < TIMESTAMP '{label_asof}'),
pay AS (                                -- scored population: the feature mart's payments in the window
    SELECT f.txn_id, f.txn_date, f.amount, l.txn_id IS NOT NULL AS y
    FROM payment_features f LEFT JOIN lab l USING (txn_id)
    WHERE f.ts >= TIMESTAMP '{start}' AND f.ts < TIMESTAMP '{end}'),
alerted AS (                            -- one row per alerted payment (a payment can trip several rules)
    SELECT txn_id, bool_or(is_internal) AS on_qa, bool_or(decision <> 'CLOSED_UNREVIEWED') AS reviewed
    FROM alerts GROUP BY txn_id),
q_operated AS (
    SELECT p.*, 'legacy_as_operated' AS queue FROM pay p JOIN alerted a USING (txn_id) WHERE a.reviewed),
q_cleaned AS (
    SELECT p.*, 'legacy_cleaned' AS queue FROM pay p JOIN alerted a USING (txn_id)
    WHERE NOT a.on_qa
    QUALIFY row_number() OVER (PARTITION BY p.txn_date ORDER BY p.amount DESC, p.txn_id) <= 25),
q_ceiling AS (
    SELECT p.*, 'ceiling' AS queue FROM pay p WHERE p.y
    QUALIFY row_number() OVER (PARTITION BY p.txn_date ORDER BY p.amount DESC, p.txn_id) <= 25),
q AS (SELECT * FROM q_operated UNION ALL SELECT * FROM q_cleaned UNION ALL SELECT * FROM q_ceiling),
tot AS (SELECT sum(amount) FILTER (WHERE y) AS fraud_money, count(*) FILTER (WHERE y) AS fraud_n,
               count(DISTINCT txn_date) AS days FROM pay)
SELECT q.queue,
       count(*) / any_value(tot.days)                                    AS reviews_per_day,
       count(*) FILTER (WHERE q.y)                                       AS fraud_caught,
       avg(q.y::INT)                                                     AS precision,
       sum(q.amount) FILTER (WHERE q.y)                                  AS money_caught,
       sum(q.amount) FILTER (WHERE q.y) / any_value(tot.fraud_money)     AS vdr_at_25,
       count(*) FILTER (WHERE q.y) / any_value(tot.fraud_n)              AS fraud_count_recall
FROM q CROSS JOIN tot GROUP BY q.queue;

CREATE OR REPLACE TABLE queue_weekly AS       -- the same score week by week, with the running total (window over weeks)
WITH lab AS (
    SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < TIMESTAMP '{label_asof}'),
pay AS (
    SELECT f.txn_id, f.txn_date, date_trunc('week', f.txn_date) AS wk, f.amount, l.txn_id IS NOT NULL AS y
    FROM payment_features f LEFT JOIN lab l USING (txn_id)
    WHERE f.ts >= TIMESTAMP '{start}' AND f.ts < TIMESTAMP '{end}'),
alerted AS (SELECT txn_id, bool_or(is_internal) AS on_qa, bool_or(decision <> 'CLOSED_UNREVIEWED') AS reviewed FROM alerts GROUP BY 1),
cleaned AS (
    SELECT p.txn_id FROM pay p JOIN alerted a USING (txn_id) WHERE NOT a.on_qa
    QUALIFY row_number() OVER (PARTITION BY p.txn_date ORDER BY p.amount DESC, p.txn_id) <= 25),
wk AS (
    SELECT p.wk,
           sum(p.amount) FILTER (WHERE p.y) AS fraud_money,
           sum(p.amount) FILTER (WHERE p.y AND a.reviewed) AS operated_caught,
           sum(p.amount) FILTER (WHERE p.y AND c.txn_id IS NOT NULL) AS cleaned_caught
    FROM pay p LEFT JOIN alerted a USING (txn_id) LEFT JOIN cleaned c USING (txn_id)
    GROUP BY p.wk)
SELECT wk, fraud_money,
       coalesce(operated_caught, 0) / fraud_money AS operated_vdr,
       coalesce(cleaned_caught, 0) / fraud_money  AS cleaned_vdr,
       sum(coalesce(cleaned_caught, 0)) OVER (ORDER BY wk) / sum(fraud_money) OVER (ORDER BY wk) AS cleaned_vdr_running
FROM wk ORDER BY wk;
