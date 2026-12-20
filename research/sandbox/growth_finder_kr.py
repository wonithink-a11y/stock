#!/usr/bin/env python
"""놀이터(S) — 새로 성장하는 상장 기업 찾는 방법들 (2026-12-20). 판정 아님(verdict: SANDBOX).

후보 무리 U = 상장 5년 이내 ∪ 매출 전년비 ≥ 30% (매출 있는 종목). 그 안에서 다음 달 수익과의 관계:
  매출 성장 g0 · 성장 가속 g0−g1 · '40 규칙'(g0% + 영업이익률%) · 영업이익률 · 저PSR · 12개월 모멘텀(참고, 모멘텀 계열은 닫힘)
  깃발(그 달 깃발 − 무리 나머지, 월 평균): 흑자 전환(직전 해 순이익 ≤ 0 → 최신 > 0) · 2년 연속 매출 +20% · 적자 지속 고성장
표본: 신호일 2016-01 ~ 2023-11 (2024~ 는 확인용으로 남김). 패널 = factor_discovery_kr(A4 월간, 거래대금 1억, 다음 달 수익).
실행: python research/sandbox/growth_finder_kr.py   (약 10~20분)
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "strategy-lab"))
import factor_discovery_kr as fd  # noqa: E402
from type_criteria_ic import END, growth, listing_dates  # noqa: E402

MIN_NAMES = 30


def prev_ni(NI, t, d):
    cur = fd.select_as_of(NI.get(t, []), d)
    if cur is None:
        return None
    p = fd.select_fiscal_year(NI.get(t, []), cur[1] - 1, d)
    return p[2] if p else None


def ic_stats(df, col, sign=1):
    ics = []
    for _, g in df[["date", "fwd1m", col]].dropna().groupby("date"):
        if len(g) >= MIN_NAMES and g[col].nunique() > 1:
            ics.append(sign * spearmanr(g[col], g["fwd1m"]).statistic)
    ic = np.array(ics)
    if len(ic) < 3:
        return {"months": len(ic)}
    q = []
    for _, g in df[["date", "fwd1m", col]].dropna().groupby("date"):
        if len(g) >= MIN_NAMES:
            r = (sign * g[col]).rank(pct=True)
            q.append(g.fwd1m[r > 0.8].mean() - g.fwd1m.mean())
    q = np.array(q)
    return {"months": len(ic), "ic": round(float(ic.mean()), 4), "t": round(float(ic.mean() / (ic.std(ddof=1) / np.sqrt(len(ic)))), 2),
            "top20_minus_U_bp": round(float(q.mean()) * 1e4, 1), "top20_t": round(float(q.mean() / (q.std(ddof=1) / np.sqrt(len(q)))), 2)}


def flag_stats(df, flag):
    d = []
    for _, g in df[["date", "fwd1m", flag]].dropna().groupby("date"):
        f = g[flag].astype(bool)
        if f.sum() >= 5 and (~f).sum() >= 5:
            d.append(g.fwd1m[f].mean() - g.fwd1m[~f].mean())
    d = np.array(d)
    if len(d) < 3:
        return {"months": len(d)}
    return {"months": len(d), "avg_flagged": round(float(df.groupby("date")[flag].sum().mean()), 1),
            "diff_bp": round(float(d.mean()) * 1e4, 1), "t": round(float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))), 2)}


def main():
    base, REV, NI, EQ = fd.main(return_base=True)
    base = base[base["date"] < END].copy()
    lst = listing_dates()
    g0, g1, ni, nip, rv, eq = [], [], [], [], [], []
    for t, d in zip(base["ticker"], base["date"]):
        g0.append(growth(REV, t, d, 0))
        g1.append(growth(REV, t, d, 1))
        n = fd.select_as_of(NI.get(t, []), d)
        ni.append(n[2] if n else None)
        nip.append(prev_ni(NI, t, d))
        r = fd.select_as_of(REV.get(t, []), d)
        rv.append(r[2] if r else None)
        e = fd.select_as_of(EQ.get(t, []), d)
        eq.append(e[2] if e else None)
    num = lambda v: pd.to_numeric(pd.Series(v, index=base.index), errors="coerce")  # noqa: E731
    base["g0"], base["g1"], base["ni"], base["ni_prev"] = num(g0), num(g1), num(ni), num(nip)
    rev_s, eq_s = num(rv), num(eq)
    base["psr"] = (base["pbr"] * eq_s / rev_s).where((eq_s > 0) & (rev_s > 0))
    base["accel"] = base.g0 - base.g1
    base["rule40"] = base.g0 * 100 + base["op_margin"] * 100
    age = (pd.to_datetime(base["date"]) - pd.to_datetime(base["ticker"].map(lst))).dt.days
    base["young"] = age.notna() & (age <= 5 * 365)
    base["hig"] = base.g0 >= 0.30
    base["turn"] = ((base.ni > 0) & (base.ni_prev <= 0)).where(base.ni.notna() & base.ni_prev.notna())
    base["sust"] = ((base.g0 >= 0.2) & (base.g1 >= 0.2)).where(base.g0.notna() & base.g1.notna())
    base["loss_grow"] = ((base.ni < 0) & (base.g0 >= 0.3)).where(base.ni.notna() & base.g0.notna())
    U = base[(base.young | base.hig) & (rev_s > 0)]
    subsets = {"U(신생∪고성장)": U, "신생 5년": base[base.young & (rev_s > 0)], "매출 +30%": base[base.hig]}
    signals = [("g0", 1), ("accel", 1), ("rule40", 1), ("op_margin", 1), ("psr", -1), ("mom12m", 1)]
    out = {"verdict": "SANDBOX", "end": END, "sizes": {k: int(len(v)) for k, v in subsets.items()}, "ic": {}, "flags": {}}
    for name, S in subsets.items():
        out["ic"][name] = {c: ic_stats(S, c, s) for c, s in signals}
        out["flags"][name] = {f: flag_stats(S, f) for f in ("turn", "sust", "loss_grow")}
    path = os.path.join(HERE, "growth-finder-kr-2026-12.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
