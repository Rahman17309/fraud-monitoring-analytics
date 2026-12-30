-- Point-in-time feature mart: one row per successful outgoing payment (P2P, P2M, bank withdrawal), 1 Jun to 27 Dec.
--
-- The rule for every column: a feature of payment t may use only events strictly before t.ts. In SQL that means
--   * window frames end at INTERVAL 1 MICROSECOND PRECEDING (never CURRENT ROW, never FOLLOWING), and
--   * events from other tables (logins, wrong PINs, complaints, links, freezes) are unioned into one time-ordered stream per
--     account, so the same strict frame applies to them.
-- No label, alert decision or answer-key column is read here. Complaints are used only as "a complaint had been filed by then",
-- which the fraud team knows at that moment; whether it was later confirmed is not.
-- notebooks/03_feature_mart.ipynb proves the rule by rebuilding this file on data cut at 1 Oct and comparing.

CREATE OR REPLACE TABLE payment_features AS
WITH ok AS (
    SELECT txn_id, ts, account_id, counterparty_id, channel, amount, device_id
    FROM transactions WHERE status = 'SUCCESS'),
outgoing AS (
    SELECT * FROM ok WHERE channel IN ('P2P', 'P2M', 'BANK_WITHDRAWAL')),

-- 0. When each account was first seen: signup or its first activity, whichever is earlier --------------------------------------
-- The accounts extract is a snapshot, and for 4,300+ accounts signup_ts is later than payments they received. min() is safe here:
-- if the first sighting is before t, it is also the first sighting among events before t, so no future row can change it.
first_seen AS (
    SELECT account_id, min(ts) AS first_ts FROM (
        SELECT account_id, signup_ts AS ts FROM accounts
        UNION ALL SELECT account_id, ts FROM transactions
        UNION ALL SELECT counterparty_id, ts FROM transactions WHERE channel = 'P2P'
        UNION ALL SELECT account_id, ts FROM login_events) GROUP BY 1),

-- 1. Payer stream: own outgoing payments, security events and wrong-PIN failures, in time order -------------------------------
payer_stream AS (
    SELECT account_id, ts, txn_id, 'pay' AS kind, amount FROM outgoing
    UNION ALL SELECT account_id, ts, NULL, 'sec', NULL FROM login_events
    UNION ALL SELECT account_id, ts, NULL, 'pin', NULL FROM transactions WHERE fail_reason = 'WRONG_PIN'),
payer AS (
    SELECT txn_id,
           count(*)    FILTER (WHERE kind = 'pay') OVER h1   AS payer_out_1h,
           count(*)    FILTER (WHERE kind = 'pay') OVER h24  AS payer_out_24h,
           coalesce(sum(amount) FILTER (WHERE kind = 'pay') OVER h24, 0) AS payer_amt_24h,
           count(*)    FILTER (WHERE kind = 'pay') OVER d90  AS payer_out_90d,
           median(amount) FILTER (WHERE kind = 'pay') OVER d90 AS payer_median_90d,
           count(*)    FILTER (WHERE kind = 'sec') OVER h24  AS payer_sec_24h,
           date_diff('minute', max(ts) FILTER (WHERE kind = 'sec') OVER past, ts) / 60.0 AS payer_h_since_sec,
           count(*)    FILTER (WHERE kind = 'pin') OVER h1   AS payer_wrong_pin_1h
    FROM payer_stream
    WINDOW h1   AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 1 HOUR   PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING),
           h24  AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 24 HOUR  PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING),
           d90  AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 90 DAY   PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING),
           past AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING)),

-- 2. Payer-payee pair: how many times this payer had paid this payee before -----------------------------------------------------
pair AS (
    SELECT txn_id,
           count(*) OVER (PARTITION BY account_id, counterparty_id ORDER BY ts
                          RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING) AS pair_prior_n
    FROM ok WHERE channel = 'P2P'),

-- 3. Device: when this payer first used this device, and how many other accounts had used it before -------------------------
dev_stream AS (
    SELECT account_id, device_id, ts, txn_id FROM transactions WHERE device_id IS NOT NULL
    UNION ALL SELECT account_id, device_id, ts, NULL FROM login_events WHERE device_id IS NOT NULL),
dev AS (
    SELECT txn_id,
           date_diff('minute', min(ts) OVER (PARTITION BY account_id, device_id ORDER BY ts
                     RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING), ts) / 60.0 AS device_h_known,
           count(DISTINCT account_id) OVER (PARTITION BY device_id ORDER BY ts
                     RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING) AS device_accounts_before   -- payer included
    FROM dev_stream),

-- 4. Payee stream (P2P only): receipts, onward payments, withdrawals, complaints, new links and linked freezes ----------------
complaint AS (                      -- a complaint about a payment counts against the account that received it
    SELECT t.counterparty_id AS account_id, r.reported_ts AS ts
    FROM reports r JOIN transactions t USING (txn_id) WHERE t.channel = 'P2P'),
