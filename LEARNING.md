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

## Day 4 (Thu 31 Dec 2026): the payment score and the mule queue, chosen on October, tested once

### What I did
- Wrote `src/models.py` with four candidate payment scores: an 11-flag scorecard whose points are the log2 odds ratio of each flag on
  the train window, logistic regression and gradient boosting ranked by expected fraud money (probability x amount), and an
  isolation forest that uses no labels.
- Scored all four on October against the two legacy queues, tied the cleaned legacy queue out between SQL and Python (0.7549 both),
  and applied the decision rule from day 1 in code: the scorecard (99.4%) is within 2 points of the best (100%) and is the simplest.
- Checked the gain with a day-level bootstrap (+24.1 points over the cleaned legacy queue, 95% interval +16.3 to +33.9) and drew the
  capacity curve from 1 to 25 reviews a day, which shows where the methods really differ.
- Refitted the scorecard on data to 10 Oct with labels as of 31 Oct and scored the test (1 Nov to 6 Dec) once: 97.9% against 63.6%,
  winning 4 of 5 full weeks with the fifth a tie. Only the chosen method was scored on the test.
- Built `sql/50_account_snapshot.sql`, a weekly as-of snapshot of accounts that received money (pass-through hours with an ASOF join,
  links, frozen members of the linked group) with a 28-day freeze outcome, and compared three mule queues at 10 accounts a week.
- Used the answer key, in marked cells only, to show what the labels cannot: the scorecard catches mule layering nobody reported,
  and the mule model mostly finds the mules investigators were going to freeze anyway.

### Key concepts
- **Rank by expected money, not probability.** The metric is fraud money caught, so a 30% chance on Rs 50,000 should come before a 60%
  chance on Rs 500. Supervised scores were ranked by probability x amount; the scorecard breaks point ties by amount.
- **A scorecard from log-odds.** Each flag's points are log2 of its odds ratio (with 0.5 smoothing), rounded. Correlated flags are
  double-counted, so the points rank rather than measure; the check is that the fraud rate rises with every band on new data.
- **Metric saturation.** When positives per day are fewer than the capacity, VDR@k at that k tops out near 100% for any decent
  ranker and stops separating methods. A pre-registered tie-break (the simpler wins) handles it; a capacity curve shows what was lost.
- **Choose once, test once.** The test is scored for the chosen method only, after the choice is fixed in code. Scoring every
  candidate on the test and reporting the best would turn the test into a second validation set.
- **Refit before the test the way you would before go-live.** The test model sees payments to 10 Oct and labels as of 31 Oct: what a
  team going live on 1 Nov would have, with the 21-day maturity gap applied to training too.
- **Bootstrap by day, not by payment.** Payments on the same day share fraud waves and capacity, so they are not independent.
  Resampling whole days keeps that structure in the interval.
- **Unsupervised is a fallback, not a winner.** The isolation forest beats the legacy rules (90.1%) without a single label, which is
  useful on day one of a new product, but every supervised method beats it once labels exist.
- **Label bias in account models.** When the label is "investigators froze it", the model learns what investigators already find.
  Reserving some capacity for leads the model does not rank (here the linked rule) is how the training data gets new kinds of mule.
- **ASOF joins for "time to next event".** `recv ASOF LEFT JOIN sent ON account AND sent.ts > recv.ts` finds the first outflow after
  each receipt in one pass, which gives pass-through hours without a correlated subquery.

### Interview Q&A

**Q: Three models scored 99% to 100% on validation. How did you choose?**
A: By the rule I wrote before building any of them: the best method wins unless a simpler one is within 2 points, and then the
simpler one wins. The scorecard was 0.6 points behind, so it won. I also showed the cost of that choice: with only 5 reviews a day,
boosting would catch 75.5% of the money and the scorecard 54.4%. If the team shrinks, that is the moment to revisit it.

**Q: Why would you ship a scorecard when gradient boosting is slightly better?**
A: Because at this capacity the difference is under a point of fraud money, and the scorecard tells the analyst why each payment is in
the queue: "wrong PIN in the last hour, payee already has a complaint". It is also easy to audit, to explain to a regulator, and to
change by hand when a new scam pattern appears. The capacity curve says when that trade stops being worth it.

**Q: How do you know the improvement is real and not noise?**
A: Two ways. A day-level bootstrap on October puts the gain over the cleaned legacy queue at +24.1 points with a 95% interval from
+16.3 to +33.9, so it is far from zero. And the test, scored once after the choice, shows 97.9% against 63.6% with wins in 4 of 5 full
weeks; the fifth was a tie at 100% in a quiet week.

**Q: Why rank by probability times amount?**
A: The team's goal is money stopped per review, not fraud cases found. Multiplying by the amount turns a probability into expected
fraud money, which is exactly what the metric adds up. For the scorecard the same idea is a tie-break by amount within a points level.

**Q: Your labels are victim reports. What fraud can your model never learn?**
A: Fraud with no victim to report it, mainly mule cash-outs and mule-to-mule transfers. In the test window those were 40.5% of all
fraud money in the answer key. The scorecard still caught 96.5% of the layering money because its payee signals describe the
receiving account, but only 16.9% of the cash-outs. That is why there is a separate account queue.

