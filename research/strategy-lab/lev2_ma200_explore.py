#!/usr/bin/env python3
"""2배 레버리지 + 200일선 vs 1배 보유 — E 탐색 (사전등록 findings/lev2-ma200-explore-prereg-2026-12.md).
  python research/strategy-lab/lev2_ma200_explore.py            # 3칸 판정 출력
  python research/strategy-lab/lev2_ma200_explore.py --selftest
"""
import sys
from math import erf, sqrt
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trials  # noqa: E402

D = HERE / "data" / "us-daily"
CELLS = [("^GSPC", "1970-01-01"), ("^NDX", "1985-01-01"), ("^RUT", "1987-01-01")]
PRIOR_US = 424          # 등록 시점 trials.py count us (사전등록 ⑤)
FEE, TC, LAG, MA = 0.0095, 0.0005, 20, 200


def series(close, irx):
    """(전략 일수익, 1배 일수익, 신호) — 첫 MA 일은 버린다."""
    r = close.pct_change()
    ma = close.rolling(MA).mean()
    a = (close.shift(1) >= ma.shift(1)).astype(float)          # t일 종가에 반영되는 신호
    a[ma.shift(1).isna()] = np.nan
    pos = a.shift(1)                                           # t+1일 수익에 적용
    lev = 2 * r - (irx + FEE / 252)
    sw = a.diff().abs().shift(1)                               # 전환 비용은 적용 당일 수익에서
    strat = pos * lev - TC * sw
    ok = pos.notna() & r.notna() & sw.notna()
    return strat[ok], r[ok], a[ok]


def nw_se(x, lag=LAG):
    """평균의 Newey-West(Bartlett) 표준오차."""
    x = np.asarray(x) - np.mean(x)
    n = len(x)
    s = x @ x / n
    for k in range(1, lag + 1):
        s += 2 * (1 - k / (lag + 1)) * (x[k:] @ x[:-k]) / n
    return sqrt(s / n)


def test(d):
    m = float(np.mean(d))
    se = nw_se(d)
    t = m / se
    p = 0.5 * (1 - erf(t / sqrt(2)))                           # 단측(평균 > 0)
    return m, t, p


def maxdd(ret):
    v = (1 + ret).cumprod()
    return float((v / v.cummax() - 1).min())


def dca_windows(s1, s2, years=10):
    """놀이터 지표: 매일 1달러 적립, 10년 창(1년 간격). 전략/1배 − 1 중앙 · 원금대비 최악(전략, 1배)."""
    p1, p2 = (1 + s1).cumprod().to_numpy(), (1 + s2).cumprod().to_numpy()
    n, rows = 252 * years, []
    for st in range(0, len(p1) - n, 252):
        def path(p):
            sh = np.cumsum(1.0 / p[st:st + n])
            val = sh * p[st:st + n]
            return val[-1], (val / np.arange(1, n + 1)).min() - 1
        v1, d1 = path(p1)
        v2, d2 = path(p2)
        rows.append((v2 / v1 - 1, d2, d1))
    t = np.array(rows)
    return {"windows": len(t), "medianRel": float(np.median(t[:, 0])), "worstVsPaidStrat": float(t[:, 1].min()),
            "worstVsPaidHold": float(t[:, 2].min())} if len(t) else {}


def run():
    irx_all = pd.read_parquet(D / "^IRX.parquet")["close"] / 100 / 252
    res = []
    for sym, start in CELLS:
        c = pd.read_parquet(D / f"{sym}.parquet").dropna(subset=["close"])["close"]
        c = c[c.index >= start]
        irx = irx_all.reindex(c.index).ffill().fillna(0)
        s, b, a = series(c, irx)
        dd = np.log1p(s) - np.log1p(b)
        m, t, p = test(dd)
        ex_y = float(np.expm1(m * 252))
        per = {}
        for lab, lo, hi in (("~2015", "1900", "2015-12-31"), ("2016~23", "2016", "2023-12-31"),
                            ("2024", "2024", "2024-12-31"), ("2025~", "2025", "2100")):
            x = dd[(dd.index >= lo) & (dd.index <= hi)]
            per[lab] = float(np.expm1(x.mean() * 252)) if len(x) else None
        res.append({"cell": sym, "from": str(s.index[0].date()), "to": str(s.index[-1].date()), "n": len(dd),
                    "switches": int(a.diff().abs().sum()), "meanD": m, "t": t, "p": p, "excessYr": ex_y,
                    "breakevenBpYr": round(m * 252 / 2 * 1e4, 1),
                    "mddStrat": maxdd(s), "mddHold": maxdd(b), "periods": per, "dca": dca_windows(b, s)})
    adj, ok, fam = trials.bh_with_prior([r["p"] for r in res], prior=PRIOR_US, q=0.10)
    for r, q, o in zip(res, adj, ok):
        r["pBH"], r["pass"] = q, bool(o and r["meanD"] > 0 and r["mddStrat"] < r["mddHold"])
    return res, fam


def selftest():
    idx = pd.bdate_range("2000-01-03", periods=600)
    up = pd.Series(np.linspace(100, 200, 600), idx)
    s, b, a = series(up, pd.Series(0.0, idx))
    assert a.eq(1).all() and len(s) == 600 - MA - 2          # 계속 상승 → 늘 보유(평균 준비 200 + 신호·전환 지연 2)
    assert np.allclose(s, 2 * b - FEE / 252)                  # 보유 중엔 2r − 비용, 전환 비용 없음
    dn = pd.Series(np.linspace(200, 100, 600), idx)
    s2, _, a2 = series(dn, pd.Series(0.0, idx))
    assert (a2 == 0).sum() > 300 and abs(s2[a2.shift(1) == 0]).max() < 1e-12   # 아래면 현금, 수익 0
    m, t, p = test(np.r_[np.full(500, 1e-3), np.full(500, -1e-3)] + 2e-4)
    assert m > 0 and 0 < p < 0.5
    assert maxdd(pd.Series([0.1, -0.5, 0.2])) == -0.5
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit()
    res, fam = run()
    print(f"가족 {fam} (이번 3 + 누적 us {PRIOR_US}), BH 10%")
    for r in res:
        print(f"\n== {r['cell']} {r['from']}~{r['to']} · {r['n']}일 · 전환 {r['switches']}회")
        print(f"  초과 연 {r['excessYr']:+.2%} · t {r['t']:.2f} · p {r['p']:.2e} · BH p {r['pBH']:.3f} · 통과 {r['pass']}")
        print(f"  손익분기 추가 보수 {r['breakevenBpYr']}bp/년(2배 노출 기준) · 최대낙폭 전략 {r['mddStrat']:.1%} vs 1배 {r['mddHold']:.1%}")
        print("  시기 연환산 초과 " + " · ".join(f"{k} {v:+.1%}" if v is not None else f"{k} -" for k, v in r["periods"].items()))
        d = r["dca"]
        if d:
            print(f"  적립 10년창 {d['windows']}개: 중앙 전략/1배 {d['medianRel']:+.1%} · 원금대비 최악 전략 {d['worstVsPaidStrat']:.1%} vs 1배 {d['worstVsPaidHold']:.1%}")
