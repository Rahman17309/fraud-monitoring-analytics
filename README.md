# Transaction Fraud Monitoring for a UPI Wallet

Jamun Pay, a fictional UPI and wallet app with 30,000 customers in south and west India, loses money to scams and account takeovers,
and the money leaves through mule accounts that cash out within hours. Its five-rule alert engine raises more alerts than its two
analysts can read, so whether an alert is reviewed depends on what time it fired. This project rebuilds monitoring around that
constraint: rules, anomaly detection and a network of linked accounts, judged by how much fraud money 25 reviews a day can catch.

> **Status: in progress, day 1 of 7 (28 Dec 2026 to 3 Jan 2027).** Done: data, cleaning, validation and the monitoring design. No
> rule or model has been built yet. Next: exploratory analysis of how each fraud type looks in the data.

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

## Method
- **Data:** a seeded generator (`src/generate_data.py`) writes 8 raw extracts and an answer key. Synthetic data was a choice: real
  fraud labels cannot tell you what was never reported, so a real dataset could not show what a monitoring system misses.
- **Cleaning:** `src/clean.py`, DuckDB SQL, 22 logged rules, 13 checks that stop the build. Removed rows go to a quarantine table
  with the reason.
- **Monitoring design:** [docs/monitoring_plan.md](docs/monitoring_plan.md), written before any rule or model: two decisions scored
  separately, fraud money caught at 25 reviews a day as the main metric, a 21-day label maturity rule, a time split with a test window
  scored once, and what each feature may see.

## Limits
- The data is synthetic. Findings about the method carry over; the rupee figures describe a fictional company.
- Fraud patterns follow the generator's assumptions (listed in the [data dictionary](docs/data_dictionary.md)). Real fraudsters adapt
  to the rules in place; a static dataset cannot show that.
- The legacy engine's decisions are simulated with a fixed analyst hit rate (90%), so reviewer quality is not part of the analysis.

## Run it
```bash
pip install -r requirements.txt
./run_all.sh        # about 30 seconds
```

## Repository
```
src/         generate_data.py, clean.py, build_notebooks.py, run_notebooks.py
notebooks/   01_data_quality.ipynb (executed)
docs/        data_dictionary.md, monitoring_plan.md
data/clean/  dq_log.csv, validation.json (row-level parquet files are regenerated)
data/mart/   daily_channel.csv, ledger_tie.csv
images/      charts
LEARNING.md  what I did each day, concepts, interview Q&A
```
