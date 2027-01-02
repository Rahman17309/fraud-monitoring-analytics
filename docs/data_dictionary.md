# Data dictionary

Jamun Pay is a fictional UPI and wallet app. All data is produced by `src/generate_data.py` (seed 2026) and cleaned by
`src/clean.py`. Period: payments made **1 Jun to 27 Dec 2026** (30 weeks, IST); extracts taken at **00:00 IST on 28 Dec 2026**, so
nothing reported, frozen or alerted after that moment is visible.

## Raw extracts (`data/raw/`, regenerated, not committed)

| File | Rows | Grain | What is wrong with it |
|---|---|---|---|
| `transactions.csv` | 604,555 | one row per payment as each source system sent it | 5,940 switch retries repeat a `txn_id`; the UPI switch wrote UTC (`...Z`) until 5 Oct and `+05:30` after, the wallet core writes naive IST; status codes differ by system (`00`, `ZM`, `U16` vs `SUCCESS`, `Success`, `S`); merchant payments from the switch were written in **paise** from 14 to 22 Sep; QA accounts transact on the live system; an old app build writes the device id as an all-zero UUID, `unknown` or blank; reversals are separate rows with a negative amount |
| `accounts.csv` | 30,412 | one row per account | phone written four ways (`+91 9…`, `09…`, `91-9xxxx-xxxxx`, bare); 60 invalid numbers; KYC level sometimes lower case; 25 QA accounts (KYC level `INTERNAL`) share one phone number |
| `merchants.csv` | 1,500 | one row per merchant | category spelt several ways (`Food & Dining`, `FOOD AND DINING`, `RECHARGE/BILLS` …) |
| `login_events.csv` | 6,707 | security events: `SIM_CHANGE`, `PASSWORD_RESET`, `NEW_DEVICE_LOGIN` | UTC; 66 events delivered twice |
| `fraud_reports.csv` | 2,477 | one row per report of a transaction | a scam is often reported twice (complaint, then bank notification); 18 references contain a typo; outcome `CONFIRMED`, `REJECTED` (dispute of a genuine payment) or `PENDING` |
| `account_actions.csv` | 373 | account freezes | mule freezes come from investigations, at account level, days after the complaints |
| `rule_alerts.csv` | 8,428 | one row per rule hit | the legacy engine; a transaction can trip several rules; decision is `CONFIRMED_FRAUD`, `CLEARED` or `CLOSED_UNREVIEWED` |
| `ledger_daily.csv` | 840 | finance control total per IST day and channel | the reference: successful payments, gross of reversals, excluding QA accounts |

## Clean tables (`data/clean/*.parquet`, regenerated)

| Table | Rows | Key | Notes |
|---|---|---|---|
| `transactions` | 587,793 | `txn_id` | `ts` in IST; `status` SUCCESS / FAILED with `fail_reason` (`WRONG_PIN`, `RISK_LIMIT`, `INSUFFICIENT_FUNDS`, `DEBIT_FAILED`, `UNSPECIFIED`); `device_id` null where the app sent a placeholder; `counterparty_type` merchant / account / bank_in / bank_out; `reversed_ts` and `reversed_amount` from the reversal table |
| `accounts` | 30,412 | `account_id` | `phone` 10 digits or null; `is_internal` for QA accounts |
| `merchants` | 1,500 | `merchant_id` | 10 standard categories |
| `login_events` | 6,641 | `event_id` | IST |
| `reversals` | 1,822 | `reversal_id` | each links to one successful merchant payment |
| `reports` | 2,459 | `report_id` | reports whose reference exists |
| `txn_labels` | 2,045 | `txn_id` | one label per reported transaction: `first_reported_ts`, `n_reports`, `channels`, `outcome` (CONFIRMED if any report is confirmed) |
| `account_actions` | 373 | `account_id`, `action_ts` | freezes with reason |
| `alerts` | 8,428 | `alert_id` | `is_internal` marks alerts on QA accounts' transactions |
| `quarantine` | 9,018 | `source_table`, `source_key` | what was removed and why (9,000 QA transactions, 18 report typos) |

Successful payments in the clean table: P2M 309,734 (Rs 46.89 cr), P2P 154,231 (Rs 41.78 cr), wallet loads 65,807 (Rs 20.08 cr),
bank withdrawals 40,001 (Rs 19.35 cr). 18,020 attempts failed, 231 of them on a wrong PIN.

## Marts (`data/mart/`, committed)
- `daily_channel.csv`: attempts, successes, amount and wrong-PIN failures per day and channel.
- `ledger_tie.csv`: clean totals next to the ledger for all 840 day-channels.
- `eda_signals.csv`: for 11 yes/no signals on train-window payments: payments a day, labelled fraud, precision with a 95% Wilson
  interval, lift over the base rate and share of labelled fraud money covered (from `notebooks/02_eda.ipynb`).

