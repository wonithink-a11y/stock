"""'손절 없이 작게 보유'의 위험 크기 재기 — 놀이터(판정 아님, 매매 규칙 선택 아님).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 research/sandbox/small_hold_risk.py
성장주 = growth_exit_explore 와 같은 정의·매수·비용(매출 +30%, 2017-05~2026-08). 먼저 그 파일의 --prep 이 필요하다.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "strategy-lab"))
import growth_exit_explore as g  # noqa: E402

z = np.load(g.CACHE)
P = {k: z[k] for k in z.files}
ms, D, grow = P["ms"], len(P["dates"]), P["G"] >= g.G_MIN
daily, tr = g.simulate(P, grow)
m = g.monthly(daily).M0_cash
print("1) 투자 비율(나머지 현금): 연수익 / 최대하락 / 샤프")
for f in (.3, .5, .7, 1.):
    print(f"  {f:.0%}", *[f"{n} {s['cagr']}/{s['mdd']}/{s['sharpe']}" for n, s in (("전체", g.stats(m * f)), ("~2021", g.stats(m[:"2021-12"] * f)), ("2022~", g.stats(m["2022-01":] * f)))], sep=" | ")
for hold in (3, 6):
    t = tr if hold == 3 else g.simulate(P, grow, 6)[1]
    w = t.pivot(index=["s", "j"], columns="m", values="net")
    why = t.pivot(index=["s", "j"], columns="m", values="why")
    low = []
    for k, s in enumerate(ms):
        x = ms[k + hold] if k + hold < len(ms) else D - 1
        if s in w.index.get_level_values(0):
            J = w.loc[s].index.to_numpy()
            low.append(pd.Series(np.nanmin(P["C"][s + 1:x + 1][:, J], axis=0) / P["O"][s + 1, J] - 1, index=pd.MultiIndex.from_product([[s], J])))
    low = pd.concat(low).reindex(w.index)
    print(f"2) 한 종목 {hold}개월: 도중 -40% 이하 {(low <= -.4).mean():.1%} · 끝값 -40% 이하 {(w.M0 <= -.4).mean():.1%} · 도중 최저 하위 5% {low.quantile(.05):.0%} · 1% {low.quantile(.01):.0%} · 끝값 -50% 이하 {(w.M0 <= -.5).mean():.1%}")
    for up in (.5, 1.):
        b = w.M0 >= up
        print(f"3) {hold}개월 뒤 +{up:.0%} 이상 오른 {b.sum()}건({b.mean():.1%}): 손절에 먼저 팔린 비율 손절만 {(why.M2[b] == '손절').mean():.0%} · 평균 수익 보유 {w.M0[b].mean():.0%} / 손절만 {w.M2[b].mean():.0%} / 절반+추세 {w.M3[b].mean():.0%} / 목표 매도 {w.M1[b].mean():.0%}")
paths = []                                                  # 달마다 (날짜 × 종목) 보유 가치
for k, s in enumerate(ms):
    x = ms[k + 3] if k + 3 < len(ms) else D - 1
    if x > s + 1 and s in tr.s.values:
        J = tr[(tr.s == s) & (tr.m == "M0")].j.to_numpy()
        v = pd.DataFrame(np.vstack([P["O"][s + 1, J], P["C"][s + 1:x + 1][:, J]])).ffill().to_numpy()
        paths.append((k % 3, s, x, v / v[0]))
rng = np.random.default_rng(1)
print("4) 몇 종목만 살 때 최대 하락(월말, 전액 투자, 무작위 300번) 중앙 / 나쁜 10%")
for n in (1, 3, 5):
    dd = []
    for _ in range(300):
        R = np.full((3, D), np.nan)
        for h, s, x, v in paths:
            q = v[:, rng.choice(v.shape[1], n, replace=False)].mean(1)
            r = q[1:] / q[:-1] - 1
            r[0] = (1 + r[0]) * (1 - g.COST) - 1
            r[-1] = (1 + r[-1]) * (1 - g.COST) - 1
            R[h, s + 1:x + 1] = r
        ok = ~np.isnan(R).any(0)
        dd.append(g.stats(g.monthly(pd.Series(R[:, ok].mean(0), index=pd.DatetimeIndex(P["dates"][ok]))))["mdd"])
    print(f"  {n * 3}종목 {np.median(dd):.0f}% / {np.percentile(dd, 10):.0f}%")
