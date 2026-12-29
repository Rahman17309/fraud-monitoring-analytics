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
