# Learning log: Transaction Fraud Monitoring

What I built each day, the concepts behind it, and the interview questions it prepares me for.

## Day 1 (Mon 28 Dec 2026): problem, data, cleaning and monitoring design

### What I did
- Framed the project around the real constraint: two analysts and 25 reviews a day, not a model score. Split it into two decisions,
  a payment queue and a mule-account search, because they have different labels and different costs of a mistake.
- Built a seeded generator for a UPI wallet: 30,000 customers, 45 mule rings (387 accounts), scams, account takeovers, late and
  partial reports, freezes, a five-rule legacy engine with a daily review limit, and an answer key.
- Wrote the cleaning pipeline in DuckDB SQL: 22 logged rules, 13 checks, every one of 840 day-channels tied to the finance ledger.
- Measured what the labels can and cannot see, and wrote the monitoring plan (metric, split, maturity rule, decision rule) before
  building any rule or model.

### Key concepts
- **Control totals.** A quick sum of the raw file said Rs 346.65 cr; the ledger said Rs 128.11 cr. Nine days of paise caused almost
  all of it. A tie-out to an independent total is the only check that proves a unit fix is complete.
- **Finding a unit error without a list of dates.** Compare each source-channel-day's median with that source-channel's usual median.
  A ratio near 100 means paise. Medians are used because a few large payments move a mean but not a median.
- **Fixed-offset time zones.** India has no daylight saving, so UTC to IST is always +5:30. 5,396 UTC rows changed date when
  converted. Getting this wrong moves midnight-to-5:30 am payments to the previous day, which is exactly when takeovers happen.
- **Placeholders are worse than nulls.** A null device id links nobody. An all-zero UUID links everyone who has it: 2,217 accounts
  in one fake ring. In any graph or join on an identifier, check the most common values first.
- **Label delay (maturity).** Reports arrive days after the payment (median 2.6, 95th percentile 16 days). Recent weeks always look
  cleaner, so evaluation stops 21 days before the snapshot and training labels are taken as known on the training cut-off.
- **Labels are a floor.** Only 83.9% of scam money (payments before 1 Nov) was ever reported. Unlabelled is not the same as genuine,
  so measured precision understates real precision and some "false positives" are unreported fraud.
- **Selection bias from the queue.** Analysts only confirm what they review, and the queue is worked first come, first served (86% of
  alerts after 8 pm closed unreviewed). A model trained on analyst decisions learns the review schedule as well as the fraud.
- **Victim side vs receiving side.** Complaints label the victim's payment. Mules are only found as accounts, through freezes, a
  median of 10.9 days after their ring's first scam. They need an account-level target.
- **Capacity-based metric.** With 0.9% of outgoing payments fraudulent, accuracy is meaningless. The question is how much fraud money
  the top 25 payments a day contain.

### Interview Q&A

**Q: How would you evaluate a fraud model for a team that can review 25 cases a day?**
A: Rank each day's payments, take the top 25, and measure the confirmed fraud money among them as a share of all fraud money that day
(value detection rate at capacity). I also report precision at 25 and how many alerts per day the threshold would create. AUC
measures the whole ranking, but the team only ever sees the top 25.

**Q: Why not use accuracy or a random train/test split?**
A: Accuracy: under 1% of payments are fraud, so saying "genuine" every time is 99.1% accurate. Random split: payments from the same
ring and the same days would sit in both sets, and features like "payee seen before" would use the future. I split by time and leave
a 21-day gap for labels to arrive.

**Q: Your fraud rate dropped 53% in the last two weeks. Good news?**
A: Probably not. Confirmed reports take up to 16 days for 95% of cases, so the last two weeks are incomplete. I compare like with like:
fraud rate by payment week measured at the same age (for example, reported within 7 days), or I wait until the window is mature.

**Q: What data quality issue matters most in fraud network analysis?**
A: Placeholder identifiers. A default device id or a shared test phone number joins thousands of unrelated accounts. Here an all-zero
device id made a 2,217-account component; after setting placeholders to null the largest was 23. I always look at the most frequent
values of every linking key before building a graph.

**Q: How do you know your cleaning didn't drop or double count transactions?**
A: I tie the clean table to an independent control total, the finance ledger, for every day and channel: 840 of 840 matched exactly on
count and within Re 1 on amount. Every removed row goes to a quarantine table with a reason, and every rule logs how many rows it
touched.

