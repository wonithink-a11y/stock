#!/usr/bin/env python
"""놀이터(S) — 신호끼리 횡단면 상관 지도 (2026-12-20). 판정 아님, 수익률을 보지 않는다(검정 칸 0).

목적: type-criteria-ic-2026-12 에서 여섯 유형 모두 같은 부호였던 신호들이 서로 얼마나 겹치는지 잰다.
겹침이 낮고 방향이 같은 쌍만 나중에 순위평균 조합 후보(E 사전등록)로 올린다.

신호(좋은 쪽이 +가 되게 부호를 맞춘다): 저PBR · 이익수익률 · 저PSR · ROE 지속성 · ROE · 저변동(60일) · 저거래대금 ·
저회전율 · 1개월 반전(−rev1m) · 3개월 반전(−mom3m) · 매출 성장.
표본: 신호일 2016-01~2023-11, 거래대금 1억 이상(factor_discovery_kr 관례). 월별 Spearman 상관 → 월 평균.
실행: python research/sandbox/signal_corr_map.py  (약 15분)
"""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "strategy-lab"))
sys.path.insert(0, HERE)
import factor_discovery_kr as fd  # noqa: E402
from type_criteria_ic import growth  # noqa: E402

END = "2023-12-01"
MIN_NAMES = 30
SIG = {  # 이름: (열, 부호)
    "저PBR": ("pbr", -1), "이익수익률": ("earnings_yield", 1), "저PSR": ("psr", -1),
    "ROE지속성": ("roe_consistency", 1), "ROE": ("roe", 1), "저변동60": ("rv60_pct", -1),
    "저거래대금": ("dv20_log", -1), "저회전율": ("turnover_ratio_pct", -1),
    "1개월반전": ("rev1m", -1), "3개월반전": ("mom3m", -1), "매출성장": ("rev_growth", 1),
}


def main():
    base, REV, NI, EQ = fd.main(return_base=True)
    base = base[base["date"] < END].copy()
    eq = [(fd.select_as_of(EQ.get(t, []), d) or (None, None, np.nan))[2] for t, d in zip(base["ticker"], base["date"])]
    rv = [(fd.select_as_of(REV.get(t, []), d) or (None, None, np.nan))[2] for t, d in zip(base["ticker"], base["date"])]
    eq, rv = pd.to_numeric(pd.Series(eq, index=base.index)), pd.to_numeric(pd.Series(rv, index=base.index))
    base["psr"] = (base["pbr"] * eq / rv).where((eq > 0) & (rv > 0))
    base["rev_growth"] = pd.to_numeric(pd.Series([growth(REV, t, d, 0) for t, d in zip(base["ticker"], base["date"])],
                                                 index=base.index), errors="coerce")
    names = list(SIG)
    X = pd.DataFrame({n: base[c] * s for n, (c, s) in SIG.items()})
    X["date"] = base["date"]
    mats, ns = [], []
    for _, g in X.groupby("date"):
        g = g[names]
        if len(g) < MIN_NAMES:
            continue
        mats.append(g.rank().corr(min_periods=MIN_NAMES).to_numpy())
        ns.append(len(g))
    M = np.nanmean(np.stack(mats), axis=0)
    C = pd.DataFrame(M, index=names, columns=names).round(3)
    pairs = sorted(((names[i], names[j], float(M[i, j])) for i in range(len(names)) for j in range(i + 1, len(names))),
                   key=lambda x: abs(x[2]))
    out = {"verdict": "SANDBOX", "end": END, "months": len(mats), "namesAvg": round(float(np.mean(ns)), 1),
           "corr": C.to_dict(), "pairsByAbsCorr": pairs}
    path = os.path.join(HERE, "signal-corr-map-2026-12.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(C.to_string())
    print("lowest |corr| pairs:")
    for a, b, r in pairs[:15]:
        print(f"  {a} × {b}: {r:+.3f}")
    print("saved", path)


if __name__ == "__main__":
    main()
