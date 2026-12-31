#!/usr/bin/env python
"""놀이터 — 코스닥 1년 보유를 세 회차로 나눠 보기 (판정 아님). 결과를 보기 전에 정한 것:

  출발 = 매년 4월 마지막 거래일 신호, 다음 거래일 종가 매수, 이듬해 4월 말까지. 1회차 2017~2020 · 2회차 2021~2024 · 3회차 2025~2026 출발.
  2026 출발은 아직 1년이 안 돼 자료 마지막 날까지(약 8개월) — 줄을 따로 보인다.
  조건 10개·문턱은 tenbag_basket_kosdaq.py 그대로(새 조건 없음). 비용 왕복 33.5bp, 배당 제외, 사라진 종목은 마지막 값.
  고르기 = 1회차에서 (해별 '종목 평균 − 아무거나 평균')의 평균이 가장 높은 조건 하나. 2·3회차에서 그 조건의 순위와 차이를 본다.
  조건은 전 기간 결과를 이미 본 뒤의 것이라 2·3회차도 완전히 새 자료는 아니다.

  LAB_ROOT=... python -X utf8 research/sandbox/kosdaq_three_rounds.py [--selftest]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "strategy-lab"))
import run_tenbag_basket_forward as fw  # noqa: E402
mb = fw.mb
ROUNDS = {"1회차 2017~20": range(2017, 2021), "2회차 2021~24": range(2021, 2025), "3회차 2025~26": range(2025, 2027)}


def rules(u):
    safe = u.F3 & u.F4 & u.F5
    return {"아무거나": u.F3 | ~u.F3, "안전": safe, "안전+성장": safe & u.F2, "안전+쌈+작음": u.Q, "안전+쌈": safe & u.F6, "눌림": u.F1, "눌림+안전": safe & u.F1,
            "눌림+안전 아님": u.F1 & ~safe, "빨리 큰 회사": u.F2, "적자+증자": ~u.F5 & ~u.F4}


def basket(v, rng, n=10, k=5000):
    if len(v) < 2 * n:
        return None
    m = v[np.argsort(rng.random((k, len(v))), axis=1)[:, :n]].mean(1)
    return [round(float(x - 1) * 500) for x in np.percentile(m, [10, 50, 90])] + [round(float((m < 1).mean()) * 100)]


def pick(diff, years):
    """해별 차이의 평균이 가장 높은 조건."""
    a = {r: float(np.mean([v[y] for y in years])) for r, v in diff.items()}
    return sorted(a, key=a.get, reverse=True), a


def run():
    pn = fw.panel()
    dates, _, P, _, _, trade = pn
    fin, ix = mb.load_fin(), pd.read_parquet(mb.LAB / "data/us-daily/^KQ11.parquet")["close"].dropna()
    rng, rows = np.random.default_rng(1), []
    for y in range(2017, 2027):
        s = int(np.flatnonzero((dates.year == y) & (dates.month == 4))[-1])
        z = np.flatnonzero((dates.year == y + 1) & (dates.month == 4))
        z = int(z[-1]) if len(z) and dates[-1] >= pd.Timestamp(y + 1, 4, 30) - pd.Timedelta(days=5) else len(dates) - 1
        u, _ = fw.universe(pn, s, fin)
        u = u[(u.mk == "KOSDAQ") & trade[s + 1, u.j.to_numpy()]].reset_index(drop=True)
        v = P[z, u.j.to_numpy()] / P[s + 1, u.j.to_numpy()] * (1 - mb.COST)
        a, b = ix[:dates[s + 1]], ix[:dates[z]]
        kq = round(float(b.iloc[-1] / a.iloc[-1] - 1) * 100, 1)
        for r, m in rules(u).items():
            x = v[m.to_numpy()]
            rows.append({"y": y, "from": f"{dates[s + 1]:%Y-%m-%d}", "to": f"{dates[z]:%Y-%m-%d}", "ix_to": f"{b.index[-1]:%Y-%m-%d}", "rule": r, "n": len(x), "mean": round((x.mean() - 1) * 100, 1), "median": round((np.median(x) - 1) * 100, 1),
                         "half": round(float((x <= .5).mean()) * 100, 1), "x2": round(float((x >= 2).mean()) * 100, 1), "x3": round(float((x >= 3).mean()) * 100, 1), "kosdaq": kq, "basket": basket(x, rng)})
    d = pd.DataFrame(rows)
    d["diff"] = d["mean"] - d.y.map(d[d.rule == "아무거나"].set_index("y")["mean"])
    diff = {r: g.set_index("y")["diff"].to_dict() for r, g in d.groupby("rule") if r != "아무거나"}
    out = {"rows": rows, "rounds": {}}
    for nm, ys in ROUNDS.items():
        order, avg = pick(diff, ys)
        g = d[d.y.isin(ys)].groupby("rule")[["mean", "half", "x2", "x3"]].mean().round(1)
        wins = {r: sum(diff[r][y] > 0 for y in ys) for r in order}
        out["rounds"][nm] = [{"rank": i + 1, "rule": r, "diff": round(avg[r], 1), "wins": f"{wins[r]}/{len(ys)}", **g.loc[r].to_dict()} for i, r in enumerate(order)] + [{"rule": "아무거나", **g.loc["아무거나"].to_dict()}]
        print("\n" + nm, "코스닥 평균", round(d[d.y.isin(ys) & (d.rule == "안전")].kosdaq.mean(), 1))
        print(pd.DataFrame(out["rounds"][nm]).to_string(index=False))
    out["chosen"] = out["rounds"]["1회차 2017~20"][0]["rule"]
    print("\n1회차에서 고른 조건:", out["chosen"])
    print(d.pivot(index="rule", columns="y", values="mean").to_string())
    print(d.pivot(index="rule", columns="y", values="n").to_string())
    print(d[d.rule == "아무거나"][["y", "from", "to", "ix_to", "kosdaq"]].to_string(index=False))
    for r in ("아무거나", "안전+쌈+작음", out["chosen"]):
        print(r, {y: b for y, b in zip(d[d.rule == r].y, d[d.rule == r].basket)})
    (HERE / "kosdaq-three-rounds-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    d.to_pickle(sys.argv[sys.argv.index("--dump") + 1]) if "--dump" in sys.argv else None


def selftest():
    assert pick({"a": {1: 1, 2: 5}, "b": {1: 4, 2: 0}}, [1])[0] == ["b", "a"] and pick({"a": {1: 1, 2: 5}, "b": {1: 4, 2: 0}}, [1, 2])[0] == ["a", "b"]
    assert basket(np.ones(30), np.random.default_rng(0)) == [0, 0, 0, 0] and basket(np.ones(19), None) is None
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
