"""Write the analysis notebooks from source cells, so they are diff-able and rebuildable.

Run:  python src/build_notebooks.py [name-filter]   (then python src/run_notebooks.py to execute them)
"""
from __future__ import annotations

import sys
from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
NB = ROOT / "notebooks"

SETUP = '''\
from pathlib import Path
import json
import duckdb
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import pandas as pd

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
CLEAN, MART, TRUTH, RAW, IMG = ROOT / "data/clean", ROOT / "data/mart", ROOT / "data/truth", ROOT / "data/raw", ROOT / "images"
IMG.mkdir(exist_ok=True)
pd.set_option("display.width", 170, "display.max_colwidth", 120, "display.max_columns", 20)
INK, MUTED, RED, SLATE, AMBER, GREY = "#1d232b", "#68717d", "#c8323c", "#3d5a80", "#c98a1b", "#c5cad1"
plt.rcParams.update({"figure.dpi": 110, "savefig.dpi": 160, "savefig.bbox": "tight", "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "axes.grid.axis": "y", "grid.color": "#e7e9ec", "axes.axisbelow": True, "axes.edgecolor": GREY,
                     "font.size": 10, "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.titlelocation": "left", "axes.titlesize": 12, "axes.titleweight": "bold"})
con = duckdb.connect()
con.execute("SET threads = 1")
for f in CLEAN.glob("*.parquet"):
    con.execute(f"CREATE VIEW {f.stem} AS SELECT * FROM '{f.as_posix()}'")
sql = lambda s: con.sql(s).df()
SNAPSHOT = pd.Timestamp("2026-12-28")
CAPACITY = 25          # alerts the review team works per day (from the ops team; the generator uses the same figure)
'''

NB01 = [
    ("md", """\
# 01 · Data quality: can these extracts support a fraud monitoring system?

**Question:** Jamun Pay's fraud team wants to replace a five-rule alert engine that its two analysts cannot keep up with. Before
designing anything, can the transactions, logins, reports and alerts be trusted, and what do the labels actually measure?

The extracts come from `src/generate_data.py` (a seeded generator with documented assumptions; the company is fictional) and are
cleaned by `src/clean.py`. The generator also writes an answer key, which `clean.py` never reads. Sections 5 and 6 use it, and every
cell that does says so: in real life those numbers are unknowable, which is the point of showing them."""),
    ("code", SETUP),
    ("md", "## 1. What the pipeline changed\nEvery rule, with the rows it touched."),
    ("code", "log = pd.read_csv(CLEAN / 'dq_log.csv')\nprint(log.to_string(index=False))"),
    ("md", "## 2. Does it tie?\nThe build stops if any of these fail."),
    ("code", """\
v = json.load(open(CLEAN / "validation.json"))
for c in v["checks"]:
    print("PASS" if c["passed"] else "FAIL", "|", c["check"], "|", c["detail"])
print(f"\\n{v['passed']}/{v['total']} checks passed")"""),
    ("md", "What would someone adding up the raw file have reported? Same status filter a quick query would use, compared with the finance ledger:"),
    ("code", """\
raw = pd.read_csv(RAW / "transactions.csv", dtype=str)
ledger = pd.read_csv(RAW / "ledger_daily.csv", parse_dates=["txn_date"])
ok = raw["status"].isin(["00", "SUCCESS", "Success", "S"]) & raw["txn_type"].eq("PAYMENT")
raw_sum = raw.loc[ok, "amount"].astype(float).sum()
led_sum = ledger["gross_amount"].sum()
clean_sum = sql("SELECT sum(amount) FROM transactions WHERE status = 'SUCCESS'").iloc[0, 0]
print(f"raw file, successful payments: Rs {raw_sum / 1e7:,.2f} cr")
print(f"finance ledger:                Rs {led_sum / 1e7:,.2f} cr")
print(f"clean table:                   Rs {clean_sum / 1e7:,.2f} cr")
print(f"raw overstates the ledger {raw_sum / led_sum:.2f}x")

# where the gap comes from, step by step
dedup = raw[ok].drop_duplicates("txn_id")
acc = pd.read_parquet(CLEAN / "accounts.parquet")
qa = set(acc.loc[acc["is_internal"], "account_id"])
no_qa = dedup[~dedup["account_id"].isin(qa) & ~dedup["counterparty_id"].isin(qa)]
steps = pd.DataFrame({"step": ["raw successful payments", "minus switch retries", "minus QA accounts", "paise days divided by 100 (= clean)"],
                      "rs_cr": [raw_sum / 1e7, dedup["amount"].astype(float).sum() / 1e7, no_qa["amount"].astype(float).sum() / 1e7, clean_sum / 1e7]})
print(steps.round(2).to_string(index=False))"""),
    ("code", """\
d_raw = raw[ok].assign(d=lambda x: pd.to_datetime(x["event_time"].str[:10])).groupby("d")["amount"].apply(lambda s: s.astype(float).sum())
d_raw = d_raw[d_raw.index >= "2026-06-01"]   # rows dated 31 May are UTC stamps of 1 Jun payments (rule T3)
d_led = ledger.groupby("txn_date")["gross_amount"].sum()
fig, ax = plt.subplots(figsize=(10, 3.6))
ax.plot(d_led.index, d_led / 1e5, color=SLATE, lw=1.6)
ax.plot(d_raw.index, d_raw / 1e5, color=RED, lw=1.0, alpha=0.85)
pk = d_raw.idxmax()
ax.annotate(f"raw file: Rs {d_raw.max() / 1e7:.1f} cr on {pk:%d %b}\\nswitch wrote merchant payments in paise for 9 days", (pk, d_raw.max() / 1e5),
            xytext=(40, -10), textcoords="offset points", color=RED, fontsize=9, va="top")
ax.text(d_led.index[5], d_led.max() / 1e5 * 2.2, "finance ledger and clean table (identical)", color=SLATE, fontsize=9)
ax.set_yscale("log"); ax.set_ylabel("Rs lakh per day (log scale)")
ax.set_title("Adding up the raw file gives 2.7x the money that moved")
fig.savefig(IMG / "01_raw_vs_ledger.png"); plt.show()"""),
    ("md", """\
## 3. The placeholder device: one fake ring of 2,000 strangers

An old app build reports the device id as an all-zero UUID, `unknown` or blank. That is harmless for totals and fatal for network
analysis: every account on that build appears to share one phone. Building the account-device graph both ways:"""),
    ("code", """\
def components(pairs):
    G = nx.Graph(); G.add_edges_from(("a:" + a, "d:" + d) for a, d in pairs)
    sizes = sorted((sum(1 for n in c if n.startswith("a:")) for c in nx.connected_components(G)), reverse=True)
    return G, sizes

raw_pairs = raw[raw["txn_type"].eq("PAYMENT") & ~raw["account_id"].isin(qa)][["account_id", "device_id"]].fillna("").drop_duplicates().values
clean_pairs = sql("SELECT DISTINCT account_id, device_id FROM transactions WHERE device_id IS NOT NULL").values
G_raw, s_raw = components(raw_pairs)
G_cl, s_cl = components(clean_pairs)
placeholder_accts = sql("SELECT count(DISTINCT account_id) FROM transactions WHERE device_id IS NULL").iloc[0, 0]
print(f"accounts with a placeholder device on at least one payment: {placeholder_accts:,}")
print(f"raw ids:   largest group of accounts sharing devices = {s_raw[0]:,}; next = {s_raw[1:4]}")
print(f"clean ids: largest group = {s_cl[0]:,}; next = {s_cl[1:4]}")
multi = [s for s in s_cl if s >= 2]
print(f"clean: {len(multi):,} groups of 2+ accounts sharing a device; {sum(s >= 5 for s in s_cl)} of 5+ accounts")"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.4))
k = 12
ax.bar(np.arange(k) - 0.2, s_raw[:k], width=0.4, color=RED, label="device id as written")
ax.bar(np.arange(k) + 0.2, s_cl[:k], width=0.4, color=SLATE, label="placeholders set to null")
ax.set_yscale("log"); ax.set_xticks(range(k), [f"#{i + 1}" for i in range(k)])
ax.set_xlabel("largest groups of accounts linked by a shared device, ranked"); ax.set_ylabel("accounts (log scale)")
ax.text(0.15, s_raw[0], f"  {s_raw[0]:,} accounts 'share' the all-zero device", color=RED, va="center", fontsize=9)
ax.text(1.0, s_cl[0] * 1.6, f"after cleaning the largest group is {s_cl[0]} accounts", color=SLATE, fontsize=9)
ax.legend(frameon=False, loc="upper right")
ax.set_title("One placeholder device id would turn every old-app user into one ring")
fig.savefig(IMG / "01_placeholder_device.png"); plt.show()"""),
    ("md", """\
Shared devices are not proof of fraud even after cleaning: families share a phone, and so does anyone who sells or hands down a
handset. Which of the clean groups are rings is Thursday's question; today the point is that without this rule the biggest "ring"
would be an artefact of an app release."""),
    ("md", """\
## 4. The legacy rule engine: more alerts than people

Five rules raise alerts; two analysts work 25 a day, in the order they arrive. Whatever is left at the end of the day is closed
unreviewed. From the alert extract alone (no answer key):"""),
    ("code", """\
al = sql(\"\"\"
    WITH a AS (SELECT txn_id, min(alert_ts) AS alert_ts, any_value(decision) AS decision, bool_or(is_internal) AS is_internal,
                      string_agg(rule_code, '+' ORDER BY rule_code) AS rules FROM alerts GROUP BY txn_id)
    SELECT a.*, CAST(a.alert_ts AS DATE) AS d FROM a\"\"\")
per_day = al.groupby("d").agg(alerts=("txn_id", "size"), qa=("is_internal", "sum"), unreviewed=("decision", lambda s: (s == "CLOSED_UNREVIEWED").sum()))
print(f"alerted transactions: {len(al):,} ({len(sql('SELECT * FROM alerts')):,} alerts; some transactions trip two rules)")
print(f"per day: mean {per_day['alerts'].mean():.1f}, median {per_day['alerts'].median():.0f}, max {per_day['alerts'].max()}; capacity {CAPACITY}")
print(f"days over capacity: {(per_day['alerts'] > CAPACITY).sum()} of {len(per_day)}")
print(f"closed unreviewed: {(al['decision'] == 'CLOSED_UNREVIEWED').mean():.1%} of alerted transactions")
print(f"raised on internal QA accounts: {al['is_internal'].mean():.1%} of alerted transactions, "
      f"{al.loc[al['decision'] != 'CLOSED_UNREVIEWED', 'is_internal'].mean():.1%} of the ones reviewed")
rev = al[al["decision"] != "CLOSED_UNREVIEWED"]
print(f"reviewed and confirmed fraud: {(rev['decision'] == 'CONFIRMED_FRAUD').mean():.1%} of reviews")
print()
by_rule = sql(\"\"\"SELECT rule_code, count(*) AS alerts, round(avg((decision = 'CONFIRMED_FRAUD')::INT) FILTER (WHERE decision <> 'CLOSED_UNREVIEWED'), 3) AS confirmed_share_of_reviewed,
                     round(avg((decision = 'CLOSED_UNREVIEWED')::INT), 3) AS unreviewed_share, round(avg(is_internal::INT), 3) AS qa_share
                  FROM alerts GROUP BY 1 ORDER BY 1\"\"\")
print(by_rule.to_string(index=False))"""),
    ("md", "The queue is worked first come, first served, so whether an alert is reviewed depends on what time it fired, not on how risky it is:"),
    ("code", """\
al["hour"] = al["alert_ts"].dt.hour
band = pd.cut(al["hour"], [-1, 5, 11, 15, 19, 23], labels=["00-05", "06-11", "12-15", "16-19", "20-23"])
print(al.groupby(band, observed=True)["decision"].apply(lambda s: (s == "CLOSED_UNREVIEWED").mean()).rename("closed_unreviewed").round(3).to_string())"""),
    ("code", """\
pdw = per_day.copy(); pdw.index = pd.to_datetime(pdw.index)
wk = pdw.resample("W-SUN").mean()
fig, ax = plt.subplots(figsize=(10, 3.6))
ax.fill_between(wk.index, 0, wk["alerts"], color=GREY, step="mid", alpha=0.6)
ax.fill_between(wk.index, 0, wk["qa"], color=AMBER, step="mid", alpha=0.9)
ax.axhline(CAPACITY, color=RED, lw=1.4)
ax.text(wk.index[1], CAPACITY + 1, f"review capacity: {CAPACITY} a day", color=RED, fontsize=9)
ax.text(wk.index[-9], wk["qa"].iloc[-9] / 2, "alerts on internal QA accounts", color="#7a5410", fontsize=9)
ax.text(wk.index[-9], wk["alerts"].iloc[-9] + 2, "all alerted transactions", color=MUTED, fontsize=9)
ax.set_ylabel("per day (weekly average)")
ax.set_title(f"Alerts exceed the team on {(per_day['alerts'] > CAPACITY).mean():.0%} of days; {(al['decision'] == 'CLOSED_UNREVIEWED').mean():.0%} close unreviewed")
fig.savefig(IMG / "01_legacy_backlog.png"); plt.show()"""),
    ("md", """\
## 5. What the labels measure (and when)

A transaction is labelled when the victim complains, the bank notifies, or an analyst confirms it. That has three consequences for
anything trained or scored on labels: they arrive late, some never arrive, and only the victim's side is labelled. Mule accounts
are found by investigators, at account level, and frozen.

**Report delay**, from transactions made 1 Jun to 31 Oct (old enough that a report taking up to 58 days would be visible):"""),
    ("code", """\
lab = sql(\"\"\"SELECT l.*, t.ts, t.amount, t.channel, date_diff('second', t.ts, l.first_reported_ts) / 86400.0 AS lag_days
              FROM txn_labels l JOIN transactions t USING (txn_id)\"\"\")
conf = lab[lab["outcome"] == "CONFIRMED"]
old = conf[conf["ts"] < "2026-11-01"]
qs = old["lag_days"].quantile([0.5, 0.8, 0.9, 0.95, 0.99])
for p_, v_ in qs.items():
    print(f"{p_:.0%} of confirmed reports arrive within {v_:5.1f} days")
for d_ in [7, 14, 21, 28]:
    print(f"share reported within {d_:>2} days: {(old['lag_days'] <= d_).mean():.1%}")
print(f"\\nlabels: {len(lab):,} transactions; confirmed {len(conf):,}, rejected disputes {(lab['outcome'] == 'REJECTED').sum():,}, pending {(lab['outcome'] == 'PENDING').sum():,}")
print("confirmed, by first channel:", conf["channels"].value_counts().to_dict())"""),
    ("md", "**Weekly confirmed fraud, as the label table shows it on 28 Dec.** The last weeks look quiet only because their reports have not come in yet:"),
    ("code", """\
conf_w = conf.assign(wk=conf["ts"].dt.to_period("W-SUN").dt.start_time).groupby("wk")["amount"].sum() / 1e5
print(conf_w.tail(6).round(2).to_string())
recent = conf_w.iloc[-2:].mean(); before = conf_w.iloc[-10:-2].mean()
print(f"\\nlast 2 weeks average Rs {recent:.2f} lakh vs Rs {before:.2f} lakh in the 8 weeks before ({recent / before - 1:+.0%})")"""),
    ("md", "**Answer key (not available in real life):** what share of the money really lost to fraud ever got a label, by week?"),
    ("code", """\
truth = pd.read_csv(TRUTH / "txn_truth.csv")
tx = sql("SELECT txn_id, ts, amount, status, channel, account_id, counterparty_id FROM transactions").merge(truth, on="txn_id")
victim = tx[tx["typology"].isin(["scam_payment", "ato_payment"]) & tx["status"].eq("SUCCESS")].copy()
victim = victim.merge(lab[["txn_id", "outcome", "first_reported_ts"]], on="txn_id", how="left")
victim["wk"] = victim["ts"].dt.to_period("W-SUN").dt.start_time
w = victim.groupby("wk").apply(lambda g: pd.Series({"true_lakh": g["amount"].sum() / 1e5, "labelled_lakh": g.loc[g["outcome"] == "CONFIRMED", "amount"].sum() / 1e5}))
w["labelled_share"] = w["labelled_lakh"] / w["true_lakh"]
mature = victim[victim["ts"] < "2026-11-01"]
print(f"victim-side fraud: {len(victim):,} payments, Rs {victim['amount'].sum() / 1e5:,.1f} lakh")
print(f"labelled by 28 Dec, payments before 1 Nov: {mature.loc[mature['outcome'] == 'CONFIRMED', 'amount'].sum() / mature['amount'].sum():.1%} of the money")
for typ, g in mature.groupby("typology"):
    print(f"  {typ:<13} {g.loc[g['outcome'] == 'CONFIRMED', 'amount'].sum() / g['amount'].sum():.1%} labelled")
print(w.tail(5).round(2).to_string())
print(f"\\nconfirmed labels that are really fraud: {truth.set_index('txn_id').loc[conf['txn_id'], 'is_fraud'].mean():.1%}")
print(f"rejected disputes that are really genuine: {1 - truth.set_index('txn_id').loc[lab.loc[lab['outcome'] == 'REJECTED', 'txn_id'], 'is_fraud'].mean():.1%}")"""),
    ("code", """\
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1, 1.5]})
xs = np.linspace(0, 40, 401)
a1.plot(xs, [(old["lag_days"] <= x).mean() for x in xs], color=SLATE, lw=1.8)
for d_ in [7, 21]:
    y_ = (old["lag_days"] <= d_).mean(); a1.plot([d_, d_], [0, y_], color=GREY, lw=0.8); a1.text(d_ + 0.6, y_ - 0.08, f"{y_:.0%} by day {d_}", fontsize=9)
a1.set_xlabel("days from payment to first report"); a1.set_ylabel("share of confirmed reports"); a1.set_ylim(0, 1.02)
a1.set_title("Reports arrive late")
a2.bar(w.index, w["true_lakh"], width=5, color=GREY, label="lost to fraud (answer key)")
a2.bar(w.index, w["labelled_lakh"], width=5, color=RED, label="labelled by 28 Dec")
a2.set_ylabel("Rs lakh per week"); a2.legend(frameon=False, loc="upper left")
a2.annotate("recent weeks: labels\\nstill arriving", (w.index[-2], w["labelled_lakh"].iloc[-2]), xytext=(-110, 50), textcoords="offset points",
            arrowprops=dict(arrowstyle="-", color=MUTED), fontsize=9)
a2.set_title("Some never arrive, and recent weeks look safer than they are")
fig.savefig(IMG / "01_label_maturity.png"); plt.show()"""),
    ("md", "**Mules:** only freezes tell us about the receiving side. Using the answer key to see how complete they are:"),
    ("code", """\
roles = pd.read_csv(TRUTH / "account_truth.csv").fillna("")
mules = roles[roles["role"] == "mule"]
fz = sql("SELECT DISTINCT account_id FROM account_actions WHERE reason = 'MULE_INVESTIGATION'")
print(f"mule accounts (answer key): {len(mules)} in {mules['ring_id'].nunique()} rings")
print(f"frozen as mules by 28 Dec: {mules['account_id'].isin(fz['account_id']).sum()} ({mules['account_id'].isin(fz['account_id']).mean():.0%}); "
      f"rings with at least one freeze: {mules.loc[mules['account_id'].isin(fz['account_id']), 'ring_id'].nunique()}")
cash = tx[tx["typology"].eq("mule_cashout")]
print(f"cashed out to bank by mules: Rs {cash['amount'].sum() / 1e5:,.1f} lakh in {len(cash):,} withdrawals, none of them labelled at transaction level")
ring_first = victim[victim["typology"].eq("scam_payment")].groupby("ring_id")["ts"].min()
fz_ring = sql("SELECT account_id, min(action_ts) AS fz FROM account_actions WHERE reason = 'MULE_INVESTIGATION' GROUP BY 1").merge(mules, on="account_id").groupby("ring_id")["fz"].min()
gap = (fz_ring - ring_first).dt.total_seconds().dropna() / 86400
print(f"days from a ring's first scam payment to its first freeze: median {gap.median():.1f}, range {gap.min():.1f} to {gap.max():.1f}")
before = cash.merge(fz_ring.rename("fz"), on="ring_id", how="left")
print(f"cash-outs made before their ring's first freeze: {(before['ts'] < before['fz'].fillna(pd.Timestamp.max)).mean():.0%}")"""),
    ("md", """\
## 6. The legacy rules against the answer key

How much of the money lost to fraud did the current system even raise an alert on, and how much was reviewed?"""),
    ("code", """\
alerted = set(al["txn_id"]); reviewed = set(al.loc[al["decision"] != "CLOSED_UNREVIEWED", "txn_id"]); confirmed = set(al.loc[al["decision"] == "CONFIRMED_FRAUD", "txn_id"])
tot = victim["amount"].sum()
for name, s_ in [("raised an alert", alerted), ("alert reviewed", reviewed), ("confirmed by an analyst", confirmed)]:
    print(f"victim-side fraud money that {name:<24}: {victim.loc[victim['txn_id'].isin(s_), 'amount'].sum() / tot:.1%}")
al_t = al.merge(truth[["txn_id", "is_fraud", "typology"]], on="txn_id", how="left")
print(f"\\nshare of alerted transactions that are fraud (any typology): {al_t['is_fraud'].mean():.1%}")
print(al_t["typology"].value_counts().to_string())"""),
    ("md", """\
## 7. What this means for the design

* **Score against mature labels only.** 21 days from the payment covers the large majority of reports (section 5), so the test window
  ends on 6 Dec and the last three weeks are used only for a live demo. A model tuned on the latest weeks would learn that December
  is safe.
* **Labels are a floor.** A share of the money lost was never reported. Precision measured on labels understates true precision, so
  anything reported as "false positives" is partly unreported fraud.
* **Two units of analysis.** Victims' payments are labelled one by one; mules are only known as accounts, through freezes. Payment
  scoring and account-network scoring need separate targets.
* **Capacity is the constraint, not accuracy.** The question to answer is how much fraud money 25 reviews a day can catch, not AUC.
  The first cheap win needs no model at all: stop alerting on QA accounts.
* **Null, not placeholder.** Device links are only usable after the placeholder rule; the network work on Thursday starts from the
  clean device ids and treats households as the main source of innocent sharing.

The full design, with the split dates, the metrics and what each step may see, is in `docs/monitoring_plan.md`."""),
]

