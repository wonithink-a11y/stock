#!/usr/bin/env python
"""놀이터(S) — 종목 유형 × 기준 IC 표 (2026-12-20). 판정 아님(verdict: SANDBOX).

유형 정의는 docs/control/운용사-대가-공개규칙-지도-2026-12-20.md §3 '그대로'(사용자 결정 12-20).
알려진 결함(고치지 않고 표기만): 유형이 겹친다(한 종목이 여러 칸) · '쇠퇴'는 PBR 하위로도
정의되어 그 안의 PBR IC 는 범위 제한으로 의미가 약하다.

  신생        상장 3년 이내 (A1a listedAt, 없으면 A4 첫 거래일 — A4 시작 직후 2개월은 '모름')
  적자        직전 연간 순이익 < 0
  고성장 흑자  순이익 > 0 ∧ 매출 성장(전년비) 날짜별 상위 30%
  성숙 흑자    나머지 흑자 (순이익 > 0 ∧ 고성장 아님)
  쇠퇴        매출 2년 연속 감소 ∨ PBR 날짜별 하위 20%   (20% 는 문서에 숫자가 없어 결과 보기 전 고정)

표본: 신호일 2016-01 ~ 2023-11 (2024~ 는 확인용으로 남김). 기준 = factor_discovery_kr 23개 + psr + rev_growth.
지표: 월별 Spearman IC 평균·t, 월수, 월평균 종목 수. 월 종목 30 미만 달은 빼고, 남은 달이 24 미만이면 '신뢰 안 함'.
실행: python research/sandbox/type_criteria_ic.py   (약 10~20분, A4 전체)
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.join(os.path.dirname(HERE), "strategy-lab")
sys.path.insert(0, LAB)
import factor_discovery_kr as fd  # noqa: E402

END = "2023-12-01"
MIN_NAMES, MIN_MONTHS = 30, 24
CRITERIA = [f for f, _, _ in fd.FACTOR_ORDER] + ["psr", "rev_growth"]
TYPES = ["전체", "신생", "적자", "고성장흑자", "성숙흑자", "쇠퇴"]


def listing_dates():
    out = {}
    with open(fd.A1A_PATH, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("listedAt"):
                out[r["ticker"]] = r["listedAt"]
    first = pd.read_parquet(fd.A4_PATH, columns=["ticker", "date"])
    first["date"] = first["date"].astype(str)
    first = first.groupby("ticker")["date"].min()
    a4_start = first.min()
    cutoff = str((pd.Timestamp(a4_start) + pd.Timedelta(days=60)).date())
    for t, d in first.items():
        if t not in out and d > cutoff:  # 패널 시작 직후 첫 거래는 상장일인지 알 수 없다
            out[t] = d
    return out


def growth(rec_map, t, d, back):
    """back=0: 최신 회계연도 전년비, back=1: 그 직전 해 전년비."""
    cur = fd.select_as_of(rec_map.get(t, []), d)
    if cur is None:
        return None
    fy = cur[1] - back
    a = fd.select_fiscal_year(rec_map.get(t, []), fy, d)
    b = fd.select_fiscal_year(rec_map.get(t, []), fy - 1, d)
    if a is None or b is None or not b[2] or b[2] <= 0:
        return None
    return a[2] / b[2] - 1.0


def main():
    base, REV, NI, EQ = fd.main(return_base=True)
    base = base[base["date"] < END].copy()
    lst = listing_dates()

    ni, g0, g1, eqs, revs = [], [], [], [], []
    for t, d in zip(base["ticker"], base["date"]):
        n = fd.select_as_of(NI.get(t, []), d)
        rv = fd.select_as_of(REV.get(t, []), d)
        eq = fd.select_as_of(EQ.get(t, []), d)
        ni.append(n[2] if n else np.nan)
        revs.append(rv[2] if rv else np.nan)
        eqs.append(eq[2] if eq else np.nan)
        g0.append(growth(REV, t, d, 0))
        g1.append(growth(REV, t, d, 1))
    num = lambda v: pd.to_numeric(pd.Series(v, index=base.index), errors="coerce")
    base["ni"], base["rev_growth"], base["rev_growth_prev"] = num(ni), num(g0), num(g1)
    eq_s, rev_s = num(eqs), num(revs)
    # PSR = 시총/매출, 시총 ≈ PBR × 자본 (a3e-ev-value-family 와 같은 근사). 자본·매출 ≤ 0 은 정의 안 함
    base["psr"] = (base["pbr"] * eq_s / rev_s).where((eq_s > 0) & (rev_s > 0))

    ld = base["ticker"].map(lst)
    age = (pd.to_datetime(base["date"]) - pd.to_datetime(ld)).dt.days
    rg_rank = base.groupby("date")["rev_growth"].rank(pct=True)
    pbr_rank = base.groupby("date")["pbr"].rank(pct=True)
    prof = base["ni"] > 0
    hi = prof & (rg_rank >= 0.7)
    masks = {
        "전체": pd.Series(True, index=base.index),
        "신생": age.notna() & (age <= 3 * 365),
        "적자": base["ni"] < 0,
        "고성장흑자": hi,
        "성숙흑자": prof & ~hi,
        "쇠퇴": ((base["rev_growth"] < 0) & (base["rev_growth_prev"] < 0)) | (pbr_rank <= 0.2),
    }

    rows = []
    for ty in TYPES:
        sub_t = base[masks[ty].fillna(False)]
        for c in CRITERIA:
            s = sub_t[["date", "fwd1m", c]].dropna()
            ics, ns = [], []
            for _, g in s.groupby("date"):
                if len(g) < MIN_NAMES or g[c].nunique() < 2:
                    continue
                ics.append(spearmanr(g[c], g["fwd1m"]).statistic)
                ns.append(len(g))
            ic = np.array(ics)
            m = len(ic)
            t = float(ic.mean() / (ic.std(ddof=1) / np.sqrt(m))) if m > 2 and ic.std(ddof=1) > 0 else None
            rows.append({"type": ty, "criterion": c, "months": m,
                         "namesAvg": round(float(np.mean(ns)), 1) if ns else 0,
                         "icMean": round(float(ic.mean()), 4) if m else None,
                         "t": round(t, 2) if t is not None else None,
                         "trusted": m >= MIN_MONTHS})
    overlap = {f"{a}∩{b}": int((masks[a] & masks[b]).fillna(False).sum())
               for i, a in enumerate(TYPES[1:]) for b in TYPES[i + 2:]}
    sizes = {ty: int(masks[ty].fillna(False).sum()) for ty in TYPES}
    out = {"verdict": "SANDBOX", "end": END, "sizes": sizes, "overlap": overlap, "rows": rows}
    path = os.path.join(HERE, "type-criteria-ic-2026-12.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("sizes", sizes)
    print("overlap", overlap)
    df = pd.DataFrame(rows)
    piv = df.pivot(index="criterion", columns="type", values="icMean").reindex(CRITERIA)[TYPES]
    print(piv.round(3).to_string())
    print("saved", path)


if __name__ == "__main__":
    main()
