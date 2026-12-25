"""놀이터(S) — 인스타 '댄 쟁거 돌파 매매' 규칙을 적힌 그대로. 판정 아님.

  python research/sandbox/zanger_trendline_breakout.py us|kr|check     # check = 게시물의 넷플릭스 2025-04 예시 재현

규칙(게시물 9장 중 1~8장에서 읽은 것):
  선    앞뒤 5거래일보다 고가가 높은 날 = 고점. 최근 확인된 고점 2개(뒤가 더 낮음)를 이은 하락선
  돌파  어제 종가는 선 아래 · 오늘 종가가 선 위 · 양봉 · 거래량 > 직전 20일 평균 × 1.5
  매수  다음 날 시가. 시가 > 전날 종가 × 1.03 이거나 손절 폭 > 8% 면 건너뜀. 손절 = 돌파일 저가
  매도  +2R 에서 절반(그 뒤 손절 = 매수가) → 나머지는 저점 추세선을 종가가 깨면 다음 날 시가
게시물에 없어 여기서 정한 것(결과 보기 전): 같은 날 손절·목표가 다 닿으면 손절 먼저 · 갭으로 넘으면 시가 체결 ·
  상승선 = 매수 직전에 확인된 마지막 저점 → 매수 뒤 확인된 최근 저점(더 높은 것) · 종목당 동시 1건 · 확인은 5거래일 뒤.
비교군 매도 3종: all_2R(목표에서 전부) · all_trend(+2R 뒤 손절만 매수가로, 전부 추세 이탈까지) · all_trend_raw(손절 안 올림)
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "strategy-lab"
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(LAB))
K = 5
COST = {"us": 0.0005, "kr": 0.00335}
MODES = ("half", "all_2R", "all_trend", "all_trend_raw")


def pivots(x, sign):
    """앞뒤 K일보다 엄격히 높은(sign=1)/낮은(-1) 날의 위치."""
    y, n = x * sign, len(x)
    if n < 2 * K + 1:
        return np.array([], int)
    w = np.lib.stride_tricks.sliding_window_view(y, 2 * K + 1)
    side = np.delete(w, K, axis=1).max(axis=1)
    return np.flatnonzero(w[:, K] > side) + K


def signals(o, h, l, c, v):
    n, ph = len(c), pivots(h, 1)
    vavg = pd.Series(v).rolling(20).mean().shift(1).to_numpy()
    touched, out = 0, []
    for t in range(25, n - 1):
        j = np.searchsorted(ph, t - 1 - K, side="right")          # 어제까지 확인된 고점
        if j < 2:
            continue
        a, b = ph[j - 2], ph[j - 1]
        if h[b] >= h[a]:
            continue
        s = (h[b] - h[a]) / (b - a)
        line, prev = h[b] + s * (t - b), h[b] + s * (t - 1 - b)
        if c[t - 1] > prev or h[t] <= line:
            continue
        touched += 1
        if c[t] > line and c[t] > o[t] and v[t] > 1.5 * vavg[t]:
            out.append(t)
    return out, touched


def trade(o, h, l, c, pl, t, mode):
    """돌파일 t → (진입 위치, [(청산 위치, 가격, 비중, 시가청산?)], 손절폭) 또는 None."""
    e, n = t + 1, len(c)
    px, stop = o[e], l[t]
    if px > c[t] * 1.03 or stop >= px or (px - stop) / px > 0.08:
        return None
    risk, tgt = px - stop, px + 2 * (px - stop)
    j = np.searchsorted(pl, e - 1 - K, side="right")
    anchor = pl[j - 1] if j else None
    legs, left, hit = [], 1.0, False
    for d in range(e, n):
        if l[d] <= stop:                                           # 손절 먼저(보수)
            p = min(o[d], stop) if d > e else stop
            legs.append((d, p, left, False)); return e, legs, risk / px
        if not hit and h[d] >= tgt:
            hit, p = True, max(o[d], tgt)
            if mode == "all_2R":
                legs.append((d, p, 1.0, False)); return e, legs, risk / px
            if mode == "half":
                legs.append((d, p, 0.5, False)); left = 0.5
            if mode != "all_trend_raw":
                stop = px
        if hit and anchor is not None and d + 1 < n:
            q = pl[np.searchsorted(pl, e):np.searchsorted(pl, d - K, side="right")]
            if len(q) and l[q[-1]] > l[anchor]:
                b = q[-1]
                if c[d] < l[b] + (l[b] - l[anchor]) / (b - anchor) * (d - b):
                    legs.append((d + 1, o[d + 1], left, True)); return e, legs, risk / px
    legs.append((n - 1, c[-1], left, False))                       # 자료 끝·폐지
    return e, legs, risk / px


def load_us():
    m = pd.read_csv(LAB / "data/us-pit/security_master.csv", dtype=str, keep_default_na=False)
    raw, px = LAB / "data/us-pit/raw", {}
    for r in m.itertuples():
        f = raw / "yf" / f"{r.price_symbol}.parquet"
        g = raw / "tiingo_prices" / f"{r.price_symbol}.json.gz"
        if r.price_source == "yfinance" and f.exists():
            d = pd.read_parquet(f)[["open", "high", "low", "close", "volume"]]
            d.index = pd.to_datetime(d.index)
        elif r.price_source == "tiingo" and g.exists():
            d = pd.DataFrame(json.loads(gzip.decompress(g.read_bytes())))
            if d.empty:
                continue
            d.index = pd.to_datetime(d["date"].str[:10])
            fac = d["splitFactor"][::-1].cumprod()[::-1].shift(-1).fillna(1.0)   # 뒤에 올 분할 배수
            d = pd.DataFrame({k: d[k] / fac for k in ("open", "high", "low", "close")} | {"volume": d["volume"] * fac})
        else:
            continue
        d = d[(d.volume > 0) & (d.open > 0)].dropna().loc["2015-01-01":]
        end = pd.Timestamp(r.end) if r.end else pd.Timestamp("2100")
        px[f"{r.ticker}|{r.start}"] = (d.loc[:end + pd.DateOffset(days=10)], pd.Timestamp(r.start), end)
    return {k: (d, (d.index >= s) & (d.index <= e)) for k, (d, s, e) in px.items() if len(d) > 60}


def load_kr():
    fs = sorted((LAB / ".cache/a2a_parquet").glob("*.parquet")) + sorted((LAB / ".cache/a2b").glob("*.parquet"))
    d = pd.concat([pd.read_parquet(f, columns=["date", "open", "high", "low", "close", "volume", "ticker"]) for f in fs])
    d["date"] = pd.to_datetime(d["date"])
    d = d[(d.date >= "2016-02-01") & (d.volume > 0) & (d.open > 0) & (d.low > 0)].drop_duplicates(["ticker", "date"])
    tv = d.assign(tv=d.close * d.volume).pivot(index="date", columns="ticker", values="tv")
    mem = tv.rolling(20, min_periods=15).mean().rank(axis=1, ascending=False) <= 500      # 유동 500(그날까지 정보)
    out = {}
    for k, g in d.sort_values("date").groupby("ticker"):
        g = g.set_index("date")[["open", "high", "low", "close", "volume"]].astype(float)
        if len(g) > 60:
            out[k] = (g, mem[k].reindex(g.index).fillna(False).to_numpy(bool))
    return out


def bench(px):
    """같은 유니버스 등가중: 그날 시가·종가 시점의 누적값."""
    on, itd = {}, {}
    for k, (d, m) in px.items():
        c1 = d.close.shift(1)
        r1, r2 = (d.open / c1 - 1).where(m), (d.close / d.open - 1).where(m)
        on[k], itd[k] = r1.where(r1.abs() < .5), r2.where(r2.abs() < .5)
    a, b = pd.DataFrame(on).mean(axis=1).fillna(0), pd.DataFrame(itd).mean(axis=1).fillna(0)
    clo = ((1 + a) * (1 + b)).cumprod()
    return clo / (1 + b), clo                                      # 시가 시점, 종가 시점


def run(px, cost):
    bo, bc = bench(px)
    rows, touched, closed_under = [], 0, 0
    for k, (d, m) in px.items():
        o, h, l, c, v = (d[x].to_numpy(float) for x in ("open", "high", "low", "close", "volume"))
        sig, tc = signals(o, h, l, c, v); touched += tc
        pl, ix = pivots(l, -1), d.index
        for mode in MODES:
            busy = -1
            for t in sig:
                if t <= busy or not m[t]:
                    continue
                r = trade(o, h, l, c, pl, t, mode)
                if r is None:
                    continue
                e, legs, rk = r
                busy = legs[-1][0]
                g = sum(w * (p / o[e] - 1) for _, p, w, _ in legs)
                b = sum(w * ((bo if at_open else bc).loc[ix[x]] / bo.loc[ix[e]] - 1) for x, _, w, at_open in legs)
                rows.append((mode, k, ix[e], ix[busy], o[e], rk, g, g - cost, g - cost - b, g / rk, busy - e,
                             [(ix[x], p, w) for x, p, w, _ in legs]))
    return pd.DataFrame(rows, columns="mode sym entry exit px risk gross net excess R hold legs".split()), touched


def boot(x, months, n=1000, seed=0):
    """월 군집 부트스트랩 90% 구간."""
    g = pd.DataFrame({"x": x, "m": months}).groupby("m").x.agg(["sum", "count"]).to_numpy()
    i = np.random.default_rng(seed).integers(0, len(g), (n, len(g)))
    s = g[i].sum(axis=1)
    return np.percentile(s[:, 0] / s[:, 1], [5, 95])


def table(T, periods):
    for mode in MODES:
        for nm, a, b in periods:
            x = T[(T["mode"] == mode) & (T.entry >= a) & (T.entry <= b)]
            if len(x) < 20:
                continue
            lo, hi = boot(x.net.to_numpy(), x.entry.dt.to_period("M"))
            elo, ehi = boot(x.excess.to_numpy(), x.entry.dt.to_period("M"))
            w, z = x.net[x.net > 0], x.net[x.net <= 0]
            print(f"{mode:14s} {nm:9s} n={len(x):5d} 승률 {100*(x.net>0).mean():5.1f}% gross {100*x.gross.mean():+.2f}% net {100*x.net.mean():+.2f}% "
                  f"[{100*lo:+.2f},{100*hi:+.2f}] 손익분기 {1e4*x.gross.mean():+.0f}bp 중앙 {100*x.net.median():+.2f}% 평균이익 {100*w.mean():+.1f} 평균손실 {100*z.mean():+.1f} "
                  f"R {x.R.mean():+.2f} 보유중앙 {x.hold.median():.0f}일 | 초과 {100*x.excess.mean():+.2f}% [{100*elo:+.2f},{100*ehi:+.2f}]")


def portfolio(T, px, cost, start, end, cash0=1e7, risk=1e5, k=46, draws=200):
    """게시물 설정: 아무 46종목 · 1,000만 원 · 거래당 손실 10만 원(현금 안에서). 같은 46종목 균등 매수 후 보유와 비교."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    names = [s for s, (d, m) in px.items() if len(d.loc[:start]) and m[d.index.searchsorted(start) - 1] and d.index[-1] > start]
    H = T[(T["mode"] == "half") & (T.entry >= start) & (T.entry <= end)]
    by = {s: g for s, g in H.groupby("sym")}
    rng, out = np.random.default_rng(1), []
    for _ in range(draws):
        pick = rng.choice(names, k, replace=False)
        ev = []
        for s in pick:
            if s in by:
                ev += list(by[s][["entry", "px", "risk", "legs"]].itertuples(index=False, name=None))
        ev.sort(key=lambda z: z[0])
        cash, pend, n, wins = cash0, [], 0, 0
        for en, p0, rk, legs in ev:
            for x in sorted([q for q in pend if q[0] < en], key=lambda q: q[0]):
                cash += x[1]
            pend = [q for q in pend if q[0] >= en]
            size = min(risk / rk, cash)
            if size < 1e4:
                continue
            cash -= size; n += 1
            pend += [(x, size * w * (p / p0 - cost)) for x, p, w in legs]
            wins += sum(w * (p / p0 - 1) for _, p, w in legs) > cost
        fin = cash + sum(q[1] for q in pend)
        bh = np.mean([px[s][0].close.loc[:end].iloc[-1] / px[s][0].close.loc[:start].iloc[-1] - 1 for s in pick])
        out.append((fin / cash0 - 1, bh, n, wins / max(n, 1)))
    a = np.array(out)
    print(f"46종목 무작위 {draws}회 {start.date()}~{end.date()}: 전략 누적 중앙 {100*np.median(a[:,0]):+.1f}% (5~95% {100*np.percentile(a[:,0],5):+.1f}~{100*np.percentile(a[:,0],95):+.1f}) · "
          f"그냥 보유 중앙 {100*np.median(a[:,1]):+.1f}% · 전략이 이긴 비율 {100*(a[:,0]>a[:,1]).mean():.0f}% · 거래 중앙 {np.median(a[:,2]):.0f}건 · 승률 중앙 {100*np.median(a[:,3]):.1f}% (5~95% {100*np.percentile(a[:,3],5):.1f}~{100*np.percentile(a[:,3],95):.1f})")