NB02 = [
    ("md", """\
# 02 · Exploratory analysis: what does fraud look like before anyone reports it?

**Question:** which observable signals separate the payments victims later report from ordinary payments, and which accounts
receive that money? Every signal here must be computable at the moment of payment, from data the fraud team already has.

**Scope, fixed by `docs/monitoring_plan.md`:** outgoing payments (P2P, P2M, bank withdrawals) made in the **train window, 1 Jun to
9 Sep**, with labels **as they were known on 30 Sep**. October onwards is not looked at, so the validation and test months stay
unseen. The answer key is used only in section 8, and the cell says so."""),
    ("code", SETUP + '''\
from scipy import stats
TRAIN_START, TRAIN_END, LABEL_ASOF = "2026-06-01", "2026-09-10", "2026-09-30"
N_DAYS = (pd.Timestamp(TRAIN_END) - pd.Timestamp(TRAIN_START)).days

def wilson(k, n, z=1.96):
    """95% Wilson interval for a proportion (stable when k is small)."""
    if n == 0:
        return (np.nan, np.nan)
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)
'''),
    ("md", """\
## 1. The analysis table: one row per payment, signals as of that moment

Built in DuckDB SQL. Each signal looks only backwards from the payment's own timestamp: window frames end at the current row (or
just before it), and the login and wrong-PIN lookups use `ts < payment.ts`. Labels count only if first reported before 30 Sep."""),
    ("code", """\
con.execute(f\"\"\"
CREATE OR REPLACE TABLE pay AS
WITH lab AS (                       -- labels as the team knew them on 30 Sep
    SELECT txn_id, outcome FROM txn_labels WHERE first_reported_ts < TIMESTAMP '{LABEL_ASOF}'),
ok AS (SELECT * FROM transactions WHERE status = 'SUCCESS'),
pair AS (                           -- n-th payment from this payer to this payee (1 = first time since 1 Jun)
    SELECT txn_id, row_number() OVER (PARTITION BY account_id, counterparty_id ORDER BY ts, txn_id) AS pair_n
    FROM ok WHERE channel = 'P2P'),
vel AS (                            -- payer's other outgoing payments in the hour / day before (current row excluded by -1)
    SELECT txn_id,
           count(*) OVER (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 1 HOUR PRECEDING AND CURRENT ROW) - 1 AS out_1h,
           count(*) OVER (PARTITION BY account_id ORDER BY ts RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND CURRENT ROW) - 1 AS out_24h
    FROM ok WHERE channel IN ('P2P', 'P2M', 'BANK_WITHDRAWAL')),
fanin AS (                          -- P2P payments the payee received in the 7 days before this one
    SELECT txn_id, count(*) OVER (PARTITION BY counterparty_id ORDER BY ts
                                  RANGE BETWEEN INTERVAL 7 DAY PRECEDING AND INTERVAL 1 MICROSECOND PRECEDING) AS payee_in_7d
    FROM ok WHERE channel = 'P2P'),
dev AS (SELECT account_id, device_id, min(ts) AS first_seen FROM transactions WHERE device_id IS NOT NULL GROUP BY ALL)
SELECT t.txn_id, t.ts, t.account_id, t.counterparty_id, t.channel, t.amount,
       coalesce(l.outcome = 'CONFIRMED', false) AS y,
       coalesce(l.outcome = 'REJECTED', false)  AS rejected,
       hour(t.ts) AS hr,
       date_diff('second', pa.signup_ts, t.ts) / 86400.0 AS payer_age_d,
       date_diff('second', pe.signup_ts, t.ts) / 86400.0 AS payee_age_d,
       coalesce(pair.pair_n = 1, false) AS new_payee,
       vel.out_1h, vel.out_24h, coalesce(fanin.payee_in_7d, 0) AS payee_in_7d,
       EXISTS (SELECT 1 FROM login_events e WHERE e.account_id = t.account_id
               AND e.ts < t.ts AND e.ts >= t.ts - INTERVAL 24 HOUR) AS security_24h,
       EXISTS (SELECT 1 FROM transactions w WHERE w.account_id = t.account_id AND w.fail_reason = 'WRONG_PIN'
               AND w.ts < t.ts AND w.ts >= t.ts - INTERVAL 1 HOUR) AS wrong_pin_1h,
       coalesce(date_diff('second', dev.first_seen, t.ts) < 86400, false) AS new_device_24h
FROM ok t
JOIN accounts pa ON pa.account_id = t.account_id
LEFT JOIN accounts pe ON pe.account_id = t.counterparty_id
LEFT JOIN lab l USING (txn_id)
LEFT JOIN pair USING (txn_id) LEFT JOIN vel USING (txn_id) LEFT JOIN fanin USING (txn_id)
LEFT JOIN dev ON dev.account_id = t.account_id AND dev.device_id = t.device_id
WHERE t.channel IN ('P2P', 'P2M', 'BANK_WITHDRAWAL') AND t.ts >= '{TRAIN_START}' AND t.ts < '{TRAIN_END}'
\"\"\")
pay = sql("SELECT * FROM pay ORDER BY ts, txn_id")
base = pay["y"].mean()
print(f"outgoing payments in the train window: {len(pay):,} over {N_DAYS} days ({len(pay) / N_DAYS:,.0f} a day)")
print(f"labelled confirmed fraud by 30 Sep: {pay['y'].sum():,} payments ({base:.2%}), Rs {pay.loc[pay['y'], 'amount'].sum() / 1e5:,.1f} lakh "
      f"({pay.loc[pay['y'], 'amount'].sum() / pay['amount'].sum():.2%} of the money)")
print(f"rejected disputes (genuine payments a customer reported): {pay['rejected'].sum():,}")
print(f"fraud payments a day: {pay['y'].sum() / N_DAYS:.1f}, against {CAPACITY} reviews a day")"""),
    ("md", "## 2. Where fraud sits: channel"),
    ("code", """\
rows = []
for ch, g in pay.groupby("channel"):
    lo, hi = wilson(g["y"].sum(), len(g))
    rows.append(dict(channel=ch, payments=len(g), fraud=int(g["y"].sum()), rate_pct=100 * g["y"].mean(), ci95=f"{100 * lo:.2f}-{100 * hi:.2f}",
                     fraud_lakh=g.loc[g["y"], "amount"].sum() / 1e5, share_of_fraud_money=g.loc[g["y"], "amount"].sum() / pay.loc[pay["y"], "amount"].sum()))
print(pd.DataFrame(rows).round(3).to_string(index=False))"""),
    ("md", """\
Victims' payments are P2P transfers to a person, plus a few takeover purchases at merchants. **No withdrawal is ever labelled**,
although mules move the money out through withdrawals within hours: the receiving side is invisible to the labels (section 7).
From here on the payment-level analysis is mostly about P2P, where 92% of the labelled fraud money is."""),
    ("md", "## 3. Amount"),
    ("code", """\
p2p = pay[pay["channel"] == "P2P"].copy()
grp = {"confirmed fraud": p2p[p2p["y"]], "rejected dispute": p2p[p2p["rejected"]], "other": p2p[~p2p["y"] & ~p2p["rejected"]]}
print(pd.DataFrame({k: g["amount"].quantile([0.1, 0.25, 0.5, 0.75, 0.9]).round(0) for k, g in grp.items()}).T.to_string())
u = stats.mannwhitneyu(grp["confirmed fraud"]["amount"], grp["other"]["amount"], alternative="greater")
auc_amt = u.statistic / (len(grp["confirmed fraud"]) * len(grp["other"]))
print(f"\\nMann-Whitney U, fraud > other: p = {u.pvalue:.1e}; probability a random fraud payment is larger than a random other one = {auc_amt:.3f}")

bands = [0, 1_000, 2_000, 5_000, 10_000, 25_000, 1e9]
labels_ = ["<1k", "1-2k", "2-5k", "5-10k", "10-25k", "25k+"]
p2p["band"] = pd.cut(p2p["amount"], bands, labels=labels_, right=False)
amt = p2p.groupby("band", observed=True).agg(payments=("y", "size"), fraud=("y", "sum"), fraud_money=("amount", lambda s: s[p2p.loc[s.index, "y"]].sum()))
amt["rate_pct"] = 100 * amt["fraud"] / amt["payments"]
amt["share_of_fraud_money"] = amt["fraud_money"] / amt["fraud_money"].sum()
amt["per_day"] = amt["payments"] / N_DAYS
print(amt[["payments", "per_day", "fraud", "rate_pct", "share_of_fraud_money"]].round(3).to_string())"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.6))
x = np.arange(len(amt))
ax.bar(x, amt["rate_pct"], color=[GREY] * 3 + [RED] * 3, width=0.62)
for i, r in enumerate(amt["rate_pct"]):
    ax.text(i, r + 0.4, f"{r:.1f}%", ha="center", fontsize=9, color=INK)
ax.set_xticks(x, [f"Rs {b}\\n{pdv:,.0f} a day\\n{sh:.0%} of fraud money" for b, pdv, sh in zip(amt.index, amt["per_day"], amt["share_of_fraud_money"])], fontsize=8.5)
ax.set_ylim(0, amt["rate_pct"].max() * 1.18)
ax.set_ylabel("labelled fraud, % of P2P payments")
big = amt.loc[["5-10k", "10-25k", "25k+"]]
ax.set_title(f"P2P payments of Rs 5,000+ are {big['per_day'].sum():.0f} a day and hold {big['share_of_fraud_money'].sum():.0%} of P2P fraud money")
fig.savefig(IMG / "02_amount_bands.png"); plt.show()"""),
    ("md", """\
Amount alone is a strong first filter, but not a queue: the bands that hold most of the fraud money still contain far more payments
a day than two analysts can read, and **rejected disputes** (genuine payments a customer called fraud) are ordinary in size."""),
    ("md", """\
## 4. Time of day, and two kinds of fraud

The labels do not say whether a payment was a scam or a takeover. A takeover leaves a trace the scam does not: a SIM change,
password reset or new-device login on the payer's account shortly before. Splitting labelled fraud by that trace:"""),
    ("code", """\
p2p_all = pay.copy()
p2p_all["kind"] = np.where(~p2p_all["y"], "not labelled", np.where(p2p_all["security_24h"], "after a security event (takeover-like)", "no security event (scam-like)"))
print(p2p_all[p2p_all["y"]].groupby("kind").agg(payments=("y", "size"), median_amount=("amount", "median"),
      night_share=("hr", lambda h: (h < 5).mean()), p2m_share=("channel", lambda c: (c == "P2M").mean())).round(3).to_string())
hourly = pay.groupby("hr").agg(payments=("y", "size"), fraud=("y", "sum"))
hourly["per_1000"] = 1000 * hourly["fraud"] / hourly["payments"]
k_by = p2p_all[p2p_all["y"]].groupby(["hr", "kind"]).size().unstack(fill_value=0)
hourly = hourly.join(k_by)
print()
print(hourly.round(1).to_string())
night = pay[pay["hr"] < 5]; day = pay[pay["hr"] >= 5]
print(f"\\nmidnight to 5 am: {len(night) / len(pay):.1%} of payments, {night['y'].sum() / pay['y'].sum():.1%} of labelled fraud; "
      f"rate {1000 * night['y'].mean():.1f} vs {1000 * day['y'].mean():.1f} per 1,000 the rest of the day")
chi = stats.chi2_contingency([[night["y"].sum(), (~night["y"]).sum()], [day["y"].sum(), (~day["y"]).sum()]])
print(f"chi-square test, night vs rest: p = {chi.pvalue:.1e}")"""),
    ("code", """\
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1.2, 1]})
a1.plot(hourly.index, hourly["per_1000"], color=RED, lw=1.8, marker="o", ms=3)
a1.set_xticks(range(0, 24, 3), [f"{h:02d}:00" for h in range(0, 24, 3)])
a1.set_ylabel("labelled fraud per 1,000 payments"); a1.set_xlabel("hour of payment (IST)")
pk = hourly["per_1000"].idxmax()
a1.annotate(f"{hourly.loc[pk, 'per_1000']:.0f} per 1,000 at {pk:02d}:00", (pk, hourly.loc[pk, "per_1000"]), xytext=(25, -5), textcoords="offset points", fontsize=9, color=RED)
a1.text(12, hourly["per_1000"].iloc[8:22].max() + 6, f"daytime: about {1000 * day['y'].mean():.0f} per 1,000", ha="center", fontsize=9, color=MUTED)
a1.set_title("Fraud is rarest when most people pay")
ato = "after a security event (takeover-like)"; scm = "no security event (scam-like)"
a2.bar(hourly.index, hourly[scm], color=SLATE, width=0.8)
a2.bar(hourly.index, hourly[ato], bottom=hourly[scm], color=RED, width=0.8)
a2.text(1, hourly[scm].max() * 0.95, "after a SIM change, reset\\nor new-device login", color=RED, fontsize=9, va="top")
a2.text(9, hourly[scm].max() * 1.05, "no security event", color=SLATE, fontsize=9)
a2.set_xticks(range(0, 24, 6), [f"{h:02d}:00" for h in range(0, 24, 6)]); a2.set_ylabel("labelled fraud payments")
a2.set_title("Two shapes: night takeovers, evening scams")
fig.savefig(IMG / "02_hour_profile.png"); plt.show()"""),
    ("md", """\
Night is where the **rate** is highest, but most labelled fraud by **count** happens in the evening, when scam victims are talked into
paying. A rule built on night hours (the legacy R02) can only ever reach the takeover share."""),
    ("md", """\
## 5. Who is being paid

A mule account is opened shortly before it starts receiving money, and it receives from many strangers. Both are visible before
any complaint: the payee's account age and the number of payments it received in the previous 7 days."""),
    ("code", """\
age_bins = [0, 7, 14, 30, 60, 120, 1e5]
age_lab = ["<7d", "7-14d", "14-30d", "30-60d", "60-120d", "120d+"]
p2p["payee_age"] = pd.cut(p2p["payee_age_d"], age_bins, labels=age_lab, right=False)
pa_t = p2p.groupby("payee_age", observed=True).agg(payments=("y", "size"), fraud=("y", "sum"),
       fraud_money=("amount", lambda s: s[p2p.loc[s.index, "y"]].sum()))
pa_t["rate_pct"] = 100 * pa_t["fraud"] / pa_t["payments"]
pa_t["ci95"] = [f"{100 * a:.1f}-{100 * b:.1f}" for a, b in (wilson(k, n) for k, n in zip(pa_t["fraud"], pa_t["payments"]))]
pa_t["share_of_fraud_money"] = pa_t["fraud_money"] / pa_t["fraud_money"].sum()
print(pa_t[["payments", "fraud", "rate_pct", "ci95", "share_of_fraud_money"]].round(3).to_string())
print()
fi_bins = [0, 1, 3, 5, 10, 1e5]; fi_lab = ["0", "1-2", "3-4", "5-9", "10+"]
p2p["fanin"] = pd.cut(p2p["payee_in_7d"], fi_bins, labels=fi_lab, right=False)
fi_t = p2p.groupby("fanin", observed=True).agg(payments=("y", "size"), fraud=("y", "sum"))
fi_t["rate_pct"] = 100 * fi_t["fraud"] / fi_t["payments"]
print("payments the payee received in the previous 7 days:")
print(fi_t.round(2).to_string())
young = p2p[p2p["payee_age_d"] < 60]
print(f"\\npayee account under 60 days old: {len(young) / len(p2p):.1%} of P2P payments, {young['y'].sum() / p2p['y'].sum():.1%} of labelled P2P fraud, "
      f"{young.loc[young['y'], 'amount'].sum() / p2p.loc[p2p['y'], 'amount'].sum():.1%} of its money")
# 'first payment to this payee' depends on how much history exists before the payment
mon = p2p[~p2p["y"]].groupby(p2p["ts"].dt.to_period("M"))["new_payee"].mean()
print("\\nshare of unlabelled P2P payments that are a first payment to that payee, by month:", mon.round(3).to_dict())"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.6))
x = np.arange(len(pa_t))
cis = np.array([wilson(k, n) for k, n in zip(pa_t["fraud"], pa_t["payments"])]) * 100
ax.bar(x, pa_t["rate_pct"], color=[RED if r > 2 else GREY for r in pa_t["rate_pct"]], width=0.62)
ax.errorbar(x, pa_t["rate_pct"], yerr=[pa_t["rate_pct"] - cis[:, 0], cis[:, 1] - pa_t["rate_pct"]], fmt="none", ecolor=INK, lw=0.8, capsize=3)
for i, (r, n) in enumerate(zip(pa_t["rate_pct"], pa_t["payments"])):
    ax.text(i + 0.33, r + 0.25, f"{r:.1f}%", fontsize=9, color=INK)
ax.set_xticks(x, [f"payee {a}\\n{n / N_DAYS:,.0f} payments a day" for a, n in zip(pa_t.index, pa_t["payments"])], fontsize=8.5)
ax.set_ylim(0, cis[:, 1].max() * 1.12)
ax.set_ylabel("labelled fraud, % of P2P payments")
old = pa_t.loc["120d+", "rate_pct"]
ax.set_title(f"Paying an account under 60 days old: about {young['y'].mean() / p2p.loc[p2p['payee_age_d'] >= 60, 'y'].mean():.0f}x the fraud rate of paying an older one")
fig.savefig(IMG / "02_payee_age.png"); plt.show()"""),
    ("md", """\
New accounts are also where genuine new customers are (20% of customers sign up during the period), so payee age is a ranking
signal, not a block. **"First payment to this payee"** turned out weak, partly because the history only starts on 1 Jun: the share
of ordinary payments that look like a first payment falls month by month (last line above) as history builds up. It is checked
again on the validation month."""),
    ("md", "## 6. Signals side by side, judged the way the queue will be"),
    ("md", """\
For each yes/no signal: how often it fires (payments a day, against 25 reviews), the fraud rate when it fires with a 95% interval,
the lift over the base rate, and the share of labelled fraud money it covers. A signal that covers a lot of money but fires 150
times a day cannot be a queue on its own; one that fires twice a day at 60% precision is a near-free win."""),
    ("code", """\
signals = {
    "amount >= Rs 10,000": pay["amount"] >= 10_000,
    "payee account < 60 days": pay["payee_age_d"] < 60,
    "payee < 60 days and amount >= Rs 5,000": (pay["payee_age_d"] < 60) & (pay["amount"] >= 5_000),
    "payee received 3+ payments in 7 days, account < 60 days": (pay["payee_in_7d"] >= 3) & (pay["payee_age_d"] < 60),
    "payee received 5+ payments in 7 days": pay["payee_in_7d"] >= 5,
    "security event on payer in last 24 h": pay["security_24h"],
    "wrong PIN on payer in last hour": pay["wrong_pin_1h"],
    "2+ other outgoing payments in last hour": pay["out_1h"] >= 2,
    "midnight to 5 am": pay["hr"] < 5,
    "device first used in last 24 h": pay["new_device_24h"],
    "first payment to this payee": pay["new_payee"],
}
fraud_money = pay.loc[pay["y"], "amount"].sum()
rows = []
for name, m in signals.items():
    k, n = int(pay.loc[m, "y"].sum()), int(m.sum()); lo, hi = wilson(k, n)
    rows.append(dict(signal=name, per_day=n / N_DAYS, fraud=k, precision=k / n, ci_lo=lo, ci_hi=hi, lift=(k / n) / base,
                     money_coverage=pay.loc[m & pay["y"], "amount"].sum() / fraud_money))
sig = pd.DataFrame(rows).sort_values("lift", ascending=False)
sig.round(4).to_csv(MART / "eda_signals.csv", index=False)
print(f"base rate {base:.2%}; {pay['y'].sum() / N_DAYS:.1f} labelled fraud payments a day")
print(sig.round(3).to_string(index=False))"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 4.6))
ax.axvspan(0.08, CAPACITY, color="#f4f5f7", zorder=0)
ax.text(1.0, 0.1, f"fits in {CAPACITY}\\nreviews a day", color=MUTED, fontsize=9)
short = {"wrong PIN on payer in last hour": ("wrong PIN, last hour", (10, -3)),
         "security event on payer in last 24 h": ("security event, last 24 h", (40, 34)),
         "2+ other outgoing payments in last hour": ("burst: 2+ payments in an hour", (-8, 18)),
         "payee received 5+ payments in 7 days": ("payee fan-in 5+ in 7 days", (-30, -26)),
         "payee received 3+ payments in 7 days, account < 60 days": ("young payee with fan-in 3+", (14, -12)),
         "payee < 60 days and amount >= Rs 5,000": ("young payee, Rs 5,000+", (18, 4)),
         "payee account < 60 days": ("payee < 60 days", (8, 22)),
         "midnight to 5 am": ("midnight to 5 am", (-20, 18)),
         "amount >= Rs 10,000": ("Rs 10,000+", (-60, -24)),
         "device first used in last 24 h": ("new device", (-6, -26)),
         "first payment to this payee": ("first payment to payee", (6, 40))}
for _, r in sig.iterrows():
    c = RED if r["per_day"] <= CAPACITY and r["precision"] >= 0.3 else SLATE
    ax.scatter(r["per_day"], r["precision"], s=40 + 900 * r["money_coverage"], color=c, alpha=0.75, edgecolor="white", zorder=3)
    lab_, off = short[r["signal"]]
    ax.annotate(f"{lab_} ({r['money_coverage']:.0%})", (r["per_day"], r["precision"]), xytext=off, textcoords="offset points", fontsize=8, color=INK,
                arrowprops=dict(arrowstyle="-", color=GREY, lw=0.6, shrinkA=0, shrinkB=4))
ax.text(0.99, 0.97, "bubble size and (%) = share of labelled fraud money covered", transform=ax.transAxes, ha="right", va="top", fontsize=8, color=MUTED)
ax.set_xscale("log"); ax.set_xlim(0.8, 1500); ax.set_ylim(-0.08, 1.08)
ax.set_xlabel("payments a day the signal fires on (log scale)"); ax.set_ylabel("share of them that are labelled fraud")
ax.set_title("The precise signals cover little money; the broad ones fire too often to review")
fig.savefig(IMG / "02_signal_map.png"); plt.show()"""),
    ("md", """\
No single signal is a queue. The precise ones (wrong PIN, security event, bursts of payments, a payee receiving from many people)
fire a few times a day and catch a fraction of the money each. The broad ones (amount, payee age) cover most of the money but fire
100+ times a day. That is the case for **combining** them into one ranked score on Thursday, rather than adding rules."""),
    ("md", """\
## 7. The receiving side: accounts that pass money straight through

Labels never mark a withdrawal, so mules have to be found from how their accounts behave. For every account that received a P2P
payment in the train window: how much came in, how quickly it went out to a bank, and whether investigators had frozen it as a mule
by 30 Sep."""),
    ("code", """\
acct = sql(f\"\"\"
WITH inflow AS (SELECT counterparty_id AS account_id, ts, amount FROM transactions
                WHERE status = 'SUCCESS' AND channel = 'P2P' AND ts >= '{TRAIN_START}' AND ts < '{TRAIN_END}'),
wd AS (SELECT account_id, ts, amount FROM transactions
       WHERE status = 'SUCCESS' AND channel = 'BANK_WITHDRAWAL' AND ts >= '{TRAIN_START}' AND ts < '{TRAIN_END}'),
nxt AS (                -- for each receipt, the account's next withdrawal (ASOF join: first withdrawal at or after the receipt)
    SELECT i.account_id, i.ts, i.amount, w.ts AS next_wd
    FROM inflow i ASOF LEFT JOIN wd w ON w.account_id = i.account_id AND w.ts >= i.ts),
fz AS (SELECT DISTINCT account_id FROM account_actions WHERE reason = 'MULE_INVESTIGATION' AND action_ts < '{LABEL_ASOF}')
SELECT n.account_id, count(*) AS receipts, count(DISTINCT s.account_id) AS senders, sum(n.amount) AS amount_in,
       median(date_diff('minute', n.ts, n.next_wd) / 60.0) AS median_h_to_withdrawal,
       coalesce(any_value(w2.out), 0) / sum(n.amount) AS withdrawn_share,
       n.account_id IN (SELECT account_id FROM fz) AS frozen_mule
FROM nxt n
JOIN (SELECT counterparty_id AS account_id_r, account_id, ts FROM transactions WHERE status = 'SUCCESS' AND channel = 'P2P') s
     ON s.account_id_r = n.account_id AND s.ts = n.ts
LEFT JOIN (SELECT account_id, sum(amount) AS out FROM wd GROUP BY 1) w2 ON w2.account_id = n.account_id
GROUP BY n.account_id\"\"\")
summ = acct.groupby("frozen_mule").agg(accounts=("account_id", "size"), median_receipts=("receipts", "median"), median_senders=("senders", "median"),
        median_amount_in=("amount_in", "median"), median_h_to_withdrawal=("median_h_to_withdrawal", "median"), median_withdrawn_share=("withdrawn_share", "median"))
print(summ.round(2).to_string())
acct["pass_through"] = (acct["receipts"] >= 3) & (acct["median_h_to_withdrawal"] < 12) & (acct["withdrawn_share"] >= 0.5)
pt = acct[acct["pass_through"]]
print(f"\\npass-through pattern (3+ receipts, money out to a bank within 12 h at the median, half or more withdrawn): {len(pt)} accounts")
print(f"  of which frozen as mules by 30 Sep: {pt['frozen_mule'].sum()} ({pt['frozen_mule'].mean():.0%}); "
      f"frozen mules showing the pattern: {pt['frozen_mule'].sum()} of {acct['frozen_mule'].sum()}")"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.8))
h = acct.dropna(subset=["median_h_to_withdrawal"])
bins = np.logspace(np.log10(0.05), np.log10(3000), 40)
ax.hist(h.loc[~h["frozen_mule"], "median_h_to_withdrawal"], bins=bins, color=GREY, label="other receiving accounts")
ax2 = ax.twinx()
ax2.hist(h.loc[h["frozen_mule"], "median_h_to_withdrawal"], bins=bins, color=RED, alpha=0.8)
ax2.spines["right"].set_visible(True); ax2.set_ylabel("frozen mules", color=RED); ax2.tick_params(axis="y", colors=RED); ax2.grid(False)
ax.set_xscale("log"); ax.set_xlabel("median hours from receiving a payment to the next bank withdrawal (log scale)"); ax.set_ylabel("other accounts", color=MUTED)
m_ = h.loc[h["frozen_mule"], "median_h_to_withdrawal"].median(); o_ = h.loc[~h["frozen_mule"], "median_h_to_withdrawal"].median()
ax.axvline(12, color=INK, lw=0.8, ls=":"); ax.text(12.5, ax.get_ylim()[1] * 0.92, "12 hours", fontsize=9)
ax.set_title(f"Mules withdraw within hours (median {m_:.1f} h); other accounts that ever withdraw take weeks (median {o_:,.0f} h)")
fig.savefig(IMG / "02_passthrough.png"); plt.show()"""),
    ("md", """\
Two scales are used because frozen mules are a few hundred accounts among tens of thousands; the shapes, not the heights, are the
point. Accounts with no withdrawal at all are not in the chart (most genuine receivers never withdraw in the window). Freezes are
themselves incomplete and late, so "not frozen" is not "not a mule": section 8 checks how many pass-through accounts are mules
nobody had frozen yet."""),
    ("md", """\
## 8. Answer key: are the labels showing us the right picture?

**This section reads `data/truth`, which no rule or model may use.** It checks whether the conclusions above, drawn from labels,
would hold for the fraud that was never reported."""),
    ("code", """\
truth = pd.read_csv(TRUTH / "txn_truth.csv")
acc_truth = pd.read_csv(TRUTH / "account_truth.csv")
pt_ = pay.merge(truth[["txn_id", "is_fraud", "typology"]], on="txn_id", how="left", validate="one_to_one")
assert (pt_["txn_id"].values == pay["txn_id"].values).all()   # same rows, same order, so the signal masks line up
victim = pt_[pt_["typology"].isin(["scam_payment", "ato_payment"])]
print("victim-side fraud in the train window, labelled by 30 Sep vs not:")
print(victim.groupby("typology").agg(payments=("y", "size"), labelled=("y", "mean"), money=("amount", "sum"),
      money_labelled=("amount", lambda s: s[victim.loc[s.index, "y"]].sum() / s.sum())).round(3).to_string())
lab_mix = victim[victim["y"]]["typology"].value_counts(normalize=True); true_mix = victim["typology"].value_counts(normalize=True)
print(f"\\ntakeovers are {lab_mix['ato_payment']:.1%} of labelled fraud payments but {true_mix['ato_payment']:.1%} of all fraud payments")
# does the security-event split recover the typology?
lv = victim[victim["y"]]
print(f"labelled fraud split by the security-event trace: takeover-like payments that are takeovers {lv.loc[lv['security_24h'], 'typology'].eq('ato_payment').mean():.1%}; "
      f"takeovers with the trace {lv.loc[lv['typology'].eq('ato_payment'), 'security_24h'].mean():.1%}")
print()
rows = []
for name, m in signals.items():
    rows.append(dict(signal=name, labelled_money_coverage=pay.loc[m & pay["y"], "amount"].sum() / fraud_money,
                     true_money_coverage=victim.loc[m.loc[victim.index], "amount"].sum() / victim["amount"].sum()))
print("does each signal cover the same share of ALL victim fraud money as of labelled fraud money?")
print(pd.DataFrame(rows).round(3).to_string(index=False))"""),
    ("code", """\
acct_t = acct.merge(acc_truth, on="account_id", how="left")
pt2 = acct_t[acct_t["pass_through"]]
print(f"pass-through accounts: {len(pt2)}; real mules (answer key): {(pt2['role'] == 'mule').sum()} ({(pt2['role'] == 'mule').mean():.0%})")
print(f"  real mules not yet frozen by 30 Sep among them: {((pt2['role'] == 'mule') & ~pt2['frozen_mule']).sum()}")
print(f"  roles of the rest: {pt2.loc[pt2['role'] != 'mule', 'role'].value_counts().to_dict()}")
live = acct_t[acct_t["role"] == "mule"]
print(f"mules that received a P2P payment in the train window: {len(live)}; showing the pattern: {live['pass_through'].sum()} ({live['pass_through'].mean():.0%})")"""),
    ("md", """\
## 9. What the exploration says for the next three days

* **Fraud money is concentrated, but not where the legacy rules look.** It is in P2P payments of Rs 5,000 or more to young accounts,
  and in the evening rather than at night. The night rule (R02) can only reach takeovers.
* **The payee carries the strongest broad signal.** Payee account age and the payee's recent fan-in are known before any complaint
  and separate fraud far better than anything about the payer, except the takeover trace.
* **Precise signals are few and cheap.** Wrong PIN, a recent security event, a burst of payments and a high fan-in each fire a few
  times a day at high precision. Together with amount and payee age they should be combined into one score, ranked, and cut at 25.
* **Labels under-show scams.** Takeover victims report more often, so labelled fraud over-represents takeovers. A model trained on
  labels will learn takeovers better than scams; evaluation by fraud money should be checked by typology on the answer key.
* **Mules can be found from behaviour, before investigators get to them.** Fast pass-through to a bank is rare among ordinary
  accounts. The account side (Thursday) combines it with shared devices, phones and payout accounts.

Wednesday turns these signals into a point-in-time feature mart in SQL; Thursday builds and validates the scores."""),
]