**Q: Your mule model beats the rule on its own label. Why not just use it?**
A: Because the label is the investigators' freeze, so the model is rewarded for copying them. On October both queues contained 19
real mules, but 11 of the rule's had not been frozen within 28 days against 1 of the model's. The model saves investigators time on
mules they would find anyway, about 2.3 days earlier in the November test; the rule finds the ones they miss. I would run the model
and keep a few slots each week for rule leads, so the next model learns from new kinds of mule.

**Q: What would make you distrust these results?**
A: Three things. The data is generated, so the signals are cleaner than a real fraud team would see. Fraudsters adapt to whatever is
deployed, which a static test cannot show. And the account decision rule was written after the candidates were built, so the
November account result is weaker evidence than the payment test, which followed a rule fixed on day 1.

## Day 5 (Fri 1 Jan 2027): the investigation board

### What I did
- Built a one-file dashboard for the people who act on the scores: each day's 25 payments as case files with triage buttons, the
  linked-account network as known that morning, and the weekly mule queue beside the rule's leads the model skipped.
- Wrote the board's tables in SQL (`sql/60_dashboard.sql`): QUALIFY for each day's top 25, running totals with window frames, links
  and events kept with their timestamps so the page can show any day as it looked then.
- Tied the page to the published results before writing it: the test VDR@25 for all three queues, precision, the weekly shares,
  the November mule queue and the linked groups (networkx against the recursive CTE) all match. 13 of 13 checks.
- Checked the page in headless Chromium: all 57 days and 8 weeks render, the network opens whole groups, triage works, no
  JavaScript errors and no sideways scroll at 390 px. 13 of 13 checks.
- Used a new design for this project: investigation board, cool grey with red for fraud only, Archivo and Archivo Narrow, d3-force.

### Key concepts
- **A dashboard is a report on the published numbers, not a new analysis.** The board re-applies the chosen methods with the
  same dates; nothing is refitted or tuned. If its totals do not equal the notebook's, one of them is wrong, so the build stops.
- **Point-in-time views in the interface too.** The feature mart never used the future; the board must not either. Links carry
  `valid_from`, freezes a timestamp, and every case-file number is computed from events before the start of the chosen day.
- **Replay as a training tool.** Hiding the outcome, letting an analyst triage, then revealing what was reported later turns the
  board into a calibration exercise for reviewers, with no extra data.
- **Graph views need a reason to exist.** The network earns its place because the strongest payee signals are about groups
  (linked to a frozen mule, fan-in, money passing between linked accounts), which a table shows badly.
- **Showing the model's blind spot next to its output.** Putting the rule's leads beside the model's 10 makes the label bias from
  day 4 visible to the people deciding, not just to the analyst who wrote the notebook.
- **Tie-out and browser checks as gates.** The page is only written after the data checks pass, and the screenshot script exits
  non-zero on any JavaScript error, so a broken board cannot be committed quietly.

### Interview Q&A

**Q: How do you make sure a dashboard shows the same numbers as your analysis?**
A: The build re-creates the headline results from the dashboard's own tables and compares them with the files the notebook wrote:
97.9%, 63.6% and 45.3% of test fraud money for the three queues, 26.3% precision, each test week, 17 of 50 mule freezes. If any
differs, the script exits before writing the page. A separate browser check confirms the page displays those same numbers.

**Q: Why a network view for fraud?**
A: Because mules work in rings. A payee that shares a phone and payout account with four frozen accounts is a lead no single
payment shows. In the week of 2 Nov the linked rule's top lead had 15 complaints and sat in a group of 5 with 4 frozen, yet the
model scored it 0.001; it had received nothing that week. The answer key says it is a mule; investigators never froze it.

**Q: What does "as known that morning" mean in practice?**
A: Every element is filtered to events before the start of the chosen day: links by when they first appeared, freezes by their
time, complaints by when they were filed. Without that, a replay of 2 Nov would show freezes from 20 Nov and look far more obvious
than it was, which is hindsight bias built into a tool.

**Q: The board shows live days whose labels are not mature. Is that misleading?**
A: It would be if they looked the same. Live days are hatched in the strip and their summaries say "reported so far" and call the
figures floors. On 7 to 27 Dec the scorecard's queue holds 94.4% of the Rs 18.6 lakh reported so far; that number will move as
reports arrive, so it is not used to judge the method.

**Q: How would this go to production?**
A: The SQL tables become scheduled jobs on the warehouse, refreshed each morning; the scorecard and mule model run as a daily
and weekly batch; the page reads from those tables instead of an embedded payload. The two check scripts become tests in the
pipeline, and triage decisions get written back as labels, which also fixes part of the label bias.

## Day 6 (Sat 2 Jan 2027): what it is worth in rupees, and the recommendations

### What I did
- Turned "fraud money reviewed" into "fraud money stopped". In SQL (`sql/70_impact.sql`) I followed every labelled-fraud payee
  forward with a running total of what it sent on or withdrew, so each review can be valued by what is still in the account when it
  happens.
