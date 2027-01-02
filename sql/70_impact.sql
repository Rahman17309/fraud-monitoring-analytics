-- Day 6 impact inputs. Parameters: {start}, {end} (payment time, IST, end exclusive), {label_asof}, {max_lag_h}.
-- Needs two tables registered from Python (src/impact.py):
--   queued(txn_id, queue, review)                     payments each candidate queue reviews in the window (review: live or
--                                                     morning, used in Python for the review time)
--   mule_q(asof, account_id, queue, frozen_in_window, mule_freeze_ts)   accounts each weekly mule queue opens
--
-- 1. queue_caught   : labelled fraud money each queue reviews, per day (for the day-level bootstrap) with a running total
-- 2. payee_outflow  : for every labelled-fraud P2P payment, each later outflow of the payee (P2P sent, bank withdrawal), with the
--                     running total of money that has left the payee since the payment (window frame over the payee's outflows)
-- 3. recovery_curve : for each queue and each review lag (hours after the payment), the share of the money it reviews that is
--                     still sitting in the payee account: amount minus what the payee moved out, floored at zero. P2M fraud is
--                     counted as not recoverable (money paid to a merchant settles through the acquirer, outside this data).
-- 4. mule_cashout   : bank withdrawals by each opened account from the day after its Monday (one day to investigate) until it was
--                     actually frozen, or for 28 days if it never was: the cash a Monday freeze would have stopped.

CREATE OR REPLACE TABLE impact_pay AS
WITH lab AS (
    SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < TIMESTAMP '{label_asof}')
SELECT f.txn_id, f.ts, f.txn_date, f.channel, f.counterparty_id AS payee, f.amount
FROM payment_features f JOIN lab USING (txn_id)
WHERE f.ts >= TIMESTAMP '{start}' AND f.ts < TIMESTAMP '{end}';

CREATE OR REPLACE TABLE queue_caught AS
WITH days AS (SELECT DISTINCT txn_date FROM payment_features WHERE ts >= TIMESTAMP '{start}' AND ts < TIMESTAMP '{end}'),
qs AS (SELECT DISTINCT queue FROM queued),
grid AS (SELECT d.txn_date, q.queue FROM days d CROSS JOIN qs q),
fraud_day AS (SELECT txn_date, sum(amount) AS fraud_money, count(*) AS fraud_n FROM impact_pay GROUP BY 1),
caught AS (
    SELECT p.txn_date, q.queue, sum(p.amount) AS caught_money, count(*) AS caught_n
    FROM impact_pay p JOIN queued q USING (txn_id) GROUP BY 1, 2)
SELECT g.txn_date, g.queue,
       coalesce(f.fraud_money, 0) AS fraud_money, coalesce(f.fraud_n, 0) AS fraud_n,
       coalesce(c.caught_money, 0) AS caught_money, coalesce(c.caught_n, 0) AS caught_n,
       sum(coalesce(c.caught_money, 0)) OVER w / nullif(sum(coalesce(f.fraud_money, 0)) OVER w, 0) AS running_vdr
FROM grid g LEFT JOIN fraud_day f USING (txn_date) LEFT JOIN caught c USING (txn_date, queue)
WINDOW w AS (PARTITION BY g.queue ORDER BY g.txn_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
ORDER BY g.queue, g.txn_date;

CREATE OR REPLACE TABLE payee_outflow AS
WITH fp AS (SELECT * FROM impact_pay WHERE channel = 'P2P'),
outs AS (
    SELECT account_id, ts, amount FROM transactions
    WHERE status = 'SUCCESS' AND channel IN ('P2P', 'BANK_WITHDRAWAL'))
SELECT fp.txn_id, fp.amount, o.ts AS out_ts,
       date_diff('second', fp.ts, o.ts) / 3600.0 AS hours_after,
       sum(o.amount) OVER (PARTITION BY fp.txn_id ORDER BY o.ts, o.amount
                           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS left_so_far
FROM fp JOIN outs o ON o.account_id = fp.payee AND o.ts > fp.ts AND o.ts <= fp.ts + INTERVAL ({max_lag_h}) HOUR;

CREATE OR REPLACE TABLE recovery_curve AS
WITH lags AS (SELECT unnest([0.5, 1, 2, 3, 4, 6, 8, 12, 18, 24, 36, 48]) AS lag_h),
pl AS (                                           -- money that had left each payee by each lag: last running total within the lag
    SELECT p.txn_id, l.lag_h, p.amount, p.channel,
           coalesce(max(o.left_so_far) FILTER (WHERE o.hours_after <= l.lag_h), 0) AS left_by_lag
    FROM impact_pay p CROSS JOIN lags l LEFT JOIN payee_outflow o USING (txn_id)
    GROUP BY ALL),
still AS (
    SELECT txn_id, lag_h, amount,
           CASE WHEN channel = 'P2P' THEN greatest(amount - left_by_lag, 0) ELSE 0 END AS still_there
    FROM pl)
SELECT q.queue, s.lag_h, sum(s.amount) AS reviewed_fraud_money, sum(s.still_there) AS still_in_payee,
       sum(s.still_there) / sum(s.amount) AS recoverable_share
FROM still s JOIN queued q USING (txn_id)
GROUP BY ALL ORDER BY q.queue, s.lag_h;

CREATE OR REPLACE TABLE mule_cashout AS
WITH wd AS (SELECT account_id, ts, amount FROM transactions WHERE status = 'SUCCESS' AND channel = 'BANK_WITHDRAWAL')
SELECT m.asof, m.account_id, m.queue, m.frozen_in_window,
       coalesce(sum(w.amount), 0) AS cashout_after_monday
FROM mule_q m
LEFT JOIN wd w ON w.account_id = m.account_id
              AND w.ts >= m.asof + INTERVAL 1 DAY
              AND w.ts < CASE WHEN m.frozen_in_window THEN m.mule_freeze_ts ELSE m.asof + INTERVAL 28 DAY END
GROUP BY ALL ORDER BY m.queue, m.asof, m.account_id;