NB03 = [
    ("md", """\
# 03 · SQL deep-dive: a point-in-time feature mart, account links and the baselines to beat

**Question:** can every signal from day 2 be computed for every payment, from 1 Jun to 27 Dec, using only what the fraud team could
have known at that moment, and what do the two legacy baselines catch at 25 reviews a day?

All of it is SQL in [`sql/`](../sql), run by `src/features.py` on DuckDB:

| File | Builds | SQL techniques |
|---|---|---|
| `10_account_links.sql` | `account_pairs`: accounts sharing a device, address or payout account, with the time each link became known | self-join on a shared key, `greatest()` for the time both sides existed |
| `20_payment_features.sql` | `payment_features`: one row per outgoing payment, 24 feature columns | event streams built with `UNION ALL`, named `WINDOW`s with `RANGE` frames that end 1 µs before the row, `FILTER` inside window aggregates, `count(DISTINCT) OVER` |
| `30_link_components.sql` | `link_components`: linked groups of accounts as known on a date | recursive CTE (reachability with `UNION`) |
| `40_baselines.sql` | `queue_scores`, `queue_weekly`: VDR@25 for the legacy queue as operated, cleaned, and a perfect ranker | `QUALIFY row_number() OVER (PARTITION BY day ...)`, running totals |

Train window for the feature checks: payments 1 Jun to 9 Sep, labels as known on 30 Sep. The baselines are also scored on the
validation month (October, labels as of 28 Dec), which is allowed by the plan: it is where methods are compared. **November and
December are not scored.** The answer key is read only in section 5, and the cell says so."""),
    ("code", SETUP + '''\
import sys, time
from sklearn.metrics import roc_auc_score
sys.path.insert(0, str(ROOT / "src"))
import features as F
TRAIN_START, TRAIN_END, LABEL_ASOF = "2026-06-01", "2026-09-10", "2026-09-30"
VAL_START, VAL_END = "2026-10-01", "2026-11-01"
'''),
    ("md", "## 1. Build the mart"),
    ("code", """\
fcon = F.connect()
F.build(fcon)      # timings are printed by `python src/features.py`, not here, so a rebuild gives a byte-identical notebook
print(fcon.sql(\"\"\"
    SELECT channel, count(*) AS payments, min(ts)::DATE AS first, max(ts)::DATE AS last,
           count(*) FILTER (WHERE ts < '2026-09-10') AS train, count(*) FILTER (WHERE ts >= '2026-10-01' AND ts < '2026-11-01') AS validation
    FROM payment_features GROUP BY 1 ORDER BY 2 DESC\"\"\").df().to_string(index=False))
cols = [c for c in fcon.sql("SELECT * FROM payment_features LIMIT 0").df().columns]
print(f"\\n{len(cols)} columns:", ", ".join(cols))
lab = fcon.sql(f"SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < '{LABEL_ASOF}'").df()
pf = fcon.sql(f"SELECT * FROM payment_features WHERE ts >= '{TRAIN_START}' AND ts < '{TRAIN_END}' ORDER BY ts, txn_id").df()
pf["y"] = pf["txn_id"].isin(lab["txn_id"])
print(f"\\ntrain window: {len(pf):,} payments, {pf['y'].sum():,} labelled fraud; day 2 had 230,475 and 971 (same population)")"""),
    ("md", """\
## 2. A data problem the mart exposed: payees that "sign up" after they are paid

Day 2 took the payee's age from `accounts.signup_ts`. The first feature-mart run gave ages down to -202 days: the accounts extract is
a snapshot, and for thousands of accounts `signup_ts` is later than payments they received (on a real system: a wallet opened on a
phone number that could already receive UPI payments). Day 2's banding put these payments in no band, but its "under 60 days" line
counted them as young. The mart now measures **days since the account was first seen**: its signup or its first activity,
whichever is earlier."""),
    ("code", """\
acc = sql("SELECT account_id, signup_ts FROM accounts")
p2p = pf[pf["channel"] == "P2P"].merge(acc.rename(columns={"account_id": "counterparty_id", "signup_ts": "payee_signup"}), on="counterparty_id", how="left")
p2p["age_signup"] = (p2p["ts"] - p2p["payee_signup"]).dt.total_seconds() / 86400
allp = fcon.sql("SELECT count(*) AS n, count(DISTINCT counterparty_id) AS payees FROM payment_features WHERE payee_signup_later").df()
gap = -p2p.loc[p2p["age_signup"] < 0, "age_signup"]
print(f"all P2P payments, 1 Jun to 27 Dec, to a payee whose signup_ts is later: {allp['n'][0]:,} to {allp['payees'][0]:,} accounts")
print(f"train window: {(p2p['age_signup'] < 0).sum():,} of {len(p2p):,} P2P payments ({(p2p['age_signup'] < 0).mean():.1%}); "
      f"signup a median {gap.median():.0f} days later (max {gap.max():.0f}); labelled fraud among them: {p2p.loc[p2p['age_signup'] < 0, 'y'].sum()}")
rows = []
for name, age in [("day 2: days since signup_ts", p2p["age_signup"]), ("day 3: days since first seen", p2p["payee_age_d"])]:
    young = age < 60
    rate_y, rate_o = p2p.loc[young, "y"].mean(), p2p.loc[~young, "y"].mean()
    rows.append({"definition": name, "share_of_P2P_payments": young.mean(), "share_of_labelled_P2P_fraud": p2p.loc[young, "y"].sum() / p2p["y"].sum(),
                 "fraud_rate_young_pct": 100 * rate_y, "fraud_rate_older_pct": 100 * rate_o, "rate_ratio": rate_y / rate_o})
print()
print(pd.DataFrame(rows).round(3).to_string(index=False))"""),
    ("md", """\
The conclusion survives and gets sharper: payments to young payees are a smaller slice of traffic than day 2 said, and almost all of
the labelled fraud is still there, so the rate ratio rises. The README's day-2 table is corrected with these numbers."""),
    ("md", """\
## 3. Feature catalog: what each column means and how well it ranks on its own

Ranking power is measured as the single-feature AUC on train-window P2P payments (where 92% of labelled fraud money is): the
chance a random labelled-fraud payment scores higher than a random other one. 0.5 is no signal. A value under 0.5 means fraud sits
at the low end (payee age, pair history). Missing values get the fill in the table, which Thursday's models will use too."""),
    ("code", """\
CATALOG = [  # column, group, definition, fill for missing
    ("amount", "payment", "payment amount, Rs", None),
    ("hr", "payment", "hour of the payment, IST", None),
    ("amount_vs_payer_median", "payer", "amount / payer's median outgoing amount over the previous 90 days", 1.0),
    ("payer_age_d", "payer", "days since the payer was first seen", None),
    ("payer_out_1h", "payer", "payer's outgoing payments in the previous hour", None),
    ("payer_out_24h", "payer", "payer's outgoing payments in the previous 24 h", None),
    ("payer_amt_24h", "payer", "payer's outgoing amount in the previous 24 h", None),
    ("payer_out_90d", "payer", "payer's outgoing payments in the previous 90 days", None),
    ("payer_sec_24h", "payer", "SIM changes, password resets and new-device logins in the previous 24 h", None),
    ("payer_h_since_sec", "payer", "hours since the payer's last security event (none: 10,000)", 10_000),
    ("payer_wrong_pin_1h", "payer", "wrong-PIN failures in the previous hour", None),
    ("device_h_known", "device", "hours since the payer first used this device (first use: 0)", 0),
    ("device_other_accounts", "device", "other accounts that used this device before", 0),
    ("payee_age_d", "payee", "days since the payee was first seen", None),
    ("pair_prior_n", "payee", "earlier payments from this payer to this payee since 1 Jun", None),
    ("payee_in_7d", "payee", "P2P payments the payee received in the previous 7 days", None),
    ("payee_senders_7d", "payee", "distinct senders to the payee in the previous 7 days", None),
    ("payee_in_amt_24h", "payee", "amount the payee received in the previous 24 h", None),
    ("payee_in_amt_7d", "payee", "amount the payee received in the previous 7 days", None),
    ("payee_wd_share_7d", "payee", "payee's bank withdrawals / receipts, previous 7 days (no receipts: 0)", 0),
    ("payee_p2p_out_7d", "payee", "P2P payments the payee sent in the previous 7 days (layering)", None),
    ("payee_complaints_before", "network", "complaints already filed about payments the payee received", None),
    ("payee_linked_accounts", "network", "accounts linked to the payee by device, address or payout account, link known before", None),
    ("payee_linked_frozen", "network", "of those, accounts already frozen as mules", None),
]
p2p_tr = pf[pf["channel"] == "P2P"]
rows = []
for col, grp, desc, fill in CATALOG:
    x = p2p_tr[col].astype(float); x = x.fillna(fill) if fill is not None else x
    auc = roc_auc_score(p2p_tr["y"], x)
    rows.append(dict(feature=col, group=grp, definition=desc, missing_pct=100 * pf[col].isna().mean(), fill=fill,
                     median_fraud=x[p2p_tr["y"]].median(), median_other=x[~p2p_tr["y"]].median(), auc=auc, strength=abs(auc - 0.5)))
cat = pd.DataFrame(rows).sort_values("strength", ascending=False)
cat.drop(columns="strength").round(3).to_csv(MART / "feature_catalog.csv", index=False)
print(f"P2P payments in the train window: {len(p2p_tr):,}, labelled fraud {p2p_tr['y'].sum():,}\\n")
print(cat[["feature", "group", "missing_pct", "median_fraud", "median_other", "auc"]].round(3).to_string(index=False))"""),
    ("code", """\
gc = {"payment": GREY, "payer": SLATE, "device": AMBER, "payee": RED, "network": INK}
c2 = cat.iloc[::-1]
fig, ax = plt.subplots(figsize=(10, 6.2))
ax.barh(range(len(c2)), c2["auc"] - 0.5, left=0.5, color=[gc[g] for g in c2["group"]], height=0.66)
for i, (a, f) in enumerate(zip(c2["auc"], c2["feature"])):
    ax.text(a + (0.006 if a >= 0.5 else -0.006), i, f"{a:.2f}", va="center", ha="left" if a >= 0.5 else "right", fontsize=8, color=INK)
ax.set_yticks(range(len(c2)), c2["feature"], fontsize=8.5)
ax.axvline(0.5, color=INK, lw=0.8)
ax.set_xlim(0.05, 1.0); ax.grid(axis="x", color="#e7e9ec"); ax.grid(axis="y", visible=False)
ax.set_xlabel("single-feature AUC on train-window P2P payments (0.5 = no signal; left of the line: fraud at the low end)")
for k, (g, c) in enumerate(gc.items()):
    ax.text(0.86, 5.6 - k * 0.95, g, color=c, fontsize=9, fontweight="bold", va="center")
t1, t2 = cat.iloc[0], cat.iloc[1]
ax.set_title(f"Strongest alone: {t1['feature']} (AUC {t1['auc']:.2f}) and the new {t2['feature']} ({t2['auc']:.2f})")
fig.savefig(IMG / "03_feature_auc.png"); plt.show()"""),
    ("md", """\
AUC is used here only to sort columns, not as the headline metric (the plan scores fraud money at 25 reviews a day). Three things
stand out. **Amount** is the best single column, but day 2 showed it fires on 100+ payments a day. Right behind it is
**`payee_linked_accounts`**, which needs the link table and did not exist on day 2: mule rings share devices and payout accounts,
genuine payees mostly link to nobody. The **payee** columns as a group beat the payer's own history, as day 2 suggested.
And several payer columns sit near 0.5 on their own but are precise when they fire (wrong PIN, security event): rare yes/no signals
have low AUC by construction, which is why the day-2 signal map judged them by precision and volume instead.
`payee_linked_frozen` is weak alone (0.55) because freezes come late; its value is precision on the accounts it does flag (section 5)."""),
    ("md", """\
## 4. Leakage test: rebuild the mart as it would have looked on a past date

`F.connect(cutoff)` hides every row born after the cut-off (payments, logins, complaints, freezes, accounts) and runs the same SQL.
If any feature of a payment made before the cut-off changes, that feature read the future. Two cut-offs, every column, every row.

A test that always passes proves nothing, so it is run on two deliberately leaky columns too: the payee's receipts in a 7-day window
**centred** on the payment, and the payee's complaints with **no time filter**."""),
    ("code", """\
LEAKY = \"\"\"
SELECT t.txn_id,
       count(*) OVER (PARTITION BY counterparty_id ORDER BY ts
                      RANGE BETWEEN INTERVAL 84 HOUR PRECEDING AND INTERVAL 84 HOUR FOLLOWING) - 1 AS leaky_payee_in_centred_7d,
       (SELECT count(*) FROM reports r JOIN transactions x USING (txn_id) WHERE x.counterparty_id = t.counterparty_id) AS leaky_payee_complaints_ever
FROM transactions t WHERE t.status = 'SUCCESS' AND t.channel = 'P2P'\"\"\"

def compare(a, b, key="txn_id"):
    a, b = a.sort_values(key).reset_index(drop=True), b.sort_values(key).reset_index(drop=True)
    assert (a[key].values == b[key].values).all(), "different payments"
    out = {}
    for c in a.columns.drop(key):
        x, y = a[c], b[c]
        if pd.api.types.is_numeric_dtype(x) and not pd.api.types.is_bool_dtype(x):
            same = np.isclose(x.astype(float), y.astype(float), rtol=0, atol=1e-9, equal_nan=True)
        else:
            same = ((x == y) | (x.isna() & y.isna())).to_numpy()
        out[c] = int((~same).sum())
    return out

feat_cols = [c for c in cols if c != "payee_signup_later"]      # the data-quality flag reads the snapshot on purpose
results = []
for cutoff in ["2026-08-01", "2026-10-01"]:
    ccon = F.connect(cutoff); F.build(ccon)
    sel = f"SELECT {', '.join(feat_cols)} FROM payment_features WHERE ts < '{cutoff}'"
    a, b = fcon.sql(sel).df(), ccon.sql(sel).df()
    diff = compare(a, b)
    la, lb = (c.sql(f"SELECT * FROM ({LEAKY}) WHERE txn_id IN (SELECT txn_id FROM transactions WHERE ts < '{cutoff}')").df() for c in (fcon, ccon))
    ldiff = compare(la, lb)
    results.append(dict(cutoff=cutoff, payments_compared=len(a), columns=len(feat_cols) - 1, cells_compared=len(a) * (len(feat_cols) - 1),
                        mismatched_cells=sum(diff.values()), **{f"{k} (control)": v for k, v in ldiff.items()}, control_rows=len(la)))
    assert sum(diff.values()) == 0, {k: v for k, v in diff.items() if v}
res = pd.DataFrame(results)
print(res.T.to_string(header=False))
for r in results:
    print(f"\\ncut {r['cutoff']}: leaky centred window differs on {r['leaky_payee_in_centred_7d (control)'] / r['control_rows']:.1%} of P2P payments, "
          f"leaky complaint count on {r['leaky_payee_complaints_ever (control)'] / r['control_rows']:.1%}")"""),
    ("md", """\
**Every one of the mart's cells is identical** on both cut-offs, while the two leaky controls change on hundreds of payments, so
the test can fail. The share is small (under 1%) because most payees receive rarely; a leak does not have to touch many rows to
inflate a validation score, because the rows it touches are the ones near fraud. The second control is the classic mistake: "how many complaints has this payee had" without a time
filter looks harmless in a notebook and quietly hands the model the answer.

Note what the test does and does not cover. It proves no feature reads rows that did not exist yet. It cannot catch a column that
was *edited* later in the source system (a corrected amount, a back-dated signup); for those the protection is the snapshot design
of the extracts and the `payee_signup_later` problem above."""),
    ("md", """\
## 5. Account links and linked groups, in SQL

Shared device, shared address, shared payout account. Households share devices and addresses innocently, so a link is evidence, not
a verdict. Groups are connected components of the links known on 30 Sep, from the recursive CTE in `30_link_components.sql`, and
checked against networkx."""),
    ("code", """\
print(fcon.sql("SELECT link_types, count(*) AS pairs, min(valid_from)::DATE AS first_known FROM account_pairs GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))
F.run_sql(fcon, "30_link_components.sql", asof=LABEL_ASOF)
comp = fcon.sql(f\"\"\"
    SELECT c.*, coalesce(f.account_id IS NOT NULL, false) AS frozen_mule
    FROM link_components c
    LEFT JOIN (SELECT DISTINCT account_id FROM account_actions WHERE reason = 'MULE_INVESTIGATION' AND action_ts < '{LABEL_ASOF}') f USING (account_id)\"\"\").df()
edges = fcon.sql(f"SELECT a, b FROM account_pairs WHERE valid_from < '{LABEL_ASOF}'").df()
G = nx.from_pandas_edgelist(edges, "a", "b")
nx_parts = sorted(sorted(c) for c in nx.connected_components(G))
sql_parts = sorted(sorted(g["account_id"]) for _, g in comp.groupby("component"))
print(f"\\nlinks known by {LABEL_ASOF}: {len(edges):,}; accounts with a link: {len(comp):,} in {comp['component'].nunique():,} groups "
      f"(recursive CTE); same partition as networkx: {nx_parts == sql_parts}")
g = comp.groupby("component").agg(size=("account_id", "size"), frozen=("frozen_mule", "sum"))
print("\\ngroups by size:", g["size"].value_counts().sort_index().to_dict())
hit = g[g["frozen"] > 0]
print(f"groups containing an account frozen as a mule by {LABEL_ASOF}: {len(hit)}; accounts in them: {hit['size'].sum()}, "
      f"of which not frozen: {(hit['size'] - hit['frozen']).sum()}")"""),
    ("code", """\
# ANSWER KEY: how good is "linked to a frozen mule" as a lead for investigators?
acc_truth = pd.read_csv(TRUTH / "account_truth.csv")
ct = comp.merge(acc_truth[["account_id", "role"]], on="account_id", how="left").merge(g[["frozen"]], left_on="component", right_index=True)
lead = ct[(ct["frozen"] > 0) & ~ct["frozen_mule"]]
rest = ct[(ct["frozen"] == 0)]
print(f"unfrozen accounts in a group with a frozen mule: {len(lead)}; real mules {(lead['role'] == 'mule').sum()} ({(lead['role'] == 'mule').mean():.0%})")
print(f"accounts in groups with no frozen mule: {len(rest)}; real mules {(rest['role'] == 'mule').sum()} ({(rest['role'] == 'mule').mean():.1%})")
print("roles of the non-mule leads:", lead.loc[lead["role"] != "mule", "role"].value_counts().to_dict())
by_size = ct.assign(mule=ct["role"] == "mule").groupby(ct["component"].map(g["size"]).clip(upper=8))["mule"].mean()
print("share of linked accounts that are mules, by group size (8 = 8+):", by_size.round(3).to_dict())"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.6))
sz = g.assign(kind=np.where(g["frozen"] > 0, "has a frozen mule", "no frozen mule")).groupby(["size", "kind"]).size().unstack(fill_value=0)
x = np.arange(len(sz))
ax.bar(x, sz.get("no frozen mule", 0), color=GREY, width=0.7)
ax.bar(x, sz.get("has a frozen mule", 0), bottom=sz.get("no frozen mule", 0), color=RED, width=0.7)
ax.set_xticks(x, sz.index); ax.set_xlabel(f"accounts in the linked group (links known by {LABEL_ASOF})"); ax.set_ylabel("groups")
pairs2 = sz.loc[2].sum() if 2 in sz.index else 0
ax.text(x[0] + 0.5, sz.sum(axis=1).max() * 0.85, f"{pairs2} pairs: mostly households\\nsharing a device and address", fontsize=9, color=MUTED)
i5 = list(sz.index).index(5)
ax.annotate("", xy=(x[-1] + 0.3, sz.sum(axis=1).max() * 0.2), xytext=(x[i5] - 0.3, sz.sum(axis=1).max() * 0.2),
            arrowprops=dict(arrowstyle="-", color=RED, lw=1))
ax.text((x[i5] + x[-1]) / 2, sz.sum(axis=1).max() * 0.23, "5+ accounts: rings (red = a member already frozen)", color=RED, ha="center", fontsize=9)
big = g[g["size"] >= 5]
ax.set_title(f"Linked groups of 5+ accounts: {len(big)}, and {(big['frozen'] > 0).mean():.0%} of them already contain a frozen mule")
fig.savefig(IMG / "03_link_groups.png"); plt.show()"""),
    ("md", """\
Group size is the first cut: pairs are households, groups of five or more are almost always rings. Inside a ring that investigators
have already touched, the unfrozen members are strong leads (the answer key shows most of them are mules investigators missed), and
the payment mart already carries this as `payee_linked_frozen`, known at payment time. Thursday's account score combines it with
the pass-through behaviour from day 2."""),
    ("md", """\
## 6. The baselines, in SQL: what 25 reviews a day catch today

`40_baselines.sql` scores three queues per window. **As operated** is what happened. **Cleaned** keeps the same five rules but drops
QA accounts and ranks each day's alerts by amount, cut at 25: a change that costs nothing to ship. **Ceiling** is a perfect ranker:
each day's 25 largest labelled-fraud payments, the most any queue of this size could catch. Labelled fraud runs at about 10 payments
a day, under the 25 reviews, so the ceiling is close to 100%: **capacity is not what limits this team, ranking is.**"""),
    ("code", """\
scores = []
for window, (s, e, asof) in {"train": (TRAIN_START, TRAIN_END, LABEL_ASOF), "validation": (VAL_START, VAL_END, "2026-12-28")}.items():
    F.run_sql(fcon, "40_baselines.sql", start=s, end=e, label_asof=asof)
    q = fcon.sql("SELECT * FROM queue_scores").df().assign(window=window, labels_asof=asof)
    scores.append(q)
    if window == "validation":
        weekly = fcon.sql("SELECT * FROM queue_weekly").df()
base = pd.concat(scores)
order = {"legacy_as_operated": 0, "legacy_cleaned": 1, "ceiling": 2}
base = base.sort_values(["window", "queue"], key=lambda c: c.map(order) if c.name == "queue" else c).reset_index(drop=True)
base[["window", "labels_asof", "queue", "reviews_per_day", "fraud_caught", "precision", "money_caught", "vdr_at_25", "fraud_count_recall"]].round(4).to_csv(MART / "baselines.csv", index=False)
print(base[["window", "queue", "reviews_per_day", "fraud_caught", "precision", "money_caught", "vdr_at_25"]].round(3).to_string(index=False))
print("\\nvalidation month, week by week (weeks starting Monday; the first and last are partial):")
print(weekly.assign(wk=weekly["wk"].dt.date).round(3).to_string(index=False))"""),
    ("code", """\
# where does the cleaned queue lose the validation month's fraud money?
F.run_sql(fcon, "40_baselines.sql", start=VAL_START, end=VAL_END, label_asof="2026-12-28")
loss = fcon.sql(f\"\"\"
WITH lab AS (SELECT txn_id FROM txn_labels WHERE outcome = 'CONFIRMED' AND first_reported_ts < '2026-12-28'),
fr AS (SELECT f.txn_id, f.txn_date, f.amount FROM payment_features f JOIN lab USING (txn_id) WHERE f.ts >= '{VAL_START}' AND f.ts < '{VAL_END}'),
al AS (SELECT txn_id, bool_or(is_internal) AS on_qa FROM alerts GROUP BY 1),
ranked AS (SELECT p.txn_id, row_number() OVER (PARTITION BY p.txn_date ORDER BY p.amount DESC, p.txn_id) AS rk
           FROM payment_features p JOIN al USING (txn_id) WHERE NOT al.on_qa AND p.ts >= '{VAL_START}' AND p.ts < '{VAL_END}')
SELECT CASE WHEN r.txn_id IS NULL THEN 'no rule fired' WHEN r.rk <= 25 THEN 'reviewed (top 25 by amount)' ELSE 'alerted, ranked below 25' END AS outcome,
       count(*) AS payments, sum(amount) AS money, sum(amount) / sum(sum(amount)) OVER () AS share_of_money
FROM fr LEFT JOIN ranked r USING (txn_id) GROUP BY 1 ORDER BY 3 DESC\"\"\").df()
print(loss.round(3).to_string(index=False))"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.9))
labels_q = {"legacy_as_operated": "legacy, as operated", "legacy_cleaned": "legacy, cleaned", "ceiling": "perfect ranker (ceiling)"}
cols_q = {"legacy_as_operated": GREY, "legacy_cleaned": SLATE, "ceiling": INK}
for j, w in enumerate(["train", "validation"]):
    sub = base[base["window"] == w].set_index("queue")
    ax.text(0, j * 4.5 - 0.8, {"train": "Train, payments 1 Jun to 9 Sep (labels as of 30 Sep)", "validation": "Validation, October (labels as of 28 Dec)"}[w],
            fontsize=9, fontweight="bold", color=INK, va="center")
    for i, qn in enumerate(order):
        y = j * 4.5 + i
        v = sub.loc[qn, "vdr_at_25"]
        ax.barh(y, v, color=cols_q[qn], height=0.72)
        ax.text(v + 0.01, y, f"{v:.1%}  ({sub.loc[qn, 'precision']:.0%} of reviews are fraud)", va="center", fontsize=8.5, color=INK)
ax.set_yticks([0, 1, 2, 4.5, 5.5, 6.5], [f"{labels_q[q]}" for q in order] * 2, fontsize=8.5)
ax.set_ylim(7.1, -1.5); ax.set_xlim(0, 1.15); ax.grid(axis="x", color="#e7e9ec"); ax.grid(axis="y", visible=False)
ax.set_xlabel("share of labelled fraud money caught by 25 reviews a day (VDR@25)")
v = base[base["window"] == "validation"].set_index("queue")["vdr_at_25"]
ax.set_title(f"October: the legacy rules catch {v['legacy_as_operated']:.0%} as operated, {v['legacy_cleaned']:.0%} cleaned; 25 reviews could catch {v['ceiling']:.0%}")
plt.subplots_adjust(left=0.22)
fig.savefig(IMG / "03_baselines.png"); plt.show()"""),
    ("md", """\
## 7. What day 3 hands to day 4

* **A mart that cannot see the future, with the proof.** 24 feature columns per payment for 1 Jun to 27 Dec, built in about 4 seconds,
  identical on every cell when rebuilt on data cut at 1 Aug and 1 Oct, while two deliberately leaky columns fail the same test.
* **One correction to day 2.** Payee age now means days since first seen; the young-payee rate ratio was understated.
* **New network columns are the strongest single rankers.** Complaints already filed against the payee and links to frozen mules
  come from SQL over the complaint stream and the link table, and are known at payment time.
* **The bar for Thursday.** On the validation month the cleaned legacy queue (free to ship) catches more than the queue as
  operated and is the baseline a model must beat under the plan's decision rule. A perfect ranker would catch almost everything,
  because labelled fraud is fewer than 25 payments a day. Of the money the cleaned queue misses, the larger part is on payments no
  legacy rule fired on, so re-ranking the same alerts cannot close the gap; a score over all payments can.
* **Leads for investigators, today.** Unfrozen accounts in a linked group with a frozen mule are a short list that needs no model."""),
]