def check():
    """게시물의 넷플릭스 예시가 그대로 나와야 한다."""
    px = {k: v for k, v in load_us().items() if k.startswith("NFLX|")}
    T, _ = run(px, 0)
    x = T[(T["mode"] == "half") & (T.entry == "2025-04-16")]
    assert len(x) == 1, "4/16 매수가 안 나왔다"
    r = x.iloc[0]
    print(r.entry.date(), round(r.px, 2), "손절폭", round(100 * r.risk, 1), [(str(a.date()), round(p, 2), w) for a, p, w in r.legs], f"{100*r.gross:+.1f}%")
    assert abs(r.px - 97.63) < .02 and abs(r.legs[0][1] - 103.29) < .03 and str(r.legs[0][0].date()) == "2025-04-22"
    assert str(r.exit.date()) == "2025-05-23" and abs(r.legs[1][1] - 118.40) < .02 and abs(100 * r.gross - 13.5) < .1
    print("재현 OK")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    mk = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mk == "check":
        check(); sys.exit()
    px = load_us() if mk == "us" else load_kr()
    T, touched = run(px, COST[mk])
    last = max(d.index[-1] for d, _ in px.values())
    print(mk, "종목", len(px), "자료 끝", last.date(), "장중 선 접촉", touched)
    P = ([("게시물기간", "2022-01-01", "2100")] if mk == "us" else []) + [("2016~23", "2016-01-01", "2023-12-31"), ("2024", "2024-01-01", "2024-12-31"), ("2025~", "2025-01-01", "2100")]
    table(T, P)
    portfolio(T, px, COST[mk], "2022-01-03", str(last.date()))
    if mk == "us":
        portfolio(T, px, COST[mk], "2016-01-04", "2021-12-31")
