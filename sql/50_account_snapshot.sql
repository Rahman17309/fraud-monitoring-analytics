-- Account snapshot for mule investigations: one row per customer account that is not frozen and received a P2P payment in the
-- 30 days before {asof}, with features computed only from events before {asof}, and the outcome over the next {horizon} days.
-- Parameters: {asof} (snapshot moment, IST), {horizon} (days the outcome window lasts).
--
-- Point-in-time rule, as in 20_payment_features.sql: every input row is filtered to ts < {asof}. The outcome columns
-- (frozen_in_window, frozen_ts) are the only things that look after {asof}; they are the label, never a feature.
-- Needs link_components built by 30_link_components.sql with the same {asof}.

CREATE OR REPLACE TABLE account_snapshot AS
WITH ok AS (
    SELECT txn_id, ts, account_id, counterparty_id, channel, amount
    FROM transactions WHERE status = 'SUCCESS' AND ts < TIMESTAMP '{asof}'),
frz AS (                                  -- first freeze of any kind, and first mule freeze
    SELECT account_id, min(action_ts) AS any_freeze_ts,
           min(action_ts) FILTER (WHERE reason = 'MULE_INVESTIGATION') AS mule_freeze_ts
    FROM account_actions GROUP BY 1),
first_seen AS (
    SELECT account_id, min(ts) AS first_ts FROM (
        SELECT account_id, signup_ts AS ts FROM accounts WHERE signup_ts < TIMESTAMP '{asof}'
        UNION ALL SELECT account_id, ts FROM ok
        UNION ALL SELECT counterparty_id, ts FROM ok WHERE channel = 'P2P') GROUP BY 1),
recv AS (                                    -- P2P receipts in the last 30 days
    SELECT counterparty_id AS account_id, ts, amount, account_id AS sender, txn_id
    FROM ok WHERE channel = 'P2P' AND ts >= TIMESTAMP '{asof}' - INTERVAL 30 DAY),
sent AS (                                    -- money leaving the account: withdrawals and onward P2P, last 30 days (+ for the ASOF join)
    SELECT account_id, ts, channel, amount FROM ok
    WHERE channel IN ('BANK_WITHDRAWAL', 'P2P') AND ts >= TIMESTAMP '{asof}' - INTERVAL 30 DAY),
passthru AS (                                -- for each receipt, hours until the next money left the account (ASOF join)
    SELECT r.account_id, r.txn_id, date_diff('minute', r.ts, s.ts) / 60.0 AS h_to_next_out
    FROM recv r ASOF LEFT JOIN sent s ON s.account_id = r.account_id AND s.ts > r.ts),
complaints AS (                              -- complaints already filed about payments the account received
    SELECT t.counterparty_id AS account_id, count(*) AS complaints
    FROM reports r JOIN transactions t USING (txn_id)
    WHERE t.channel = 'P2P' AND r.reported_ts < TIMESTAMP '{asof}' GROUP BY 1),
links AS (
    SELECT p.account_id, count(*) AS linked_accounts,
           count(*) FILTER (WHERE f.mule_freeze_ts < TIMESTAMP '{asof}') AS linked_frozen
    FROM (SELECT a AS account_id, b AS other FROM account_pairs WHERE valid_from < TIMESTAMP '{asof}'
          UNION ALL SELECT b, a FROM account_pairs WHERE valid_from < TIMESTAMP '{asof}') p
    LEFT JOIN frz f ON f.account_id = p.other GROUP BY 1),
comp_frozen AS (                             -- frozen mules anywhere in the account's linked group
    SELECT c.component, count(*) FILTER (WHERE f.mule_freeze_ts < TIMESTAMP '{asof}') AS group_frozen
    FROM link_components c LEFT JOIN frz f USING (account_id) GROUP BY 1),
r_agg AS (
    SELECT account_id,
           count(*) FILTER (WHERE ts >= TIMESTAMP '{asof}' - INTERVAL 7 DAY)                       AS in_n_7d,
           count(*)                                                                                AS in_n_30d,
           coalesce(sum(amount) FILTER (WHERE ts >= TIMESTAMP '{asof}' - INTERVAL 7 DAY), 0)       AS in_amt_7d,
           sum(amount)                                                                             AS in_amt_30d,
           count(DISTINCT sender) FILTER (WHERE ts >= TIMESTAMP '{asof}' - INTERVAL 7 DAY)         AS senders_7d,
           count(DISTINCT sender)                                                                  AS senders_30d,
           max(amount)                                                                             AS max_in_30d
    FROM recv GROUP BY 1),
s_agg AS (
    SELECT account_id,
           coalesce(sum(amount) FILTER (WHERE channel = 'BANK_WITHDRAWAL'), 0) AS wd_amt_30d,
           coalesce(sum(amount) FILTER (WHERE channel = 'P2P'), 0)             AS p2p_out_amt_30d
    FROM sent GROUP BY 1),
p_agg AS (
    SELECT account_id, median(h_to_next_out) AS median_h_to_out,
           avg((h_to_next_out <= 24)::INT) AS share_out_24h          -- receipts followed by an outflow within a day (none: 0)
    FROM passthru GROUP BY 1)
SELECT a.account_id, TIMESTAMP '{asof}' AS asof,
       date_diff('minute', fs.first_ts, TIMESTAMP '{asof}') / 1440.0 AS age_d,
       a.kyc_level,
       r.in_n_7d, r.in_n_30d, r.in_amt_7d, r.in_amt_30d, r.senders_7d, r.senders_30d, r.max_in_30d,
       coalesce(s.wd_amt_30d, 0) / r.in_amt_30d                         AS wd_share_30d,
       coalesce(s.p2p_out_amt_30d, 0) / r.in_amt_30d                    AS p2p_out_share_30d,
       coalesce(pa.median_h_to_out, 720)                                AS median_h_to_out,   -- never left within the window: 720 h
       coalesce(pa.share_out_24h, 0)                                    AS share_out_24h,
       coalesce(c.complaints, 0)                                        AS complaints,
       coalesce(l.linked_accounts, 0)                                   AS linked_accounts,
       coalesce(l.linked_frozen, 0)                                     AS linked_frozen,
       coalesce(lc.component_size, 1)                                   AS group_size,
       coalesce(cf.group_frozen, 0)                                     AS group_frozen,
       -- outcome (label), after {asof}
       f.mule_freeze_ts,
       coalesce(f.mule_freeze_ts < TIMESTAMP '{asof}' + INTERVAL {horizon} DAY, FALSE) AS frozen_in_window
FROM r_agg r
JOIN accounts a USING (account_id)
JOIN first_seen fs USING (account_id)
LEFT JOIN s_agg s USING (account_id)
LEFT JOIN p_agg pa USING (account_id)
LEFT JOIN complaints c USING (account_id)
LEFT JOIN links l USING (account_id)
LEFT JOIN link_components lc USING (account_id)
LEFT JOIN comp_frozen cf ON cf.component = lc.component
LEFT JOIN frz f USING (account_id)
WHERE NOT a.is_internal
  AND (f.any_freeze_ts IS NULL OR f.any_freeze_ts >= TIMESTAMP '{asof}');
