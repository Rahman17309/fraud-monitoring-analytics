"""Scoring methods for the two decisions in docs/monitoring_plan.md, and the capacity metrics they are judged by.

Payments (which 25 to review each day):
    scorecard          points per flag, from the log-odds of each flag on the training window; rank by points, then amount
    logistic           logistic regression on the 24 mart features (log-scaled, missing indicators), rank by p x amount
    isolation_forest   unsupervised anomaly score on the same features, no labels at all
    gradient_boosting  histogram gradient boosting on the raw features, rank by p x amount

Accounts (which to investigate as mules each week):
    linked_rule        accounts in a linked group with a frozen mule first, then pass-through accounts, then by money received
    logistic / gradient_boosting on the account snapshot (sql/50_account_snapshot.sql)

Everything here is fitted on one window and applied to a later one; nothing reads the answer key.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED = 2026

# ---- payments -------------------------------------------------------------------------------------------------------------------
PAY_FEATURES = ["amount", "hr", "payer_age_d", "payer_out_1h", "payer_out_24h", "payer_amt_24h", "payer_out_90d",
                "amount_vs_payer_median", "payer_sec_24h", "payer_h_since_sec", "payer_wrong_pin_1h", "device_h_known",
                "device_other_accounts", "payee_age_d", "pair_prior_n", "payee_in_7d", "payee_senders_7d", "payee_in_amt_24h",
                "payee_in_amt_7d", "payee_wd_share_7d", "payee_p2p_out_7d", "payee_complaints_before", "payee_linked_accounts",
                "payee_linked_frozen"]
FILL = {"amount_vs_payer_median": 1.0, "payer_h_since_sec": 10_000.0, "device_h_known": 0.0, "device_other_accounts": 0.0,
        "payee_wd_share_7d": 0.0}

# the day-2 signals, written as yes/no flags a reviewer can read on the alert
FLAG_TEXT = {
    "wrong_pin": "wrong PIN in the previous hour",
    "security_event": "SIM change, reset or new-device login in the previous 24 h",
    "complained_payee": "a complaint was already filed about money this payee received",
    "payee_fan_in": "payee received from 3+ senders in the previous 7 days",
    "payee_passthrough": "payee withdrew half or more of what it received in 7 days",
    "linked_payee": "payee shares a device, address or payout account with 2+ accounts",
    "young_payee": "payee first seen under 60 days ago",
    "large": "amount Rs 5,000 or more",
    "night": "midnight to 5 am",
    "unusual_amount": "5x or more the payer's usual amount",
    "new_device": "payer on a device it has not used before",
}


def flags(d: pd.DataFrame) -> pd.DataFrame:
    f = {
        "wrong_pin": d["payer_wrong_pin_1h"] > 0,
        "security_event": d["payer_sec_24h"] > 0,
        "complained_payee": d["payee_complaints_before"] > 0,
        "payee_fan_in": d["payee_senders_7d"] >= 3,
        "payee_passthrough": d["payee_wd_share_7d"].fillna(0) >= 0.5,
        "linked_payee": d["payee_linked_accounts"] >= 2,
        "young_payee": d["payee_age_d"] < 60,
        "large": d["amount"] >= 5000,
        "night": d["hr"] < 5,
        "unusual_amount": d["amount_vs_payer_median"].fillna(1) >= 5,
        "new_device": (d["device_h_known"].fillna(0) == 0) & (d["payer_out_90d"] > 0),
    }
    return pd.DataFrame({k: v.fillna(False).astype(int) for k, v in f.items()}, index=d.index)


def fit_scorecard(d: pd.DataFrame, y: pd.Series) -> pd.DataFrame:
    """Points = log2 of the odds ratio of fraud with vs without the flag (0.5 smoothing), rounded, floored at 0."""
    fl, y = flags(d), y.astype(int).to_numpy()
    rows = []
    for c in fl.columns:
        on = fl[c].to_numpy() == 1
        r1 = (y[on].sum() + 0.5) / (on.sum() + 1)
        r0 = (y[~on].sum() + 0.5) / ((~on).sum() + 1)
        lor = np.log2((r1 / (1 - r1)) / (r0 / (1 - r0)))
        rows.append({"flag": c, "meaning": FLAG_TEXT[c], "fires_pct": 100 * on.mean(), "fraud_rate_on": r1,
                     "fraud_rate_off": r0, "log2_odds_ratio": lor, "points": int(max(0, round(lor)))})
    return pd.DataFrame(rows).sort_values("points", ascending=False, ignore_index=True)


def scorecard_points(d: pd.DataFrame, card: pd.DataFrame) -> pd.Series:
    return flags(d).mul(card.set_index("flag")["points"]).sum(axis=1)


def scorecard_rank(d: pd.DataFrame, card: pd.DataFrame) -> pd.Series:
    """Points first; amount breaks ties (amounts are below Rs 1 cr, so they never outweigh a point)."""
    return scorecard_points(d, card) + d["amount"] / 1e7


def x_raw(d: pd.DataFrame) -> pd.DataFrame:
    x = d[PAY_FEATURES].astype(float)
    x["is_p2p"] = (d["channel"] == "P2P").astype(float)
    x["is_withdrawal"] = (d["channel"] == "BANK_WITHDRAWAL").astype(float)
    return x


def x_linear(d: pd.DataFrame) -> pd.DataFrame:
    """Missing payee features (non-P2P payments) become 0 plus an indicator; long-tailed counts and amounts are log1p-scaled."""
    x = x_raw(d)
    for c in PAY_FEATURES:
        if x[c].isna().any():
            x[c + "_missing"] = x[c].isna().astype(float)
            x[c] = x[c].fillna(FILL.get(c, 0.0))
    for c in ["amount", "payer_age_d", "payer_out_24h", "payer_amt_24h", "payer_out_90d", "amount_vs_payer_median",
              "payer_h_since_sec", "device_h_known", "device_other_accounts", "payee_age_d", "pair_prior_n", "payee_in_7d",
              "payee_senders_7d", "payee_in_amt_24h", "payee_in_amt_7d", "payee_p2p_out_7d", "payee_complaints_before",
              "payee_linked_accounts"]:
        x[c] = np.log1p(x[c].clip(lower=0))
    return x


def fit_payment_models(d: pd.DataFrame, y: pd.Series) -> dict:
    y = y.astype(int)
    lin = x_linear(d)
    return {
        "scorecard": fit_scorecard(d, y),
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=3000)).fit(lin, y),
        "isolation_forest": make_pipeline(StandardScaler(), IsolationForest(n_estimators=200, random_state=SEED)).fit(lin),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                            min_samples_leaf=50, l2_regularization=1.0,
                                                            random_state=SEED).fit(x_raw(d), y),
    }


def payment_scores(models: dict, d: pd.DataFrame) -> pd.DataFrame:
    """One ranking column per method; higher = review first. Supervised models rank by expected fraud money (p x amount)."""
    lin = x_linear(d)
    return pd.DataFrame({
        "scorecard": scorecard_rank(d, models["scorecard"]),
        "logistic": models["logistic"].predict_proba(lin)[:, 1] * d["amount"].to_numpy(),
        "isolation_forest": -models["isolation_forest"].score_samples(lin),
        "gradient_boosting": models["gradient_boosting"].predict_proba(x_raw(d))[:, 1] * d["amount"].to_numpy(),
    }, index=d.index)


def daily_top(d: pd.DataFrame, score: pd.Series, k: int) -> pd.Series:
    """True for the payments a queue of k reviews a day would look at (ties broken by txn_id, so the result is reproducible)."""
    r = d.assign(_s=score.to_numpy()).sort_values(["txn_date", "_s", "txn_id"], ascending=[True, False, True])
    r["_rk"] = r.groupby("txn_date").cumcount()
    return (r["_rk"] < k).reindex(d.index)


def vdr(d: pd.DataFrame, picked: pd.Series, y: pd.Series) -> float:
    """Share of the window's fraud money in the picked payments."""
    m = d["amount"] * y.astype(int)
    return float(m[picked].sum() / m.sum())


