# Monitoring plan (written on day 1, before any rule or model is built)

Everything here was fixed before looking at results, so that later days cannot choose the split or the metric that flatters them.
Numbers quoted come from `notebooks/01_data_quality.ipynb`.

## The two decisions

| Decision | Who makes it | Unit | Label available | Constraint |
|---|---|---|---|---|
| **Which payments go to the review queue today** | 2 fraud analysts | payment (outgoing P2P, P2M, withdrawal) | victim report or analyst confirmation (`txn_labels`, outcome CONFIRMED) | 25 reviews a day |
| **Which accounts to investigate as mules** | investigations team | account | freeze with reason `MULE_INVESTIGATION` | an investigation per account; a wrong freeze blocks a real customer |

They are scored separately. Mules are never labelled at payment level, so a payment model trained on reports cannot learn the
receiving side, and a network score cannot be judged on victims' complaints.

## Why capacity, not accuracy
The legacy engine raised 34.5 alerted payments a day against 25 reviews; 42.1% closed unreviewed, and because the queue is worked in
arrival order, 86% of alerts after 8 pm were never looked at. A better model that still sends 35 alerts a day changes little.
So the primary metric is about **what 25 reviews a day catch**.

## Metrics
- **Primary: fraud money caught at capacity (VDR@25).** Each day, rank that day's outgoing payments, take the top 25, and add up the
  confirmed-fraud money among them. Divide by all confirmed-fraud money in the window.
- Precision at 25 (share of reviews that are confirmed fraud), alerts per day, share of fraud money in payments of Rs 10,000 or more
  (where a delay costs most).
- Accounts: mules found per 10 accounts investigated; days earlier than the actual freeze; money withdrawn by mules before they would
  have been found.
- **Not used as the headline:** AUC and accuracy. In the answer key 0.9% of outgoing payments are fraud (mule cash-outs included), so a model that always says "genuine" is 99.1% accurate and catches nothing.

## Labels
- Confirmed reports are the positive class; everything else in a mature window is treated as negative, knowing that the answer key
  shows 11.3% of the fraud money before 1 Nov was never labelled. Precision on labels is therefore a floor.
- Rejected disputes (261) are negatives, and a useful hard set: real customers who looked like victims.
- Pending reports (59, all in the last 10 days) are left out of scoring.
- **Maturity: 21 days.** 97.6% of confirmed reports arrive within 21 days of the payment (82.9% within 7). The last 21 days before
  the 28 Dec snapshot are not scored.

## Split (by payment time, IST)

| Window | Payments | Used for | Labels as known on |
|---|---|---|---|
| Train | 1 Jun to 9 Sep | fitting rules thresholds and models for validation | 30 Sep |
| Validation | 1 to 31 Oct | choosing between methods | 28 Dec (mature) |
| Test | 1 Nov to 6 Dec | scored **once**, after the choice is made | 28 Dec (mature) |
| Live | 7 to 27 Dec | the queue a deployed system would show today; not scored | not mature |

For the test, the chosen method is refitted on payments up to 10 Oct with labels as of 31 Oct, which is what a team deploying on
1 Nov would have had. The 21-day gap between the last training payment and the label date is the maturity rule applied to training.

## What each step may see
| Input | Rule |
|---|---|
| Payment history, velocity, payee newness, device age | events strictly before the payment's timestamp |
| Login events (SIM change, password reset, new device) | events before the payment |
| Failed attempts and wrong PINs | before the payment (failures are a signal, so they stay in the clean table) |
| Shared device, address and payout links | links first seen before the payment; households are the main innocent source |
| Labels and freezes | only those reported before the cut-off date of the window being trained |
| Answer key | never, for any step; only for evaluation cells that say so |

## Baselines to beat
1. **Legacy as operated:** five rules, first come first served, 25 a day (what happened).
2. **Legacy, cleaned:** same rules without QA accounts, ranked by amount instead of arrival time. Costs nothing to ship.

## Decision rule
A method replaces the cleaned legacy queue if, on the validation month, it catches more confirmed-fraud money at 25 reviews a day,
and does so in at least 4 of the 5 full test weeks (2 Nov to 6 Dec). If two methods are within 2 points of VDR@25 on validation, the simpler one is chosen.

## Added on day 4 (31 Dec), before the account queue was scored on the test
The plan above did not fix how the account queue is chosen. Day 4 set it: investigators open 10 accounts a week; candidates are
scored on the October Mondays (5 to 26 Oct) by accounts frozen as mules within 28 days per 10 opened; within 1 per 10 the simpler
method wins; the test is the November Mondays (2 to 30 Nov) with the chosen method refitted on snapshots up to 28 Sep. Because this
rule was written after the candidates had been built, the account result is reported as weaker evidence than the payment result.
