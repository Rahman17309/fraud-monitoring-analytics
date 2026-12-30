-- Account links: two customer accounts are linked when they share a device, a postal address or a payout bank account.
-- Every link carries valid_from, the first moment both sides were visible, so a feature can ask "was this link known at time t?".
-- QA accounts are left out. Device ids that were placeholders are already null in the clean table (rule T7 in clean.py).

CREATE OR REPLACE TABLE account_seen AS             -- when each account first used each device / payout account
WITH dev AS (
    SELECT account_id, device_id AS key, ts FROM transactions WHERE device_id IS NOT NULL
    UNION ALL
    SELECT account_id, device_id, ts FROM login_events WHERE device_id IS NOT NULL),
pay AS (
    SELECT account_id, counterparty_id AS key, ts FROM transactions
    WHERE channel = 'BANK_WITHDRAWAL' AND status = 'SUCCESS'),
adr AS (
    SELECT account_id, address_hash AS key, signup_ts AS ts FROM accounts WHERE address_hash IS NOT NULL)
SELECT s.account_id, s.link_type, s.key, min(s.ts) AS first_seen
FROM (SELECT *, 'device' AS link_type FROM dev
      UNION ALL SELECT *, 'payout' FROM pay
      UNION ALL SELECT *, 'address' FROM adr) s
JOIN accounts a ON a.account_id = s.account_id AND NOT a.is_internal
GROUP BY ALL;

CREATE OR REPLACE TABLE account_links AS            -- one row per linked pair and link type, a < b
SELECT x.account_id AS a, y.account_id AS b, x.link_type, x.key,
       greatest(x.first_seen, y.first_seen) AS valid_from
FROM account_seen x
JOIN account_seen y ON y.link_type = x.link_type AND y.key = x.key AND y.account_id > x.account_id;

CREATE OR REPLACE TABLE account_pairs AS            -- one row per linked pair, the earliest link of any type
SELECT a, b, min(valid_from) AS valid_from, string_agg(DISTINCT link_type, '+' ORDER BY link_type) AS link_types
FROM account_links GROUP BY a, b;
