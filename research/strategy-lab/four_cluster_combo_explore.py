#!/usr/bin/env python
"""네 무리 대표 순위평균 — E 탐색 (사전등록 findings/four-cluster-combo-explore-prereg-2026-12.md, aef54c05).

C4 = 저PSR · ROE지속성 · 저변동60 · 1개월반전 날짜별 백분위 순위의 평균(4개 중 3개 이상), V = 저PSR 순위. 같은 행 집합.
K1 C4 IC · K2 C4 상위 5분위 − 모집단 net(33.5bp × 실제 교체율) · K3 IC(C4−V) · K4 상위 5분위 초과(C4−V) gross.
판정 신호일 2024-01 ~ 2026-07, 누적 K = 4 + trials count kr, BH 10%.

  python research/strategy-lab/four_cluster_combo_explore.py            # 실행(약 15분)
  python research/strategy-lab/four_cluster_combo_explore.py --selftest
"""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from decline_revgrowth_explore import boot_ci, one_sided, semi_set  # noqa: E402
from run_decline_revgrowth_forward import nw_t  # noqa: E402

JUDGE_START, JUDGE_END, SEEN_END = "2024-01-01", "2026-08-01", "2024-01-01"
COST_BP = 33.5
MIN_ROWS, MIN_MONTHS, MIN_SIG = 100, 24, 3
SIGNALS = {"psr": -1, "roe_consistency": 1, "rv60_pct": -1, "rev1m": -1}   # 좋은 쪽 = +
OUT = os.path.join(HERE, "findings", "four-cluster-combo-explore-results-2026-12.json")


def add_psr(base, REV, EQ):
    import factor_discovery_kr as fd
    pick = lambda m, t, d: (fd.select_as_of(m.get(t, []), d) or (None, None, np.nan))[2]
    eq = pd.to_numeric(pd.Series([pick(EQ, t, d) for t, d in zip(base["ticker"], base["date"])], index=base.index))
    rv = pd.to_numeric(pd.Series([pick(REV, t, d) for t, d in zip(base["ticker"], base["date"])], index=base.index))
    base["psr"] = (base["pbr"] * eq / rv).where((eq > 0) & (rv > 0))
    return base


def scores(df, signals=SIGNALS, min_sig=MIN_SIG):
    """날짜별 백분위 순위(좋은 쪽 높게)의 평균. 있는 신호 < min_sig 면 NaN."""
    R = pd.DataFrame({c: (df[c] * s).groupby(df["date"]).rank(pct=True, method="average") for c, s in signals.items()})
    return R.mean(axis=1).where(R.notna().sum(axis=1) >= min_sig)


def monthly(df, col):
    """df: date, ticker, fwd1m, col. 월별 IC · 상위 5분위 초과 · 하위 초과 · 교체율 · 상위 20 초과."""
    out, prev = [], None
    for d, g in df.groupby("date", sort=True):
        g = g.dropna(subset=[col])
        if len(g) < MIN_ROWS:
            continue
        q = pd.qcut(g[col].rank(method="first"), 5, labels=False)
        top = g[q == 4]
        tset = set(top["ticker"])
        turn = 0.0 if prev is None else len(tset - prev) / len(tset)
        prev = tset
        ew = g["fwd1m"].mean()
        out.append({"date": d, "n": len(g), "ic": float(g[col].rank().corr(g["fwd1m"].rank())),
                    "top": float(top["fwd1m"].mean() - ew), "bot": float(g[q == 0]["fwd1m"].mean() - ew),
                    "top20": float(g.nlargest(20, col)["fwd1m"].mean() - ew), "turn": turn})
    return pd.DataFrame(out)


def summarize(mc, mv=None):
    if len(mc) == 0:
        return {"months": 0}
    top_bp, cost = mc["top"] * 1e4, mc["turn"] * COST_BP
    net = top_bp - cost
    s = {"months": int(len(mc)), "namesAvg": round(float(mc["n"].mean()), 1), "trusted": len(mc) >= MIN_MONTHS,
         "K1_ic": {"mean": round(float(mc["ic"].mean()), 4), "t": one_sided(mc["ic"])[0], "p": one_sided(mc["ic"])[1],
                   "nw_t": nw_t(mc["ic"].to_numpy(), 3)[0]},
         "K2_topNet": {"grossBp": round(float(top_bp.mean()), 1), "grossCI95": boot_ci(top_bp), "costBp": round(float(cost.mean()), 1),
                       "netBp": round(float(net.mean()), 1), "t": one_sided(net)[0], "p": one_sided(net)[1],
                       "turnover": round(float(mc["turn"].iloc[1:].mean()), 3) if len(mc) > 1 else None,
                       "breakevenBp": round(float(top_bp.mean() / mc["turn"].iloc[1:].mean()), 1) if len(mc) > 1 and mc["turn"].iloc[1:].mean() > 0 else None},
         "bottomMinusEwBp": round(float(mc["bot"].mean() * 1e4), 1), "top20MinusEwBp": round(float(mc["top20"].mean() * 1e4), 1)}
    if mv is not None and len(mv):
        j = mc.merge(mv, on="date", suffixes=("", "_v"))
        dic, dtop = j["ic"] - j["ic_v"], (j["top"] - j["top_v"]) * 1e4
        s["K3_dIC"] = {"mean": round(float(dic.mean()), 4), "t": one_sided(dic)[0], "p": one_sided(dic)[1], "months": int(len(j))}
        s["K4_dTop"] = {"meanBp": round(float(dtop.mean()), 1), "t": one_sided(dtop)[0], "p": one_sided(dtop)[1]}
        s["V_ic"] = round(float(j["ic_v"].mean()), 4)
        s["V_topBp"] = round(float(j["top_v"].mean() * 1e4), 1)
    return s


