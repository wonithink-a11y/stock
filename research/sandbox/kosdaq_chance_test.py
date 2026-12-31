#!/usr/bin/env python
"""놀이터 — '안전+성장'의 우위가 우연인가 (코스닥 1년 보유, 판정 아님). GPT 제안을 고쳐 결과 전에 정한 것:

  ① 종목 섞기: 해마다 종목 수익을 섞는다(9개 조건의 겹침은 그대로). 9개 조건 중 가장 큰 '10년 평균 차이'의 분포와 비교 — p ≤ .05 라야 우연을 밀어낸다.
  ② 해 뒤집기: 해별 차이 벡터(9개 조건 한꺼번에)의 부호를 2^10 가지로 뒤집어 가장 큰 t 의 분포와 비교 — p ≤ .05. 같은 해 종목이 함께 움직이는 것을 반영하는 더 엄한 쪽.
  ③ 출발 달 바꾸기: 4~12월 말 출발(그때까지 접수된 직전 연간 재무, 1년 보유, 1년이 찬 출발만). 9개 달 중 7개 이상 양이어야 유지.
  셋 중 하나라도 못 미치면 '우연을 배제 못 함'. 안전(현금·증자·흑자)의 반토막 비율 감소도 같은 방법으로 잰다.
"""
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kosdaq_three_rounds as k3  # noqa: E402
fw, mb = k3.fw, k3.mb


def tmax(D):
    """D(해, 조건) → 부호 뒤집기 2^n 의 (관측 t, 조건별 최대 t 보정 p)."""
    n = len(D)
    t = lambda A: A.mean(-2) / (A.std(-2, ddof=1) / n ** .5)  # noqa: E731
    S = np.array(list(itertools.product((1, -1), repeat=n)))
    m = t(S[:, :, None] * D[None]).max(1)
    o = t(D)
    return o, np.array([(m >= x - 1e-12).mean() for x in o])


def year(pn, fin, per, me, y, mo):
    dates, _, P, _, _, trade = pn
    s = int(me[pd.Period(f"{y}-{mo:02d}", "M")])
    q = me.get(pd.Period(f"{y}-{mo:02d}", "M") + 12)
    full = q is not None and (q < len(dates) - 1)
    if s + 1 >= len(dates) or (mo != 4 and not full):
        return None
    z = int(q) if full else len(dates) - 1
    u, _ = fw.universe(pn, s, fin)
    u = u[(u.mk == "KOSDAQ") & trade[s + 1, u.j.to_numpy()]].reset_index(drop=True)
    v = P[z, u.j.to_numpy()] / P[s + 1, u.j.to_numpy()] * (1 - mb.COST)
    return v, {r: m.to_numpy() for r, m in k3.rules(u).items() if r != "아무거나"}


def run():
    pn, fin = fw.panel(), mb.load_fin()
    per = pn[0].to_period("M")
    me = pd.Series(range(len(pn[0])), index=per).groupby(level=0).last()
    Y = [year(pn, fin, per, me, y, 4) for y in range(2017, 2027)]
    names = list(Y[0][1])
    out, rng = {}, np.random.default_rng(11)
    for what, f, sign in (("수익", lambda v: v, 1), ("반토막", lambda v: (v <= .5).astype(float), -1)):
        D = np.array([[sign * (f(v)[m[r]].mean() - f(v).mean()) for r in names] for v, m in Y])
        null = np.zeros((4000, len(names)))
        for v, m in Y:
            W = np.array([m[r] / m[r].sum() for r in names]).T
            x = f(v)
            for i in range(len(null)):
                null[i] += sign * (rng.permutation(x) @ W - x.mean()) / len(Y)
        mx = null.max(1)
        t, p2 = tmax(D)
        out[what] = {r: {"diff%p": round(D[:, i].mean() * 100, 2), "wins": f"{(D[:, i] > 0).sum()}/10", "p_종목섞기(최대값 보정)": round(float((1 + (mx >= D[:, i].mean()).sum()) / 4001), 4),
                         "t": round(float(t[i]), 2), "p_해뒤집기(최대값 보정)": round(float(p2[i]), 4)} for i, r in enumerate(names)}
        print(what), print(pd.DataFrame(out[what]).T.to_string())
    mt = {}
    for mo in range(4, 13):
        z = [x for y in range(2017, 2026) if (x := year(pn, fin, per, me, y, mo))]
        mt[mo] = {"n": len(z), **{r: round(float(np.mean([v[m[r]].mean() - v.mean() for v, m in z])) * 100, 2) for r in ("안전", "안전+성장", "안전+쌈+작음", "눌림", "눌림+안전", "적자+증자")},
                  "안전 반토막 낮은 해": sum((v[m["안전"]] <= .5).mean() < (v <= .5).mean() for v, m in z)}
    out["출발 달"] = mt
    print(pd.DataFrame(mt).T.to_string())
    (HERE / "kosdaq-chance-test-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def selftest():
    a = np.full((10, 2), .1) + np.random.default_rng(0).normal(0, .01, (10, 2))
    a[:, 1] -= .1
    t, p = tmax(a)
    assert p[0] < .002 and p[1] > .1
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
