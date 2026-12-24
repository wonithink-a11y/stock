#!/usr/bin/env python3
"""내부자 장내매수 E 결과의 사후 진단(판정 불사용). 본 결과 = findings/insider-owner-explore-results-2026-12.json.

    python research/strategy-lab/insider_owner_explore_diag.py

  krx      = KRX 공식 일별 자료(폐지 종목 포함, 실제 거래대금·공식 등락률)로 처음부터 다시 계산. 수정주가×원거래량의 미래 정보와 폐지 누락을 같이 점검.
  shift±250 = 같은 종목, 250거래일 전·후의 날짜로 옮긴 가짜 사건(그 전후 60거래일에 실제 사건이 있으면 뺀다). '원래 그런 회사' 몫의 크기.
  random   = 사건마다 같은 날·같은 칸의 대조 종목 하나로 바꾼 가짜 사건. 0 근처여야 계산이 맞다.
  by12m    = 직전 250거래일 수익 5분위까지 맞춘 대조(오래 떨어진 종목의 반등인지). 방식은 bySize 와 같다.
  vsKospi  = 대조 대신 같은 기간 코스피 수익을 뺀 값(실제로 지수 대신 샀을 때).
  bySize   = 같은 날 시가총액 5분위까지 맞춘 대조(기존 대조 칸 안에서 시총 5분위가 같은 종목 ≥ 5).
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import insider_owner_explore as X  # noqa: E402

OUT = X.OUT.with_name("insider-owner-explore-diag-2026-12.json")


def krx_market():
    from krx_daily_panel import build, clean_returns
    kd, kt, K, _, mk = build()
    kd = [d.strftime("%Y%m%d") for d in kd]
    lo = next(i for i, d in enumerate(kd) if d >= "20151101")
    keep = np.array([t.endswith("0") and "KONEX" not in str(mk.get(t, "")).upper() for t in kt])      # 보통주만, 코넥스 제외
    R, VAL, CAP = clean_returns(K["R"][lo:, keep]), K["VAL"][lo:, keep].astype(float), K["MCAP"][lo:, keep].astype(float)
    ok = ~np.isnan(R)
    C = np.where(ok, 1000 * np.cumprod(1 + np.where(ok, np.maximum(R, -0.9999), 0), axis=0), np.nan)
    M = X.Market(kd[lo:], [t for t, k in zip(kt, keep) if k], C, np.where(ok, np.nan_to_num(VAL), np.nan) / C)
    return M, CAP


def kospi_proxy(KM, CAP):
    """코스피 보통주 시가총액 가중 지수(배당 제외). 코스피 지수 전체 기간 자료가 로컬에 없어 KRX 자료로 만든다."""
    import pandas as pd
    from krx_daily_panel import build
    mk = build()[4]
    k = np.array(["KOSPI" in str(mk.get(t, "")).upper() or "유가" in str(mk.get(t, "")) or str(mk.get(t, "")).upper() == "STK" for t in KM.ti])
    assert 500 < k.sum() < 1500, f"코스피 종목 수 {k.sum()}"
    r = KM.C[1:, k] / KM.C[:-1, k] - 1
    w = np.where(np.isnan(r), np.nan, CAP[:-1, k])
    d = np.nansum(w * r, axis=1) / np.nansum(w, axis=1)
    return pd.Series(np.concatenate([[1.0], np.cumprod(1 + d)]), index=KM.dates)


def main():
    assert X.OUT.exists(), "본 실행이 먼저다"
    dates, tick, C, V = X.load_prices()
    M = X.Market(dates, tick, C, V)
    reports = X.load_reports()
    ev, _, bd, _ = X.build(reports, dates)
    P = [e for e in ev if e["person"]]
    J, _ = X.outcomes(P, M, bd, X.HS)
    out = {}

    KM, CAP = krx_market()
    evk, _, bdk, _ = X.build(reports, KM.dates)
    JK, st = X.outcomes([e for e in evk if e["person"]], KM, bdk, X.HS)
    out["krx"] = {"cells": X.pack(JK), "flow": dict(st), "dates": [KM.dates[0], KM.dates[-1]]}
    miss = JK[~JK["t"].isin(set(tick))]
    out["krx"]["missingInA2"] = {"events": len(miss), "stocks": int(miss["t"].nunique()), "x20Bp": float(miss["x20"].mean() * 1e4) if len(miss) else None,
                                 "x60Bp": float(miss["x60"].mean() * 1e4) if len(miss) else None}

    own = collections.defaultdict(list)
    for e in P:
        own[e["t"]].append(e["s"])
    own = {t: np.array(v) for t, v in own.items()}
    T = len(dates)
    for sh in (-250, 250):
        fake = []
        for e in P:
            s = e["s"] + sh
            if 0 <= s < T and np.abs(own[e["t"]] - s).min() > 60:
                fake.append(dict(e, s=s, dt=dates[s]))
        F, _ = X.outcomes(fake, M, bd, X.HS)
        out[f"shift{sh:+d}"] = X.pack(F)

    rng = np.random.default_rng(20261225)
    cache, rows, size, year = {}, [], [], []
    kj, ki = KM.ti, {d: i for i, d in enumerate(KM.dates)}
    a2k = np.array([kj.get(t, -1) for t in tick])
    for e in J.itertuples():
        if e.s not in cache:
            liq, g3, g5 = M.liquid(e.s)
            ok = liq.copy()
            ok[[M.ti[t] for t in bd.get(e.s, ()) if t in M.ti]] = False
            cap = np.where(a2k >= 0, CAP[ki[dates[e.s]], a2k], np.nan) if dates[e.s] in ki else np.full(len(tick), np.nan)
            g = np.full(len(tick), -1)
            m = liq & ~np.isnan(cap)
            g[m] = np.minimum((np.argsort(np.argsort(cap[m])) * 5) // max(m.sum(), 1), 4)
            y = np.full(len(tick), -1)
            if e.s >= 250:
                r12 = C[e.s] / C[e.s - 250] - 1
                m = liq & ~np.isnan(r12)
                y[m] = np.minimum((np.argsort(np.argsort(r12[m])) * 5) // max(m.sum(), 1), 4)
            cache = {e.s: (ok, g3, g5, g, y, {h: M.ret(e.s + 1, e.s + 1 + h)[0] for h in X.HS})}
        ok, g3, g5, g, y, R = cache[e.s]
        c = np.flatnonzero(ok & (g3 == g3[e.j]) & (g5 == g5[e.j]))
        k = rng.choice(c)
        base = {"month": e.month, "t": e.t, "n30": e.n30}
        rows.append({**base, **{f"raw{h}": R[h][k] for h in X.HS}, **{f"x{h}": R[h][k] - R[h][c].mean() for h in X.HS}})
        for q, acc in ((g, size), (y, year)):
            cs = c[q[c] == q[e.j]]
            if len(cs) < X.MIN_CTRL or q[e.j] < 0:
                continue
            acc.append({**base, "q12": int(y[e.j]), **{f"raw{h}": R[h][e.j] for h in X.HS}, **{f"x{h}": R[h][e.j] - R[h][cs].mean() for h in X.HS}})
    import pandas as pd
    out["random"], out["bySize"], out["by12m"] = (X.pack(pd.DataFrame(a)) for a in (rows, size, year))
    out["by12mQuintileOfEvents"] = {int(k): int(v) for k, v in pd.Series([r["q12"] for r in year]).value_counts().sort_index().items()}
    kp = kospi_proxy(KM, CAP)
    real = pd.read_parquet(X.HERE / ".cache" / "kospi_1001.parquet")["종가"]                                  # 2024~ 만 있어 대조용
    real.index = pd.to_datetime(real.index).strftime("%Y%m%d")
    z = pd.concat([kp.rename("a"), real.rename("b")], axis=1).dropna()
    out["kospiProxyCheck"] = {"dates": [z.index[0], z.index[-1]], "proxyRet": float(z.a.iloc[-1] / z.a.iloc[0] - 1), "kospiRet": float(z.b.iloc[-1] / z.b.iloc[0] - 1)}
    kp = kp.reindex(dates).to_numpy(float)
    K = J.copy()
    for h in X.HS:
        K[f"x{h}"] = K[f"raw{h}"] - (kp[K["s"] + 1 + h] / kp[K["s"] + 1] - 1)
    K = K.dropna(subset=["x20", "x60"])
    yy = K["month"].str[:4].astype(int)
    out["vsKospi"] = X.pack(K)
    for nm, m in (("2016~23", yy <= 2023), ("2024", yy == 2024), ("2025~", yy >= 2025)):
        out["vsKospi " + nm] = X.pack(K[m])
    # 한 종목·하루에 몰린 사건을 하나로(종목-신호일 단위), 극단값 상하 1% 자르기
    out["perStockDay"] = X.pack(J.drop_duplicates(["t", "s"]))
    W = J.copy()
    for h in X.HS:
        W[f"x{h}"] = W[f"x{h}"].clip(W[f"x{h}"].quantile(.01), W[f"x{h}"].quantile(.99))
    out["winsor1pct"] = X.pack(W)
    out["positiveMonths"] = {f"{g}_h{h}": round(float((d.groupby("month")[f"x{h}"].mean() > 0).mean()), 3) for g, d in X.split(J).items() for h in X.HS}
    out["byYear_h60"] = {g: {y: round(float(v), 1) for y, v in (d.groupby(d["month"].str[:4])["x60"].mean() * 1e4).items()} for g, d in X.split(J).items()}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    for k, v in out.items():
        v = v.get("cells", v) if isinstance(v, dict) else v
        if all(isinstance(c, dict) and "months" in c for c in v.values()):
            print(f"{k:12}", " | ".join(f"{a}: n{c['events']} g{c['grossBp']} t{c['t']:.1f} med{c['eventMedianBp']}" for a, c in v.items()))
        else:
            print(k, json.dumps(v, ensure_ascii=False))
    print("krx 부가", out["krx"]["flow"], out["krx"]["missingInA2"], out["krx"]["dates"])


if __name__ == "__main__":
    main()
