#!/usr/bin/env python
"""성장기업 후보 세 가지 — E 탐색 (사전등록 findings/growth-candidates-explore-prereg-2026-12.md, 9fd54675).

무리 Y = 상장 5년 이내 ∧ 매출 > 0 · H = 매출 전년비 ≥ 30% ∧ 매출 > 0 (정의는 research/sandbox/growth_finder_kr.py 그대로).
G1 Y 안 40규칙 IC · G2 H 안 저PSR IC · G3 H 안 저PSR 상위 20% − H net · G4 H 안 흑자 전환 − H 나머지 net (33.5bp × 실제 교체율).
판정 신호일 2024-01 ~ 2026-07, 누적 K = 4 + trials count kr, BH 10%.

  python research/strategy-lab/growth_candidates_explore.py            # 실행(약 15분)
  python research/strategy-lab/growth_candidates_explore.py --selftest
"""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sandbox"))
from decline_revgrowth_explore import one_sided, semi_set  # noqa: E402
from run_decline_revgrowth_forward import nw_t  # noqa: E402

JUDGE_START, JUDGE_END, SEEN_END = "2024-01-01", "2026-08-01", "2024-01-01"
COST_BP = 33.5
MIN_NAMES, MIN_FLAG, MIN_MONTHS = 30, 5, 18
OUT = os.path.join(HERE, "findings", "growth-candidates-explore-results-2026-12.json")
CELLS = ["G1", "G2", "G3", "G4"]


def features(base, REV, NI, EQ, lst):
    import factor_discovery_kr as fd
    from type_criteria_ic import growth
    g0, ni, nip, rv, eq = [], [], [], [], []
    for t, d in zip(base["ticker"], base["date"]):
        g0.append(growth(REV, t, d, 0))
        n = fd.select_as_of(NI.get(t, []), d)
        ni.append(n[2] if n else None)
        p = fd.select_fiscal_year(NI.get(t, []), n[1] - 1, d) if n else None
        nip.append(p[2] if p else None)
        r = fd.select_as_of(REV.get(t, []), d)
        rv.append(r[2] if r else None)
        e = fd.select_as_of(EQ.get(t, []), d)
        eq.append(e[2] if e else None)
    num = lambda v: pd.to_numeric(pd.Series(v, index=base.index), errors="coerce")  # noqa: E731
    b = base.copy()
    b["g0"], b["ni"], b["ni_prev"], b["rev"] = num(g0), num(ni), num(nip), num(rv)
    eq_s = num(eq)
    b["lowpsr"] = -(b["pbr"] * eq_s / b["rev"]).where((eq_s > 0) & (b["rev"] > 0))
    b["rule40"] = b["g0"] * 100 + b["op_margin"] * 100
    age = (pd.to_datetime(b["date"]) - pd.to_datetime(b["ticker"].map(lst))).dt.days
    b["Y"] = age.notna() & (age <= 5 * 365) & (b["rev"] > 0)
    b["H"] = (b["g0"] >= 0.30) & (b["rev"] > 0)
    b["turn"] = ((b["ni"] > 0) & (b["ni_prev"] <= 0)).where(b["ni"].notna() & b["ni_prev"].notna())
    return b


def monthly_rank(df, col):
    """월별 IC · 상위 20% − 무리 · 하위 20% − 무리 · 상위 교체율."""
    out, prev = [], None
    for d, g in df.groupby("date", sort=True):
        g = g.dropna(subset=[col, "fwd1m"])
        if len(g) < MIN_NAMES or g[col].nunique() < 2:
            continue
        r = g[col].rank(pct=True)
        top = g[r > 0.8]
        tset = set(top["ticker"])
        turn = 0.0 if prev is None else len(tset - prev) / max(len(tset), 1)
        prev = tset
        ew = g["fwd1m"].mean()
        out.append({"date": d, "n": len(g), "ic": float(g[col].rank().corr(g["fwd1m"].rank())),
                    "top": float(top["fwd1m"].mean() - ew), "bot": float(g[r <= 0.2]["fwd1m"].mean() - ew), "turn": turn})
    return pd.DataFrame(out)


def monthly_flag(df, flag):
    out, prev = [], None
    for d, g in df.groupby("date", sort=True):
        g = g.dropna(subset=[flag, "fwd1m"])
        f = g[flag].astype(bool)
        if f.sum() < MIN_FLAG or (~f).sum() < MIN_FLAG:
            continue
        tset = set(g.loc[f, "ticker"])
        turn = 0.0 if prev is None else len(tset - prev) / len(tset)
        prev = tset
        out.append({"date": d, "n": int(f.sum()), "diff": float(g.loc[f, "fwd1m"].mean() - g.loc[~f, "fwd1m"].mean()), "turn": turn})
    return pd.DataFrame(out)


def s_ic(m):
    if len(m) == 0:
        return {"months": 0}
    t, p = one_sided(m["ic"])
    return {"months": int(len(m)), "namesAvg": round(float(m["n"].mean()), 1), "mean": round(float(m["ic"].mean()), 4),
            "t": t, "p": p, "nw_t": nw_t(m["ic"].to_numpy(), 3)[0], "trusted": len(m) >= MIN_MONTHS}


