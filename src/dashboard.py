"""Build the investigation board: dashboard/jamun_investigation_board.html, one self-contained file.

What it shows (1 Nov to 27 Dec 2026, the test window and the live window):
  - each day's 25-payment review queue from the deployed scorecard (points refitted on data to 10 Oct, as notebook 04 did for
    the test), with each payment's flags, what the legacy engine did with it, and, for days whose labels are mature, whether it
    was reported as fraud later
  - the network of accounts linked by a shared device, address or payout account, as known on the selected day, plus the
    money that moved between them
  - the weekly mule queue (logistic regression refitted on snapshots to 28 Sep, 10 accounts a week) and the linked rule's leads

Nothing is chosen here: the methods, cut-offs and refit dates are the ones notebook 04 used. sql/60_dashboard.sql builds the
tables; this script runs the tie-out checks below and only then writes the page. If a check fails, no page is written and the
script exits non-zero. Results go to dashboard/checks.json.

Checks:
  - the refitted scorecard's points are the published ones (scorecard_points.csv) with the one change notebook 04 printed
  - test window (1 Nov to 6 Dec): VDR@25 for the scorecard, legacy as operated and legacy cleaned, and the scorecard's
    precision, re-created from the board's tables, match payment_method_scores.csv
  - the same week by week match test_weekly.csv
  - every one of the 57 days has 25 payments in its queue
  - the November mule queue re-creates mule_queue_scores.csv (50 opened, 17 frozen within 28 days)
  - linked groups computed from the board's links (networkx) equal the SQL recursive CTE (sql/30_link_components.sql) on two dates
  - every account the page refers to is in the account table, and no event is after the window
  - the payload has no missing or non-finite numbers where a number is expected

Run:  python src/dashboard.py
"""
from __future__ import annotations

import base64
import json
import math
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import features as F  # noqa: E402
import models as M  # noqa: E402

MART, DASH, VENDOR = ROOT / "data/mart", ROOT / "dashboard", ROOT / "dashboard/vendor"
OUT = DASH / "jamun_investigation_board.html"

# the dates notebook 04 used (docs/monitoring_plan.md)
TRAIN_END, REFIT_END, REFIT_ASOF, MATURE = "2026-09-10", "2026-10-10", "2026-10-31", "2026-12-28"
START, TEST_END, END, HIST_START = "2026-11-01", "2026-12-07", "2026-12-28", "2026-10-02"
K_PAY, K_ACC, HORIZON = 25, 10, 28

