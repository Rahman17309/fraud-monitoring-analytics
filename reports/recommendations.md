# Jamun Pay: what better fraud monitoring is worth, and what to change first

**To:** Head of Risk, fraud operations lead, investigations lead · **From:** Analytics · **Data to:** 27 Dec 2026 (labels as of
28 Dec) · **Basis:** [`notebooks/05_impact.ipynb`](../notebooks/05_impact.ipynb), [`sql/70_impact.sql`](../sql/70_impact.sql),
[`src/impact.py`](../src/impact.py) (16 tie-out checks), and the scorecard and mule model chosen in
[`notebooks/04_scoring.ipynb`](../notebooks/04_scoring.ipynb)

Jamun Pay is a fictional wallet and the data are generated (see the [README](../README.md#method)). Every figure below is printed by
the notebook or by `src/impact.py`; nothing is typed in by hand. Measured on the test window (payments 1 Nov to 6 Dec, 36 days) and
annualised.

## In one paragraph

The new scorecard finds the fraud; **when** the team reads it decides whether the money comes back. Its 25 reviews a day hold
**97.9%** of the test window's labelled fraud money against 45.3% for the legacy queue as it is worked today. But a scam payment can
only be stopped while the money is still in the payee account, and mules move it on fast: **80%** of it is still there 2 hours after
the payment, **35%** by a next-morning review. Run as a morning queue, the better ranking would stop slightly *less* money than the
legacy queue does today (Rs 98.3 lakh a year against Rs 101.7 lakh at base assumptions), because the legacy team reads alerts the same
day. Reviewing payments that score **20 points or more as they arrive** (about 9 a day) and filling the rest of the 25 next morning
keeps the 97.9% and reaches the money while 80% of it is still recoverable: about **Rs 124 lakh a year** more stopped than today
(Rs 70 to 163 lakh across the assumptions). Freezing the mule model's confirmed hits on the Monday they are flagged adds about
**Rs 21 lakh**. Both need no new model, only a change in how the queues are worked.

![The levers side by side](../images/06_levers.png)

## The levers

Fraud money stopped a year, Rs lakh. "Low" and "high" move the assumptions together, from least to most favourable to the change.
The measured interval holds the assumptions at base and resamples the 36 test days 1,000 times.

| # | Lever | Kind | Low | Base | High | Measured interval at base |
|---|---|---|---:|---:|---:|---|
| 1 | Two-tier scorecard queue instead of the legacy queue as operated | measured x assumed | 70.3 | **123.9** | 163.0 | 77.6 to 177.7 |
| 2 | Two-tier instead of the scorecard as a morning-only queue | measured x assumed | 63.4 | **127.2** | 178.7 | 88.1 to 168.6 |
| 3 | Freeze the mule model's confirmed hits on the Monday they are flagged | measured x assumed | 12.9 | **20.6** | 25.7 | 5 weeks only, not resampled |

Rows 1 and 2 are alternatives with the same new queue, measured against two different old ones; do not add them. Rows 1 and 3 can be
added: about Rs 144 lakh a year at base.

| Assumption | Low | Base | High | Why it matters |
|---|---:|---:|---:|---|
| Hours from payment to a live review | 4 | 2 | 1 | the recovery curve falls fastest in the first 8 hours |
| Share of the money still in the payee that a hold returns | 60% | 80% | 95% | never measured at Jamun Pay; the widest single range |
| Reviewed fraud the analyst recognises | 90% | 90% | 90% | the ops team's figure, used by the legacy engine |
| Share of a confirmed mule's cash-outs after day 1 that a Monday freeze stops | 50% | 80% | 100% | investigators need time to confirm |

P2M fraud (9.1% of labelled fraud money) is counted as not recoverable, and money a mule has already passed to another mule is
counted as gone, although a network hold could follow it. Both make the figures conservative.

## Recommendations

### 1. Review the riskiest payments as they arrive: a two-tier queue (Owner: fraud operations lead)

![Reviewed is not stopped](../images/06_recovery_curve.png)

- **What the data show.** For every labelled-fraud P2P payment, `sql/70_impact.sql` follows the payee forward with a running total of
  what it sends on or withdraws. Half the money has gone within about 8 hours; after 12 hours the curve flattens at 30% to 37%, the
  money mules never move. Day 4's queue (each day's top 25) can only be known after midnight, so as tested it is read the next morning,
  a median 18.9 hours after the payment.
- **The design.** Payments at 20 points or more, the bands where October's labelled fraud rate was 59.1% and 68.3%, go to an analyst as
  they happen and the payee's balance is held for the review. That is 9.1 a day on the test window (never more than 25). The slots
  left each day are filled the next morning with the highest-ranked remaining payments, as today's morning queue would.
- **What it is worth.** The two-tier queue reviews the same Rs 38.8 lakh of test-window fraud money as the morning queue, with Rs 30.9
  lakh still in the payees at review against Rs 13.5 lakh. At base that is Rs 225.6 lakh a year stopped, against Rs 101.7 lakh for the
  legacy queue as operated and Rs 98.3 lakh for the morning queue.
- **What not to do.** A single live threshold (10 points, set on October volumes so that it averages 21.8 alerts a day) brings back
  the legacy problem: on the test window it averaged 25.7 a day, went over 25 on 14 of 36 days and reached 66, and in arrival order the
  team read only 72.3% of the fraud money.

![Which queue, worked when](../images/06_queues.png)

### 2. Measure the hold recovery rate in the first month (Owner: fraud operations with finance)
How much of a held balance actually goes back to the victim is assumed (60% to 95%) and moves lever 1 more than the data do. Log every
hold placed from the live tier, the amount held and the amount returned, and recompute lever 1 with the measured rate after four
weeks. Lever 1 is proportional to this rate, so the measured figure replaces the assumption directly.

### 3. Freeze confirmed mules on the Monday they are flagged (Owner: investigations lead)
- **What the data show.** The mule model's 17 confirmed hits in November withdrew Rs 2.48 lakh to banks between the day after they were
  flagged and the day investigators actually froze them.
- **What it is worth.** Rs 20.6 lakh a year at base, if investigators confirm and freeze within a day of opening the account. This
  is the smallest lever and the least certain (5 weeks of data, freezes arrive in batches), but it costs nothing beyond working the
  Monday queue on Monday.

### 4. Give 4 of the 10 weekly mule slots to the linked rule's leads (Owner: investigations lead)

![Mule slots](../images/06_mule_slots.png)

- **Why.** The mule model learns from freezes, so it mostly finds mules investigators would have frozen anyway. The rule for how many
  slots to reserve was fixed before November was read: the largest number whose October hit rate stays within 1 per 10 of the pure
  model queue. That is 4 (3.5 against 4.5 frozen per 10 on October).
- **What happened on November.** The hit rate did not fall at all (3.4 per 10 either way), and in the answer key the queue opened 26
  real mules instead of 21, 9 of them never frozen by investigators within 28 days (4 without the reserved slots).
- **Caveat.** The gain is only visible in the answer key; live, it shows up as freezes that would not otherwise happen. It is also the
  remedy for the model's label bias: leads the rule brings in and investigators confirm become new training labels.

### 5. Keep the scorecard, and revisit the choice if capacity or fraud changes (Owner: Analytics)
At 25 reviews a day every supervised model saturates (day 4), so the simplest won. The two-tier design leans on the points bands
being stable: check monthly that the 20+ tier still runs at about 9 a day and that its labelled fraud rate stays above 50%. If the team
shrinks or fraud volume rises, the capacity curve says gradient boosting catches much more at short queues (75.5% against 54.4% at 5
a day on October), and that is the time to switch.

## What this does not claim
- **The rupees describe a fictional company.** The method carries over: follow the payee's balance forward, value a review by what is
  still there, and keep assumptions apart from measurement.
- **No costs are netted off.** Holding a payee's balance for review will sometimes delay a genuine payment; at 20+ points October's
  labelled fraud rate was 59% to 68%, so between a third and two fifths of live holds would be on genuine payments. That friction is not priced here.
- **Labels are a floor.** Only labelled fraud is valued. The answer key says the queue also holds 96.5% of unlabelled mule-to-mule
  money (day 4), which is not counted.
- **Fraudsters adapt.** A live tier that holds balances will change how fast mules move money; the recovery curve should be re-measured
  each quarter.