- `feature_catalog.csv`: the 24 features of the payment mart: group, definition, missing share, fill value for models, medians for
  labelled fraud vs other, and single-feature AUC on train-window P2P payments (from `notebooks/03_feature_mart.ipynb`).
- `baselines.csv`: VDR@25, precision, reviews a day and money caught for the legacy queue as operated, cleaned, and a perfect
  ranker, on the train window (labels as of 30 Sep) and October (labels as of 28 Dec).
- `payment_features.parquet` (regenerated, not committed): 503,966 successful outgoing payments, 1 Jun to 27 Dec. Every feature
  uses only events strictly before the payment (`sql/20_payment_features.sql`). `payee_signup_later` is a data-quality flag that
  reads the snapshot and must not be used as a feature.
- `account_pairs.parquet` (regenerated, not committed): 4,327 linked pairs of customer accounts, with the link types and
  `valid_from`, the moment both sides of the shared device, address or payout account had been seen.

- `account_snapshot` (built in memory by `sql/50_account_snapshot.sql` for one Monday at a time, not stored): one row per customer
  account that is not frozen and received a P2P payment in the 30 days before the snapshot. Features from events before the snapshot:
  age since first seen, receipts and senders over 7 and 30 days, largest receipt, share of receipts withdrawn to a bank or paid on,
  median hours from a receipt to the next outflow (ASOF join; none: 720), share of receipts followed by an outflow within 24 h,
  complaints already filed about its receipts, linked accounts, linked accounts frozen as mules, linked group size and frozen
  members of the group. Outcome (label only): `frozen_in_window`, frozen as a mule within the next 28 days.
- `scorecard_points.csv`: the 11 scorecard flags, how often each fires on the train window, fraud rate with and without it, log2 odds
  ratio and points (from `notebooks/04_scoring.ipynb`).
- `validation_capacity_curve.csv`: share of October's labelled fraud money caught at 1 to 25 reviews a day, for the four candidate
  payment scores and the cleaned legacy queue.
- `payment_method_scores.csv`: VDR@25, precision and fraud caught on October for every candidate and baseline, and on the test
  window (1 Nov to 6 Dec) for the chosen scorecard and the baselines only.
- `test_weekly.csv`: test-window VDR@25 week by week, scorecard against the cleaned legacy queue.
- `mule_queue_scores.csv`: the chosen account queue on October and on the November test: accounts opened, frozen within 28 days,
  frozen per 10 opened with a Wilson interval, median days before the actual freeze.

**Known problem found on day 3:** the accounts extract is a snapshot. For 4,327 accounts `signup_ts` is later than P2P payments they
received (14,508 payments, up to 202 days earlier). Account age in the mart is therefore measured from the account's first sighting:
the earlier of its signup and its first payment, receipt or login.

## Answer key (`data/truth/`, regenerated; never read by `clean.py`)
- `txn_truth.csv`: `is_fraud`, `typology` (`genuine`, `scam_payment`, `ato_payment`, `mule_layering`, `mule_cashout`, `mule_camouflage`, `internal_test`), `ring_id`, `incident_id`, the real device id.
- `account_truth.csv`: role (`genuine`, `scam_victim`, `ato_victim`, `mule`, `internal_test`) and ring.
- `rings.csv`, `ato_crew_devices.csv`.

## Generator assumptions
All are constants at the top of `src/generate_data.py`.

**Customers.** 30,000 accounts in six south and west Indian cities; 20% sign up during the period. Activity is lognormal across
accounts (mean 0.10 payments a day). Mix: 56% merchant payments, 25% person-to-person, 12% wallet loads, 7% withdrawals to a bank.
Merchant amounts follow the category (median Rs 280 for food, Rs 4,200 for electronics); P2P median Rs 650, 88% to a short list of
contacts. 8% pay rent of about Rs 14,000 to the same landlord on the 1st to 5th of each month. 6% live in 2-4 person households that
share a phone and an address (innocent device sharing); 12% change phone during the period; 7% are on an old app build that sends a
placeholder device id. 3% of payments fail.

**Mule rings.** 45 rings of 4 to 14 accounts (387 mules), opened within a week of each other, sharing 1 to 3 phones, often an address
and a payout bank account. A ring goes live a week after opening and stays live 2 to 6 weeks. Each receives 20 to 70 scams.

**Scams (authorised push payment).** A victim sends 1 to 4 payments (median Rs 9,000) to one or two mules of a ring, mostly in the
evening. 40% of receipts are passed to a second mule; every receipt is withdrawn to a bank within about 12 hours.

