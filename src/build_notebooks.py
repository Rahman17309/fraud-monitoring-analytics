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

NOTEBOOKS = {"01_data_quality": NB01, "02_eda": NB02}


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