pair_ends AS (SELECT a AS account_id, b AS other, valid_from FROM account_pairs
              UNION ALL SELECT b, a, valid_from FROM account_pairs),
mule_freeze AS (SELECT account_id, min(action_ts) AS frozen_ts FROM account_actions
                WHERE reason = 'MULE_INVESTIGATION' GROUP BY 1),
payee_stream AS (
    SELECT counterparty_id AS account_id, ts, txn_id, 'in' AS kind, amount, account_id AS sender FROM ok WHERE channel = 'P2P'
    UNION ALL SELECT account_id, ts, NULL, 'p2p_out', amount, NULL FROM ok WHERE channel = 'P2P'
    UNION ALL SELECT account_id, ts, NULL, 'wd', amount, NULL FROM ok WHERE channel = 'BANK_WITHDRAWAL'
    UNION ALL SELECT account_id, ts, NULL, 'complaint', NULL, NULL FROM complaint
    UNION ALL SELECT account_id, valid_from, NULL, 'link', NULL, NULL FROM pair_ends
    UNION ALL SELECT p.account_id, greatest(p.valid_from, f.frozen_ts), NULL, 'linked_freeze', NULL, NULL     -- known once both happened
              FROM pair_ends p JOIN mule_freeze f ON f.account_id = p.other),
payee AS (
    SELECT txn_id,
           count(*) FILTER (WHERE kind = 'in') OVER d7                         AS payee_in_7d,
           count(DISTINCT sender) FILTER (WHERE kind = 'in') OVER d7           AS payee_senders_7d,
           coalesce(sum(amount) FILTER (WHERE kind = 'in') OVER h24, 0)        AS payee_in_amt_24h,
           coalesce(sum(amount) FILTER (WHERE kind = 'in') OVER d7, 0)         AS payee_in_amt_7d,
           coalesce(sum(amount) FILTER (WHERE kind = 'wd') OVER d7, 0)         AS payee_wd_amt_7d,
           count(*) FILTER (WHERE kind = 'p2p_out') OVER d7                    AS payee_p2p_out_7d,
           count(*) FILTER (WHERE kind = 'complaint') OVER past                AS payee_complaints_before,
           count(*) FILTER (WHERE kind = 'link') OVER past                     AS payee_linked_accounts,
           count(*) FILTER (WHERE kind = 'linked_freeze') OVER past            AS payee_linked_frozen
    FROM payee_stream
    WINDOW h24  AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING),
           d7   AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 7 DAY   PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING),
           past AS (PARTITION BY account_id ORDER BY ts RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING))

SELECT o.txn_id, o.ts, CAST(o.ts AS DATE) AS txn_date, o.account_id, o.counterparty_id, o.channel, o.amount,
       hour(o.ts) AS hr,
       date_diff('day', DATE '2026-06-01', CAST(o.ts AS DATE)) AS history_d,     -- days of history the extract holds before t
       date_diff('minute', fa.first_ts, o.ts) / 1440.0 AS payer_age_d,
       p.payer_out_1h, p.payer_out_24h, p.payer_amt_24h, p.payer_out_90d,
       o.amount / nullif(p.payer_median_90d, 0) AS amount_vs_payer_median,
       p.payer_sec_24h, p.payer_h_since_sec, p.payer_wrong_pin_1h,
       d.device_h_known,
       d.device_accounts_before - CASE WHEN d.device_h_known IS NULL THEN 0 ELSE 1 END AS device_other_accounts,
       date_diff('minute', fe.first_ts, o.ts) / 1440.0 AS payee_age_d,
       pe.signup_ts > o.ts AS payee_signup_later,        -- data-quality flag only (it reads the snapshot); not a feature
       pr.pair_prior_n,
       y.payee_in_7d, y.payee_senders_7d, y.payee_in_amt_24h, y.payee_in_amt_7d,
       y.payee_wd_amt_7d / nullif(y.payee_in_amt_7d, 0) AS payee_wd_share_7d,
       y.payee_p2p_out_7d, y.payee_complaints_before, y.payee_linked_accounts, y.payee_linked_frozen
FROM outgoing o
JOIN accounts pa ON pa.account_id = o.account_id
LEFT JOIN accounts pe ON pe.account_id = o.counterparty_id AND o.channel = 'P2P'
JOIN first_seen fa ON fa.account_id = o.account_id
LEFT JOIN first_seen fe ON fe.account_id = o.counterparty_id AND o.channel = 'P2P'
JOIN payer p USING (txn_id)
LEFT JOIN dev d USING (txn_id)
LEFT JOIN pair pr USING (txn_id)
LEFT JOIN payee y USING (txn_id)
WHERE NOT pa.is_internal;