NB04 = [
    ("md", """\
# 04 · Core method: a payment score and a mule score, chosen on October, tested once on November

**Question:** which 25 payments should the analysts review each day, and which accounts should investigators open each week, so
that the most fraud money is stopped? Day 3 set the bar: the cleaned legacy queue (same five rules, QA accounts removed, ranked by
amount) catches **75.5%** of October's labelled fraud money at 25 reviews a day.

**Fixed before this notebook, in `docs/monitoring_plan.md`:** train on payments 1 Jun to 9 Sep with labels as known on 30 Sep;
choose on October (labels as of 28 Dec); a method replaces the cleaned queue if it catches more fraud money at 25 a day on October
**and** wins in at least 4 of the 5 full test weeks (2 Nov to 6 Dec); within 2 points, the simpler method wins. The test is scored
once, after the choice, with the chosen method refitted on payments up to 10 Oct and labels as of 31 Oct.

The answer key is read only in cells marked **ANSWER KEY**."""),
    ("code", SETUP + '''\
import sys
sys.path.insert(0, str(ROOT / "src"))
import features as F
import models as M
TRAIN_END, TRAIN_ASOF = "2026-09-10", "2026-09-30"
VAL_START, VAL_END, MATURE = "2026-10-01", "2026-11-01", "2026-12-28"
REFIT_END, REFIT_ASOF = "2026-10-10", "2026-10-31"
TEST_START, TEST_END = "2026-11-01", "2026-12-07"
SIMPLICITY = ["scorecard", "logistic", "isolation_forest", "gradient_boosting"]     # simplest first, fixed before scoring

def wilson(k, n, z=1.96):
    """95% Wilson interval for a proportion (stable when k is small)."""
    if n == 0:
        return (np.nan, np.nan)
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)

fcon = F.connect()
F.build(fcon)
pf = fcon.sql("SELECT * FROM payment_features ORDER BY ts, txn_id").df()
labels = sql("SELECT txn_id, first_reported_ts FROM txn_labels WHERE outcome = 'CONFIRMED'")
y_asof = lambda asof: pf["txn_id"].isin(labels.loc[labels["first_reported_ts"] < asof, "txn_id"])
win = lambda a, b: (pf["ts"] >= a) & (pf["ts"] < b)
tr, va = pf[pf["ts"] < TRAIN_END], pf[win(VAL_START, VAL_END)]
y_tr, y_va = y_asof(TRAIN_ASOF)[tr.index], y_asof(MATURE)[va.index]
print(f"train: {len(tr):,} payments, {y_tr.sum():,} labelled fraud ({y_tr.mean():.2%})")
print(f"validation (October): {len(va):,} payments, {y_va.sum():,} labelled fraud, {y_va.sum() / 31:.1f} a day, "
      f"Rs {va.loc[y_va, 'amount'].sum() / 1e5:.1f} lakh")'''),
    ("md", """\
## 1. Four candidate payment scores, scored on October

| Method | What it is | Ranks by |
|---|---|---|
| **Scorecard** | the day-2 signals as 11 yes/no flags; points = log2 of each flag's odds ratio on the train window | points, then amount |
| **Logistic regression** | 24 mart features, log-scaled, missing indicators | probability x amount (expected fraud money) |
| **Isolation forest** | unsupervised anomaly score on the same features; uses no labels | anomaly score |
| **Gradient boosting** | histogram gradient boosting on the raw features | probability x amount |

The legacy queues come from `sql/40_baselines.sql`; the cleaned queue is also rebuilt here in Python as a tie-out of the two
implementations."""),
    ("code", """\
models = M.fit_payment_models(tr, y_tr)
S_va = M.payment_scores(models, va)

F.run_sql(fcon, "40_baselines.sql", start=VAL_START, end=VAL_END, label_asof=MATURE)
base_va = fcon.sql("SELECT * FROM queue_scores").df().set_index("queue")
alerted = sql("SELECT txn_id, bool_or(is_internal) AS on_qa FROM alerts GROUP BY 1")
legacy_score = lambda d: pd.Series(np.where(d["txn_id"].isin(alerted.loc[~alerted["on_qa"], "txn_id"]), d["amount"], -1.0), index=d.index)
pick = M.daily_top(va, legacy_score(va), 25) & va["txn_id"].isin(alerted.loc[~alerted["on_qa"], "txn_id"])
print(f"tie-out, cleaned legacy VDR@25: SQL {base_va.loc['legacy_cleaned', 'vdr_at_25']:.4f}, Python {M.vdr(va, pick, y_va):.4f}")

rows = []
for q in ["legacy_as_operated", "legacy_cleaned"]:
    rows.append({"method": q, "vdr_at_25": base_va.loc[q, "vdr_at_25"], "precision_at_25": base_va.loc[q, "precision"],
                 "fraud_caught": base_va.loc[q, "fraud_caught"]})
for m in SIMPLICITY:
    top = M.daily_top(va, S_va[m], 25)
    rows.append({"method": m, "vdr_at_25": M.vdr(va, top, y_va), "precision_at_25": y_va[top].mean(), "fraud_caught": int(y_va[top].sum())})
val = pd.DataFrame(rows)
print(val.round(4).to_string(index=False))

# the decision rule from the monitoring plan
best = val.loc[val["method"].isin(SIMPLICITY), "vdr_at_25"].max()
eligible = [m for m in SIMPLICITY if val.set_index("method").loc[m, "vdr_at_25"] >= best - 0.02]
CHOSEN = eligible[0]
beats = val.set_index("method").loc[CHOSEN, "vdr_at_25"] > base_va.loc["legacy_cleaned", "vdr_at_25"]
print(f"\\nbest VDR@25 {best:.4f}; within 2 points: {eligible}; chosen (simplest): {CHOSEN}; beats cleaned legacy on October: {beats}")"""),
    ("md", """\
**The headline metric saturates.** October has about 6 labelled fraud payments a day and the queue has 25 slots, so every
supervised method catches almost all of the money and the decision rule has to fall back on simplicity. Two checks follow, neither
of which can change the choice (the rule is fixed): how sure the gain over the cleaned queue is, and how the methods compare when
the queue is much shorter than 25, which is where they differ."""),
    ("code", """\
# day-level bootstrap: resample October's 31 days with replacement, 2,000 times
rng = np.random.default_rng(2026)
days = np.sort(va["txn_date"].unique())
money = (va["amount"] * y_va).groupby(va["txn_date"]).sum()
caught = {m: (va["amount"] * y_va * M.daily_top(va, S_va[m], 25)).groupby(va["txn_date"]).sum() for m in SIMPLICITY}
caught["legacy_cleaned"] = (va["amount"] * y_va * pick).groupby(va["txn_date"]).sum()
idx = rng.integers(0, len(days), size=(2000, len(days)))
boot = {m: c.reindex(days).to_numpy()[idx].sum(1) / money.reindex(days).to_numpy()[idx].sum(1) for m, c in caught.items()}
for m in SIMPLICITY:
    d = boot[m] - boot["legacy_cleaned"]
    print(f"{m:18s} minus cleaned legacy: {np.mean(d):+.3f} points of VDR@25, 95% interval {np.percentile(d, 2.5):+.3f} to {np.percentile(d, 97.5):+.3f}")
d = boot["gradient_boosting"] - boot[CHOSEN]
print(f"\\ngradient boosting minus {CHOSEN}: {np.mean(d):+.4f}, 95% interval {np.percentile(d, 2.5):+.4f} to {np.percentile(d, 97.5):+.4f}")"""),
    ("code", """\
ks = np.arange(1, 26)
curve = pd.DataFrame({m: [M.vdr(va, M.daily_top(va, S_va[m], k), y_va) for k in ks] for m in SIMPLICITY}, index=ks)
curve["legacy_cleaned"] = [M.vdr(va, M.daily_top(va, legacy_score(va), k) & va["txn_id"].isin(alerted.loc[~alerted["on_qa"], "txn_id"]), y_va) for k in ks]
curve.index.name = "reviews_per_day"
curve.round(4).to_csv(MART / "validation_capacity_curve.csv")
print(curve.loc[[3, 5, 8, 10, 15, 25]].round(3).to_string())
bar = base_va.loc["legacy_cleaned", "vdr_at_25"]
need = {m: int(curve.index[curve[m] >= bar][0]) for m in SIMPLICITY if (curve[m] >= bar).any()}
print(f"\\nreviews a day each method needs to match the cleaned legacy queue at 25 ({bar:.1%}):", need)

fig, ax = plt.subplots(figsize=(10, 4.2))
style = {"scorecard": (RED, 2.4), "logistic": (SLATE, 1.4), "gradient_boosting": (INK, 1.4), "isolation_forest": (AMBER, 1.4), "legacy_cleaned": (GREY, 2.4)}
names = {"scorecard": "scorecard", "logistic": "logistic regression", "gradient_boosting": "gradient boosting",
         "isolation_forest": "isolation forest (no labels)", "legacy_cleaned": "legacy rules, cleaned"}
for m, (c, lw) in style.items():
    ax.plot(ks, curve[m], color=c, lw=lw)
    ly = {"gradient_boosting": 1.07, "logistic": 1.01, "scorecard": 0.95, "isolation_forest": 0.88}.get(m, curve[m].iloc[-1])
    ax.text(25.4, ly, f"{names[m]}  {curve[m].iloc[-1]:.0%}", color=c, va="center", fontsize=8.5)
ax.axhline(bar, color=GREY, lw=0.8, ls=":")
ax.annotate(f"scorecard matches the legacy queue's 25 with {need[CHOSEN]} reviews", xy=(need[CHOSEN], bar), xytext=(need[CHOSEN] + 2, bar - 0.22),
            fontsize=8.5, color=RED, ha="left", arrowprops=dict(arrowstyle="-", color=RED, lw=0.8, shrinkA=0))
ax.set_xlim(1, 33); ax.set_ylim(0, 1.1); ax.set_xticks([1, 5, 10, 15, 20, 25])
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_xlabel("reviews a day"); ax.set_ylabel("October fraud money caught")
ax.set_title(f"October: the scorecard catches {curve[CHOSEN].iloc[-1]:.0%} of labelled fraud money at 25 reviews a day, the legacy rules {bar:.0%}")
fig.savefig(IMG / "04_capacity_curve.png"); plt.show()"""),
    ("md", """\
## 2. The scorecard, and whether its points mean what they say

Points come from the train window only. A reviewer sees which flags fired, so every alert explains itself. The check below is on
October: if the points rank, the fraud rate must rise with the score band, and the intervals should not overlap much."""),
    ("code", """\
card = models["scorecard"]
card.round({"fires_pct": 2, "fraud_rate_on": 4, "fraud_rate_off": 5, "log2_odds_ratio": 2}).to_csv(MART / "scorecard_points.csv", index=False)
print(card[["flag", "meaning", "fires_pct", "fraud_rate_on", "points"]].round({"fires_pct": 2, "fraud_rate_on": 3}).to_string(index=False))

pts = M.scorecard_points(va, card)
bands = pd.cut(pts, [-1, 0, 9, 19, 29, 200], labels=["0", "1-9", "10-19", "20-29", "30+"])
bt = pd.DataFrame({"band": bands, "y": y_va, "amount": va["amount"]}).groupby("band", observed=True).agg(
    payments=("y", "size"), fraud=("y", "sum"), fraud_money=("amount", lambda a: a[y_va[a.index]].sum()))
bt["fraud_rate"] = bt["fraud"] / bt["payments"]
bt["ci95"] = [f"{100 * a:.2f}-{100 * b:.2f}%" for a, b in (wilson(k, n) for k, n in zip(bt["fraud"], bt["payments"]))]
bt["share_of_fraud_money"] = bt["fraud_money"] / bt["fraud_money"].sum()
bt["per_day"] = bt["payments"] / 31
print("\\nOctober, by scorecard band:")
print(bt.round(4).to_string())
print("fraud rate rises with every band:", bool(bt["fraud_rate"].is_monotonic_increasing))"""),
    ("code", """\
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1.25, 1]})
c2 = card.iloc[::-1]
a1.barh(range(len(c2)), c2["points"], color=[RED if p >= 8 else SLATE if p > 0 else GREY for p in c2["points"]], height=0.65)
a1.set_yticks(range(len(c2)), c2["meaning"], fontsize=8)
for i, (p, f) in enumerate(zip(c2["points"], c2["fires_pct"])):
    a1.text(p + 0.2, i, f"{p}  (fires on {f:.1f}%)", va="center", fontsize=7.5, color=INK)
a1.set_xlim(0, c2["points"].max() + 5); a1.grid(axis="y", visible=False); a1.grid(axis="x", color="#e7e9ec")
a1.set_xlabel("points (train window, 1 Jun to 9 Sep)"); a1.set_title("The scorecard: 11 flags a reviewer can read")
ci = np.array([wilson(k, n) for k, n in zip(bt["fraud"], bt["payments"])])
x = np.arange(len(bt))
a2.bar(x, bt["fraud_rate"], color=[GREY, GREY, SLATE, RED, RED], width=0.65)
a2.errorbar(x, bt["fraud_rate"], yerr=[np.clip(bt["fraud_rate"] - ci[:, 0], 0, None), np.clip(ci[:, 1] - bt["fraud_rate"], 0, None)], fmt="none", ecolor=INK, lw=0.8, capsize=3)
for i, (r, n, top) in enumerate(zip(bt["fraud_rate"], bt["per_day"], ci[:, 1])):
    a2.text(i, max(r, top) + 0.03, f"{r:.1%}\\n{n:,.0f}/day", ha="center", fontsize=7.5, color=INK)
a2.set_xticks(x, bt.index); a2.set_xlabel("scorecard points"); a2.set_ylim(0, 1.0)
a2.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}")); a2.set_ylabel("share labelled fraud, October")
a2.set_title("October: fraud rate climbs with every band")
plt.tight_layout(); fig.savefig(IMG / "04_scorecard.png"); plt.show()"""),
    ("md", """\
## 3. The test, scored once

The choice is now fixed. As the plan says, the scorecard's points are refitted on payments up to 10 Oct with labels as known on
31 Oct, which is what a team going live on 1 Nov would have had, and applied to 1 Nov to 6 Dec (labels as of 28 Dec). The other
candidates are not scored on the test: only the chosen method and the baselines are."""),
    ("code", """\
rf = pf[pf["ts"] < REFIT_END]
card_live = M.fit_scorecard(rf, y_asof(REFIT_ASOF)[rf.index])
te = pf[win(TEST_START, TEST_END)]
y_te = y_asof(MATURE)[te.index]
print("points changed by the refit:", {r.flag: (int(o), int(r.points)) for r, o in zip(card_live.itertuples(), card.set_index("flag").loc[card_live["flag"], "points"]) if o != r.points} or "none")
top_te = M.daily_top(te, M.scorecard_rank(te, card_live), 25)

F.run_sql(fcon, "40_baselines.sql", start=TEST_START, end=TEST_END, label_asof=MATURE)
base_te = fcon.sql("SELECT * FROM queue_scores").df().set_index("queue")
wk_sql = fcon.sql("SELECT * FROM queue_weekly").df()
print(f"\\ntest: {len(te):,} payments, {y_te.sum():,} labelled fraud, Rs {te.loc[y_te, 'amount'].sum() / 1e5:.1f} lakh")
test = pd.DataFrame([
    {"method": "legacy_as_operated", "vdr_at_25": base_te.loc["legacy_as_operated", "vdr_at_25"], "precision_at_25": base_te.loc["legacy_as_operated", "precision"]},
    {"method": "legacy_cleaned", "vdr_at_25": base_te.loc["legacy_cleaned", "vdr_at_25"], "precision_at_25": base_te.loc["legacy_cleaned", "precision"]},
    {"method": CHOSEN, "vdr_at_25": M.vdr(te, top_te, y_te), "precision_at_25": y_te[top_te].mean()},
    {"method": "ceiling", "vdr_at_25": base_te.loc["ceiling", "vdr_at_25"], "precision_at_25": base_te.loc["ceiling", "precision"]}])
print(test.round(4).to_string(index=False))

wk = te.assign(y=y_te, pick=top_te, money=te["amount"] * y_te, wk=pd.to_datetime(te["txn_date"]).dt.to_period("W-SUN").dt.start_time)
weekly = wk.groupby("wk").apply(lambda g: pd.Series({"fraud_money": g["money"].sum(), "scorecard": g.loc[g["pick"], "money"].sum() / g["money"].sum()}), include_groups=False)
weekly = weekly.join(wk_sql.assign(wk=pd.to_datetime(wk_sql["wk"])).set_index("wk")["cleaned_vdr"].rename("legacy_cleaned"))
full = weekly.loc["2026-11-02":"2026-11-30"]
weekly.round(4).to_csv(MART / "test_weekly.csv")
print("\\nweek by week (the week of 26 Oct is the partial 1 Nov; the five full weeks run 2 Nov to 6 Dec):")
print(weekly.round(3).to_string())
wins = int((full["scorecard"] > full["legacy_cleaned"]).sum())
print(f"\\nfull test weeks the scorecard beats the cleaned legacy queue: {wins} of {len(full)} -> replaces it: {beats and wins >= 4}")
pd.concat([val.assign(window="validation"), test.assign(window="test")]).round(4).to_csv(MART / "payment_method_scores.csv", index=False)"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 3.8))
x = np.arange(len(full))
ax.bar(x - 0.19, full["legacy_cleaned"], width=0.36, color=GREY)
ax.bar(x + 0.19, full["scorecard"], width=0.36, color=RED)
for i, (a, b) in enumerate(zip(full["legacy_cleaned"], full["scorecard"])):
    ax.text(i - 0.19, a + 0.015, f"{a:.0%}", ha="center", fontsize=8, color=MUTED)
    ax.text(i + 0.19, b + 0.015, f"{b:.0%}", ha="center", fontsize=8, color=RED, fontweight="bold")
ax.set_xticks(x, [f"week of {d:%d %b}" for d in full.index]); ax.set_ylim(0, 1.12)
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}")); ax.set_ylabel("labelled fraud money caught")
ax.text(0.99, 1.06, "grey: legacy rules, cleaned   red: scorecard", transform=ax.get_yaxis_transform(), ha="right", fontsize=8.5, color=MUTED)
t = test.set_index("method")["vdr_at_25"]
ax.set_title(f"Test, 2 Nov to 6 Dec, scored once: the scorecard wins {wins} of {len(full)} weeks ({t[CHOSEN]:.0%} vs {t['legacy_cleaned']:.0%} overall)")
fig.savefig(IMG / "04_test_weekly.png"); plt.show()"""),
    ("code", """\
# ANSWER KEY: all fraud money in the test window, reported or not, by type
truth = pd.read_csv(TRUTH / "txn_truth.csv", usecols=["txn_id", "is_fraud", "typology"])
tt = te.merge(truth, on="txn_id", how="left").set_index(te.index)
legacy_pick = M.daily_top(te, legacy_score(te), 25) & te["txn_id"].isin(alerted.loc[~alerted["on_qa"], "txn_id"])
ak = tt[tt["is_fraud"]].assign(scorecard=top_te[tt["is_fraud"]], legacy_cleaned=legacy_pick[tt["is_fraud"]], labelled=y_te[tt["is_fraud"]])
by = ak.groupby("typology").apply(lambda g: pd.Series({
    "payments": len(g), "money_lakh": g["amount"].sum() / 1e5, "labelled_share": g.loc[g["labelled"], "amount"].sum() / g["amount"].sum(),
    "legacy_cleaned": g.loc[g["legacy_cleaned"], "amount"].sum() / g["amount"].sum(),
    "scorecard": g.loc[g["scorecard"], "amount"].sum() / g["amount"].sum()}), include_groups=False)
tot = ak["amount"].sum()
print(by.round(3).to_string())
print(f"\\nall fraud money, test window: legacy cleaned {ak.loc[ak['legacy_cleaned'], 'amount'].sum() / tot:.1%}, scorecard {ak.loc[ak['scorecard'], 'amount'].sum() / tot:.1%}")
print(f"fraud money in mule cash-outs and layering (never reported by a victim): {ak.loc[ak['typology'].str.startswith('mule'), 'amount'].sum() / tot:.1%}")"""),
    ("md", """\
## 4. The mule queue: which accounts to investigate each week

Mules are never labelled on a payment, so the payment score cannot learn them; the label here is the investigators' own freeze.
Every Monday, `sql/50_account_snapshot.sql` builds one row per unfrozen account that received a P2P payment in the previous 30 days,
from events before that Monday only, and records whether investigators froze it as a mule in the next 28 days. Investigators open
**10 accounts a week**; an account opened once is not opened again in the same window.

| Window | Snapshots (Mondays) | Outcome known by |
|---|---|---|
| Train | 6 Jul to 31 Aug (9) | 28 Sep (before the 30 Sep label date) |
| Validation | 5 to 26 Oct (4) | 23 Nov |
| Test | 2 to 30 Nov (5), refit on snapshots to 28 Sep | 28 Dec |

Candidates: the **linked rule** from days 2-3 (in a linked group with a frozen mule, then pass-through, then by money received),
**logistic regression** and **gradient boosting** on the 17 snapshot features. Chosen on October by frozen mules per 10 opened;
within 1 per 10, the simpler wins."""),
    ("code", """\
def snapshot(asof, horizon=28):
    F.run_sql(fcon, "30_link_components.sql", asof=asof)
    F.run_sql(fcon, "50_account_snapshot.sql", asof=asof, horizon=horizon)
    return fcon.sql("SELECT * FROM account_snapshot ORDER BY account_id").df()

mondays = lambda a, b: [d.strftime("%Y-%m-%d") for d in pd.date_range(a, b, freq="W-MON")]
A_tr = pd.concat([snapshot(d) for d in mondays("2026-07-06", "2026-08-31")], ignore_index=True)
A_va = pd.concat([snapshot(d) for d in mondays("2026-10-05", "2026-10-26")], ignore_index=True)
print(f"train snapshots: {len(A_tr):,} account-weeks, {A_tr['frozen_in_window'].sum()} frozen within 28 days")
print(f"validation snapshots: {len(A_va):,} account-weeks, frozen within 28 days by week:",
      A_va.groupby("asof")["frozen_in_window"].sum().set_axis(A_va["asof"].dt.strftime("%d %b").unique()).to_dict())

ACC_SIMPLICITY, K = ["linked_rule", "logistic", "gradient_boosting"], 10
amods = M.fit_account_models(A_tr)
AS_va = M.account_scores(amods, A_va)

def queue_stats(s, sc):
    q = M.weekly_queue(s, sc, K)
    hit = q["frozen_in_window"]
    lead = (q["mule_freeze_ts"] - q["asof"]).dt.total_seconds() / 86400
    lo, hi = wilson(int(hit.sum()), len(q))
    return q, {"opened": len(q), "frozen_within_28d": int(hit.sum()), "per_10": round(float(10 * hit.mean()), 2), "per_10_ci95": f"{10 * lo:.1f}-{10 * hi:.1f}",
               "median_days_before_freeze": round(float(lead[hit].median()), 1)}

aval = pd.DataFrame({m: queue_stats(A_va, AS_va[m])[1] for m in ACC_SIMPLICITY}).T
print(aval.to_string())
abest = aval["per_10"].max()
ACHOSEN = [m for m in ACC_SIMPLICITY if aval.loc[m, "per_10"] >= abest - 1][0]
print(f"\\nchosen (simplest within 1 per 10 of the best): {ACHOSEN}")"""),
    ("code", """\
# ANSWER KEY: how many of the opened accounts are really mules, including ones investigators never froze?
acc_truth = pd.read_csv(TRUTH / "account_truth.csv", usecols=["account_id", "role"])
rows = []
for m in ACC_SIMPLICITY:
    q = M.weekly_queue(A_va, AS_va[m], K).merge(acc_truth, on="account_id")
    rows.append({"method": m, "opened": len(q), "frozen_within_28d": int(q["frozen_in_window"].sum()), "real_mules": int((q["role"] == "mule").sum()),
                 "mules_never_frozen_in_28d": int(((q["role"] == "mule") & ~q["frozen_in_window"]).sum())})
ak_acc = pd.DataFrame(rows)
print(ak_acc.to_string(index=False))
print("\\nreal mules among the validation snapshots' accounts, by week:", A_va.merge(acc_truth, on="account_id").groupby("asof")["role"].apply(lambda r: int((r == "mule").sum())).to_dict())"""),
    ("md", """\
**The account label teaches the model to copy the investigators.** The rule and the models disagree in an instructive way, shown in
the two tables above: a model trained on freezes ranks the accounts investigators were going to freeze anyway, while the linked
rule also surfaces real mules that no one froze. Offline, only the freeze can be scored, so the plan's rule decides; the answer
key is reported next to it, not used to choose."""),
    ("code", """\
A_rf = pd.concat([snapshot(d) for d in mondays("2026-07-06", "2026-09-28")], ignore_index=True)
assert (A_rf["mule_freeze_ts"].where(A_rf["frozen_in_window"]).dropna() < pd.Timestamp(REFIT_ASOF)).all()   # every train label was known by 31 Oct
amods_live = M.fit_account_models(A_rf)
A_te = pd.concat([snapshot(d) for d in mondays("2026-11-02", "2026-11-30")], ignore_index=True)
sc_te = M.account_scores(amods_live, A_te)[ACHOSEN]
q_te, st = queue_stats(A_te, sc_te)
q_rule, st_rule = queue_stats(A_te, M.linked_rule(A_te))
print(f"test, {ACHOSEN}:", st)
if ACHOSEN != "linked_rule":
    print("test, linked rule (for reference):", st_rule)

# money the frozen hits withdrew to a bank between the Monday they were flagged and the day investigators actually froze them
tx = sql("SELECT account_id, ts, amount FROM transactions WHERE status = 'SUCCESS' AND channel = 'BANK_WITHDRAWAL'")
def withdrawn_before_freeze(q):
    h = q[q["frozen_in_window"]][["account_id", "asof", "mule_freeze_ts"]].merge(tx, on="account_id")
    return h.loc[(h["ts"] >= h["asof"]) & (h["ts"] < h["mule_freeze_ts"]), "amount"].sum()
print(f"cash-outs by flagged accounts before investigators froze them: {ACHOSEN} Rs {withdrawn_before_freeze(q_te) / 1e5:.2f} lakh, linked rule Rs {withdrawn_before_freeze(q_rule) / 1e5:.2f} lakh")
pd.DataFrame({"validation": aval.loc[ACHOSEN], "test": pd.Series(st)}).to_csv(MART / "mule_queue_scores.csv")"""),
    ("code", """\
# ANSWER KEY: the test queue against the truth
qt = q_te.merge(acc_truth, on="account_id"); qr = q_rule.merge(acc_truth, on="account_id")
for name, q in [(ACHOSEN, qt), ("linked_rule", qr)]:
    print(f"{name:18s} opened {len(q)}, frozen within 28 days {int(q['frozen_in_window'].sum())}, real mules {int((q['role'] == 'mule').sum())}, "
          f"real mules investigators did not freeze within 28 days {int(((q['role'] == 'mule') & ~q['frozen_in_window']).sum())}")
both = set(qt.loc[qt["role"] == "mule", "account_id"]) | set(qr.loc[qr["role"] == "mule", "account_id"])
print(f"distinct real mules found by either queue: {len(both)}; by both: {len(set(qt.loc[qt['role'] == 'mule', 'account_id']) & set(qr.loc[qr['role'] == 'mule', 'account_id']))}")

fig, ax = plt.subplots(figsize=(10, 3.6))
lab_m = {"linked_rule": "linked rule (no model)", "logistic": "logistic regression", "gradient_boosting": "gradient boosting"}
v = ak_acc.set_index("method")
y = np.arange(len(v))
ax.barh(y, v["real_mules"], color=GREY, height=0.6)
ax.barh(y, v["frozen_within_28d"], color=RED, height=0.6)
for i, (f_, r_, o_) in enumerate(zip(v["frozen_within_28d"], v["real_mules"], v["opened"])):
    ax.text(r_ + 0.3, i, f"{f_} frozen by investigators within 28 days, {r_} real mules, of {o_} opened", va="center", fontsize=8.5)
ax.set_yticks(y, [lab_m[m] for m in v.index]); ax.set_xlim(0, v["opened"].max() + 12); ax.invert_yaxis()
ax.grid(axis="y", visible=False); ax.grid(axis="x", color="#e7e9ec"); ax.set_xlabel("accounts, October (4 weekly queues of 10)")
ax.set_title("October mule queue: the model finds what investigators freeze; the rule also finds the mules they miss")
ax.text(1, -0.28, "red: frozen as a mule within 28 days   grey: real mules (answer key)", transform=ax.transAxes, ha="right", fontsize=8.5, color=MUTED)
fig.savefig(IMG / "04_mule_queue.png"); plt.show()"""),
    ("md", """\
## 5. What day 4 hands to day 5

* **Payments: the scorecard replaces the legacy queue.** On October every supervised method catches 99% to 100% of labelled fraud
  money at 25 reviews a day (cleaned legacy 75.5%), so the plan's rule picks the simplest, the 11-flag scorecard. Scored once on
  2 Nov to 6 Dec it catches 97.9% against 63.6% for the cleaned legacy queue and 45.3% as operated, and wins 4 of the 5 full weeks
  (the fifth is a tie at 100%). Both conditions of the decision rule are met.
* **The metric saturated, and that is a finding.** With about 6 labelled frauds a day and 25 slots, VDR@25 cannot separate good
  models. At 5 reviews a day the boosted model catches 75.5% and the scorecard 54.4%. The scorecard needs 9 reviews a day to match
  what the legacy rules catch with 25: capacity the team can move to mule investigations.
* **The score reaches fraud nobody reports.** Answer key, test window: the scorecard's queue holds 96.5% of mule-to-mule layering
  money although no layering payment was ever labelled, but only 16.9% of mule cash-outs to banks. Mule cash-outs and layering
  together are 40.5% of all fraud money; stopping the cash-outs is the account queue's job.
* **Accounts: logistic regression, with a caveat.** On October it finds 4.5 frozen mules per 10 accounts opened (linked rule 2.0);
  on the November test 3.4 per 10, a median 2.3 days before investigators froze them. The answer key shows why the rule should keep
  some slots: trained on freezes, the model finds mules investigators would have frozen anyway, while the rule also finds mules
  they missed (9 of its 25 real mules in November, against 4 of 21 for the model)."""),
]