**Account takeovers.** 230 older accounts are taken over: SIM change or password reset, a login from a new device (70% from 12 devices
the crews reuse), sometimes wrong-PIN attempts, then 2 to 6 payments (median Rs 15,000), 35% between midnight and 5 am, mostly to live
mule rings.

**Labels.** 70% of scam victims and 92% of takeover victims ever report; delay is lognormal (median 4 and 1.2 days). 25% of reported
payments are also notified by the bank. Disputes of genuine payments are rejected. Reports from the last 10 days are 70% still
pending. A ring is frozen 3 to 10 days after its fourth confirmed complaint, and investigators miss 15% of its members.

**Legacy rules.** R01 amount at least Rs 25,000; R02 midnight to 5 am and at least Rs 5,000; R03 three or more outgoing payments in an
hour; R04 at least Rs 2,000 within 24 hours of a new device; R05 at least Rs 10,000 to a person never paid before. Two analysts review
25 alerted transactions a day in arrival order and confirm 90% of the fraud they see; the rest close unreviewed.

## Dashboard tables (day 5, `sql/60_dashboard.sql`)
Built by `src/dashboard.py` for 1 Nov to 27 Dec (test and live windows), labels as known on 28 Dec. Not saved to disk: they live
in DuckDB while the page is built, and the page carries them as compact arrays.

| Table | Grain | Columns |
|---|---|---|
| `scored` (from Python) | payment | `score` (scorecard points + amount / 1e7, the ranking), `points`, `flag_bits` (one bit per flag, in the card's order) |
| `mule_board` (from Python) | Monday x account | the 10 accounts the logistic model opened and the linked rule's 10 leads, with the model score, both ranks, the snapshot features shown on the folder and `frozen_in_window` |
| `board_queue` | day x rank (25 a day) | payment, payer, payee, amount, points, flags, `reported` and `reported_ts` (confirmed report before 28 Dec), `legacy_alert`, `legacy_reviewed`, `legacy_rules` |
| `board_days` | day | payments, reported fraud count and money, money caught by the scorecard's 25, by the legacy queue as operated and as cleaned, legacy alerts and alerts closed unread, running totals |
| `board_universe` / `board_accounts` | account | every linked account, queue payer and P2P payee, and mule-queue account; first seen, city, KYC level, QA flag, first freeze and its reason |
| `board_links` | account pair | `valid_from` (when the link became known) and the link types; the page draws a link only if it was known before the chosen day |
| `board_events` | payment | from 2 Oct: P2P received (`in`), P2P sent (`out`) and bank withdrawals (`wd`) for every board account, for the case file and money arrows |
| `board_complaints` | report | complaints about money an account received, with when the report arrived and its outcome |

## Impact outputs (day 6, `src/impact.py` and `sql/70_impact.sql`, written by `notebooks/05_impact.ipynb`)
In-memory SQL tables (test window, labels as of 28 Dec): `impact_pay` (labelled-fraud payments), `queue_caught` (per day and queue:
fraud money, money the queue reviewed, running VDR), `payee_outflow` (every P2P sent or bank withdrawal by a fraud payment's payee in
the 48 hours after it, with the running total gone), `recovery_curve` (per queue and lag, money still in the payee), `mule_cashout`
(per opened account: bank withdrawals from the day after its Monday until its freeze, or 28 days).

| File | Grain | Columns |
|---|---|---|
| `impact_queues.csv` | queue | `vdr_at_25`, `reviewed_fraud_lakh`, `still_in_payee_at_review_lakh` (base review timing), `reviewed_live_share`, `recoverable_share`, `stopped_base_lakh_per_year` |
| `impact_recovery_curve.csv` | review lag (hours) | share of each queue's reviewed fraud money still in the payee account at that lag (P2M counted as 0) |
| `impact_levers.csv` | lever | the two ways of working compared, `kind`, low / base / high Rs lakh a year, and the day-bootstrap interval at base (L1, L2) |
| `impact_mule_slots.csv` | window x slots for the rule | accounts opened, frozen within 28 days and per 10; answer key: real mules opened, those not frozen, and their cash-outs |
| `impact_checks.json` | | summary figures, the assumptions, and the 16 tie-out checks |

Queues: `legacy_as_operated`, `legacy_cleaned` (as in `sql/40_baselines.sql`), `scorecard_morning` (each day's top 25, read at
10:00 the next day), `scorecard_threshold` (10 points or more in arrival order, first 25), `scorecard_two_tier` (20 points or more
live, the rest of the 25 filled next morning). Assumptions are the `ASSUMPTIONS` dictionary at the top of `src/impact.py`.
