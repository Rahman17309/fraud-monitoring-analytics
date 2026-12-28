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