NB05 = [
    ("md", """\
# 05 · Impact: what the new monitoring is worth in rupees, and what it is not

**Question for leadership:** day 4 showed that the scorecard's 25 reviews a day hold 97.9% of the test window's labelled fraud
money against 45.3% for the legacy queue as operated. What is that worth? Money an analyst *reviews* is not money *stopped*: a scam
payment is stopped only if it is still in the payee's account when someone places a hold, and mules move money out within hours.

Nothing is re-chosen here. `src/impact.py` uses the deployed scorecard and mule model from notebook 04, re-creates the published
test results before it computes anything (16 tie-outs), and keeps three kinds of number apart:

| Kind | Example | Where it comes from |
|---|---|---|
| measured | money each queue reviews; money still in the payee *h* hours after the payment | the clean tables, `sql/70_impact.sql` |
| assumed | how soon a live review happens; how often a hold returns the money | `ASSUMPTIONS` in `src/impact.py`, each with low / base / high |
| answer key | real mules investigators never froze | the generator; reported, never used to choose |

Test window: payments 1 Nov to 6 Dec (36 days), labels as of 28 Dec; annualised by 365 / 36 (payments) and 52 / 5 (mule weeks)."""),
    ("code", SETUP + """\
import sys
sys.path.insert(0, str(ROOT / "src"))
import impact as I
out = I.run()
n_ok, n = I.save(out)
S = out["summary"]
print(f"\\n{n_ok}/{n} checks passed")
print("assumptions (low, base, high):")
for k, v in I.ASSUMPTIONS.items():
    print(f"  {k:22s} {v}")"""),
    ("md", """\
## 1. Reviewed is not stopped: how fast the money leaves

For every labelled-fraud P2P payment in the test window, `sql/70_impact.sql` follows the payee account forward and keeps a running
total of what it sends on or withdraws. The money still there at a given lag is what a hold could freeze. P2M fraud (money paid to
a merchant) is counted as not recoverable."""),
    ("code", """\
curve = out["curve"]
print(curve.round(3).to_string())
print(f"\\nP2M share of labelled fraud money (counted as not recoverable): {S['p2m_share_of_fraud_money']:.1%}")
print(f"morning queue: median wait from payment to the 10:00 review {S['morning_median_lag_h']} h, money still in the payee {S['morning_recoverable_share']:.1%}")"""),
    ("code", """\
c = curve["scorecard_morning"]          # the payments the scorecard's 25 a day would review
fig, ax = plt.subplots(figsize=(10, 4.2))
ax.plot(c.index, c.values, color=RED, lw=2.4, marker="o", ms=4)
for h, lab in [(2, "live review at 2 h"), (S["morning_median_lag_h"], "morning queue (median wait)")]:
    v = np.interp(h, c.index, c.values)
    ax.scatter([h], [v], color=INK, zorder=5, s=30)
    ax.annotate(f"{lab}: {v:.0%} still there", xy=(h, v), xytext=(h + 2.5, v + 0.09), fontsize=9, color=INK,
                arrowprops=dict(arrowstyle="-", color=INK, lw=0.8))
ax.set_xlim(0, 49); ax.set_ylim(0, 1.05); ax.set_xticks([0, 2, 4, 6, 8, 12, 18, 24, 36, 48])
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_xlabel("hours between the payment and the review"); ax.set_ylabel("share still in the payee account")
ax.set_title(f"Half the fraud money has left the payee within about 8 hours; a next-morning review finds {S['morning_recoverable_share']:.0%}")
fig.savefig(IMG / "06_recovery_curve.png"); plt.show()"""),
    ("md", """\
## 2. Which queue, worked when

Day 4's queue is *each day's top 25*, which can only be known after midnight, so as tested it is a morning queue. Two real-time
versions are compared with it, all at 25 reviews a day:

* **threshold:** payments at or above a points cut set on October volumes (no labels), worked in arrival order;
* **two-tier:** payments at **20 points or more** (the bands where October's fraud rate was 59.1% and 68.3%) are reviewed as they
  arrive; the slots left are filled next morning with the day's highest-ranked remaining payments.

"Stopped" below uses the base assumptions: a live review 2 hours after the payment, the analyst recognises 90%, and a hold returns
80% of what is still there."""),
    ("code", """\
print(f"threshold queue: cut {S['threshold_points']} points ({S['threshold_per_day_october']} a day in October); test: {S['threshold_per_day_test_mean']} a day, "
      f"over 25 on {S['threshold_days_over_25_test']} of 36 days, up to {S['threshold_max_day_test']}")
print(f"two-tier queue: {S['two_tier_live_per_day_test']} live reviews a day on average (max {S['two_tier_live_max_day_test']}), the rest next morning\\n")
qs = out["queues"].loc[["legacy_as_operated", "legacy_cleaned", "scorecard_threshold", "scorecard_morning", "scorecard_two_tier"]]
print(qs.round(3).to_string())"""),
    ("code", """\
lab = {"legacy_as_operated": "legacy, as operated", "legacy_cleaned": "legacy, cleaned", "scorecard_threshold": "scorecard, threshold (live)",
       "scorecard_morning": "scorecard, morning queue", "scorecard_two_tier": "scorecard, two-tier"}
fig, ax = plt.subplots(figsize=(10, 3.9))
y = np.arange(len(qs))
ax.barh(y, qs["reviewed_fraud_lakh"], color=GREY, height=0.62)
ax.barh(y, qs["still_in_payee_at_review_lakh"], color=[RED if q == "scorecard_two_tier" else SLATE for q in qs.index], height=0.62)
for i, (a, b) in enumerate(zip(qs["reviewed_fraud_lakh"], qs["still_in_payee_at_review_lakh"])):
    ax.text(a + 0.4, i, f"reviewed Rs {a:.1f} lakh, Rs {b:.1f} lakh still in the payee", va="center", fontsize=8.5)
ax.set_yticks(y, [lab[q] for q in qs.index]); ax.invert_yaxis(); ax.set_xlim(0, 62)
ax.grid(axis="y", visible=False); ax.grid(axis="x", color="#e7e9ec")
ax.set_xlabel(f"labelled fraud money, test window (Rs lakh; Rs {S['fraud_money_lakh']:.1f} lakh in all)")
ax.set_title("The morning queue reviews the most fraud money but reaches it too late; two tiers keep both")
fig.savefig(IMG / "06_queues.png"); plt.show()"""),
    ("md", """\
## 3. The levers in rupees

Each lever is the difference between two ways of working, a year, in Rs lakh. *Low / base / high* move the assumptions together
(least to most favourable to the change). The *measured* interval holds the assumptions at base and resamples the 36 test days
1,000 times, so it shows how much of the range is the data and how much is the assumptions. L3 is counted over 5 November weeks
only, too few to resample."""),
    ("code", """\
lev = out["levers"]
print(lev.to_string(index=False))
sl = out["slots"]
R = S["rule_slots_chosen"]
print(f"\\nmule queue: the model's {S['mule_hits']} confirmed hits in November withdrew Rs {S['mule_hits_cashout_after_day1_lakh']} lakh after the day they were flagged, before investigators froze them")"""),
    ("code", """\
names = {"L1": "Two-tier scorecard queue\\ninstead of the legacy queue", "L2": "Two-tier instead of a\\nmorning-only scorecard queue",
         "L3": "Freeze the mule model's hits\\non the Monday they are flagged"}
fig, ax = plt.subplots(figsize=(10, 3.6))
for i, r in enumerate(lev.itertuples()):
    ax.plot([r.low_lakh_per_year, r.high_lakh_per_year], [i, i], color=GREY, lw=10, solid_capstyle="butt")
    if not np.isnan(r.measured_lo_lakh_per_year):
        ax.plot([r.measured_lo_lakh_per_year, r.measured_hi_lakh_per_year], [i + 0.22, i + 0.22], color=SLATE, lw=1.6)
    ax.scatter([r.base_lakh_per_year], [i], color=RED, zorder=5, s=46)
    ax.text(r.high_lakh_per_year + 3, i, f"Rs {r.base_lakh_per_year:.1f} lakh  ({r.low_lakh_per_year:.1f} to {r.high_lakh_per_year:.1f})", va="center", fontsize=9)
ax.set_yticks(range(len(lev)), [names[l] for l in lev["lever"]], fontsize=9); ax.invert_yaxis()
ax.set_xlim(0, lev["high_lakh_per_year"].max() * 1.45); ax.grid(axis="y", visible=False); ax.grid(axis="x", color="#e7e9ec")
ax.set_xlabel("fraud money stopped a year, Rs lakh")
ax.text(1, -0.24, "red: base   grey bar: low to high assumptions   blue line: measured interval (days resampled, base assumptions)",
        transform=ax.transAxes, ha="right", fontsize=8, color=MUTED)
ax.set_title("The money is in reviewing the riskiest payments while they are still in the payee")
fig.savefig(IMG / "06_levers.png"); plt.show()"""),
    ("md", """\
## 4. Slots for the linked rule in the weekly mule queue

Day 4 found that the mule model, trained on freezes, mostly finds the mules investigators would have frozen anyway, while the linked
rule also finds mules they miss. `impact.py` fixed the rule for reserving slots before reading November: the largest number of the
10 weekly slots *r* for the rule's leads whose October hit rate (frozen per 10 opened) stays within 1 of the pure model queue, the same
tolerance as the monitoring plan's simplicity rule. Answer-key columns are reported, not used to choose."""),
    ("code", """\
print(sl.to_string(index=False))
t = sl[sl["window"] == "test"].set_index("rule_slots")
print(f"\\nchosen on October: r = {R}. November, r = {R} vs r = 0: frozen per 10 {t.loc[R, 'frozen_per_10']} vs {t.loc[0, 'frozen_per_10']}; "
      f"real mules opened (answer key) {t.loc[R, 'answer_key_mules']} vs {t.loc[0, 'answer_key_mules']}; "
      f"real mules not frozen within 28 days {t.loc[R, 'answer_key_mules_not_frozen']} vs {t.loc[0, 'answer_key_mules_not_frozen']}")"""),
    ("code", """\
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8))
for w, c, ls in [("validation", GREY, "--"), ("test", RED, "-")]:
    d = sl[sl["window"] == w]
    a1.plot(d["rule_slots"], d["frozen_per_10"], color=c, ls=ls, marker="o", lw=2)
    a2.plot(d["rule_slots"], d["answer_key_mules"], color=c, ls=ls, marker="o", lw=2)
    a1.text(5.15, d["frozen_per_10"].iloc[-1] + (-0.22 if w == "validation" else 0.18), "October" if w == "validation" else "November", color=c, va="center", fontsize=8.5)
    a2.text(5.15, d["answer_key_mules"].iloc[-1], "October (4 weeks)" if w == "validation" else "November (5 weeks)", color=c, va="center", fontsize=8.5)
for a in (a1, a2):
    a.axvline(R, color=INK, lw=0.8, ls=":"); a.set_xticks(range(6)); a.set_xlim(-0.2, 6.6); a.set_xlabel("of 10 weekly slots given to the linked rule")
a1.set_ylim(0, 5.5); a1.set_ylabel("frozen as mules within 28 days, per 10 opened"); a1.set_title(f"What investigators would see: r = {R} chosen on October")
a2.set_ylim(0, 30); a2.set_ylabel("real mules opened (answer key)"); a2.set_title("What is really there (answer key)")
plt.tight_layout(); fig.savefig(IMG / "06_mule_slots.png"); plt.show()"""),
    ("md", """\
## 5. What day 6 hands to the recommendations

* **Reviewed is not stopped.** Of the labelled fraud money the scorecard's 25 reviews hold, 80% is still in the payee account 2 hours
  after the payment and 35% by the next morning's review. Timing is worth as much as ranking.
* **Two tiers.** Reviewing payments at 20 points or more as they arrive (about 9 a day) and filling the rest of the 25 next morning keeps
  the morning queue's 97.9% of fraud money reviewed and reaches it while 80% is still recoverable. A plain live threshold fills the
  queue with 10-point payments on busy days and reviews only 72.3%.
* **Rupees (base, a year):** Rs 123.9 lakh more stopped than the legacy queue as operated, of which the timing alone (two-tier against
  a morning-only queue) is Rs 127.2 lakh; freezing the mule model's confirmed hits on the Monday, Rs 20.6 lakh. The assumption ranges
  are wider than the measured ones, so the first thing to measure live is the hold recovery rate.
* **Mule slots:** 4 of 10 weekly slots for the linked rule cost nothing in freezes on November (3.4 per 10 either way) and open 26
  real mules instead of 21 (answer key), 9 of them never frozen by investigators within 28 days."""),
]

NOTEBOOKS = {"01_data_quality": NB01, "02_eda": NB02, "03_feature_mart": NB03, "04_scoring": NB04, "05_impact": NB05}


def build(cells):
    nb = nbf.v4.new_notebook()
    nb.cells = [nbf.v4.new_markdown_cell(s) if k == "md" else nbf.v4.new_code_cell(s) for k, s in cells]
    for i, c in enumerate(nb.cells):
        c["id"] = f"cell-{i:02d}"      # fixed ids: a rebuild with the same outputs is byte-identical
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    return nb


def main(filt: str = "") -> None:
    NB.mkdir(exist_ok=True)
    for name, cells in NOTEBOOKS.items():
        if filt in name:
            nbf.write(build(cells), NB / f"{name}.ipynb")
            print("wrote", f"notebooks/{name}.ipynb")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