# ---- accounts -------------------------------------------------------------------------------------------------------------------
ACC_FEATURES = ["age_d", "in_n_7d", "in_n_30d", "in_amt_7d", "in_amt_30d", "senders_7d", "senders_30d", "max_in_30d",
                "wd_share_30d", "p2p_out_share_30d", "median_h_to_out", "share_out_24h", "complaints", "linked_accounts",
                "linked_frozen", "group_size", "group_frozen"]
ACC_LOG = ["age_d", "in_n_7d", "in_n_30d", "in_amt_7d", "in_amt_30d", "senders_7d", "senders_30d", "max_in_30d",
           "median_h_to_out", "complaints", "linked_accounts", "group_size"]


def acc_x_linear(s: pd.DataFrame) -> pd.DataFrame:
    x = s[ACC_FEATURES].astype(float)
    x[ACC_LOG] = np.log1p(x[ACC_LOG])
    return x


def linked_rule(s: pd.DataFrame) -> pd.Series:
    """Day 2-3 leads without a model: linked to a frozen mule, then pass-through, then by money received in 7 days."""
    passthrough = (s["share_out_24h"] >= 0.5) & (s["in_n_30d"] >= 3)
    return (s["group_frozen"] > 0) * 1e9 + passthrough * 1e8 + s["in_amt_7d"]


def fit_account_models(s: pd.DataFrame) -> dict:
    y = s["frozen_in_window"].astype(int)
    return {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=3000)).fit(acc_x_linear(s), y),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=7,
                                                            min_samples_leaf=40, random_state=SEED).fit(s[ACC_FEATURES].astype(float), y),
    }


def account_scores(models: dict, s: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "linked_rule": linked_rule(s),
        "logistic": models["logistic"].predict_proba(acc_x_linear(s))[:, 1],
        "gradient_boosting": models["gradient_boosting"].predict_proba(s[ACC_FEATURES].astype(float))[:, 1],
    }, index=s.index)


def weekly_queue(s: pd.DataFrame, score: pd.Series, k: int) -> pd.DataFrame:
    """Each weekly snapshot, investigate the top k accounts not already investigated in an earlier week of the window."""
    s = s.assign(_s=score.to_numpy())
    seen, out = set(), []
    for asof, g in s.groupby("asof", sort=True):
        g = g[~g["account_id"].isin(seen)].sort_values(["_s", "account_id"], ascending=[False, True]).head(k)
        seen |= set(g["account_id"])
        out.append(g.drop(columns="_s"))
    return pd.concat(out, ignore_index=True)
