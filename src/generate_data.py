"""Seeded generator for Jamun Pay, a fictional UPI and wallet app: 30 weeks of transactions, logins, fraud reports,
account freezes and the legacy rule engine's alerts, with the problems a real extract has.

Why synthetic: fraud labels in real life are late, incomplete and partly wrong, so a real dataset cannot tell you
how much fraud a monitoring system missed. Here the generator also writes an answer key (data/truth/), which the
pipeline never reads. Notebooks use it, clearly marked, to score what the labels and rules can and cannot see.

Every assumption is a named constant below and is listed in docs/data_dictionary.md.

Outputs: data/raw/*.csv (what the extracts look like), data/truth/*.csv (answer key)
Run:  python src/generate_data.py   (seed 2026, about 30 seconds)
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
RAW, TRUTH = DATA / "raw", DATA / "truth"
SEED = 2026

# ------------------------------------------------------------------ period and scale
START = pd.Timestamp("2026-06-01")          # first event day (IST)
END = pd.Timestamp("2026-12-27")            # last event day (IST), 30 weeks
SNAPSHOT = pd.Timestamp("2026-12-28")       # extracts taken at 00:00 IST; nothing reported after this is visible
N_GENUINE = 30_000                          # customer accounts
N_TEST = 25                                 # internal QA accounts that transact on the live system
N_MERCHANTS = 1_500
MEAN_DAILY_RATE = 0.10                      # transactions per account per day (lognormal across accounts)
NEW_SIGNUP_SHARE = 0.20                     # share of genuine accounts that sign up inside the period
HOUSEHOLD_SHARE = 0.06                      # genuine accounts in 2-4 person households sharing one phone and address
OLD_APP_SHARE = 0.07                        # accounts on an old app build that reports a placeholder device id
RENT_SHARE = 0.08                           # accounts paying monthly rent by P2P to a landlord (large, regular, genuine)
PHONE_CHANGE_SHARE = 0.12                   # genuine accounts that move to a new phone during the period

# ------------------------------------------------------------------ fraud
N_RINGS = 45                                # mule rings
RING_SIZE = (4, 14)                         # mule accounts per ring
SCAMS_PER_RING = (20, 70)                   # authorised-push-payment scams paid into each ring
N_ATO = 230                                 # account takeovers
ATO_CREW_DEVICES = 12                       # devices the takeover crews reuse
P_REPORT_SCAM = 0.70                        # scam victims who ever report (the rest never do)
P_REPORT_ATO = 0.92
SCAM_LAG_MEDIAN_DAYS, ATO_LAG_MEDIAN_DAYS = 4.0, 1.2
FREEZE_AFTER_REPORTS = 4                    # investigators freeze a ring after this many confirmed complaints
P_FALSE_DISPUTE = 0.0006                    # genuine payments disputed as fraud (rejected on investigation)
PENDING_DAYS = 10                           # reports this recent may still be under investigation

# ------------------------------------------------------------------ extract problems (each has a cleaning rule)
P_RETRY_DUP = 0.012                         # switch retries re-send a row with the same txn_id
PAISE_FROM, PAISE_TO = pd.Timestamp("2026-09-14"), pd.Timestamp("2026-09-22")   # switch wrote P2M amounts in paise
SWITCH_TZ_FIX = pd.Timestamp("2026-10-05")  # before this the switch wrote UTC ('Z'); after, +05:30
P_REVERSAL = 0.006                          # merchant payments reversed 1-5 days later
P_GENUINE_FAIL = 0.03
LEGACY_CAPACITY = 25                        # alerts the two-person review team works per day; the rest close unreviewed
P_ANALYST_CATCH = 0.90                      # reviewed fraud alerts the analyst confirms

CATEGORIES = {"Grocery": 0.22, "Food & Dining": 0.16, "Recharge & Bills": 0.15, "Fuel": 0.09, "Fashion": 0.08, "Pharmacy": 0.07,
              "Electronics": 0.06, "Travel": 0.06, "Gaming": 0.05, "Education": 0.06}
CAT_MEDIAN = {"Grocery": 420, "Food & Dining": 280, "Recharge & Bills": 520, "Fuel": 700, "Fashion": 1400, "Pharmacy": 380,
              "Electronics": 4200, "Travel": 3200, "Gaming": 300, "Education": 2500}
CITIES = {"Hyderabad": 0.34, "Bengaluru": 0.22, "Chennai": 0.14, "Vijayawada": 0.08, "Pune": 0.12, "Visakhapatnam": 0.10}
# share of a day's genuine transactions by hour
HOUR_W = np.array([0.6, 0.35, 0.2, 0.15, 0.15, 0.3, 0.9, 2.2, 3.8, 5.0, 6.0, 6.4, 6.6, 6.0, 5.4, 5.2, 5.4, 6.0, 6.8, 7.4, 7.6, 6.6, 4.4, 1.9])
HOUR_W = HOUR_W / HOUR_W.sum()
SCAM_HOUR_W = np.array([0.4, 0.2, 0.1, 0.1, 0.1, 0.2, 0.5, 1.2, 2.5, 3.5, 4.5, 5.0, 5.0, 5.0, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 9.0, 8.0, 6.0, 3.0])
SCAM_HOUR_W = SCAM_HOUR_W / SCAM_HOUR_W.sum()

rng = np.random.default_rng(SEED)


def hexid(n, k=12):
    return ["".join(rng.choice(list("0123456789abcdef"), k)) for _ in range(n)]


def uuid(n):
    h = rng.integers(0, 16, size=(n, 32))
    s = np.array(list("0123456789abcdef"))[h]
    return ["-".join(["".join(r[:8]), "".join(r[8:12]), "".join(r[12:16]), "".join(r[16:20]), "".join(r[20:])]) for r in s]


def rand_ts(day0: np.ndarray, hour_w=HOUR_W) -> np.ndarray:
    """day0: datetime64[D] array -> datetime64[s] at a random hour drawn from hour_w."""
    h = rng.choice(24, size=len(day0), p=hour_w)
    sec = h * 3600 + rng.integers(0, 3600, size=len(day0))
    return day0.astype("datetime64[s]") + sec.astype("timedelta64[s]")


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True); TRUTH.mkdir(parents=True, exist_ok=True)
    days = (END - START).days + 1

    # ============================================================== merchants
    cats = rng.choice(list(CATEGORIES), N_MERCHANTS, p=list(CATEGORIES.values()))
    m_ids = np.array([f"M{100000 + i}" for i in range(N_MERCHANTS)])
    m_pop = rng.pareto(1.3, N_MERCHANTS) + 1
    spell = {"Food & Dining": ["Food & Dining", "FOOD AND DINING", "Food and dining"], "Recharge & Bills": ["Recharge & Bills", "RECHARGE/BILLS", "recharge & bills"]}
    m_cat_raw = [rng.choice(spell[c]) if c in spell and rng.random() < 0.35 else (c.upper() if rng.random() < 0.08 else c) for c in cats]
    merchants = pd.DataFrame({"merchant_id": m_ids, "merchant_name": [f"{c.split(' ')[0]} Store {i:04d}" for i, c in enumerate(cats)],
                              "category": m_cat_raw, "city": rng.choice(list(CITIES), N_MERCHANTS, p=list(CITIES.values()))})

    # ============================================================== genuine accounts
    n = N_GENUINE
    acc = np.array([f"JP{1000000 + i}" for i in range(n)])
    pre = rng.random(n) >= NEW_SIGNUP_SHARE
    signup = np.where(pre, (pd.Timestamp("2023-01-01") + pd.to_timedelta(rng.integers(0, (START - pd.Timestamp("2023-01-01")).days, n), "D")).values,
                      (START + pd.to_timedelta(rng.integers(0, days - 7, n), "D")).values).astype("datetime64[D]")
    signup_ts = rand_ts(signup)
    city = rng.choice(list(CITIES), n, p=list(CITIES.values()))
    rate = rng.lognormal(np.log(MEAN_DAILY_RATE) - 0.5 * 0.9 ** 2, 0.9, n)
    amt_scale = rng.lognormal(0, 0.45, n)
    device1 = np.array(uuid(n), dtype=object)
    address = np.array(hexid(n), dtype=object)
    payout = np.array(["BA" + h for h in hexid(n, 10)], dtype=object)
    # households: 2-4 accounts on one phone, one address, sometimes one payout account
    hh_n = int(n * HOUSEHOLD_SHARE)
    hh_idx = rng.choice(n, hh_n, replace=False)
    pos = 0
    while pos < hh_n - 1:
        k = min(int(rng.integers(2, 5)), hh_n - pos)
        members = hh_idx[pos:pos + k]
        device1[members] = device1[members[0]]; address[members] = address[members[0]]
        if rng.random() < 0.3:
            payout[members] = payout[members[0]]
        pos += k
    # phone changes: a second device from a random date
    chg = rng.random(n) < PHONE_CHANGE_SHARE
    chg_day = (START + pd.to_timedelta(rng.integers(10, days - 5, n), "D")).values.astype("datetime64[D]")
    device2 = np.array(uuid(n), dtype=object)
    old_app = rng.random(n) < OLD_APP_SHARE
    phones = 6_000_000_000 + rng.choice(3_999_999_999, n + 2000, replace=False)
    phone = phones[:n]

    # contacts and favourite merchants
    by_city = {c: np.flatnonzero(city == c) for c in CITIES}
    contacts = []
    for i in range(n):
        k = int(rng.integers(3, 9))
        local = rng.choice(by_city[city[i]], k)
        far = rng.choice(n, k)
        contacts.append(np.where(rng.random(k) < 0.8, local, far))
    fav_p = m_pop / m_pop.sum()
    favs = rng.choice(N_MERCHANTS, size=(n, 6), p=fav_p)
    landlord = rng.choice(n, n)
    rent = rng.random(n) < RENT_SHARE
    rent_amt = np.round(rng.lognormal(np.log(14000), 0.35, n), -2)

    # ============================================================== genuine transactions
    first = np.maximum(signup, np.datetime64(START.date()))
    act_days = (np.datetime64(END.date()) - first).astype(int) + 1
    cnt = rng.poisson(rate * act_days)
    a = np.repeat(np.arange(n), cnt)
    dd = first[a] + (rng.random(len(a)) * act_days[a]).astype("timedelta64[D]")
    ts = rand_ts(dd)
    ch = rng.choice(["P2M", "P2P", "WALLET_LOAD", "BANK_WITHDRAWAL"], len(a), p=[0.56, 0.25, 0.12, 0.07])
    cp = np.empty(len(a), dtype=object)
    amt = np.zeros(len(a))
    m = ch == "P2M"
    mi = np.where(rng.random(m.sum()) < 0.8, favs[a[m], rng.integers(0, 6, m.sum())], rng.choice(N_MERCHANTS, m.sum(), p=fav_p))
    cp[m] = m_ids[mi]
    amt[m] = rng.lognormal(np.log([CAT_MEDIAN[c] for c in cats[mi]]), 0.85) * amt_scale[a[m]]
    p = ch == "P2P"
    pa = a[p]
    ci = np.array([contacts[i][rng.integers(0, len(contacts[i]))] for i in pa])
    newb = rng.random(len(pa)) < 0.12
    ci[newb] = rng.choice(n, newb.sum())
    ci = np.where(ci == pa, (ci + 1) % n, ci)
    cp[p] = acc[ci]
    amt[p] = rng.lognormal(np.log(650), 1.05, p.sum()) * amt_scale[pa]
    w = ch == "WALLET_LOAD"
    cp[w] = "BANK"; amt[w] = np.round(rng.lognormal(np.log(2000), 0.8, w.sum()) * amt_scale[a[w]], -2)
    b = ch == "BANK_WITHDRAWAL"
    cp[b] = payout[a[b]]; amt[b] = np.round(rng.lognormal(np.log(3000), 0.8, b.sum()) * amt_scale[a[b]], -2)
    g = pd.DataFrame({"acc_i": a, "ts": ts, "channel": ch, "counterparty": cp, "amount": amt})
    # rent: 1st-5th of each month, to the same landlord, mostly in the morning
    rows = []
    for i in np.flatnonzero(rent):
        for mo in pd.date_range(START, END, freq="MS"):
            d = mo + pd.Timedelta(days=int(rng.integers(0, 5)))
            if np.datetime64(d.date()) < first[i] or d > END:
                continue
            rows.append((i, np.datetime64(d.date()) + np.timedelta64(int(rng.integers(7 * 3600, 22 * 3600)), "s"), "P2P", acc[landlord[i]], rent_amt[i]))
    g = pd.concat([g, pd.DataFrame(rows, columns=g.columns)], ignore_index=True)
    g["amount"] = np.clip(np.round(g["amount"], 2), 1, 100_000)
    g["account_id"] = acc[g["acc_i"]]
    use2 = chg[g["acc_i"]] & (g["ts"].values.astype("datetime64[D]") >= chg_day[g["acc_i"]])
    g["device_id"] = np.where(use2, device2[g["acc_i"]], device1[g["acc_i"]])
    g["status"] = np.where(rng.random(len(g)) < P_GENUINE_FAIL, "FAILED", "SUCCESS")
    g["is_fraud"], g["typology"], g["ring_id"], g["incident_id"] = False, "genuine", "", ""

    # ============================================================== mule rings and scams
    ring_rows, mule_acc = [], []
    nxt = n
    txn = []      # fraud-side and mule transactions
    logins = []
    ring_devices_all = []
    for r in range(N_RINGS):
        rid = f"R{r + 1:02d}"
        size = int(rng.integers(RING_SIZE[0], RING_SIZE[1] + 1))
        d0 = START + pd.Timedelta(days=int(rng.integers(0, days - 20)))
        devs = uuid(int(rng.integers(1, 4)))
        ring_devices_all += devs
        pays = ["BA" + h for h in hexid(int(rng.integers(1, 3)), 10)]
        addrs = hexid(int(rng.integers(1, 3)))
        mule_city = rng.choice(list(CITIES))
        members = []
        for k in range(size):
            mid = f"JP{1000000 + nxt}"; nxt += 1
            su = d0 + pd.Timedelta(days=int(rng.integers(0, 7)), seconds=int(rng.integers(8 * 3600, 23 * 3600)))
            members.append({"account_id": mid, "signup_ts": su, "city": mule_city, "device_id": rng.choice(devs),
                             "address_hash": rng.choice(addrs) if rng.random() < 0.65 else hexid(1)[0],
                             "payout": rng.choice(pays) if rng.random() < 0.75 else "BA" + hexid(1, 10)[0],
                             "old_app": rng.random() < 0.15, "ring_id": rid})
        mule_acc += members
        live_from = d0 + pd.Timedelta(days=7)
        live_to = min(live_from + pd.Timedelta(days=int(rng.integers(14, 46))), END)
        ring_rows.append({"ring_id": rid, "size": size, "live_from": live_from, "live_to": live_to, "devices": len(devs), "payouts": len(pays)})
        # camouflage: a few small merchant payments per mule
        for mb in members:
            for _ in range(int(rng.integers(0, 6))):
                t = mb["signup_ts"] + pd.Timedelta(hours=float(rng.uniform(2, 24 * 20)))
                if t <= END + pd.Timedelta(hours=23):
                    txn.append(dict(account_id=mb["account_id"], ts=t, channel="P2M", counterparty=m_ids[rng.choice(N_MERCHANTS, p=fav_p)],
                                    amount=round(float(rng.lognormal(np.log(250), 0.6)), 2), device_id=mb["device_id"], status="SUCCESS",
                                    is_fraud=False, typology="mule_camouflage", ring_id=rid, incident_id=""))
        span = max((live_to - live_from).days, 1)
        for s in range(int(rng.integers(*SCAMS_PER_RING))):
            v = int(rng.integers(0, n))
            day = live_from + pd.Timedelta(days=int(rng.integers(0, span + 1)))
            if day > END or np.datetime64(day.date()) < first[v]:
                continue
            t = pd.Timestamp(rand_ts(np.array([np.datetime64(day.date())]), SCAM_HOUR_W)[0])
            inc = f"S{r + 1:02d}{s:03d}"
            targets = rng.choice(len(members), min(len(members), int(rng.integers(1, 3))), replace=False)
            for j in range(int(rng.choice([1, 2, 3, 4], p=[0.45, 0.3, 0.15, 0.1]))):
                mb = members[targets[j % len(targets)]]
                am = float(min(100_000, round(rng.lognormal(np.log(9000), 0.8), 0)))
                ok = rng.random() > 0.06
                txn.append(dict(account_id=acc[v], ts=t, channel="P2P", counterparty=mb["account_id"], amount=am,
                                device_id=device2[v] if chg[v] and np.datetime64(t.date()) >= chg_day[v] else device1[v],
                                status="SUCCESS" if ok else "FAILED", is_fraud=True, typology="scam_payment", ring_id=rid, incident_id=inc))
                if ok:
                    # mule moves it on: sometimes to another mule, then out to a bank account
                    tt, amt_left, holder = t, am, mb
                    if rng.random() < 0.4 and len(members) > 1:
                        nb = members[(members.index(holder) + 1) % len(members)]
                        tt = tt + pd.Timedelta(minutes=float(rng.uniform(20, 360)))
                        amt_left = round(amt_left * float(rng.uniform(0.6, 0.95)), 0)
                        txn.append(dict(account_id=holder["account_id"], ts=tt, channel="P2P", counterparty=nb["account_id"], amount=amt_left,
                                        device_id=holder["device_id"], status="SUCCESS", is_fraud=True, typology="mule_layering", ring_id=rid, incident_id=inc))
                        holder = nb
                    tt = tt + pd.Timedelta(minutes=float(rng.uniform(30, 720)))
                    txn.append(dict(account_id=holder["account_id"], ts=tt, channel="BANK_WITHDRAWAL", counterparty=holder["payout"],
                                    amount=round(amt_left * float(rng.uniform(0.9, 1.0)), -2), device_id=holder["device_id"], status="SUCCESS",
                                    is_fraud=True, typology="mule_cashout", ring_id=rid, incident_id=inc))
                t = t + pd.Timedelta(minutes=float(rng.uniform(10, 600)))

    # ============================================================== account takeovers
    crew = uuid(ATO_CREW_DEVICES)
    older = np.flatnonzero(signup < np.datetime64("2026-03-01"))
    ato_victims = rng.choice(older, N_ATO, replace=False)
    mules_by_ring = {}
    for mb in mule_acc:
        mules_by_ring.setdefault(mb["ring_id"], []).append(mb)
    for k, v in enumerate(ato_victims):
        day = START + pd.Timedelta(days=int(rng.integers(0, days)))
        night = rng.random() < 0.35
        hour = int(rng.integers(0, 5)) if night else int(rng.choice(24, p=HOUR_W))
        t0 = day + pd.Timedelta(hours=hour, seconds=int(rng.integers(0, 3600)))
        dev = rng.choice(crew) if rng.random() < 0.7 else uuid(1)[0]
        inc = f"A{k:03d}"
        live = [rr for rr in ring_rows if rr["live_from"] <= day <= rr["live_to"]]
        logins.append(dict(account_id=acc[v], ts=t0, event=rng.choice(["SIM_CHANGE", "PASSWORD_RESET"], p=[0.6, 0.4]), device_id=dev, is_fraud=True))
        logins.append(dict(account_id=acc[v], ts=t0 + pd.Timedelta(minutes=float(rng.uniform(1, 30))), event="NEW_DEVICE_LOGIN", device_id=dev, is_fraud=True))
        t = t0 + pd.Timedelta(minutes=float(rng.uniform(5, 60)))
        for j in range(int(rng.integers(0, 3))):     # wrong-PIN attempts first
            txn.append(dict(account_id=acc[v], ts=t, channel="P2P", counterparty=acc[rng.integers(0, n)], amount=float(round(rng.lognormal(np.log(15000), 0.6), 0)),
                            device_id=dev, status="FAILED_PIN", is_fraud=True, typology="ato_payment", ring_id="", incident_id=inc))
            t += pd.Timedelta(minutes=float(rng.uniform(0.5, 5)))
        for j in range(int(rng.integers(2, 7))):
            if live and rng.random() < 0.8:
                rr = live[int(rng.integers(0, len(live)))]
                mb = mules_by_ring[rr["ring_id"]][int(rng.integers(0, rr["size"]))]
                dest, rid = mb["account_id"], rr["ring_id"]
            else:
                dest, rid = acc[int(rng.integers(0, n))], ""
            ch_ = "P2P" if rng.random() < 0.85 else "P2M"
            if ch_ == "P2M":
                dest = m_ids[np.flatnonzero(cats == "Electronics")[int(rng.integers(0, (cats == "Electronics").sum()))]]
            am = float(min(100_000, round(rng.lognormal(np.log(15000), 0.7), 0)))
            txn.append(dict(account_id=acc[v], ts=t, channel=ch_, counterparty=dest, amount=am, device_id=dev,
                            status="SUCCESS" if rng.random() > 0.08 else "FAILED", is_fraud=True, typology="ato_payment", ring_id=rid, incident_id=inc))
            t += pd.Timedelta(minutes=float(rng.uniform(1, 45)))

    f = pd.DataFrame(txn)
    f = f[f["ts"] <= END + pd.Timedelta(hours=23, minutes=59, seconds=59)]
    g["ts"] = pd.to_datetime(g["ts"])
    tx = pd.concat([g.drop(columns="acc_i"), f], ignore_index=True)
    # internal QA accounts transacting on the live system
    test_ids = [f"JP9{900000 + i}" for i in range(N_TEST)]
    qn = 9000
    qa = pd.DataFrame({"account_id": rng.choice(test_ids, qn), "ts": pd.to_datetime(rand_ts(np.datetime64(START.date()) + rng.integers(0, days, qn).astype("timedelta64[D]"))),
                       "channel": rng.choice(["P2P", "P2M"], qn), "amount": rng.choice([1.0, 10.0, 50_000.0, 99_999.0], qn, p=[0.6, 0.3, 0.06, 0.04])})
    qa["counterparty"] = np.where(qa["channel"] == "P2P", rng.choice(test_ids, qn), "M100000")
    qa["device_id"] = "qa-device-01"; qa["status"] = "SUCCESS"
    qa["is_fraud"], qa["typology"], qa["ring_id"], qa["incident_id"] = False, "internal_test", "", ""
    tx = pd.concat([tx, qa], ignore_index=True).sort_values("ts", kind="stable").reset_index(drop=True)
    tx["ts"] = tx["ts"].dt.floor("s")
    tx["txn_id"] = [f"T{10_000_000 + i}" for i in range(len(tx))]

    # placeholder device ids (old app build); the truth keeps the real device
    mule_df = pd.DataFrame(mule_acc)
    old_set = set(acc[old_app]) | set(mule_df.loc[mule_df["old_app"], "account_id"])
    tx["device_raw"] = tx["device_id"]
    om = tx["account_id"].isin(old_set) & ~tx["typology"].eq("ato_payment")
    tx.loc[om, "device_raw"] = rng.choice(["00000000-0000-0000-0000-000000000000", "unknown", ""], om.sum(), p=[0.6, 0.25, 0.15])

    # ============================================================== legacy rule engine (sees the raw device id)
    s = tx[(tx["status"] == "SUCCESS") & tx["channel"].isin(["P2P", "P2M", "BANK_WITHDRAWAL"])].copy()
    s = s.sort_values(["account_id", "ts"], kind="stable")
    codes = s["account_id"].astype("category").cat.codes.to_numpy().astype(np.int64)
    sec = (s["ts"].values.astype("datetime64[s]").astype(np.int64))
    key = codes * 10**10 + (sec - sec.min())
    vel = np.arange(len(key)) - np.searchsorted(key, key - 3600, side="left") + 1
    dv = s["device_raw"].where(~s["device_raw"].isin(["00000000-0000-0000-0000-000000000000", "unknown", ""]))
    first_dev = s.assign(dv=dv).groupby(["account_id", "dv"])["ts"].transform("min")
    first_acc = s.groupby("account_id")["ts"].transform("min")
    newdev = dv.notna() & (s["ts"] - first_dev <= pd.Timedelta(hours=24)) & (first_dev > first_acc)
    hr = s["ts"].dt.hour
    first_pair = s.groupby(["account_id", "counterparty"])["ts"].transform("min")
    newben = s["channel"].eq("P2P") & (s["ts"] == first_pair) & (first_pair > first_acc)
    rules = {"R01_HIGH_VALUE_25K": s["amount"] >= 25_000, "R02_NIGHT_5K": (hr < 5) & (s["amount"] >= 5_000),
             "R03_VELOCITY_3_IN_1H": vel >= 3, "R04_NEW_DEVICE_2K": newdev & (s["amount"] >= 2_000),
             "R05_NEW_PAYEE_10K": newben & (s["amount"] >= 10_000)}
    al = []
    for code, mask in rules.items():
        x = s.loc[np.asarray(mask), ["txn_id", "ts", "is_fraud"]].copy(); x["rule_code"] = code
        al.append(x)
    al = pd.concat(al).sort_values(["ts", "rule_code"]).reset_index(drop=True)
    al["alert_ts"] = al["ts"] + pd.to_timedelta(rng.integers(30, 900, len(al)), "s")
    al["alert_id"] = [f"AL{500000 + i}" for i in range(len(al))]
    # one review per transaction, in alert order, up to the day's capacity
    first_alert = ~al.duplicated("txn_id")
    al["review_day"] = al["alert_ts"].dt.floor("D")
    rank = al[first_alert].groupby("review_day").cumcount()
    reviewed = pd.Series(False, index=al.index); reviewed[rank.index] = rank.values < LEGACY_CAPACITY
    rv_txn = set(al.loc[reviewed, "txn_id"])
    al["decision"] = np.where(~al["txn_id"].isin(rv_txn), "CLOSED_UNREVIEWED",
                              np.where(al["is_fraud"] & (rng.random(len(al)) < P_ANALYST_CATCH), "CONFIRMED_FRAUD", "CLEARED"))
    dec = al.drop_duplicates("txn_id").set_index("txn_id")["decision"]
    al["decision"] = al["txn_id"].map(dec)          # one review covers every alert on the transaction

    # ============================================================== reports (victim side) and freezes (investigations)
    victim = tx[tx["typology"].isin(["scam_payment", "ato_payment"]) & tx["status"].eq("SUCCESS")]
    inc_rep = {}
    for inc, grp in victim.groupby("incident_id"):
        typ = grp["typology"].iloc[0]
        p_rep, med = (P_REPORT_SCAM, SCAM_LAG_MEDIAN_DAYS) if typ == "scam_payment" else (P_REPORT_ATO, ATO_LAG_MEDIAN_DAYS)
        if rng.random() < p_rep:
            inc_rep[inc] = grp["ts"].max() + pd.Timedelta(days=float(rng.lognormal(np.log(med), 0.9)))
    # ATO accounts that never reported but were caught by a legacy-rule review
    caught = set(al.loc[al["decision"].eq("CONFIRMED_FRAUD"), "txn_id"])
    reps = []
    for _, r in victim.iterrows():
        if r["incident_id"] in inc_rep:
            rep_ts = inc_rep[r["incident_id"]]
            reps.append(dict(txn_ref=r["txn_id"], reported_ts=rep_ts, channel="CUSTOMER_COMPLAINT", account_id=r["account_id"]))
            if rng.random() < 0.25:
                reps.append(dict(txn_ref=r["txn_id"], reported_ts=rep_ts + pd.Timedelta(days=float(rng.uniform(1, 12))), channel="BANK_NOTIFICATION", account_id=r["account_id"]))
        elif r["txn_id"] in caught:
            reps.append(dict(txn_ref=r["txn_id"], reported_ts=r["ts"] + pd.Timedelta(hours=float(rng.uniform(2, 30))), channel="ANALYST_REVIEW", account_id=r["account_id"]))
    # disputes of genuine payments (rejected after investigation)
    gen = tx[tx["typology"].eq("genuine") & tx["status"].eq("SUCCESS") & tx["channel"].isin(["P2M", "P2P"])]
    fd = gen.sample(frac=P_FALSE_DISPUTE * 2.5, random_state=SEED)
    fd = fd[rng.random(len(fd)) < 0.4]
    for _, r in fd.iterrows():
        reps.append(dict(txn_ref=r["txn_id"], reported_ts=r["ts"] + pd.Timedelta(days=float(rng.lognormal(np.log(8), 0.8))), channel="CUSTOMER_COMPLAINT",
                         account_id=r["account_id"], false=True))
    rep = pd.DataFrame(reps)
    rep["false"] = rep.get("false", False)
    rep["false"] = rep["false"].fillna(False).astype(bool)
    rep = rep[rep["reported_ts"] < SNAPSHOT].copy()
    rep["outcome"] = np.where(rep["false"], "REJECTED", "CONFIRMED")
    recent = rep["reported_ts"] >= SNAPSHOT - pd.Timedelta(days=PENDING_DAYS)
    rep.loc[recent & (rng.random(len(rep)) < 0.7), "outcome"] = "PENDING"
    # some reports quote the reference of the reversal or carry a typo
    typo = rng.random(len(rep)) < 0.004
    rep.loc[typo, "txn_ref"] = rep.loc[typo, "txn_ref"].str.replace("T1", "T7", n=1)
    rep = rep.sort_values("reported_ts").reset_index(drop=True)
    rep["report_id"] = [f"FR{200000 + i}" for i in range(len(rep))]

    # freezes: a ring is frozen a few days after its Nth confirmed complaint
    tx_ring = tx.set_index("txn_id")["ring_id"]
    conf = rep[rep["outcome"].eq("CONFIRMED") & rep["channel"].eq("CUSTOMER_COMPLAINT")].drop_duplicates("txn_ref").copy()
    conf["ring_id"] = conf["txn_ref"].map(tx_ring)
    freezes = []
    for rid, grp in conf.dropna(subset=["ring_id"]).query("ring_id != ''").groupby("ring_id"):
        if len(grp) >= FREEZE_AFTER_REPORTS:
            fz = grp["reported_ts"].sort_values().iloc[FREEZE_AFTER_REPORTS - 1] + pd.Timedelta(days=float(rng.uniform(3, 10)))
            if fz < SNAPSHOT:
                for mb in mules_by_ring[rid]:
                    if rng.random() < 0.85:      # investigators miss some members
                        freezes.append(dict(account_id=mb["account_id"], action_ts=fz, action="FREEZE", reason="MULE_INVESTIGATION"))
    for v in rng.choice(n, 40, replace=False):   # freezes for other reasons
        freezes.append(dict(account_id=acc[v], action_ts=SNAPSHOT - pd.Timedelta(days=float(rng.uniform(1, 200))), action="FREEZE", reason=rng.choice(["KYC_EXPIRED", "COURT_ORDER", "CUSTOMER_REQUEST"])))
    fz = pd.DataFrame(freezes).sort_values("action_ts")
    # transactions after a freeze cannot happen: drop mule rows after their freeze
    fz_map = fz[fz["reason"].eq("MULE_INVESTIGATION")].set_index("account_id")["action_ts"]
    late = tx["account_id"].map(fz_map).lt(tx["ts"]) | tx["counterparty"].map(fz_map).lt(tx["ts"])
    late_ids = set(tx.loc[late, "txn_id"])
    tx = tx[~late].copy()
    al = al[~al["txn_id"].isin(late_ids)]
    rep = rep[~rep["txn_ref"].isin(late_ids)]

    # ============================================================== login events
    lg = []
    for i in np.flatnonzero(chg):
        t = pd.Timestamp(chg_day[i]) + pd.Timedelta(hours=float(rng.uniform(8, 22)))
        if t <= END:
            if rng.random() < 0.5:
                lg.append(dict(account_id=acc[i], ts=t - pd.Timedelta(minutes=float(rng.uniform(5, 300))), event="SIM_CHANGE", device_id=device2[i], is_fraud=False))
            lg.append(dict(account_id=acc[i], ts=t, event="NEW_DEVICE_LOGIN", device_id=device2[i], is_fraud=False))
    pr = rng.choice(n, int(n * 0.03), replace=False)
    for i in pr:
        t = START + pd.Timedelta(days=float(rng.uniform(0, days)))
        if pd.Timestamp(first[i]) <= t <= END:
            lg.append(dict(account_id=acc[i], ts=t, event="PASSWORD_RESET", device_id=device1[i], is_fraud=False))
    lg = pd.DataFrame(lg + logins).sort_values("ts").reset_index(drop=True)
    lg["ts"] = lg["ts"].dt.floor("s")
    lg["event_id"] = [f"L{3000000 + i}" for i in range(len(lg))]

    # ============================================================== reversals of merchant payments
    rv = tx[tx["channel"].eq("P2M") & tx["status"].eq("SUCCESS") & tx["typology"].isin(["genuine"])].sample(frac=P_REVERSAL, random_state=SEED + 1).copy()
    rv["rev_ts"] = rv["ts"] + pd.to_timedelta(rng.uniform(1, 5, len(rv)), "D")
    rv = rv[rv["rev_ts"] <= END + pd.Timedelta(hours=23)].copy()

    # ============================================================== ledger control totals (finance; excludes QA accounts, gross of reversals)
    live = tx[tx["status"].eq("SUCCESS") & ~tx["typology"].eq("internal_test")]
    ledger = live.assign(txn_date=live["ts"].dt.date).groupby(["txn_date", "channel"]).agg(success_count=("txn_id", "size"), gross_amount=("amount", "sum")).reset_index()
    ledger["gross_amount"] = ledger["gross_amount"].round(2)

    # ============================================================== write raw extracts with their problems
    out = tx.copy()
    out["source"] = np.where(out["channel"].isin(["P2P", "P2M"]), "UPI_SWITCH", "CORE_WALLET")
    sw = out["source"].eq("UPI_SWITCH")
    utc = out["ts"] - pd.Timedelta(minutes=330)
    out["event_time"] = np.where(sw & (out["ts"] < SWITCH_TZ_FIX), utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 np.where(sw, out["ts"].dt.strftime("%Y-%m-%dT%H:%M:%S+05:30"), out["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")))
    paise = sw & out["channel"].eq("P2M") & (out["ts"] >= PAISE_FROM) & (out["ts"] < PAISE_TO + pd.Timedelta(days=1))
    out["amount_raw"] = np.where(paise, (out["amount"] * 100).round(0), out["amount"]).astype(float)
    code = {"SUCCESS": ("00", "SUCCESS"), "FAILED": ("U16", "FAILED"), "FAILED_PIN": ("ZM", "FAILED")}
    fail_codes = rng.choice(["U16", "Z9", "U30"], len(out))
    out["status_raw"] = np.where(sw, np.where(out["status"].eq("SUCCESS"), "00", np.where(out["status"].eq("FAILED_PIN"), "ZM", fail_codes)),
                                 np.where(out["status"].eq("SUCCESS"), rng.choice(["SUCCESS", "Success", "S"], len(out), p=[0.9, 0.07, 0.03]), "FAILED"))
    out["txn_type"] = "PAYMENT"; out["ref_txn_id"] = ""
    out["ingested_at"] = (out["ts"] + pd.to_timedelta(rng.integers(5, 600, len(out)), "s")).dt.strftime("%Y-%m-%d %H:%M:%S")
    revrows = pd.DataFrame({"txn_id": ["RV" + t[1:] for t in rv["txn_id"]], "account_id": rv["account_id"], "channel": "P2M", "counterparty": rv["counterparty"],
                            "amount_raw": -rv["amount"], "device_raw": "", "source": "UPI_SWITCH", "status_raw": "00", "txn_type": "REVERSAL", "ref_txn_id": rv["txn_id"]})
    revrows["event_time"] = np.where(rv["rev_ts"] < SWITCH_TZ_FIX, (rv["rev_ts"] - pd.Timedelta(minutes=330)).dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     rv["rev_ts"].dt.strftime("%Y-%m-%dT%H:%M:%S+05:30"))
    revrows["ingested_at"] = (rv["rev_ts"] + pd.Timedelta(minutes=3)).dt.strftime("%Y-%m-%d %H:%M:%S")
    cols = ["txn_id", "event_time", "account_id", "channel", "counterparty", "amount_raw", "status_raw", "txn_type", "ref_txn_id", "device_raw", "source", "ingested_at"]
    raw_tx = pd.concat([out[cols], revrows[cols]], ignore_index=True)
    dup = raw_tx[raw_tx["source"].eq("UPI_SWITCH") & (rng.random(len(raw_tx)) < P_RETRY_DUP)].copy()
    dup["ingested_at"] = (pd.to_datetime(dup["ingested_at"]) + pd.to_timedelta(rng.integers(60, 7200, len(dup)), "s")).dt.strftime("%Y-%m-%d %H:%M:%S")
    raw_tx = pd.concat([raw_tx, dup]).sort_values(["ingested_at", "txn_id"], kind="stable").reset_index(drop=True)
    raw_tx = raw_tx.rename(columns={"amount_raw": "amount", "status_raw": "status", "device_raw": "device_id", "counterparty": "counterparty_id"})
    raw_tx.to_csv(RAW / "transactions.csv", index=False)

    # accounts
    ga = pd.DataFrame({"account_id": acc, "signup_ts": pd.to_datetime(signup_ts), "city": city, "address_hash": address, "phone": phone,
                       "kyc_level": rng.choice(["FULL", "MIN"], n, p=[0.7, 0.3])})
    ma = mule_df.rename(columns={"account_id": "account_id"})[["account_id", "signup_ts", "city", "address_hash"]].copy()
    ma["phone"] = phones[n:n + len(ma)]; ma["kyc_level"] = rng.choice(["FULL", "MIN"], len(ma), p=[0.25, 0.75])
    ta = pd.DataFrame({"account_id": test_ids, "signup_ts": pd.Timestamp("2023-01-02 10:00"), "city": "Hyderabad", "address_hash": "0" * 12,
                       "phone": 9_999_999_999, "kyc_level": "INTERNAL"})
    accounts = pd.concat([ga, ma, ta], ignore_index=True)
    ph = accounts["phone"].astype(str)
    fmt = rng.choice(4, len(accounts), p=[0.55, 0.2, 0.15, 0.1])
    accounts["phone"] = np.select([fmt == 0, fmt == 1, fmt == 2], [ph.values, ("+91 " + ph).values, ("0" + ph).values], ("91-" + ph.str[:5] + "-" + ph.str[5:]).values)
    bad = rng.random(len(accounts)) < 0.002
    accounts.loc[bad, "phone"] = accounts.loc[bad, "phone"].str[:-3]
    accounts["kyc_level"] = np.where(rng.random(len(accounts)) < 0.05, accounts["kyc_level"].str.lower(), accounts["kyc_level"])
    accounts["signup_ts"] = accounts["signup_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    accounts = accounts.sample(frac=1, random_state=SEED).reset_index(drop=True)
    accounts.to_csv(RAW / "accounts.csv", index=False)

    lgo = lg.copy()
    lgo["event_time"] = (lgo["ts"] - pd.Timedelta(minutes=330)).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    lgo = pd.concat([lgo, lgo.sample(frac=0.01, random_state=SEED)]).sort_values("event_time", kind="stable")
    lgo[["event_id", "event_time", "account_id", "event", "device_id"]].to_csv(RAW / "login_events.csv", index=False)
    merchants.to_csv(RAW / "merchants.csv", index=False)
    rep["reported_ts"] = rep["reported_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    rep[["report_id", "txn_ref", "account_id", "reported_ts", "channel", "outcome"]].to_csv(RAW / "fraud_reports.csv", index=False)
    fz = fz[fz["action_ts"] < SNAPSHOT].copy(); fz["action_ts"] = fz["action_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    fz.to_csv(RAW / "account_actions.csv", index=False)
    al["alert_ts"] = al["alert_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    al[["alert_id", "txn_id", "rule_code", "alert_ts", "decision"]].to_csv(RAW / "rule_alerts.csv", index=False)
    ledger.to_csv(RAW / "ledger_daily.csv", index=False)

    # ============================================================== answer key
    tx[["txn_id", "is_fraud", "typology", "ring_id", "incident_id", "device_id"]].rename(columns={"device_id": "true_device_id"}).to_csv(TRUTH / "txn_truth.csv", index=False)
    roles = pd.DataFrame({"account_id": acc, "role": "genuine", "ring_id": ""})
    roles.loc[roles["account_id"].isin(acc[ato_victims]), "role"] = "ato_victim"
    sv = set(tx.loc[tx["typology"].eq("scam_payment"), "account_id"])
    roles.loc[roles["account_id"].isin(sv) & roles["role"].eq("genuine"), "role"] = "scam_victim"
    roles = pd.concat([roles, pd.DataFrame({"account_id": mule_df["account_id"], "role": "mule", "ring_id": mule_df["ring_id"]}),
                       pd.DataFrame({"account_id": test_ids, "role": "internal_test", "ring_id": ""})])
    roles.to_csv(TRUTH / "account_truth.csv", index=False)
    pd.DataFrame(ring_rows).to_csv(TRUTH / "rings.csv", index=False)
    pd.DataFrame({"device_id": crew}).to_csv(TRUTH / "ato_crew_devices.csv", index=False)

    print(f"transactions  {len(raw_tx):>9,} raw rows ({len(tx):,} real, {len(dup):,} retries, {len(revrows):,} reversals)")
    print(f"accounts      {len(accounts):>9,} ({n:,} customers, {len(mule_df):,} mules in {N_RINGS} rings, {N_TEST} QA)")
    print(f"fraud txns    {int(tx['is_fraud'].sum()):>9,} ({tx.loc[tx['is_fraud'], 'typology'].value_counts().to_dict()})")
    print(f"reports       {len(rep):>9,}   freezes {len(fz):,}   alerts {len(al):,}   logins {len(lgo):,}")


if __name__ == "__main__":
    main()
