# Transaction Fraud Monitoring for a UPI Wallet

Jamun Pay, a fictional UPI and wallet app with 30,000 customers in south and west India, loses money to scams and account takeovers,
and the money leaves through mule accounts that cash out within hours. Its five-rule alert engine raises more alerts than its two
analysts can read, so whether an alert is reviewed depends on what time it fired. This project rebuilds monitoring around that
constraint: rules, anomaly detection and a network of linked accounts, judged by how much fraud money 25 reviews a day can catch.

> **Status: in progress, day 6 of 7 (28 Dec 2026 to 3 Jan 2027).** Done: data, cleaning, validation, the monitoring design,
> exploratory analysis, a point-in-time feature mart with a leakage test, the legacy baselines, the two scores (a payment scorecard
> chosen on October and tested once on November, and a weekly mule queue), the investigation board, and today the rupee impact and
> the [recommendations report](reports/recommendations.md). Next: fresh-clone check and the final write-up.

**[Read the case study](https://rahman17309.github.io/work/fraud-monitoring-analytics.html)** · **[Open the investigation board](https://rahman17309.github.io/work/fraud-board-dashboard.html)** (live), or [`dashboard/jamun_investigation_board.html`](dashboard/jamun_investigation_board.html), one self-contained file.

## The business questions
1. **Fraud operations:** which 25 payments should the analysts review each day to stop the most fraud money?
2. **Investigations:** which accounts are mules, and which of them are linked into the same ring, before the complaints pile up?
3. **Leadership:** what does the current rule set catch, what does it miss, and what would a better queue be worth in rupees?

## What the data said on day 1

| Finding | Number |
|---|---|
| Adding up the raw transaction file | **Rs 346.65 cr** against Rs 128.11 cr in the finance ledger (**2.71x**), almost all from nine days of merchant payments written in paise |
| After cleaning, every day and channel ties to the ledger | 840 of 840 day-channels, exact on count and within Re 1 |
| Accounts that "share" the all-zero placeholder device | **2,217**; after the placeholder rule the largest device group is 23 |
| Legacy alerts per day | 34.5 on average against 25 reviews; over capacity on 144 of 210 days |
| Alerted payments closed unreviewed | **42.1%**, and **86%** of those raised after 8 pm |
| Alerts raised on internal QA accounts | 13.7% of alerted payments, 13.9% of the reviews actually done |
| Confirmed reports arriving within 7 / 21 days | 82.9% / 97.6% |
| Labelled fraud in the last two weeks | 53% below the 8 weeks before, only because reports have not arrived yet |
| Fraud money (payments before 1 Nov) that ever got a label, from the answer key | 88.7% (takeovers 97.9%, scams 83.9%) |
| Fraud money the legacy engine raised an alert on / that an analyst reviewed (answer key) | 79.1% / 49.2% |

![Raw file vs ledger](images/01_raw_vs_ledger.png)

**Totals first.** The UPI switch wrote merchant payments in paise for nine days in September, so a quick sum reports 2.7 times the
money that moved. The pipeline finds the days by comparing each source and channel's daily median with its usual median, divides by
100, and proves the fix by tying every day to the finance ledger.

![Placeholder device](images/01_placeholder_device.png)

**The most dangerous problem does not move a total.** An old app build reports the device id as an all-zero UUID, `unknown` or blank.
Left in, it links 2,217 unrelated customers into one "ring", which would be the strongest network signal in the data and completely
false. Set to null, the biggest group of accounts sharing a device is 23, and the network work starts from there.

![Legacy backlog](images/01_legacy_backlog.png)

**The current system is limited by people, not rules.** Alerts exceed the team on 69% of days. The queue is worked in arrival order,
so night alerts are almost always reviewed (0.2% closed unreviewed) and late-evening alerts almost never (86% closed unreviewed).
One alert in seven is on a QA test account. The rules raised an alert on 79.1% of the fraud money, but only 49.2% reached an analyst.

![Label maturity](images/01_label_maturity.png)

**Labels are late, incomplete and one-sided.** Half the confirmed reports arrive within 2.6 days, but 95% take up to 16 days, so the
last weeks always look safer than they were. About one in six rupees lost to scams is never reported. Mules are never labelled at
payment level; they appear only when investigators freeze them, a median of 10.9 days after their ring's first scam.

## What the exploration found on day 2

Train window only (payments 1 Jun to 9 Sep, labels as known on 30 Sep), so October to December stay unseen for validation and test.
All figures from [`notebooks/02_eda.ipynb`](notebooks/02_eda.ipynb).

| Finding | Number |
|---|---|
| Outgoing payments / labelled fraud | 230,475 (2,282 a day) / 971 (0.42%, 9.6 a day), Rs 142.8 lakh |
| Labelled fraud money that is P2P | **91.7%**; bank withdrawals labelled: **0** (mules' cash-outs are never reported) |
| Median amount: labelled fraud / other P2P / rejected disputes | Rs 10,950 / Rs 783 / Rs 906 |
| P2P payments of Rs 5,000 or more | 109 a day, **96%** of P2P fraud money |
| Midnight to 5 am | 1.7% of payments, 20.6% of labelled fraud (50.0 vs 3.4 per 1,000) |
| Payee account under 60 days old | 21.9% of P2P payments, **92.5%** of labelled P2P fraud (**44x** the rate of older payees). *Corrected on day 3: 18.4%, 92.4% and **54x** (see below)* |
| Payee received 5-9 payments in the previous 7 days | 58.8% of such payments are labelled fraud |
| Precise signals (wrong PIN, security event, burst, payee fan-in) | each fires **1 to 5 times a day** at 61% to 98% precision, covering 8% to 37% of fraud money |
| Frozen mules: median hours from receiving to the next bank withdrawal | **6.7 h**, against 544 h for other receiving accounts |
| Accounts with a pass-through pattern | 118; 88 already frozen; answer key: 105 are mules, **17 of them not yet frozen** |

![Signal map](images/02_signal_map.png)

**No single signal is a queue.** The precise signals fire a few times a day and catch a slice of the money each. The broad ones,
amount and payee age, cover about 80% of the fraud money but fire 30 to 150 times a day. The case for Thursday is one combined,
ranked score cut at 25, not more rules.

![Payee age](images/02_payee_age.png)

**The payee says more than the payer.** Mule accounts start receiving about a week after they are opened, so payments to accounts 7
to 14 days old are 37% fraud. Genuine new customers are there too, so payee age ranks; it does not block.

![Hour profile](images/02_hour_profile.png)

**Two kinds of fraud, two shapes.** Labels do not name the type, but a takeover leaves a SIM change, reset or new-device login on
the payer's account first. Those payments peak at night; the rest, scams, follow the evening. The legacy night rule can only reach
the takeover share. The answer key confirms the split: 99.3% of payments with the trace are takeovers.

![Pass-through](images/02_passthrough.png)

**Mules are visible from behaviour.** Money that arrives in a mule account leaves for a bank within hours. Ordinary accounts that
withdraw at all take weeks. A simple pass-through rule finds 118 accounts, 89% of them real mules, 17 of which investigators had
not frozen yet. It sees only 43% of mules, because many pass money to another mule instead of a bank: the network work on Thursday
is for those.

**What the labels hide (answer key).** 98.4% of takeover money is labelled against 84.0% of scam money, so labelled fraud
over-represents takeovers (30.0% of labelled fraud payments against 25.9% of all). Each signal's coverage of all fraud money is
within 4 points of its coverage of labelled fraud money, so the conclusions above hold for unreported fraud too.

## What the SQL deep-dive built on day 3

All figures from [`notebooks/03_feature_mart.ipynb`](notebooks/03_feature_mart.ipynb); the SQL is in [`sql/`](sql).

| Result | Number |
|---|---|
| Feature mart | 503,966 outgoing payments (1 Jun to 27 Dec) x 24 features, rebuilt from the clean tables in about 4 s |
| Leakage test: mart rebuilt on data cut at 1 Aug and at 1 Oct | **0 of 12,438,990** cells differ; two deliberately leaky controls differ on 142 to 463 payments each |
| P2P payments to a payee whose `signup_ts` is later than the payment | **14,508**, to 4,327 accounts (14.9% of train-window P2P; signup a median 77 days later) |
| Strongest single features (AUC, train-window P2P) | amount 0.91, **payee linked accounts 0.90** (new: needs the link table), payee age 0.12 (low = fraud) |
| Linked groups on 30 Sep (recursive CTE, same partition as networkx) | 595 groups; 38 of 5+ accounts, 71% of which already contain a frozen mule |
| Unfrozen accounts in a group with a frozen mule (answer key) | 39, **all 39 mules**; in groups with no frozen mule 0.4% are |
| VDR@25 on October: legacy as operated / cleaned / perfect ranker | **57.2% / 75.5% / 100%** (train: 55.7% / 69.3% / 99.9%) |
| October fraud money the cleaned queue misses | 14.8% on payments no rule fired on, 9.7% alerted but ranked below 25 |

![Baselines](images/03_baselines.png)

**The bar a model must clear.** Removing QA accounts and ranking the same alerts by amount lifts the money caught in October from
57.2% to 75.5%, with no new rule: that is the cleaned baseline from the monitoring plan, and Thursday's score has to beat it.
Labelled fraud runs at about 10 payments a day, fewer than 25 reviews, so a perfect ranker catches everything: this team is limited by
ranking, not by headcount. The larger part of what the cleaned queue misses never raised an alert, so only a score over all payments
can reach it.

![Feature AUC](images/03_feature_auc.png)

**Features that cannot see the future, and the proof.** Every feature is a SQL window over a per-account stream of events
(payments, logins, wrong PINs, complaints, links, freezes) with a frame that ends one microsecond before the payment. The test hides
every row born after a cut-off, rebuilds, and compares all 30 columns for every earlier payment: nothing moves. The same test run on
a payee complaint count without a time filter catches it, so the test can fail.

**A correction to day 2.** The accounts extract is a snapshot, and 4,327 accounts have a `signup_ts` later than payments they had
already received. Day 2 counted those payments as going to young payees. Measured as days since the account was first seen, payees
under 60 days receive 18.4% of P2P payments (not 21.9%) and still 92.4% of labelled P2P fraud, so the rate ratio is 54x, not 44x.

![Link groups](images/03_link_groups.png)

**Rings show up as groups.** Accounts sharing a device, address or payout account form pairs and small groups (households) and a
tail of groups of five or more (rings). Every unfrozen account that sits in a group with an already-frozen mule is a mule
(answer key): a short list investigators could work today without a model.

## What the scoring found on day 4

All figures from [`notebooks/04_scoring.ipynb`](notebooks/04_scoring.ipynb); the methods are in [`src/models.py`](src/models.py).
Choice on October (labels as of 28 Dec), then the test (1 Nov to 6 Dec) scored once with the chosen method refitted on data to 10 Oct.

| Result | Number |
|---|---|
| October, fraud money caught at 25 reviews a day: scorecard / logistic / gradient boosting / isolation forest (no labels) | **99.4%** / 100% / 100% / 90.1% |
| The same for the legacy queue as operated / cleaned (SQL and Python tie out at 0.7549) | 57.2% / 75.5% |
| Chosen by the plan's rule (simplest within 2 points of the best) | **the 11-flag scorecard** |
| Scorecard minus cleaned legacy, October, day-level bootstrap | +24.1 points (95% interval +16.3 to +33.9) |
| Reviews a day needed to match the cleaned legacy queue's 25: boosting / logistic / scorecard / isolation forest | 5 / 6 / **9** / 12 |
| **Test, scored once:** scorecard / cleaned legacy / as operated | **97.9%** / 63.6% / 45.3%; precision 26.3% vs 13.3% |
| Full test weeks the scorecard wins | **4 of 5** (the fifth a tie at 100%), so it replaces the legacy queue |
| Answer key, test: share of all fraud money in the queue, scorecard / cleaned legacy | 71.8% / 48.4% |
| Answer key, test: mule-to-mule layering / mule cash-outs in the scorecard's queue | 96.5% / **16.9%** (never labelled) |
| Mule queue, 10 accounts a week: frozen mules per 10 opened, October, logistic / linked rule | **4.5** / 2.0 |
| Mule queue, November test (logistic) | 3.4 per 10 (95% interval 2.2 to 4.8), a median 2.3 days before the actual freeze |
| Answer key, November: real mules investigators had not frozen within 28 days, logistic / linked rule | 4 of 21 / **9 of 25** |

![Capacity curve](images/04_capacity_curve.png)

**Every supervised score clears the bar, so the simplest one wins.** October has about six labelled frauds a day and the queue has
25 slots, so logistic regression and boosting both catch 100% of the money and the scorecard 99.4%. The rule written on day 1 says a
method within 2 points of the best loses to a simpler one, and the scorecard is the simplest. The curve shows what the headline hides:
with a short queue the models are much better (at 5 reviews a day boosting catches 75.5%, the scorecard 54.4%). That matters if the
team shrinks or fraud grows, and it is the case for revisiting the choice later. The isolation forest, with no labels, still beats the
legacy rules but trails every supervised method.

![Scorecard](images/04_scorecard.png)

**A reviewer can read every alert.** Each flag's points are the log2 odds ratio from the train window: a wrong PIN in the previous
hour is worth 13, a payee that already has a complaint 9, a large amount 5. On October the fraud rate rises with every band: no
labelled fraud below 10 points, 6.1% at 10 to 19, 59.1% at 20 to 29 and 68.3% at 30 or more, where 6 payments a day carry 75.6% of the
fraud money.

![Test weeks](images/04_test_weekly.png)

**The test agrees.** Refitted on data to 10 Oct (one flag moved by a point) and scored once on 2 Nov to 6 Dec, the scorecard catches
97.9% of labelled fraud money against 63.6% for the cleaned legacy queue. It wins four full weeks and ties the fifth, a quiet week with
Rs 1.1 lakh of fraud that both queues caught in full. Both conditions of the decision rule hold, so it replaces the legacy queue.

**What the labels do not show (answer key).** Victims never report mule-to-mule transfers, yet the scorecard's queue holds 96.5% of
that money, because the payee signals (linked accounts, fan-in, earlier complaints) describe the mule, not the victim. It holds only
16.9% of mule cash-outs to banks. Cash-outs and layering together are 40.5% of all fraud money in the test window, which is why the
second decision exists.

![Mule queue](images/04_mule_queue.png)

**The mule model learns the investigators' habits.** The account label is a freeze, so a model trained on it ranks the accounts
investigators were already going to freeze: on October logistic regression finds 4.5 frozen mules per 10 opened against 2.0 for the
linked rule, and on the November test 3.4 per 10, a median 2.3 days before the real freeze. The answer key shows the other side: on
October both queues contain 19 real mules, but 11 of the rule's had not been frozen within 28 days against 1 of the model's. The
plan's rule picks the model; the recommendation on Saturday will be to keep some weekly slots for the rule's leads, so that the
freezes the model learns from stop being only the ones investigators already find. The account rule was written on day 4, after the
candidates were built (see the plan), so this result is weaker evidence than the payment test.

## The investigation board (day 5)

![Investigation board](images/05_board.png)

[`dashboard/jamun_investigation_board.html`](dashboard/jamun_investigation_board.html) is what the two analysts and the
investigations team would open each morning, replayed for every day from 1 Nov to 27 Dec. It is one file with no external requests
(d3 and the Archivo fonts are inlined). `src/dashboard.py` builds its tables with [`sql/60_dashboard.sql`](sql/60_dashboard.sql),
re-creates the published test results from them, and writes the page only if all 13 checks pass
([`dashboard/checks.json`](dashboard/checks.json)); `src/screenshot_dashboard.py` then opens it in headless Chromium and runs 13 more
([`dashboard/browser_check.json`](dashboard/browser_check.json)).

| What the board shows | Number |
|---|---|
| Test window (1 Nov to 6 Dec) re-created from the board's own tables: scorecard / cleaned legacy / as operated | **97.9%** / 63.6% / 45.3%, equal to `payment_method_scores.csv` |
| Test days on which the ranked queue held more reported fraud money than the legacy team actually read | **28 of 36**; the same on 8 (3 with no reported fraud, 5 where both caught all of it), less on none |
| Legacy alerts in the test window | 33.2 a day; 49.2% closed without being read |
| 1 Dec, the test day with the most reported fraud | Rs 2,87,913 in 14 payments, **all 14 in the scorecard's 25**; the legacy team read 18 of 69 alerts and caught Rs 44,031 |
| Live window (7 to 27 Dec), reports so far (not mature, so floors) | scorecard queue holds 94.4% of the Rs 18.6 lakh reported, the legacy team read 59.3% |
| Mule queue weeks with any freeze within 28 days, November | 2 of 5 (9 and 8 of 10); the other three weeks 0 |

**How it works.** A day strip across the top shows each day's reported fraud money, the part the scorecard's 25 held (red) and what
the legacy team read (black tick); live days are hatched because their reports are still arriving. Picking a day opens its queue as
25 case files: amount, time, payer and payee, every flag with its points, what the legacy engine did with the same payment, and
Fraud / Clear / Escalate buttons (or the J, K, F, C and E keys). "Show what was reported later" stamps the payments that victims
reported, so the queue can be replayed as a training exercise and the tally says how many of your calls matched.

![Network](images/05_network.png)

**The network is drawn as known that morning.** Opening a case centres the board on the payee and its linked group: accounts that
share a device, address or payout account, with links that did not exist yet left out, freezes made later not shown, and the money
that moved between them in the previous 30 days drawn as arrows. Clicking an account opens its case file (money in and out over 7
days, complaints, freezes, group size, every queue it appeared in) and its own links. The groups the page computes in the browser
equal the SQL recursive CTE's on 2 Nov and 21 Dec (checked in the build).

![Mule queue](images/05_mule_queue.png)

**The mule queue shows what the model cannot.** Each Monday's 10 model picks sit next to the linked rule's leads that the model
did not open. In the week of 2 Nov the rule's first lead, JP1030305, had 15 complaints about money it received and sat in a group of
5 with 4 already frozen, but had received nothing in the previous 7 days, and the model scored it 0.001. Investigators did not freeze
it; the answer key says it is a mule. This is the case for the recommendation on Saturday to keep a few weekly slots for the rule's
leads. Freezes also arrive in batches (three November weeks produced none), so a weekly hit rate is a noisy way to judge the queue.

**Design.** An investigation board in cool grey with red only for fraud and frozen accounts, Archivo and Archivo Narrow, d3-force
for the network; no template from earlier weeks. It works at 390 px wide without sideways scroll
([phone screenshot](images/05_dashboard_phone.png)).

## What it is worth: rupee impact (day 6)

All figures from [`notebooks/05_impact.ipynb`](notebooks/05_impact.ipynb); the method is in [`src/impact.py`](src/impact.py) and
[`sql/70_impact.sql`](sql/70_impact.sql), and the actions are in the [recommendations report](reports/recommendations.md). Nothing is
re-chosen: the deployed scorecard and mule model are notebook 04's, and 16 tie-out checks re-create the published test results
before anything is valued ([`data/mart/impact_checks.json`](data/mart/impact_checks.json)). Test window (1 Nov to 6 Dec, 36 days),
annualised; measured numbers, named assumptions (low / base / high) and answer-key numbers are kept apart.

| Result | Number |
|---|---|
| Labelled fraud money still in the payee account 2 h / 8 h / next morning after the payment | **80%** / 48% / **35%** (morning review a median 18.9 h after the payment) |
| Stopped a year at base, scorecard as a morning queue vs the legacy queue as operated (same-day review) | Rs 98.3 lakh vs **Rs 101.7 lakh**: the better ranking alone, read next morning, stops slightly less |
| Two-tier queue: 20+ points reviewed as they arrive (9.1 a day), the rest of the 25 next morning | the same **97.9%** of fraud money reviewed, 79.7% of it still in the payee at review; **Rs 225.6 lakh a year** stopped |
| A single live threshold instead (10 points, 21.8 a day in October) | over 25 on 14 of 36 test days (up to 66), only 72.3% of fraud money reviewed |
| **Lever 1:** two-tier instead of the legacy queue, a year | **Rs 123.9 lakh** (assumptions Rs 70.3 to 163.0; measured Rs 77.6 to 177.7) |
| Lever 2: two-tier instead of a morning-only scorecard queue (the value of timing), a year | Rs 127.2 lakh (63.4 to 178.7) |
| Lever 3: freeze the mule model's confirmed hits on the Monday they are flagged, a year | Rs 20.6 lakh (12.9 to 25.7), from Rs 2.48 lakh withdrawn by 17 hits in November |
| Mule slots for the linked rule, chosen on October (within 1 per 10 of the pure model) | **4 of 10**; November: 3.4 frozen per 10 either way, 26 real mules opened instead of 21, 9 never frozen (answer key) |

![Recovery curve](images/06_recovery_curve.png)

**Reviewed is not stopped.** A scam is only reversible while the money sits in the payee account. `sql/70_impact.sql` follows every
labelled-fraud P2P payee forward with a running total of what it sends on or withdraws: half has gone within about 8 hours, then the
curve flattens around a third. Day 4's queue (each day's top 25) can only be known after midnight, so as tested it is read the next
morning, by which time two thirds of the money has left.

![Queues](images/06_queues.png)

**Timing is worth as much as ranking.** Read next morning, the scorecard reviews more than twice the legacy queue's fraud money yet
reaches less of it in time. The two-tier design fixes that without a new model: payments at 20 points or more (the October bands with
59.1% and 68.3% labelled fraud) are reviewed live and the payee's balance held, about 9 a day; the remaining slots are filled next
morning. A plain live threshold is worse, because on busy days the queue fills with 10-point payments in arrival order, the legacy
engine's problem again.

![Levers](images/06_levers.png)

**The assumptions are wider than the data.** At base assumptions (live review 2 hours after the payment, 90% of reviewed fraud
recognised, a hold returning 80% of what is still there) the two-tier queue stops Rs 123.9 lakh a year more than the legacy queue.
Resampling the 36 days gives Rs 77.6 to 177.7 lakh; moving the assumptions gives Rs 70.3 to 163.0 lakh. The hold recovery rate has
never been measured, so the report asks for it in the first month. P2M fraud (9.1% of the money) and money already passed to a
second mule are counted as unrecoverable, and no cost of holding genuine payments is netted off.

![Mule slots](images/06_mule_slots.png)

**Slots for the rule, chosen before November was read.** Reserving 4 of the 10 weekly slots for the linked rule's leads kept October
within the plan's tolerance (3.5 against 4.5 frozen per 10). On November it cost nothing in freezes (3.4 per 10 either way) and, in
the answer key, opened 26 real mules instead of 21. Confirmed rule leads also become training labels the model would never produce
on its own.

## Method
- **Data:** a seeded generator (`src/generate_data.py`) writes 8 raw extracts and an answer key. Synthetic data was a choice: real
  fraud labels cannot tell you what was never reported, so a real dataset could not show what a monitoring system misses.
- **Cleaning:** `src/clean.py`, DuckDB SQL, 22 logged rules, 13 checks that stop the build. Removed rows go to a quarantine table
  with the reason.
- **Monitoring design:** [docs/monitoring_plan.md](docs/monitoring_plan.md), written before any rule or model: two decisions scored
  separately, fraud money caught at 25 reviews a day as the main metric, a 21-day label maturity rule, a time split with a test window
  scored once, and what each feature may see.
- **Exploration:** `notebooks/02_eda.ipynb`, train window only. Signals are computed in DuckDB SQL as of each payment's timestamp
  (window frames that end before the current row, ASOF joins); rates carry 95% Wilson intervals; the signal table is in
  `data/mart/eda_signals.csv`.
- **Feature mart (SQL):** `src/features.py` runs `sql/10_account_links.sql` and `sql/20_payment_features.sql` on DuckDB. Every
  feature looks strictly backwards; `notebooks/03_feature_mart.ipynb` proves it by rebuilding on data cut at two past dates.
  Linked groups come from a recursive CTE (`sql/30_link_components.sql`); baselines from `sql/40_baselines.sql`.
- **Scoring:** `src/models.py`, used by `notebooks/04_scoring.ipynb`. Payments: four candidates (scorecard with points from train
  log-odds, logistic regression and gradient boosting ranked by expected fraud money, isolation forest), chosen on October by VDR@25
  with the plan's simplicity rule, a day-level bootstrap for the gain, and one test on 1 Nov to 6 Dec. Accounts: weekly snapshots from
  `sql/50_account_snapshot.sql` (as-of features, a 28-day freeze outcome), 10 accounts opened a week, three candidates.
- **Dashboard:** `src/dashboard.py` applies the deployed scorecard and mule model to 1 Nov to 27 Dec (nothing refitted beyond what
  notebook 04 did), builds the board's tables with `sql/60_dashboard.sql` (QUALIFY for each day's top 25, running totals with
  window frames), ties them to the published results and writes one HTML file; `src/screenshot_dashboard.py` checks it in a browser.
