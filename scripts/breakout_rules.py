"""추세선 돌파 규칙 ZB-1.0 — 스캐너(scripts/breakout-scan.py)와 놀이터 시험(research/sandbox/zanger_trendline_breakout.py)이 같이 쓴다.

규칙 설명은 놀이터 파일 머리말. **기록이 쌓이는 동안 바꾸지 않는다** — 바꾸면 새 버전(VERSION)이고 기록도 새로 시작한다.
"""
import numpy as np
import pandas as pd

VERSION = "ZB-1.0"
K = 5


def pivots(x, sign):
    """앞뒤 K일보다 엄격히 높은(sign=1)/낮은(-1) 날의 위치."""
    y, n = x * sign, len(x)
    if n < 2 * K + 1:
        return np.array([], int)
    w = np.lib.stride_tricks.sliding_window_view(y, 2 * K + 1)
    side = np.delete(w, K, axis=1).max(axis=1)
    return np.flatnonzero(w[:, K] > side) + K


def signals(o, h, l, c, v):
    """→ ([(돌파일 위치, 선 값, 거래량 배수)], 장중에 선을 건드린 횟수)."""
    n, ph = len(c), pivots(h, 1)
    vavg = pd.Series(v).rolling(20).mean().shift(1).to_numpy()
    touched, out = 0, []
    for t in range(25, n):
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
            out.append((t, line, v[t] / vavg[t]))
    return out, touched


def trade(o, h, l, c, pl, t, mode):
    """돌파일 t → (진입 위치, [(청산 위치, 가격, 비중, 시가청산?)], 손절폭, 진행 중?) 또는 None(건너뜀)."""
    e, n = t + 1, len(c)
    if e >= n:                                                     # 다음 날 시가가 아직 없다
        return None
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
            legs.append((d, p, left, False)); return e, legs, risk / px, False
        if not hit and h[d] >= tgt:
            hit, p = True, max(o[d], tgt)
            if mode == "all_2R":
                legs.append((d, p, 1.0, False)); return e, legs, risk / px, False
            if mode == "half":
                legs.append((d, p, 0.5, False)); left = 0.5
            if mode != "all_trend_raw":
                stop = px
        if hit and anchor is not None and d + 1 < n:
            q = pl[np.searchsorted(pl, e):np.searchsorted(pl, d - K, side="right")]
            if len(q) and l[q[-1]] > l[anchor]:
                b = q[-1]
                if c[d] < l[b] + (l[b] - l[anchor]) / (b - anchor) * (d - b):
                    legs.append((d + 1, o[d + 1], left, True)); return e, legs, risk / px, False
    legs.append((n - 1, c[-1], left, False))                       # 자료 끝·폐지 — 아직 안 끝난 거래
    return e, legs, risk / px, True