**Q: The labels come from customer complaints. What biases does that create?**
A: Three. Delay: recent fraud is under-counted. Under-reporting: some victims never complain (about 1 in 6 scam rupees here), and
scam victims under-report more than takeover victims, so a model trained on labels may learn takeovers better. Coverage: only the
victim's payment is labelled, never the mule's cash-out. I treat labels as a floor and keep a separate account-level target.

**Q: The legacy rules flag 79% of fraud money. Why is the team still losing money?**
A: Because only 49.2% of it was reviewed. Alerts exceed capacity on 69% of days, the queue is worked in arrival order, and one
alerted payment in seven is a QA test account. Removing QA accounts and ranking by risk instead of arrival time are free fixes to try
before any model.

**Q: Why synthetic data for a fraud project?**
A: Real labels only show reported fraud, so a real dataset cannot measure what a system misses. The generator writes an answer key
that the pipeline never reads, so I can measure under-reporting and missed fraud. The cost is that fraud behaviour comes from my
assumptions, so I claim the method works, not that the rupee amounts describe a real company.

## Day 2 (Tue 29 Dec 2026): exploratory analysis of the train window

### What I did
- Restricted the exploration to the train window (payments 1 Jun to 9 Sep, labels as known on 30 Sep), so the validation and test
  months stay unseen and cannot shape the features.
- Built one analysis table in DuckDB SQL with signals as of each payment's own timestamp: velocity with `RANGE` window frames, payee
  fan-in with a frame that ends just before the current row, first payment to a payee with `row_number()`, security events and wrong
  PINs with `EXISTS` on earlier rows, and each receipt's next withdrawal with an `ASOF` join.
- Profiled fraud by channel, amount, hour, payer and payee; put 11 signals on one chart of "how often it fires" against "how often it
  is right"; looked at the receiving side through pass-through behaviour; and checked against the answer key whether label-based
  conclusions hold for unreported fraud.

### Key concepts
- **Exploration is part of the split.** Looking at October while choosing features leaks the validation month into the design as
  surely as training on it. The EDA uses only what a team would have had on 30 Sep.
- **Point-in-time features.** A feature is only valid if it could have been computed at the moment of the payment. In SQL that means
  window frames ending at (or just before) the current row, and joins with `e.ts < payment.ts`. A frame that includes the payment
  itself, or a total over the whole period, quietly uses the future.
- **Precision, coverage and volume together.** For a team with 25 reviews a day a signal has three numbers that matter: payments a day
  it fires on, the share of them that are fraud, and the share of fraud money it covers. Wrong PIN in the last hour is 98% precise
  but covers 15% of the money; payee under 60 days covers 82% but fires 155 times a day. Neither is a queue alone.
- **Lift and Wilson intervals.** Lift = rate when the signal fires / base rate (0.42%). For small counts (66 burst payments) a normal
  interval can go below zero; the Wilson interval stays inside 0 to 1 and is honest about the uncertainty.
- **Effect size, not just p-values.** With 70,000 P2P payments every difference is "significant" (Mann-Whitney p printed as 0). The
  useful number is the effect: a random fraud payment is larger than a random genuine one 91% of the time.
- **Inferring a hidden category from its footprint.** Labels do not say scam or takeover, but a takeover needs a SIM change, reset or
  new device first. Splitting on that trace gave two clearly different shapes (night vs evening, Rs 14,608 vs Rs 9,743 median), and
  the answer key confirmed it (99.3% of payments with the trace are takeovers).
- **History warm-up bias.** "First payment to this payee" looked weak because the data starts on 1 Jun: 90% of ordinary June P2P
  payments look like first payments, falling to 46% in September. A history-based feature needs a warm-up period before it is fair.
- **Rate vs count.** Night has the highest fraud rate (50 per 1,000) but only 21% of labelled fraud; most of it happens in the evening.
  A rule on the riskiest hours misses most of the money.
- **Label-coverage bias by type.** Takeover victims report 98% of the money, scam victims 84%, so a model trained on labels sees
  relatively more takeovers. I checked that each signal's coverage of all fraud money is close to its coverage of labelled money.
- **The receiving side has no labels, only behaviour.** Mules withdraw a median 6.7 hours after receiving; other accounts take weeks.
  Freezes are late, so some "false positives" of a pass-through rule (17 here) are mules nobody had frozen yet.

### Interview Q&A

