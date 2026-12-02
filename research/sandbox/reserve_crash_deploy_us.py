"""놀이터(S, 판정 아님): 예비금을 모았다가 고점 대비 D% 이상 빠지면 한꺼번에 넣는 적립식.

매 거래일 1달러. 기준 A = 매일 전부 종가 매수.
변형 = (1−f) 는 매일 매수, f 는 예비금(^IRX 이자). 종가가 직전 최고 종가 대비 −D% 이하인 날
예비금 전부 + 그날 1달러 전부 매수(낙폭 구간 안에서는 계속 전부 매수).
값 = 기간 끝 평가액(남은 예비금 포함) / A − 1. 10년 창(1년 간격)으로 나눠 본다.
실행: python research/sandbox/reserve_crash_deploy_us.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

D = Path(__file__).resolve().parents[1] / "strategy-lab" / "data" / "us-daily"
import sys
irx = pd.read_parquet(D / "^IRX.parquet")["close"] / 100 / 252
if "--no-interest" in sys.argv:   # 예비금을 계좌에 그냥 둔 경우(이자 0)
    irx = irx * 0
CELLS = [(f, d) for f in (0.2, 0.5) for d in (0.10, 0.20, 0.30)]


def sim(close, rate, f=0.0, dd=None):
    c = close.to_numpy()
    r = rate.reindex(close.index).ffill().fillna(0).to_numpy()
    peak = np.maximum.accumulate(c)
    sh = res = 0.0
    deployed_days = 0
    for i in range(len(c)):
        res *= 1 + r[i]
        if dd is not None and c[i] <= peak[i] * (1 - dd):
            sh += (res + 1.0) / c[i]
            res = 0.0
            deployed_days += 1
        else:
            sh += (1 - f) / c[i]
            res += f
    return sh * c[-1] + res, deployed_days


def compare(close):
    a, _ = sim(close, irx)
    return {f"f{int(f*100)}·D{int(d*100)}": sim(close, irx, f, d)[0] / a - 1 for f, d in CELLS}


def main():
    pd.set_option("display.width", 250, "display.max_columns", 20)
    for sym in ["^GSPC", "SPY", "QQQ", "IWM"]:
        c = pd.read_parquet(D / f"{sym}.parquet")
        c = (c["adjclose"] if c["adjclose"].notna().all() else c["close"]).dropna()
        n = 252 * 10
        w = pd.DataFrame([compare(c.iloc[s:s + n]) for s in range(0, len(c) - n, 252)])
        full = compare(c)
        peak = c.cummax()
        out = pd.DataFrame({
            "전체": pd.Series(full),
            "10년창 중앙": w.median(), "10년창 최악": w.min(), "10년창 최고": w.max(),
            "이긴비율": (w > 0).mean(),
        })
        hit = {int(d*100): f"{(c <= peak*(1-d)).mean():.0%}" for _, d in CELLS[:3]}
        print(f"\n== {sym} {c.index[0]:%Y}~{c.index[-1]:%Y} · 10년창 {len(w)}개 · 낙폭 구간 날 비율 {hit}")
        print(out.to_string(float_format=lambda x: f"{x:+.2%}"))


if __name__ == "__main__":
    main()
