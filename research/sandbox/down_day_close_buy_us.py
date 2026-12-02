"""놀이터(S, 판정 아님): 미국 주식을 '떨어진 날 종가에만' 사면 매일 사는 것보다 나은가.

매 거래일 1달러가 쌓인다. A = 매일 종가에 1달러. B = 종가 < 전일 종가인 날, 쌓인 현금 전부를
그날 종가에. B1 = −1% 이하인 날만. 기다리는 현금 이자: 0 또는 ^IRX(3개월 국채).
비교 = 같은 기간 마지막 날 평가액(남은 현금 포함) 비율 B/A − 1.
대상: SPY·QQQ·IWM·^GSPC(1970~) + 현 S&P500 생존 503종목(생존 편향 — 두 방식에 같이 걸린다).
실행: python research/sandbox/down_day_close_buy_us.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

D = Path(__file__).resolve().parents[1] / "strategy-lab" / "data"
irx = pd.read_parquet(D / "us-daily" / "^IRX.parquet")["close"] / 100 / 252  # 일 이자율


def sim(close, thr, rate):
    """thr: None=매일, 0=하락일, -0.01=−1% 이하. rate: 날짜별 일 이자율(없으면 0)."""
    c = close.to_numpy()
    r = rate.reindex(close.index).ffill().fillna(0).to_numpy() if rate is not None else np.zeros(len(c))
    ret = np.r_[np.nan, c[1:] / c[:-1] - 1]
    sh = cash = 0.0
    for i in range(len(c)):
        cash = cash * (1 + r[i]) + 1.0
        if thr is None or (i > 0 and (ret[i] < 0 if thr == 0 else ret[i] <= thr)):
            sh += cash / c[i]
            cash = 0.0
    return sh * c[-1] + cash


TH = (("하락일", 0), ("-1%이하", -0.01), ("-2%이하", -0.02), ("-3%이하", -0.03))


def compare(close, rate=None):
    a = sim(close, None, rate)
    return {k: sim(close, t, rate) / a - 1 for k, t in TH}


def windows(close, years=10, step=252):
    n = 252 * years
    out = []
    for s in range(0, len(close) - n, step):
        out.append(compare(close.iloc[s:s + n]))
    return pd.DataFrame(out)


def main():
    rows = []
    for sym in ["SPY", "QQQ", "IWM", "^GSPC"]:
        c = pd.read_parquet(D / "us-daily" / f"{sym}.parquet")
        c = (c["adjclose"] if "adjclose" in c and c["adjclose"].notna().all() else c["close"]).dropna()
        full_i = compare(c, irx)
        w = windows(c)
        for k, _ in TH:
            n_buy = int(((c.pct_change() < 0) if k == "하락일" else (c.pct_change() <= dict(TH)[k])).sum())
            rows.append({"대상": sym, "기간": f"{c.index[0]:%Y}~{c.index[-1]:%Y}", "조건": k,
                         "매수일/년": n_buy / (len(c) / 252), "전체(이자)": full_i[k],
                         "10년창 중앙": w[k].median(), "10년창 최악": w[k].min(),
                         "10년창 이긴비율": (w[k] > 0).mean(), "창 수": len(w)})
    pd.set_option("display.width", 250, "display.max_columns", 20)
    print("== 지수·ETF (값 = B/A − 1, 같은 날 같은 돈)")
    print(pd.DataFrame(rows).to_string(index=False, float_format=lambda x: f"{x:+.2%}" if abs(x) < 5 else f"{x:.0f}"))

    st = []
    for f in sorted((D / "us-universe" / "prices").glob("*.parquet")):
        c = pd.read_parquet(f)["close"].dropna()
        c = c[c.index >= "2016-09-01"]          # 최근 10년 공통 창
        if len(c) < 2400 or (c <= 0).any():
            continue
        r = compare(c, irx)
        st.append({"t": f.stem, **r})
    s = pd.DataFrame(st)
    print(f"\n== S&P500 생존 {len(s)}종목, 2016-09~2026-09 (이자 포함)")
    for k, _ in TH:
        q = s[k].quantile([.1, .25, .5, .75, .9])
        print(f"  {k}: 이긴 비율 {(s[k] > 0).mean():.0%} · 중앙 {q[.5]:+.2%} · 10~90% {q[.1]:+.2%} ~ {q[.9]:+.2%}")


if __name__ == "__main__":
    main()