**Q: How do you avoid leakage during EDA, not just during modelling?**
A: I fix the split before exploring and explore only the train window, with labels as they were known at the train cut-off. Features
are computed as of each row's timestamp: SQL window frames that end at the current row, `EXISTS` lookups restricted to earlier
events, and ASOF joins. If a feature needs data after the payment, it cannot be used to decide on that payment.

**Q: You have 11 candidate fraud signals. How do you compare them for a team that reviews 25 cases a day?**
A: On three numbers each: alerts a day, precision, and share of fraud money covered, plotted together against the capacity line. Here
the precise signals (wrong PIN, recent security event, payment bursts, payee fan-in) fire 1 to 5 times a day at 61% to 98%
precision; the broad ones (amount, payee age) cover about 80% of the money but fire 30 to 150 times a day. That says combine and
rank, not add rules.

**Q: Your test says p < 0.001. Is that a finding?**
A: Not on its own. With tens of thousands of rows almost any difference is significant. I report the effect: the probability that a
random fraud payment is larger than a random genuine one is 0.91, and fraud is 44 times as common when the payee account is under 60
days old. Those say how useful a signal is; the p-value only says it is not noise.

**Q: The labels don't say whether a case was a scam or an account takeover. How would you separate them?**
A: By the footprint each one needs. A takeover requires access first, so a SIM change, password reset or new-device login appears on
the victim's account shortly before. Splitting on that gave two distinct profiles (takeovers at night, larger and sometimes at
merchants; scams in the evening). I would confirm with investigators on a sample; here the answer key showed the split was 99% pure.

**Q: Why might a feature look weak in EDA when it is actually useful?**
A: Warm-up bias is one reason. "First payment to this payee" depends on history, and my data starts on 1 Jun, so in June 90% of
ordinary payments looked like first payments. By September it was 46%. I keep it, measure it again on the validation month, and in
production compute it on a long history.

**Q: Mules are never labelled at payment level. How do you find them?**
A: From behaviour on the receiving side. Mule money leaves for a bank within hours (median 6.7 h for frozen mules) while ordinary
accounts that withdraw take weeks. A pass-through rule (3+ receipts, money out within 12 hours, half or more withdrawn) found 118
accounts, 89% real mules, including 17 not frozen yet. It misses mules that forward money to other mules, which is why the next step
is a network of shared devices, phones and payout accounts.

**Q: Your labels come mostly from complaints. Do your EDA conclusions apply to fraud that was never reported?**
A: I checked that against the answer key, which a real team would not have. Takeovers are over-represented in labels (30% of labelled
fraud payments vs 26% of all), but each signal covers within 4 points of the same share of all fraud money as of labelled money, so
the ranking of signals holds. In real life I would use a sample of investigated cases, or reports that arrived much later, for the
same check.

## Day 3 (Wed 30 Dec 2026): SQL deep-dive, a point-in-time feature mart and the baselines

### What I did
- Wrote the feature layer as four SQL files in `sql/`, run on DuckDB by `src/features.py`: account links with the time each became
  known, a payment feature mart (503,966 outgoing payments x 24 features), linked groups with a recursive CTE, and the two legacy
  baselines scored as VDR@25.
- Built every payment feature from a per-account event stream (`UNION ALL` of payments, logins, wrong PINs, complaints, new links and
  freezes) and named windows whose `RANGE` frame ends `INTERVAL 1 MICROSECOND PRECEDING`, with `FILTER` to pick the event kind and
  `count(DISTINCT sender) OVER` for distinct senders.
- Wrote a leakage test: `connect(cutoff)` hides every row born after a date, the same SQL runs, and every feature of every earlier
  payment is compared with the full build. 0 of 12,438,990 cells changed on two cut-offs; two deliberately leaky columns did change.
- Found and fixed a snapshot problem the day-2 EDA had missed (payees "signing up" after being paid) and corrected the day-2 figure.
- Built a feature catalog with definitions, fills and single-feature AUC, and scored the legacy queue as operated, cleaned, and a
  perfect ranker on the train window and October.

### Key concepts
- **Event streams make "as of" uniform.** Instead of a different join for each source (logins, PIN failures, complaints), every event
  is a row in one stream per account, and one strict window frame answers "what had happened to this account before this moment".
  Unioned events with a null `txn_id` never become output rows, they only feed the windows.
- **Frame bounds decide leakage.** `CURRENT ROW` includes other rows with the same timestamp; `FOLLOWING` and whole-partition
  aggregates read the future. Ending the frame at 1 microsecond before the row excludes the payment itself and its ties.