def s_net(m, col):
    if len(m) == 0:
        return {"months": 0}
    g = m[col] * 1e4
    cost = m["turn"] * COST_BP
    net = g - cost
    t, p = one_sided(net)
    tr = float(m["turn"].iloc[1:].mean()) if len(m) > 1 else float("nan")
    return {"months": int(len(m)), "namesAvg": round(float(m["n"].mean()), 1), "grossBp": round(float(g.mean()), 1),
            "costBp": round(float(cost.mean()), 1), "netBp": round(float(net.mean()), 1), "t": t, "p": p,
            "turnover": round(tr, 3), "breakevenBp": round(float(g.mean() / tr), 1) if tr > 0 else None,
            "nw_t": nw_t(net.to_numpy(), 3)[0], "trusted": len(m) >= MIN_MONTHS}


def cells(b):
    Y, H = b[b["Y"]], b[b["H"]]
    m_y40, m_hpsr, m_turn = monthly_rank(Y, "rule40"), monthly_rank(H, "lowpsr"), monthly_flag(H, "turn")
    res = {"G1": s_ic(m_y40), "G2": s_ic(m_hpsr), "G3": s_net(m_hpsr, "top"), "G4": s_net(m_turn, "diff")}
    res["G3"]["bottomMinusHBp"] = round(float(m_hpsr["bot"].mean() * 1e4), 1) if len(m_hpsr) else None
    res["G1"]["top20MinusYBp"] = round(float(m_y40["top"].mean() * 1e4), 1) if len(m_y40) else None
    res["G1"]["bottom20MinusYBp"] = round(float(m_y40["bot"].mean() * 1e4), 1) if len(m_y40) else None
    return res


def run():
    import factor_discovery_kr as fd
    from trials import bh_with_prior, count
    from type_criteria_ic import listing_dates
    base, REV, NI, EQ = fd.main(return_base=True)
    b = features(base, REV, NI, EQ, listing_dates())
    J = b[(b["date"] >= JUDGE_START) & (b["date"] < JUDGE_END)]
    sj = cells(J)
    prior = count("kr")
    res = {"prereg": "9fd54675", "priorK": prior, "judge": sj}
    trusted = [sj[c].get("trusted", False) for c in CELLS]
    pv = [sj[c]["p"] if trusted[i] and sj[c].get("p") is not None else 1.0 for i, c in enumerate(CELLS)]
    adj, ok, m = bh_with_prior(pv, prior=prior)
    ok = [bool(o and trusted[i]) for i, o in enumerate(ok)]
    ok[2] = ok[2] and sj["G3"]["netBp"] > 0
    ok[3] = ok[3] and sj["G4"]["netBp"] > 0
    res["untrusted"] = [c for i, c in enumerate(CELLS) if not trusted[i]]
    res["bh"] = {"family": m, "adjP": dict(zip(CELLS, adj)), "pass": dict(zip(CELLS, ok))}
    res["verdict"] = "EXPLORE_PASS" if any(ok) else ("INCONCLUSIVE" if not any(trusted) else "REJECT")

    rec = {}
    rng = lambda lo, hi, d=b: d[(d["date"] >= lo) & (d["date"] < hi)]  # noqa: E731
    rec["seen_2016_2023"] = cells(rng("2016-01-01", SEEN_END))
    rec["period_2024"] = cells(rng("2024-01-01", "2025-01-01"))
    rec["period_2025~"] = cells(rng("2025-01-01", JUDGE_END))
    for mk in ["KOSPI", "KOSDAQ"]:
        rec[f"judge_{mk}"] = cells(J[J["market"] == mk])
    rec["judge_exSemis"] = cells(J[~J["ticker"].isin(semi_set())])
    rec["judge_cross_Y_lowpsr"] = s_ic(monthly_rank(J[J["Y"]], "lowpsr"))
    rec["judge_cross_H_rule40"] = s_ic(monthly_rank(J[J["H"]], "rule40"))
    rec["judge_avg_sizes"] = {"Y": round(float(J[J["Y"]].groupby("date").size().mean()), 1),
                              "H": round(float(J[J["H"]].groupby("date").size().mean()), 1),
                              "turn_in_H": round(float(J[J["H"]].groupby("date")["turn"].sum().mean()), 1)}
    res["recordOnly"] = rec
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: res[k] for k in ("verdict", "bh", "judge", "untrusted")}, ensure_ascii=False, indent=1, default=str))
    print("saved", OUT)


def selftest():
    rng = np.random.default_rng(5)
    rows = []
    for d in pd.date_range("2024-01-01", periods=24, freq="MS").strftime("%Y-%m-%d"):
        for i in range(120):
            a, z = rng.normal(size=2)
            rows.append({"date": d, "ticker": f"T{i:03d}", "Y": i < 60, "H": i >= 40, "rule40": a, "lowpsr": a,
                         "turn": float(i % 10 == 0), "fwd1m": 0.01 * a + 0.005 * (i % 10 == 0) + rng.normal(0, 0.01)})
    b = pd.DataFrame(rows)
    r = cells(b)
    assert r["G1"]["months"] == 24 and r["G1"]["mean"] > 0.3 and r["G1"]["p"] < 0.01
    assert r["G2"]["mean"] > 0.3 and r["G3"]["grossBp"] > 0 and r["G3"]["costBp"] > 0
    assert abs(r["G3"]["netBp"] - (r["G3"]["grossBp"] - r["G3"]["costBp"])) < 0.11
    assert r["G4"]["months"] == 24 and r["G4"]["grossBp"] > 0 and r["G4"]["turnover"] == 0.0
    m = monthly_rank(b[b["H"]], "lowpsr")
    assert m["turn"].iloc[0] == 0.0 and 0 < m["turn"].iloc[1:].mean() <= 1
    thin = b[b["ticker"] < "T020"]
    assert len(monthly_rank(thin, "rule40")) == 0 and len(monthly_flag(thin[thin["H"]], "turn")) == 0
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