checks: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append({"check": name, "passed": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def mondays(a: str, b: str) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in pd.date_range(a, b, freq="W-MON")]


def main() -> None:
    con = F.connect()
    con.execute(f"CREATE VIEW payment_features AS SELECT * FROM '{(MART / 'payment_features.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW account_pairs AS SELECT * FROM '{(MART / 'account_pairs.parquet').as_posix()}'")
    pf = con.sql("SELECT * FROM payment_features ORDER BY ts, txn_id").df()
    labels = con.sql("SELECT txn_id, first_reported_ts FROM txn_labels WHERE outcome = 'CONFIRMED'").df()
    y_asof = lambda asof: pf["txn_id"].isin(labels.loc[labels["first_reported_ts"] < asof, "txn_id"])

    # ---- 1. the deployed scorecard: fitted on payments to 10 Oct with labels as of 31 Oct (notebook 04, cell "refit")
    rf = pf[pf["ts"] < REFIT_END]
    card = M.fit_scorecard(rf, y_asof(REFIT_ASOF)[rf.index])
    pub = pd.read_csv(MART / "scorecard_points.csv").set_index("flag")["points"]
    moved = {f: (int(pub[f]), int(p)) for f, p in card.set_index("flag")["points"].items() if int(pub[f]) != int(p)}
    check("refitted scorecard = published points except the one change notebook 04 printed", moved == {"wrong_pin": (13, 14)}, str(moved))

    win = pf[(pf["ts"] >= START) & (pf["ts"] < END)]
    order = list(card["flag"])
    fl = M.flags(win)[order]
    bits = sum(fl[c].to_numpy() << i for i, c in enumerate(order))
    scored = pd.DataFrame({"txn_id": win["txn_id"].to_numpy(), "score": M.scorecard_rank(win, card).to_numpy(),
                           "points": M.scorecard_points(win, card).to_numpy().astype(int), "flag_bits": bits.astype(int)})
    con.register("scored", scored)

    # ---- 2. the weekly mule queue: logistic regression refitted on snapshots to 28 Sep (notebook 04), run every Monday
    def snapshot(asof: str) -> pd.DataFrame:
        F.run_sql(con, "30_link_components.sql", asof=asof)
        F.run_sql(con, "50_account_snapshot.sql", asof=asof, horizon=HORIZON)
        return con.sql("SELECT * FROM account_snapshot ORDER BY account_id").df()

    A_rf = pd.concat([snapshot(d) for d in mondays("2026-07-06", "2026-09-28")], ignore_index=True)
    amods = M.fit_account_models(A_rf)
    weeks = mondays("2026-11-02", "2026-12-21")
    A = pd.concat([snapshot(d) for d in weeks], ignore_index=True)
    A["p"] = M.account_scores(amods, A)["logistic"].to_numpy()
    q_model = M.weekly_queue(A, A["p"], K_ACC)
    q_rule = M.weekly_queue(A, M.linked_rule(A), K_ACC)
    q_model["model_rank"] = q_model.groupby("asof").cumcount() + 1
    q_rule["rule_rank"] = q_rule.groupby("asof").cumcount() + 1

    nov = q_model[q_model["asof"] < "2026-12-01"]
    pub_acc = pd.read_csv(MART / "mule_queue_scores.csv", index_col=0)["test"]
    check("November mule queue re-creates mule_queue_scores.csv (opened, frozen within 28 days)",
          len(nov) == int(pub_acc["opened"]) and int(nov["frozen_in_window"].sum()) == int(pub_acc["frozen_within_28d"]),
          f"{len(nov)} opened, {int(nov['frozen_in_window'].sum())} frozen")

    keep = ["asof", "account_id", "p", "frozen_in_window", "mule_freeze_ts", "age_d", "in_n_7d", "in_amt_7d", "senders_7d",
            "share_out_24h", "median_h_to_out", "complaints", "linked_accounts", "group_size", "group_frozen"]
    mb = pd.concat([q_model[keep + ["model_rank"]].assign(rule_rank=np.nan),
                    q_rule[keep + ["rule_rank"]].assign(model_rank=np.nan)], ignore_index=True)
    mb = mb.groupby(["asof", "account_id"], as_index=False).agg(
        {**{c: "first" for c in keep if c not in ("asof", "account_id")}, "model_rank": "min", "rule_rank": "min"})
    con.register("mule_board", mb)

    # ---- 3. board tables (SQL)
    F.run_sql(con, "60_dashboard.sql", start=START, end=END, label_asof=MATURE, hist_start=HIST_START)
    df = lambda s: con.sql(s).df()
    queue, days = df("SELECT * FROM board_queue ORDER BY txn_date, rk"), df("SELECT * FROM board_days")
    accts, links = df("SELECT * FROM board_accounts"), df("SELECT * FROM board_links")
    events, compl = df("SELECT * FROM board_events"), df("SELECT * FROM board_complaints")
    days["txn_date"] = pd.to_datetime(days["txn_date"]).dt.strftime("%Y-%m-%d")

    # ---- 4. tie-out against the published test results
    pub_pay = pd.read_csv(MART / "payment_method_scores.csv").query("window == 'test'").set_index("method")
    t = days[days["txn_date"] < TEST_END]
    fm = t["fraud_money"].sum()
    vdr = {"scorecard": t["caught_scorecard"].sum() / fm, "legacy_as_operated": t["caught_operated"].sum() / fm,
           "legacy_cleaned": t["caught_cleaned"].sum() / fm}
    for m, v in vdr.items():
        check(f"test VDR@25, {m}, from the board's tables = payment_method_scores.csv", abs(v - pub_pay.loc[m, "vdr_at_25"]) < 5e-5,
              f"{v:.4f} vs {pub_pay.loc[m, 'vdr_at_25']:.4f}")
    qt = queue[queue["txn_date"].astype(str) < TEST_END]
    prec = qt["reported"].mean()
    check("test precision at 25, scorecard = payment_method_scores.csv", abs(prec - pub_pay.loc["scorecard", "precision_at_25"]) < 5e-5,
          f"{prec:.4f}")
    tw = pd.read_csv(MART / "test_weekly.csv")
    wk = t.assign(wk=pd.to_datetime(t["wk"]).dt.strftime("%Y-%m-%d")).groupby("wk")[["fraud_money", "caught_scorecard", "caught_cleaned"]].sum()
    wk["sc"], wk["lc"] = wk["caught_scorecard"] / wk["fraud_money"], wk["caught_cleaned"] / wk["fraud_money"]
    j = tw.set_index("wk").join(wk[["sc", "lc"]])
    check("week-by-week scorecard and cleaned-legacy shares = test_weekly.csv",
          bool(((j["scorecard"] - j["sc"]).abs() < 5e-5).all() and ((j["legacy_cleaned"] - j["lc"]).abs() < 5e-5).all()),
          f"{len(j)} weeks")
    per_day = queue.groupby("txn_date").size()
    check("every day from 1 Nov to 27 Dec has 25 payments in its queue", len(per_day) == 57 and bool((per_day == K_PAY).all()),
          f"{len(per_day)} days")

    # linked groups: networkx on the board's links vs the SQL recursive CTE, on two dates
    for asof in ("2026-11-02", "2026-12-21"):
        F.run_sql(con, "30_link_components.sql", asof=asof)
        sq = df("SELECT account_id, component_size FROM link_components").set_index("account_id")["component_size"]
        g = nx.Graph()
        g.add_edges_from(links.loc[links["valid_from"] < asof, ["a", "b"]].itertuples(index=False, name=None))
        py = pd.Series({n: len(c) for c in nx.connected_components(g) for n in c})
        check(f"linked groups on {asof}: board links (networkx) = SQL recursive CTE", py.sort_index().equals(sq.sort_index().astype(py.dtype)),
              f"{len(py):,} accounts in {nx.number_connected_components(g)} groups")

    ids = set(accts["account_id"])
    refs = set(queue["payer"]) | set(queue.loc[queue["channel"] == "P2P", "payee"]) | set(links["a"]) | set(links["b"]) | set(mb["account_id"]) | set(events["account_id"])
    check("every account the page refers to is in the account table", refs <= ids, f"{len(ids):,} accounts")
    check("no event, link or complaint after the window", bool((events["ts"] < END).all() and (links["valid_from"] < END).all()
                                                               and (compl["reported_ts"] < END).all()))

    # ---- 5. payload (compact arrays; times as IST strings to the minute)
    ts = lambda s: pd.to_datetime(s).dt.strftime("%Y-%m-%d %H:%M")
    txt = lambda x: x if isinstance(x, str) else ""
    aidx = {a: i for i, a in enumerate(accts["account_id"])}
    queue["txn_date"] = pd.to_datetime(queue["txn_date"]).dt.strftime("%Y-%m-%d")
    payload = {
        "window": {"start": START, "test_end": "2026-12-06", "live_start": "2026-12-07", "end": "2026-12-27", "labels_asof": "2026-12-28"},
        "flags": [{"k": r.flag, "text": r.meaning, "points": int(r.points)} for r in card.itertuples()],
        "headline": {"test_scorecard": vdr["scorecard"], "test_operated": vdr["legacy_as_operated"], "test_cleaned": vdr["legacy_cleaned"],
                     "test_precision": float(prec), "test_precision_cleaned": float(pub_pay.loc["legacy_cleaned", "precision_at_25"]),
                     "test_fraud_money": float(fm)},
        "days": [[r.txn_date, int(r.payments), int(r.fraud_n), round(float(r.fraud_money)), round(float(r.caught_scorecard)),
                  int(r.caught_scorecard_n), round(float(r.caught_operated)), round(float(r.caught_cleaned)), int(r.legacy_alerts),
                  int(r.legacy_unread)] for r in days.itertuples()],
        "queue": [[r.txn_date, r.txn_id, ts(pd.Series([r.ts]))[0], r.channel, aidx[r.payer], aidx.get(r.payee, -1), round(float(r.amount), 2),
                   int(r.points), int(r.flag_bits), int(r.reported), (ts(pd.Series([r.reported_ts]))[0] if r.reported else ""),
                   int(r.legacy_alert), int(r.legacy_reviewed), r.legacy_rules] for r in queue.itertuples()],
        "accounts": [[r.account_id, (ts(pd.Series([r.first_ts]))[0] if pd.notna(r.first_ts) else ""), txt(r.city), txt(r.kyc_level),
                      int(bool(r.is_internal)), (ts(pd.Series([r.freeze_ts]))[0] if pd.notna(r.freeze_ts) else ""), txt(r.freeze_reason)]
                     for r in accts.itertuples()],
        "links": [[aidx[r.a], aidx[r.b], ts(pd.Series([r.valid_from]))[0], r.link_types] for r in links.itertuples()],
        "events": [[aidx[r.account_id], t_, r.kind, round(float(r.amount), 2), aidx.get(r.other, -1) if isinstance(r.other, str) else -1]
                   for r, t_ in zip(events.itertuples(), ts(events["ts"]))],
        "complaints": [[aidx[a], t_, o] for a, t_, o in zip(compl["account_id"], ts(compl["reported_ts"]), compl["outcome"])],
        "mule": [[pd.Timestamp(r.asof).strftime("%Y-%m-%d"), aidx[r.account_id], round(float(r.p), 4), int(bool(r.frozen_in_window)),
                  (pd.Timestamp(r.mule_freeze_ts).strftime("%Y-%m-%d") if pd.notna(r.mule_freeze_ts) else ""),
                  -1 if pd.isna(r.model_rank) else int(r.model_rank), -1 if pd.isna(r.rule_rank) else int(r.rule_rank),
                  round(float(r.age_d), 1), int(r.in_n_7d), round(float(r.in_amt_7d)), int(r.senders_7d),
                  round(float(r.share_out_24h), 3), (round(float(r.median_h_to_out), 1) if pd.notna(r.median_h_to_out) else -1),
                  int(r.complaints), int(r.linked_accounts), int(r.group_size), int(r.group_frozen)] for r in mb.itertuples()],
        "mule_weeks": weeks,
        "mule_mature_before": "2026-12-01",
    }

    # mule queue figures the page quotes (November, the test weeks)
    nov_rule = q_rule[q_rule["asof"] < "2026-12-01"]
    payload["mule_summary"] = {"nov_opened": len(nov), "nov_frozen": int(nov["frozen_in_window"].sum()),
                               "nov_rule_opened": len(nov_rule), "nov_rule_frozen": int(nov_rule["frozen_in_window"].sum()),
                               "nov_overlap": int(len(set(nov["account_id"]) & set(nov_rule["account_id"])))}

    bad = []

    def walk(o, path="payload"):
        if isinstance(o, float) and not math.isfinite(o):
            bad.append(path)
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o[:100000]):
                walk(v, f"{path}[{i}]")
    walk(payload)
    check("payload has no missing or non-finite numbers", not bad, ", ".join(bad[:5]))

    passed = all(c["passed"] for c in checks)
    summary = {"passed": sum(c["passed"] for c in checks), "of": len(checks),
               "headline": payload["headline"], "mule_summary": payload["mule_summary"],
               "counts": {"days": len(payload["days"]), "queue": len(payload["queue"]), "accounts": len(payload["accounts"]),
                          "links": len(payload["links"]), "events": len(payload["events"]), "mule_rows": len(payload["mule"])},
               "checks": checks}
    (DASH / "checks.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    if not passed:
        print(f"{summary['of'] - summary['passed']} check(s) failed: page not written")
        sys.exit(1)

    # ---- 6. the page
    payload["checks"] = {"passed": summary["passed"], "of": summary["of"]}
    fonts = "\n".join(
        f"@font-face{{font-family:'{fam}';font-style:normal;font-weight:{w};font-display:swap;"
        f"src:url(data:font/woff2;base64,{base64.b64encode((VENDOR / 'fonts' / f'{file}-latin-{w}-normal.woff2').read_bytes()).decode()}) format('woff2')}}"
        for fam, file, ws in [("Archivo", "archivo", (400, 600, 800)), ("Archivo Narrow", "archivo-narrow", (400, 600))] for w in ws)
    html = (DASH / "template.html").read_text()
    html = html.replace("/*__FONTS__*/", fonts).replace("/*__D3__*/", (VENDOR / "d3-7.9.0.min.js").read_text())
    html = html.replace("/*__DATA__*/", "window.BOARD = " + json.dumps(payload, separators=(",", ":")) + ";")
    OUT.write_text(html)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.2f} MB), {summary['passed']}/{summary['of']} checks passed")


if __name__ == "__main__":
    main()
