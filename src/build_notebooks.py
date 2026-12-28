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

NOTEBOOKS = {"01_data_quality": NB01}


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
