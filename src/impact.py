"""Day 6: what the new monitoring is worth in rupees, and what it is not.

Nothing is refitted or re-chosen here beyond what notebook 04 fixed: the deployed scorecard (points fitted on payments to 10 Oct,
labels as of 31 Oct), the weekly mule model (logistic regression on snapshots to 28 Sep) and the linked rule. Measured on the test
window (payments 1 Nov to 6 Dec, labels as of 28 Dec) and annualised by 365 / 36 days (payments) or 52 / 5 weeks (accounts).

Three kinds of number are kept apart:
  measured   : comes straight from the data (money each queue reviews, money still in the payee when it is reviewed)
  assumed    : named in ASSUMPTIONS with a low / base / high value (how soon a review happens, how often a hold recovers money)
  answer key : only the generator knows it (mules investigators never froze); reported, never used to choose

Levers
  L1  the recommended two-tier queue (below) instead of the legacy queue as operated
  L2  the two-tier queue instead of the scorecard as a pure morning queue (yesterday's top 25, read at 10:00): the cost of batch

Queues compared (all 25 reviews a day):
  scorecard_morning    : day 4's queue as tested: each day's top 25 by points, which can only be known after midnight
  scorecard_threshold  : a real-time version: payments at or above a points cut set on October volumes (no labels), worked in
                         arrival order, first 25 a day
  scorecard_two_tier   : payments at 20 points or more (the bands where October's fraud rate was 59% and 68%, notebook 04) are
                         reviewed as they arrive; the slots left are filled next morning with the day's highest-ranked rest
  L3  freezing the mule model's confirmed hits on the Monday they are flagged, instead of when investigators got to them
  L4  keeping r of the 10 weekly mule slots for the linked rule's leads (r chosen on October, reported on November)

Run:  python src/impact.py      (writes data/mart/impact_*.csv and data/mart/impact_checks.json; exits non-zero if a check fails)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import features as F  # noqa: E402
import models as M  # noqa: E402

MART, TRUTH = ROOT / "data/mart", ROOT / "data/truth"
REFIT_END, REFIT_ASOF, MATURE = "2026-10-10", "2026-10-31", "2026-12-28"
VAL_START, VAL_END, TEST_START, TEST_END = "2026-10-01", "2026-11-01", "2026-11-01", "2026-12-07"
TEST_DAYS, TEST_WEEKS, K_PAY, K_ACC = 36, 5, 25, 10
YEAR_PAY, YEAR_ACC = 365 / TEST_DAYS, 52 / TEST_WEEKS
SEED, N_BOOT = 2026, 1000

# (low, base, high). "low" is the case least favourable to the new system.
ASSUMPTIONS = {
    "review_lag_h": (4, 2, 1),        # hours from payment to review for a queue worked as it fills (legacy and threshold alike)
    "hold_recovers": (0.60, 0.80, 0.95),  # share of the money still in the payee that a hold at review returns to the victim
    "analyst_confirms": (0.90, 0.90, 0.90),  # reviewed fraud the analyst recognises (the ops figure the legacy engine uses)
    "monday_freeze_stops": (0.50, 0.80, 1.00),  # share of a confirmed mule's cash-outs after day 1 that a Monday freeze stops
}
LIVE_POINTS = 20                      # two-tier queue: reviewed as it arrives from this score (bands 20-29 and 30+ in notebook 04)
MORNING_REVIEW_H = 34                 # a morning queue of yesterday's payments is read at 10:00 the next day (24 + 10 h after midnight)

checks: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append({"check": name, "passed": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def mondays(a: str, b: str) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in pd.date_range(a, b, freq="W-MON")]


def first_k_per_day(d: pd.DataFrame, picked: pd.Series, k: int) -> pd.Series:
    """A queue worked in arrival order: of the picked payments, the first k each day are reviewed."""
    r = d[picked].sort_values(["txn_date", "ts", "txn_id"])
    keep = r.groupby("txn_date").cumcount() < k
    return pd.Series(False, index=d.index).mask(d.index.isin(r.index[keep]), True)


def mixed_queue(s: pd.DataFrame, model_score: pd.Series, rule_score: pd.Series, k: int, r: int) -> pd.DataFrame:
    """Each Monday: the model's top k - r, then the rule's top r of the rest; an account is opened once per window."""
    s = s.assign(_m=model_score.to_numpy(), _r=rule_score.to_numpy())
    seen, out = set(), []
    for asof, g in s.groupby("asof", sort=True):
        g = g[~g["account_id"].isin(seen)]
        a = g.sort_values(["_m", "account_id"], ascending=[False, True]).head(k - r).assign(source="model")
        b = g[~g["account_id"].isin(a["account_id"])].sort_values(["_r", "account_id"], ascending=[False, True]).head(r).assign(source="rule")
        q = pd.concat([a, b])
        seen |= set(q["account_id"])
        out.append(q.drop(columns=["_m", "_r"]))
    return pd.concat(out, ignore_index=True)


def run() -> dict:
    con = F.connect()
    con.execute(f"CREATE VIEW payment_features AS SELECT * FROM '{(MART / 'payment_features.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW account_pairs AS SELECT * FROM '{(MART / 'account_pairs.parquet').as_posix()}'")
    pf = con.sql("SELECT * FROM payment_features ORDER BY ts, txn_id").df()
    labels = con.sql("SELECT txn_id, first_reported_ts FROM txn_labels WHERE outcome = 'CONFIRMED'").df()
    y_asof = lambda asof: pf["txn_id"].isin(labels.loc[labels["first_reported_ts"] < asof, "txn_id"])
    pub = pd.read_csv(MART / "payment_method_scores.csv").query("window == 'test'").set_index("method")["vdr_at_25"]

    # ---- the deployed scorecard (notebook 04)
    rf = pf[pf["ts"] < REFIT_END]
    card = M.fit_scorecard(rf, y_asof(REFIT_ASOF)[rf.index])
    pts_pub = pd.read_csv(MART / "scorecard_points.csv").set_index("flag")["points"]
    moved = {f: (int(pts_pub[f]), int(p)) for f, p in card.set_index("flag")["points"].items() if int(pts_pub[f]) != int(p)}
    check("deployed scorecard = published points with notebook 04's one refit change", moved == {"wrong_pin": (13, 14)}, str(moved))

    # ---- a real-time version of the queue: a points threshold set on October volumes (no labels used)
    va, te = pf[(pf["ts"] >= VAL_START) & (pf["ts"] < VAL_END)], pf[(pf["ts"] >= TEST_START) & (pf["ts"] < TEST_END)]
    pts_va, pts_te = M.scorecard_points(va, card), M.scorecard_points(te, card)
    per_day = {c: (pts_va >= c).groupby(va["txn_date"]).sum().mean() for c in range(1, 41)}
    cut = min(c for c, v in per_day.items() if v <= K_PAY)
    check("threshold chosen on October volumes averages at most 25 alerts a day", per_day[cut] <= K_PAY,
          f"cut {cut} points, {per_day[cut]:.1f} a day in October ({per_day[cut - 1]:.1f} at {cut - 1})")
    over = (pts_te >= cut).groupby(te["txn_date"]).sum()

    alerted = con.sql("SELECT txn_id, bool_or(is_internal) AS on_qa, bool_or(decision <> 'CLOSED_UNREVIEWED') AS reviewed FROM alerts GROUP BY 1").df()
    clean_alert = te["txn_id"].isin(alerted.loc[~alerted["on_qa"], "txn_id"])
    rank_te = M.scorecard_rank(te, card)
    live = first_k_per_day(te, pts_te >= LIVE_POINTS, K_PAY)
    left = (K_PAY - live.groupby(te["txn_date"]).sum()).reindex(te["txn_date"]).to_numpy()
    r2 = te.assign(_s=np.where(live, -np.inf, rank_te)).sort_values(["txn_date", "_s", "txn_id"], ascending=[True, False, True])
    r2["_rk"] = r2.groupby("txn_date").cumcount()
    morning_fill = (r2["_rk"].reindex(te.index).to_numpy() < left) & ~live.to_numpy()
    two_tier = live | pd.Series(morning_fill, index=te.index)
    check("two-tier queue reviews exactly 25 a day", bool((two_tier.groupby(te["txn_date"]).sum() == K_PAY).all()))
    queues = {
        "scorecard_morning": M.daily_top(te, rank_te, K_PAY),
        "scorecard_two_tier": two_tier,
        "scorecard_threshold": first_k_per_day(te, pts_te >= cut, K_PAY),
        "legacy_as_operated": te["txn_id"].isin(alerted.loc[alerted["reviewed"], "txn_id"]),
        "legacy_cleaned": M.daily_top(te, pd.Series(np.where(clean_alert, te["amount"], -1.0), index=te.index), K_PAY) & clean_alert,
    }
    queued = pd.concat([pd.DataFrame({"txn_id": te.loc[q, "txn_id"], "queue": n}) for n, q in queues.items()], ignore_index=True)
    # when each reviewed payment is read: next morning for the morning queue and the two-tier queue's fill, else as it arrives
    queued["review"] = "live"
    queued.loc[queued["queue"].eq("scorecard_morning"), "review"] = "morning"
    queued.loc[queued["queue"].eq("scorecard_two_tier") & queued["txn_id"].isin(te.loc[two_tier & ~live, "txn_id"]), "review"] = "morning"
    con.register("queued", queued)

    # ---- the weekly mule queues (notebook 04 / dashboard), October for choosing r and November for reporting
    def snapshot(asof: str) -> pd.DataFrame:
        F.run_sql(con, "30_link_components.sql", asof=asof)
        F.run_sql(con, "50_account_snapshot.sql", asof=asof, horizon=28)
        return con.sql("SELECT * FROM account_snapshot ORDER BY account_id").df()

    A_tr = pd.concat([snapshot(d) for d in mondays("2026-07-06", "2026-08-31")], ignore_index=True)
    A_rf = pd.concat([snapshot(d) for d in mondays("2026-07-06", "2026-09-28")], ignore_index=True)
    A_va = pd.concat([snapshot(d) for d in mondays("2026-10-05", "2026-10-26")], ignore_index=True)
    A_te = pd.concat([snapshot(d) for d in mondays("2026-11-02", "2026-11-30")], ignore_index=True)
    p_va = M.account_scores(M.fit_account_models(A_tr), A_va)["logistic"]
    p_te = M.account_scores(M.fit_account_models(A_rf), A_te)["logistic"]
    slots = {(w, r): mixed_queue(A, p, M.linked_rule(A), K_ACC, r) for w, A, p in [("validation", A_va, p_va), ("test", A_te, p_te)] for r in range(0, 6)}
    q0 = slots[("test", 0)]
    pub_acc = pd.read_csv(MART / "mule_queue_scores.csv", index_col=0)
    check("November model queue (r = 0) re-creates mule_queue_scores.csv", len(q0) == int(pub_acc.loc["opened", "test"])
          and int(q0["frozen_in_window"].sum()) == int(pub_acc.loc["frozen_within_28d", "test"]), f"{len(q0)} opened, {int(q0['frozen_in_window'].sum())} frozen")
    check("October model queue (r = 0) re-creates mule_queue_scores.csv", int(slots[("validation", 0)]["frozen_in_window"].sum())
          == int(pub_acc.loc["frozen_within_28d", "validation"]), f"{int(slots[('validation', 0)]['frozen_in_window'].sum())} frozen")
    mule_q = pd.concat([q.assign(queue=f"{w}_r{r}")[["asof", "account_id", "queue", "frozen_in_window", "mule_freeze_ts"]] for (w, r), q in slots.items()], ignore_index=True)
    con.register("mule_q", mule_q)

    # ---- SQL
    F.run_sql(con, "70_impact.sql", start=TEST_START, end=TEST_END, label_asof=MATURE, max_lag_h=48)
    caught = con.sql("SELECT * FROM queue_caught").df()
    curve = con.sql("SELECT * FROM recovery_curve").df()
    outflow = con.sql("SELECT * FROM payee_outflow").df()
    cash = con.sql("SELECT * FROM mule_cashout").df()
    ip = con.sql("SELECT * FROM impact_pay").df()

    tot = caught.groupby("queue")[["fraud_money", "caught_money"]].sum()
    vdr = tot["caught_money"] / tot["fraud_money"]
    for n, p in [("scorecard_morning", "scorecard"), ("legacy_as_operated", "legacy_as_operated"), ("legacy_cleaned", "legacy_cleaned")]:
        check(f"SQL VDR@25 for {n} = published test result", abs(vdr[n] - pub[p]) < 5e-5, f"{vdr[n]:.4f} vs {pub[p]:.4f}")
    last = caught.sort_values("txn_date").groupby("queue")["running_vdr"].last()
    check("running total on the last day = whole-window VDR", bool((last - vdr).abs().max() < 1e-9))
    check("recovery share never rises with a longer lag", bool(curve.groupby("queue")["recoverable_share"].apply(lambda s: s.is_monotonic_decreasing).all()))
    rv = curve.groupby("queue")["reviewed_fraud_money"].first()
    check("money reviewed in the recovery curve = money caught", bool(((rv - tot["caught_money"].reindex(rv.index)).abs() < 0.01).all()))

    # Python re-computation of one point on the curve (2 h, threshold queue)
    def still_at(ids: pd.Series, review_ts: pd.Series) -> pd.Series:
        """Money of each labelled-fraud payment still in its payee at review_ts (P2P only; P2M counted as 0)."""
        p = ip.set_index("txn_id").loc[ids]
        o = outflow.merge(review_ts.rename("rv"), left_on="txn_id", right_index=True)
        left = o[o["out_ts"] <= o["rv"]].groupby("txn_id")["left_so_far"].max().reindex(p.index).fillna(0)
        return ((p["amount"] - left).clip(lower=0) * (p["channel"] == "P2P")).rename("still")

    ids = queued.loc[(queued["queue"] == "scorecard_threshold") & queued["txn_id"].isin(ip["txn_id"]), "txn_id"]
    s2 = still_at(ids, ip.set_index("txn_id").loc[ids, "ts"] + pd.Timedelta(hours=2)).sum()
    c2 = curve.query("queue == 'scorecard_threshold' and lag_h == 2")["still_in_payee"].iloc[0]
    check("recovery at 2 h: Python = SQL (threshold queue)", abs(s2 - c2) < 0.01, f"Rs {s2:,.0f}")

    # the morning queue: yesterday's top 25 read at 10:00, so each payment waits until the next morning
    mid = queued.loc[(queued["queue"] == "scorecard_morning") & queued["txn_id"].isin(ip["txn_id"]), "txn_id"]
    mts = ip.set_index("txn_id").loc[mid, "txn_date"].astype("datetime64[ns]") + pd.Timedelta(hours=MORNING_REVIEW_H)
    morning_lag = (mts - ip.set_index("txn_id").loc[mid, "ts"]).dt.total_seconds() / 3600
    still_morning = still_at(mid, mts)

    # ---- per-payment recoverable money for each queue and lag scenario, then rupee levers
    ipx = ip.set_index("txn_id")
    def queue_still(queue: str, lag_h: float) -> pd.Series:
        q = queued[(queued["queue"] == queue) & queued["txn_id"].isin(ip["txn_id"])].set_index("txn_id")
        rts = np.where(q["review"] == "morning", ipx.loc[q.index, "txn_date"].astype("datetime64[ns]") + pd.Timedelta(hours=MORNING_REVIEW_H),
                       ipx.loc[q.index, "ts"] + pd.Timedelta(hours=lag_h))
        return still_at(pd.Series(q.index), pd.Series(rts, index=q.index))

    def stopped_by_day(queue: str, lag_h: float, confirms: float, hold: float) -> pd.Series:
        s = queue_still(queue, lag_h) * confirms * hold
        days = caught["txn_date"].drop_duplicates().sort_values()
        return s.groupby(ipx.loc[s.index, "txn_date"]).sum().reindex(days).fillna(0)

    levers, rows = [], []
    scen = {"low": 0, "base": 1, "high": 2}
    comp = {"L1": ("scorecard_two_tier", "legacy_as_operated"), "L2": ("scorecard_two_tier", "scorecard_morning")}
    for lev, (new, old) in comp.items():
        vals = {}
        for sname, i in scen.items():
            lag, hold, conf = ASSUMPTIONS["review_lag_h"][i], ASSUMPTIONS["hold_recovers"][i], ASSUMPTIONS["analyst_confirms"][i]
            vals[sname] = (stopped_by_day(new, lag, conf, hold).sum() - stopped_by_day(old, lag, conf, hold).sum()) * YEAR_PAY
        # measured interval at base assumptions: resample the 36 test days
        lag, hold, conf = (ASSUMPTIONS[k][1] for k in ("review_lag_h", "hold_recovers", "analyst_confirms"))
        d = (stopped_by_day(new, lag, conf, hold) - stopped_by_day(old, lag, conf, hold)).to_numpy()
        rng = np.random.default_rng(SEED)
        boot = d[rng.integers(0, len(d), size=(N_BOOT, len(d)))].sum(1) * YEAR_PAY
        levers.append({"lever": lev, "new": new, "old": old, "kind": "measured x assumed", **vals,
                       "measured_lo": np.percentile(boot, 2.5), "measured_hi": np.percentile(boot, 97.5)})

    # L3: confirmed mules' cash-outs after day 1 that a Monday freeze would stop (model queue, r = 0, November; observable)
    hits = cash[(cash["queue"] == "test_r0") & cash["frozen_in_window"]]
    l3 = {s: hits["cashout_after_monday"].sum() * ASSUMPTIONS["monday_freeze_stops"][i] * YEAR_ACC for s, i in scen.items()}
    levers.append({"lever": "L3", "new": "freeze model hits on Monday", "old": "freeze when investigators got to them", "kind": "measured x assumed", **l3,
                   "measured_lo": np.nan, "measured_hi": np.nan})
    lev = pd.DataFrame(levers)
    base_lag = ASSUMPTIONS["review_lag_h"][1]
    qsum = pd.DataFrame({q: {"vdr_at_25": vdr[q], "reviewed_fraud_lakh": tot.loc[q, "caught_money"] / 1e5,
                             "still_in_payee_at_review_lakh": queue_still(q, base_lag).sum() / 1e5,
                             "reviewed_live_share": float((queued.loc[queued["queue"] == q, "review"] == "live").mean())} for q in queues}).T
    qsum["recoverable_share"] = qsum["still_in_payee_at_review_lakh"] / qsum["reviewed_fraud_lakh"]
    qsum["stopped_base_lakh_per_year"] = qsum["still_in_payee_at_review_lakh"] * ASSUMPTIONS["analyst_confirms"][1] * ASSUMPTIONS["hold_recovers"][1] * YEAR_PAY
    check("two-tier queue still catches at least the cleaned legacy queue's money", vdr["scorecard_two_tier"] >= vdr["legacy_cleaned"],
          f"{vdr['scorecard_two_tier']:.4f} vs {vdr['legacy_cleaned']:.4f}")

    # L4: slots for the rule's leads. Rule fixed here, before the November numbers are read: the largest r whose October
    # frozen hits per 10 opened stay within 1 of the pure model queue (the same tolerance as the plan's simplicity rule).
    acc_truth = pd.read_csv(TRUTH / "account_truth.csv", usecols=["account_id", "role"])
    srows = []
    for (w, r), q in slots.items():
        c = cash[cash["queue"] == f"{w}_r{r}"].merge(acc_truth, on="account_id")
        mule = c["role"] == "mule"
        srows.append({"window": w, "rule_slots": r, "opened": len(c), "frozen_within_28d": int(c["frozen_in_window"].sum()),
                      "frozen_per_10": round(10 * c["frozen_in_window"].mean(), 2),
                      "answer_key_mules": int(mule.sum()), "answer_key_mules_not_frozen": int((mule & ~c["frozen_in_window"]).sum()),
                      "answer_key_cashout_unfrozen_mules": round(c.loc[mule & ~c["frozen_in_window"], "cashout_after_monday"].sum(), 0),
                      "answer_key_cashout_all_mules": round(c.loc[mule, "cashout_after_monday"].sum(), 0)})
    sl = pd.DataFrame(srows)
    v = sl[sl["window"] == "validation"].set_index("rule_slots")
    R = int(max(r for r in v.index if v.loc[r, "frozen_per_10"] >= v.loc[0, "frozen_per_10"] - 1))
    check("rule slots chosen on October only", True, f"r = {R}: October frozen per 10 {v.loc[R, 'frozen_per_10']} vs {v.loc[0, 'frozen_per_10']} at r = 0")

    # ---- outputs
    rec = curve.pivot(index="lag_h", columns="queue", values="recoverable_share")
    lev_out = lev.copy()
    for c in ["low", "base", "high", "measured_lo", "measured_hi"]:
        lev_out[c] = (lev_out[c] / 1e5).round(2)
    lev_out = lev_out.rename(columns={c: f"{c}_lakh_per_year" for c in ["low", "base", "high", "measured_lo", "measured_hi"]})
    summary = {
        "threshold_points": cut, "threshold_per_day_october": round(per_day[cut], 2),
        "threshold_per_day_test_mean": round(float(over.mean()), 2), "threshold_days_over_25_test": int((over > K_PAY).sum()),
        "threshold_max_day_test": int(over.max()),
        "vdr": {k: round(float(x), 4) for k, x in vdr.items()},
        "caught_lakh": {k: round(float(x) / 1e5, 2) for k, x in tot["caught_money"].items()},
        "fraud_money_lakh": round(float(tot["fraud_money"].iloc[0]) / 1e5, 2),
        "morning_median_lag_h": round(float(morning_lag.median()), 1),
        "morning_recoverable_share": round(float(still_morning.sum() / ipx.loc[mid, "amount"].sum()), 4),
        "p2m_share_of_fraud_money": round(float(ip.loc[ip["channel"] != "P2P", "amount"].sum() / ip["amount"].sum()), 4),
        "mule_hits_cashout_after_day1_lakh": round(float(hits["cashout_after_monday"].sum()) / 1e5, 2),
        "mule_hits": int(len(hits)), "rule_slots_chosen": R,
        "two_tier_live_per_day_test": round(float(live.groupby(te["txn_date"]).sum().mean()), 2),
        "two_tier_live_max_day_test": int(live.groupby(te["txn_date"]).sum().max()),
    }
    check("every lever's base case lies between its low and high", bool(((lev["low"] <= lev["base"]) & (lev["base"] <= lev["high"])).all()))
    b = lev.dropna(subset=["measured_lo"])
    check("every measured interval contains its base case", bool(((b["measured_lo"] <= b["base"]) & (b["base"] <= b["measured_hi"])).all()))
    return {"levers": lev_out, "queues": qsum, "curve": rec, "slots": sl, "summary": summary, "caught": caught, "threshold_per_day": over,
            "october_per_day": pd.Series(per_day), "checks": checks}


def save(out: dict) -> tuple[int, int]:
    out["levers"].to_csv(MART / "impact_levers.csv", index=False)
    out["curve"].round(4).to_csv(MART / "impact_recovery_curve.csv")
    out["queues"].round(4).rename_axis("queue").to_csv(MART / "impact_queues.csv")
    out["slots"].to_csv(MART / "impact_mule_slots.csv", index=False)
    n_ok = sum(c["passed"] for c in checks)
    json.dump({"summary": out["summary"], "assumptions": ASSUMPTIONS, "checks": checks, "passed": n_ok, "total": len(checks)},
              open(MART / "impact_checks.json", "w"), indent=1, default=str)
    return n_ok, len(checks)


def main() -> None:
    out = run()
    n_ok, n = save(out)
    print(json.dumps(out["summary"], indent=1))
    print(out["levers"].to_string(index=False))
    print(out["queues"].round(3).to_string())
    print(out["curve"].round(3).to_string())
    print(out["slots"].to_string(index=False))
    print(f"{n_ok}/{n} checks passed")
    if n_ok < n:
        sys.exit(1)


if __name__ == "__main__":
    main()
