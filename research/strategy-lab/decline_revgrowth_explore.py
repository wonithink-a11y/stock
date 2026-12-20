#!/usr/bin/env python
"""쇠퇴 종목 안 매출 성장 순위 — E 탐색 (사전등록 findings/decline-revgrowth-explore-prereg-2026-12.md, f37e2feb).

쇠퇴 = PIT 최신 연간 매출 전년비 g0 < 0 ∧ 직전 해 g1 < 0 (PBR 조건 없음).
C1 = 월별 Spearman(g0, 다음 달 수익률) 평균, 단측 t.
C2 = 쇠퇴 안 g0 상위 5분위 등가중 − 쇠퇴 등가중, 33.5bp 매월 전액 차감, 단측 t.
판정 표본 신호일 2024-01 ~ 2026-07, 누적 K = 2 + trials count kr, BH 10%.
기록 전용: 2016~2023 · 시기 세 칸 · KOSPI/KOSDAQ · 반도체 제외 · 반등/비반등 · 놀이터 정의 · 하위 5분위 · 5월 신호 IC.

  python research/strategy-lab/decline_revgrowth_explore.py            # 실행(약 15분), 결과 json 저장
  python research/strategy-lab/decline_revgrowth_explore.py --selftest # 합성 자료로 계산부만 점검
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "research", "sandbox"))

JUDGE_START, JUDGE_END = "2024-01-01", "2026-08-01"   # 신호일 2024-01 ~ 2026-07
SEEN_END = "2024-01-01"
COST_BP = 33.5
MIN_NAMES, MIN_MONTHS = 30, 24
N_CELLS = 2
OUT = os.path.join(HERE, "findings", "decline-revgrowth-explore-results-2026-12.json")


def one_sided(x):
    """평균 > 0 단측 t·p. 표본 < 3 이면 None."""
    x = np.asarray(x, dtype=float)
    if len(x) < 3 or x.std(ddof=1) == 0:
        return None, None
    t = x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))
    return float(t), float(stats.t.sf(t, len(x) - 1))


def boot_ci(x, n=2000, seed=0):
    x = np.asarray(x, dtype=float)
    if len(x) < 3:
        return None
    rng = np.random.default_rng(seed)
    m = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return [float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))]


def monthly(dec):
    """dec: date, g0, fwd1m, ticker. 월별 IC·상위−전체·하위−전체·상위 교체율. 종목 < MIN_NAMES 달은 뺀다."""
    out, prev_top = [], None
    for d, g in dec.groupby("date", sort=True):
        if len(g) < MIN_NAMES or g["g0"].nunique() < 2:
            continue
        q = pd.qcut(g["g0"].rank(method="first"), 5, labels=False)
        top = g[q == 4]
        ew = g["fwd1m"].mean()
        tset = set(top["ticker"])
        turn = None if prev_top is None else 1 - len(tset & prev_top) / len(tset)
        prev_top = tset
        out.append({"date": d, "n": len(g),
                    "ic": float(stats.spearmanr(g["g0"], g["fwd1m"]).statistic),
                    "topEx": float(top["fwd1m"].mean() - ew),
                    "botEx": float(g[q == 0]["fwd1m"].mean() - ew),
                    "turnover": turn})
    return pd.DataFrame(out)


def summarize(m):
    if len(m) == 0:
        return {"months": 0}
    ic_t, ic_p = one_sided(m["ic"])
    top_bp = m["topEx"] * 1e4
    net = top_bp - COST_BP
    t_t, t_p = one_sided(net)
    return {"months": int(len(m)), "namesAvg": round(float(m["n"].mean()), 1),
            "C1": {"icMean": round(float(m["ic"].mean()), 4), "t": ic_t, "p": ic_p},
            "C2": {"grossBp": round(float(top_bp.mean()), 1), "grossCI95": boot_ci(top_bp),
                   "netBp": round(float(net.mean()), 1), "t": t_t, "p": t_p,
                   "breakevenBp": round(float(top_bp.mean()), 1),
                   "turnover": round(float(m["turnover"].dropna().mean()), 3) if m["turnover"].notna().any() else None},
            "bottomMinusEwBp": round(float(m["botEx"].mean() * 1e4), 1),
            "trusted": len(m) >= MIN_MONTHS}


def add_growth(base, REV):
    from type_criteria_ic import growth
    base["g0"] = [growth(REV, t, d, 0) for t, d in zip(base["ticker"], base["date"])]
    base["g1"] = [growth(REV, t, d, 1) for t, d in zip(base["ticker"], base["date"])]
    base["g0"] = pd.to_numeric(base["g0"], errors="coerce")
    base["g1"] = pd.to_numeric(base["g1"], errors="coerce")
    return base


def semi_set():
    import factor_discovery_kr as fd
    themes = json.load(open(os.path.join(REPO, "config", "themeTree.json"), encoding="utf-8"))["themes"]
    s = {x["t"] for g in themes["AI·반도체"].values() for x in g}
    with open(fd.A1A_PATH, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("sector") == "반도체 제조업":
                s.add(r["ticker"])
    return s


def run():
    import factor_discovery_kr as fd
    from trials import bh_with_prior, count
    base, REV, NI, EQ = fd.main(return_base=True)
    base = add_growth(base, REV)
    decl = base[(base["g0"] < 0) & (base["g1"] < 0)].dropna(subset=["g0", "fwd1m"])

    judge = decl[(decl["date"] >= JUDGE_START) & (decl["date"] < JUDGE_END)]
    mj = monthly(judge)
    sj = summarize(mj)

    prior = count("kr")
    res = {"verdict": None, "prereg": "f37e2feb", "priorK": prior, "judge": sj}
    if not sj.get("trusted"):
        res["verdict"] = "INCONCLUSIVE"
        res["note"] = f"판정 달 {sj.get('months')} < {MIN_MONTHS}"
    else:
        pv = [sj["C1"]["p"] if sj["C1"]["p"] is not None else 1.0,
              sj["C2"]["p"] if sj["C2"]["p"] is not None else 1.0]
        adj, ok, m = bh_with_prior(pv, prior=prior)
        ok[1] = ok[1] and sj["C2"]["netBp"] > 0
        res["bh"] = {"family": m, "adjP": {"C1": adj[0], "C2": adj[1]}, "pass": {"C1": ok[0], "C2": ok[1]}}
        res["verdict"] = "EXPLORE_PASS" if any(ok) else "REJECT"

    # ---- 기록 전용 ----
    rec = {}
    rec["seen_2016_2023"] = summarize(monthly(decl[decl["date"] < SEEN_END]))
    for name, lo, hi in [("2016~23", "2016-01-01", "2024-01-01"), ("2024", "2024-01-01", "2025-01-01"),
                         ("2025~", "2025-01-01", JUDGE_END)]:
        rec[f"period_{name}"] = summarize(monthly(decl[(decl["date"] >= lo) & (decl["date"] < hi)]))
    for mk in ["KOSPI", "KOSDAQ"]:
        rec[f"judge_{mk}"] = summarize(monthly(judge[judge["market"] == mk]))
    semis = semi_set()
    rec["judge_exSemis"] = summarize(monthly(judge[~judge["ticker"].isin(semis)]))
    rec["judge_rebound_vs_not_bp"] = round(float(
        (judge[judge["g0"] > 0].groupby("date")["fwd1m"].mean()
         - judge[judge["g0"] <= 0].groupby("date")["fwd1m"].mean()).mean() * 1e4), 1) \
        if (judge["g0"] > 0).any() else None
    pbr_rank = base.groupby("date")["pbr"].rank(pct=True)
    sand = base[(((base["g0"] < 0) & (base["g1"] < 0)) | (pbr_rank <= 0.2))].dropna(subset=["g0", "fwd1m"])
    rec["judge_sandboxDef"] = summarize(monthly(sand[(sand["date"] >= JUDGE_START) & (sand["date"] < JUDGE_END)]))
    may = mj[mj["date"].str[5:7] == "05"] if len(mj) else mj
    rec["judge_mayOnlyIC"] = {"years": int(len(may)), "ics": may["ic"].round(4).tolist() if len(may) else []}
    rec["judge_monthlyNames"] = mj[["date", "n"]].to_dict("records") if len(mj) else []
    res["recordOnly"] = rec

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({"verdict": res["verdict"], "judge": sj, "bh": res.get("bh")}, ensure_ascii=False, indent=1))
    print("saved", OUT)


def selftest():
    rng = np.random.default_rng(1)
    rows = []
    for mi, d in enumerate(pd.date_range("2024-01-01", periods=30, freq="MS").strftime("%Y-%m-%d")):
        for i in range(60):
            g0 = rng.normal()
            rows.append({"date": d, "ticker": f"T{i:03d}", "g0": g0, "fwd1m": 0.01 * g0 + rng.normal(0, 0.01)})
    m = monthly(pd.DataFrame(rows))
    s = summarize(m)
    assert s["months"] == 30 and s["trusted"]
    assert s["C1"]["icMean"] > 0.3 and s["C1"]["p"] < 1e-6
    assert s["C2"]["grossBp"] > 0 and s["bottomMinusEwBp"] < 0
    assert abs(s["C2"]["netBp"] - (s["C2"]["grossBp"] - COST_BP)) < 0.11
    thin = monthly(pd.DataFrame(rows[:20]))          # 한 달 20종목 < MIN_NAMES → 제외
    assert len(thin) == 0 and summarize(thin) == {"months": 0}
    assert one_sided([1.0, 1.0]) == (None, None)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