def evaluate(df):
    df = df.copy()
    df["C4"] = scores(df)
    df["V"] = df.groupby("date")["psr"].rank(pct=True, ascending=False)     # 저PSR = 높은 순위
    common = df.dropna(subset=["C4", "V", "fwd1m"])
    return common, summarize(monthly(common, "C4"), monthly(common, "V"))


def run():
    import factor_discovery_kr as fd
    from trials import bh_with_prior, count
    base, REV, NI, EQ = fd.main(return_base=True)
    base = add_psr(base, REV, EQ)
    common, _ = evaluate(base)
    J = common[(common["date"] >= JUDGE_START) & (common["date"] < JUDGE_END)]
    sj = summarize(monthly(J, "C4"), monthly(J, "V"))
    prior = count("kr")
    res = {"prereg": "aef54c05", "priorK": prior, "judge": sj}
    if not sj.get("trusted"):
        res["verdict"] = "INCONCLUSIVE"
    else:
        pv = [x if x is not None else 1.0 for x in (sj["K1_ic"]["p"], sj["K2_topNet"]["p"], sj["K3_dIC"]["p"], sj["K4_dTop"]["p"])]
        adj, ok, m = bh_with_prior(pv, prior=prior)
        ok[1] = ok[1] and sj["K2_topNet"]["netBp"] > 0
        res["bh"] = {"family": m, "adjP": dict(zip(["K1", "K2", "K3", "K4"], adj)), "pass": dict(zip(["K1", "K2", "K3", "K4"], ok))}
        res["verdict"] = "EXPLORE_PASS" if any(ok) else "REJECT"
        res["betterThanValue"] = bool(ok[2] or ok[3])

    rec = {}
    rng = lambda lo, hi, d=common: d[(d["date"] >= lo) & (d["date"] < hi)]
    rec["seen_2016_2023"] = summarize(monthly(rng("2016-01-01", SEEN_END), "C4"), monthly(rng("2016-01-01", SEEN_END), "V"))
    for nm, lo, hi in [("2024", "2024-01-01", "2025-01-01"), ("2025~", "2025-01-01", JUDGE_END)]:
        rec[f"period_{nm}"] = summarize(monthly(rng(lo, hi), "C4"), monthly(rng(lo, hi), "V"))
    for mk in ["KOSPI", "KOSDAQ"]:
        x = J[J["market"] == mk]
        rec[f"judge_{mk}"] = summarize(monthly(x, "C4"), monthly(x, "V"))
    semis = semi_set()
    x = J[~J["ticker"].isin(semis)]
    rec["judge_exSemis"] = summarize(monthly(x, "C4"), monthly(x, "V"))
    variants = {"psr+roec": {"psr": -1, "roe_consistency": 1}, "psr+rev1m": {"psr": -1, "rev1m": -1},
                "3신호(반전 제외)": {"psr": -1, "roe_consistency": 1, "rv60_pct": -1}}
    for nm, sig in variants.items():
        y = J.copy()
        y["S"] = scores(y, sig, min_sig=len(sig))
        rec[f"judge_variant_{nm}"] = summarize(monthly(y.dropna(subset=["S"]), "S"))
    res["recordOnly"] = rec
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({"verdict": res["verdict"], "bh": res.get("bh")}, ensure_ascii=False, indent=1))
    print("saved", OUT)


def selftest():
    rng = np.random.default_rng(3)
    rows = []
    for d in pd.date_range("2024-01-01", periods=30, freq="MS").strftime("%Y-%m-%d"):
        for i in range(150):
            a, b, v, r = rng.normal(size=4)                                   # 네 신호가 각각 독립 정보
            rows.append({"date": d, "ticker": f"T{i:03d}", "psr": np.exp(-a), "roe_consistency": b,
                         "rv60_pct": -v, "rev1m": -r,
                         "fwd1m": 0.01 * (a + b + v + r) + rng.normal(0, 0.01)})
    df = pd.DataFrame(rows)
    df.loc[df.index[:5], ["roe_consistency", "rv60_pct"]] = np.nan          # 신호 2개뿐 → C4 결측
    sc = scores(df)
    assert sc.iloc[:5].isna().all() and sc.iloc[5:].notna().all()
    common, s = evaluate(df)
    assert len(common) == len(df) - 5 and s["trusted"] and s["months"] == 30
    assert s["K1_ic"]["mean"] > s["V_ic"] > 0, "네 독립 정보를 합친 C4 가 PSR 단독보다 IC 가 커야 한다"
    assert s["K3_dIC"]["p"] < 0.01 and s["K2_topNet"]["costBp"] > 0
    assert abs(s["K2_topNet"]["netBp"] - (s["K2_topNet"]["grossBp"] - s["K2_topNet"]["costBp"])) < 0.11
    m = monthly(common, "C4")
    assert m["turn"].iloc[0] == 0.0 and 0 < m["turn"].iloc[1:].mean() <= 1
    thin = df[df["ticker"] < "T050"]                                          # 50행 < MIN_ROWS
    assert len(monthly(thin, "psr")) == 0
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