- Found that timing matters as much as ranking: 80% of the money is still there 2 hours after the payment, 35% by the time a
  next-morning queue reads it. As tested on day 4, the scorecard is a morning queue, and at base assumptions it would stop slightly
  less than the legacy team does today (Rs 98.3 against Rs 101.7 lakh a year).
- Designed a two-tier queue from published numbers only: 20+ points reviewed live (9.1 a day), the rest of the 25 next morning. It
  keeps 97.9% of fraud money reviewed and stops Rs 123.9 lakh a year more than the legacy queue at base (Rs 70.3 to 163.0 lakh across
  the assumptions; Rs 77.6 to 177.7 lakh measured). Rejected the simpler live threshold with numbers: it overflowed on 14 of 36 days.
- Sized the mule side: Monday freezes of confirmed hits are worth about Rs 20.6 lakh a year; 4 of 10 weekly slots for the linked
  rule, chosen on October before reading November, cost no freezes and opened 5 more real mules (answer key).
- Wrote the recommendations report with owners, the assumption table and what the figures do not claim. 16 tie-outs in `impact.py`.

### Key concepts
- **Reviewed is not stopped.** A detection metric (VDR@25) says what reaches an analyst; value depends on what can still be done
  when it does. For push-payment scams that is the balance left in the payee, which decays within hours.
- **The recovery curve.** Share of fraud money still recoverable as a function of review lag, built from a running sum of the
  payee's outflows (a window frame per fraud payment). It turns a vague "act faster" into a number per hour of delay.
- **Batch vs real-time is a design decision with a price.** "Each day's top 25" is only knowable after midnight. Translating a
  daily ranking into a live rule needs care: a single threshold fills up in arrival order on busy days; a high live tier plus a
  morning fill does not.
- **Measured vs assumed vs answer key.** Keep them in separate columns. A bootstrap over days measures sampling noise; it says
  nothing about an assumption like the hold recovery rate, which here moves the result more than the data do.
- **Low / base / high move together.** Setting every assumption to its least favourable value gives a floor a sceptic can accept,
  rather than a single optimistic number.
- **Choose on one window, report on the next, even for operational settings.** The number of rule slots was fixed on October by a
  stated rule before November was read, the same discipline as the model choice.
- **Conservative defaults.** P2M fraud and money already passed to a second mule were counted as unrecoverable, and the headline
  uses labelled fraud only; every simplification pushes the estimate down, and the report says which way each one points.

### Interview Q&A

**Q: Your model catches 97.9% of fraud money at 25 reviews a day. How much money does that save?**
A: Not 97.9% of anything, because a review only saves money that can still be recovered. I measured how fast money leaves the
payee: 80% is still there 2 hours after the payment, 35% the next morning. The daily top 25 can only be read the next morning, so
as tested it would stop about Rs 98 lakh a year, slightly less than the legacy team reading alerts the same day. Worked as a two-tier
queue it stops about Rs 226 lakh, Rs 124 lakh more than today at base assumptions, between Rs 70 and 163 lakh across them.

**Q: Why not just set a live score threshold that gives 25 alerts a day?**
A: I tried it: 10 points averages 21.8 a day on October, but on the test window it averaged 25.7, went over 25 on 14 of 36 days
and reached 66. Worked in arrival order, the team reads only 72.3% of the fraud money, the same failure as the legacy engine. The
two-tier version puts only the 20+ bands live, about 9 a day and never more than 25, and fills the rest by rank next morning.

**Q: How did you make the rupee estimate defensible?**
A: Three separations. Measured inputs (money reviewed, balance left at review) come from SQL with tie-outs to the published test
results. Assumptions (review lag, hold recovery, analyst recognition, freeze speed) are named with low, base and high values that
move together. A day-level bootstrap gives the measured interval at base. I also show which assumption matters most, the hold
recovery rate, and ask for it to be measured in the first month.

**Q: What is not in the number?**
A: Costs: holding a payee's balance delays some genuine payments, and at 20+ points between a third and two fifths of live holds
would be on genuine payments. Unreported fraud: the answer key shows the queue also holds most mule-to-mule money, not valued.
And adaptation: fraudsters will move money faster once holds start, so the recovery curve needs re-measuring each quarter.

**Q: How did you decide how many mule-queue slots to give the rule?**
A: With a rule fixed before looking at the test month: the largest number of the 10 weekly slots whose October hit rate stays
within 1 per 10 of the pure model, the same tolerance as the plan's simplicity rule. That gave 4. On November it cost nothing in
freezes (3.4 per 10 either way), and the answer key shows 26 real mules opened instead of 21. It also feeds the model labels it
would never generate itself, which is the fix for its label bias.

**Q: How would you present this to a Head of Risk?**
A: One paragraph first: the model finds the fraud, timing decides whether the money comes back, and the two-tier queue is worth
about Rs 1.2 cr a year with no new model. Then the lever table with ranges, then four actions with owners, and a section on what
the number does not claim. Charts state the finding in the title.
