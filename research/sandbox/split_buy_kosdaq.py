#!/usr/bin/env python
"""놀이터 — 500만원을 한 번에 vs 나눠 사기 (코스닥, 판정 아님). 결과를 보기 전에 정한 것:

  10종목 × 50만원, 출발 2017~2023 년 4월 말(7번), 36개월 뒤 같은 날 평가. 해마다 5,000번 추첨, 방식끼리 같은 첫 추첨을 쓴다.
  A 한 번에 10종목 / B 해마다 4·3·3 종목(그해 4월 말 새 추첨) / C 4월에 뽑은 10종목을 한 달에 하나씩.
  대기 현금 = 이자 0% · 연 2.5%(가정) · 코스닥 지수에 넣어 둠. 매수 = 월말 다음 거래일 종가, 비용 33.5bp 는 살 때 한 번, 배당 제외.
  대조군 A×f = 처음부터 A 를 평균 투자 비중만큼만(B .70, C .875) 사고 나머지는 현금. 나눠 산 효과가 '덜 투자해서'인지 가른다.
  최대 하락 = 현금을 포함한 월말 평가액의 고점 대비 하락. 매수 전에 사라진 종목 몫은 현금으로 남는다.

  LAB_ROOT=... python -X utf8 research/sandbox/split_buy_kosdaq.py [--selftest]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kosdaq_three_rounds as k3  # noqa: E402
fw, mb = k3.fw, k3.mb
H, DRAWS, F = 36, 5000, {"B": .70, "C": .875}
PLAN = {"A": [0] * 10, "B": [0] * 4 + [12] * 3 + [24] * 3, "C": list(range(10))}
RULES = ("아무거나", "안전+성장", "안전+쌈+작음")


def value(ratio, buy, cash):
    """월말 평가액(원금 1). ratio(draw, 종목 10, 월 0..36) = 산 뒤 배수(비용 포함), 사기 전은 무시. cash(월) = 현금 배수."""
    v = np.zeros((ratio.shape[0], H + 1))
    for i, b in enumerate(buy):
        w = np.broadcast_to(cash, v.shape).copy()
        w[:, b + 1:] = cash[b] * ratio[:, i, b + 1:]
        v += w / len(buy)
    v[:, 0] = 1.0
    return v


def stat(v):
    e, dd = v[:, -1], (v / np.maximum.accumulate(v, 1) - 1).min(1)
    q = np.percentile(e, [10, 50, 90])
    return {"p10": round((q[0] - 1) * 500), "median": round((q[1] - 1) * 500), "p90": round((q[2] - 1) * 500), "mean": round((e.mean() - 1) * 500),
            "loss%": round((e < 1).mean() * 100, 1), "mdd_med%": round(np.median(dd) * 100, 1), "mdd_bad10%": round(np.percentile(dd, 10) * 100, 1)}


def run():
    pn = fw.panel()
    dates, _, P, _, _, trade = pn
    fin, ix = mb.load_fin(), pd.read_parquet(mb.LAB / "data/us-daily/^KQ11.parquet")["close"].dropna()
    per = dates.to_period("M")
    me = pd.Series(range(len(dates)), index=per).groupby(level=0).last()
    last = np.where(trade.any(0), len(dates) - 1 - trade[::-1].argmax(0), -1)
    kq = ix.reindex(dates, method="ffill").to_numpy()
    pool = {}
    for y in range(2017, 2026):
        s = int(me[pd.Period(f"{y}-04", "M")])
        u, _ = fw.universe(pn, s, fin)
        u = u[(u.mk == "KOSDAQ") & trade[s + 1, u.j.to_numpy()]].reset_index(drop=True)
        pool[y] = {r: u.j[m].to_numpy() for r, m in k3.rules(u).items() if r in RULES}
    rng, V, ex = np.random.default_rng(7), {}, {}
    for y in range(2017, 2024):
        m0 = pd.Period(f"{y}-04", "M")
        t = np.array([me[m0 + k] for k in range(H + 1)])
        cash = {"0%": np.ones(H + 1), "2.5%": 1.025 ** (np.arange(H + 1) / 12), "지수": kq[t] / kq[t[0] + 1]}
        cash["지수"][0] = 1.0

        def ratio(J, buy):                       # J (draw, 10) 열 번호
            R = np.ones((*J.shape, H + 1))
            for i, b in enumerate(buy):
                e, j = t[b] + 1, J[:, i]
                g = (P[t][:, j] / P[e, j]).T * (1 - mb.COST)
                R[:, i] = np.where((last[j] >= e)[:, None], g, 1.0)
            return R
        for r in RULES:
            pick = lambda z: pool[z][r][np.argsort(rng.random((DRAWS, len(pool[z][r]))), axis=1)[:, :10]]  # noqa: E731
            J = pick(y)
            JB = np.concatenate([J[:, :4], pick(y + 1)[:, :3], pick(y + 2)[:, :3]], 1)
            RR = {p: ratio(JB if p == "B" else J, PLAN[p]) for p in PLAN}
            for c, g in cash.items():
                for p in PLAN:
                    V.setdefault((r, c, p), []).append(value(RR[p], PLAN[p], g))
                for p, f in F.items():
                    V.setdefault((r, c, f"A×{f}"), []).append(f * V[(r, c, "A")][-1] + (1 - f) * g)
        for c in ("0%", "2.5%"):                 # 지수를 같은 일정으로
            for p in PLAN:
                R = np.stack([kq[t] / kq[t[b] + 1] * (1 - .0005) for b in PLAN[p]])[None]
                V.setdefault(("코스닥 지수", c, p), []).append(value(R, PLAN[p], cash[c]))
    out = []
    for (r, c, p), v in V.items():
        out.append({"rule": r, "cash": c, "plan": p, **stat(np.concatenate(v)), "by_year": [round((np.median(a[:, -1]) - 1) * 500) for a in v]})
    d = pd.DataFrame(out)
    print(d[d.cash != "2.5%"].to_string(index=False))
    print(d[(d.cash == "2.5%")][["rule", "plan", "median", "p10", "loss%", "mdd_med%"]].to_string(index=False))
    (HERE / "split-buy-kosdaq-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def selftest():
    R = np.ones((1, 2, H + 1))
    R[0, 0], R[0, 1] = 2.0, 4.0
    v = value(R, [0, 12], np.ones(H + 1))
    assert v[0, 0] == 1 and v[0, 1] == 1.5 and v[0, 12] == 1.5 and v[0, 13] == 3
    s = stat(np.array([[1, 2, 1.0] + [1.0] * (H - 2)]))
    assert s["mdd_med%"] == -50 and s["median"] == 0
    assert abs(sum(H - b for b in PLAN["B"]) / (10 * H) - .70) < 1e-9 and abs(sum(H - b for b in PLAN["C"]) / (10 * H) - .875) < 1e-9
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