- **Impact:** `src/impact.py`, run by `notebooks/05_impact.ipynb`. Queues are compared at 25 reviews a day on the test window;
  `sql/70_impact.sql` measures the money still in each payee at review time (running totals over the payee's outflows) and mule
  cash-outs after the Monday; rupees combine those measurements with named low / base / high assumptions, and a day-level bootstrap
  (1,000 draws) gives a measured interval at base. 16 tie-outs stop the build.

## Limits
- The data is synthetic. Findings about the method carry over; the rupee figures describe a fictional company.
- Fraud patterns follow the generator's assumptions (listed in the [data dictionary](docs/data_dictionary.md)). Real fraudsters adapt
  to the rules in place; a static dataset cannot show that.
- The legacy engine's decisions are simulated with a fixed analyst hit rate (90%), so reviewer quality is not part of the analysis.

## Run it
```bash
pip install -r requirements.txt
./run_all.sh        # about a minute and a half; the browser check needs `playwright install chromium`
```

## Repository
```
src/         generate_data.py, clean.py, features.py, models.py, build_notebooks.py, run_notebooks.py, dashboard.py,
             screenshot_dashboard.py, impact.py
sql/         10_account_links, 20_payment_features, 30_link_components, 40_baselines, 50_account_snapshot, 60_dashboard, 70_impact
notebooks/   01_data_quality.ipynb, 02_eda.ipynb, 03_feature_mart.ipynb, 04_scoring.ipynb, 05_impact.ipynb (executed)
dashboard/   jamun_investigation_board.html (built), template.html, checks.json, browser_check.json, vendor/ (d3, fonts)
docs/        data_dictionary.md, monitoring_plan.md
reports/     recommendations.md (day 6: five actions with their rupee value)
data/clean/  dq_log.csv, validation.json (row-level parquet files are regenerated)
data/mart/   daily_channel.csv, ledger_tie.csv, eda_signals.csv, feature_catalog.csv, baselines.csv,
             scorecard_points.csv, validation_capacity_curve.csv, payment_method_scores.csv, test_weekly.csv, mule_queue_scores.csv,
             impact_levers.csv, impact_queues.csv, impact_recovery_curve.csv, impact_mule_slots.csv, impact_checks.json
             (payment_features.parquet and account_pairs.parquet are regenerated)
images/      charts
LEARNING.md  what I did each day, concepts, interview Q&A
```