- **When a whole-partition aggregate is safe.** `min(ts)` of an account's activity is the first sighting; if it is before the payment
  it is also the first sighting among earlier rows, so no future row can change it. `count(*)` or `max` over the partition is not safe.
- **A leakage test that can fail.** Rebuild on data as it existed at a cut-off and compare earlier rows. Then run the same test on a
  column that is leaky on purpose. A test that has never failed has not been shown to work.
- **What the cut-off test cannot catch.** It hides rows born later; it cannot see a value that was edited later in the source. The
  accounts snapshot did exactly that: 4,327 accounts have a `signup_ts` after payments they received.
- **Recompute a published number when a definition changes.** Day 2's "payee under 60 days" counted negative ages as young. With age
  from first sighting the share of P2P payments fell from 21.9% to 18.4% and the rate ratio rose from 44x to 54x. The README says so.
- **Connected components in SQL.** A recursive CTE that walks links with `UNION` (which drops rows already found) stops when nothing
  new is reachable; the group id is the smallest account id reached. I checked the partition against networkx.
- **AUC is for sorting columns, not for judging rare flags.** Wrong PIN is 98% precise when it fires but has AUC 0.56, because it
  fires on so few payments. Rare yes/no signals are judged on precision and volume.
- **A ceiling tells you what limits the team.** A perfect ranker at 25 a day catches 100% of October's labelled fraud money because
  labelled fraud is about 10 payments a day. The gap from 75.5% to 100% is ranking, not headcount.
- **`QUALIFY` for "top N per group".** `QUALIFY row_number() OVER (PARTITION BY day ORDER BY amount DESC, txn_id) <= 25` keeps each
  day's queue in one statement; `txn_id` as the tie-breaker makes the result deterministic.

### Interview Q&A

**Q: How do you build features that are guaranteed not to use the future?**
A: Every feature is a window over the account's own event stream, with a frame that ends just before the payment's timestamp, and
other sources (logins, complaints, links, freezes) are unioned into that stream with the time they became known. Then I prove it:
rebuild the whole mart on data cut at a past date and compare every feature of every earlier payment. Here 12.4 million cells were
identical on two cut-offs.

**Q: How do you know your leakage test works?**
A: I run it on columns that leak on purpose. A payee's receipts in a 7-day window centred on the payment, and the payee's complaints
counted with no time filter, both changed on hundreds of payments when the data was cut. If the test had passed them, it would have
been useless.

**Q: Your leakage test passed. Can there still be leakage?**
A: Yes, through values that were overwritten later rather than rows that were added. The accounts table is a snapshot, and 4,327
accounts have a signup date after they had already received payments. A cut-off test does not see that. The defence is to use
history tables or event logs where they exist, and to measure age from the first time the account was actually seen.

**Q: You found a mistake in yesterday's analysis. What do you do?**
A: Quantify it, fix it, and say so where the number was published. Day 2 counted payments to accounts with a later signup date as
going to young payees. The corrected figures are 18.4% of P2P payments instead of 21.9%, and a 54x rate ratio instead of 44x. The
conclusion held and got stronger, but the README now shows both numbers and why.

**Q: How would you find groups of linked accounts in SQL?**
A: Build pairs of accounts sharing a device, address or payout account, each with the time both sides were seen. Then a recursive CTE
computes reachability: start each account at itself, follow links, union away duplicates, and take the smallest reachable id as the
group. On 30 Sep there were 595 groups; groups of five or more were rings, and every unfrozen account in a group with a frozen mule
turned out to be a mule.

**Q: What baseline would you compare a fraud model against?**
A: Two: the current system as it actually ran, and the cheapest possible improvement to it. Here the legacy rules as operated caught
57.2% of October's fraud money at 25 reviews a day. The same alerts without QA accounts, ranked by amount, caught 75.5%. A model has
to beat 75.5%, not 57.2%, or the honest recommendation is the free fix.

**Q: Why is the perfect-ranker ceiling useful?**
A: It shows whether the constraint is people or ranking. Labelled fraud is about 10 payments a day, so 25 reviews are enough to catch
all of it if they are the right 25. Of the money the cleaned queue misses in October, 14.8% never raised an alert and 9.7% was alerted
but ranked below 25, so the gain has to come from scoring all payments, not from more analysts or re-ordering the alerts.
