"""ETF 상승 단계 감지(E 레인) — 사전등록 findings/etf-stage-explore-prereg-2026-12.md.
  python etf_stage_explore.py --selftest
  python etf_stage_explore.py --panel <etf_panel.parquet> --us-cache <폴더> --out <json>
"""
import argparse
import json
import math
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import t as tdist

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "sandbox")]
import etf_surge_trend_kr as sb  # noqa: E402
import trials  # noqa: E402

END = "2026-10-29"
HS = (20, 60, 90)
US = ("XLK XLF XLE XLV XLI XLY XLP XLU XLB SMH SOXX IBB XBI ITB XHB XRT KRE KBE XME XOP OIH IYR ITA IYT GDX KIE IGV FDN HACK SKYY TAN ICLN URA LIT "
      "PAVE IHI IHF BOTZ PHO COPX").split()
SIGN = {"S1": 1, "S2": 1, "S12": 1, "S3": 1, "S4": 1, "S5": -1}


def signals(E, V, F, liq):
    r21, r63 = E / E.shift(21) - 1, E / E.shift(63) - 1
    m20, m60, m120 = (E.rolling(k).mean() for k in (20, 60, 120))
    hi = E / E.rolling(252).max()
    v = V.rolling(20).mean() / V.rolling(120).mean()
    d = E.pct_change(fill_method=None)
    vol = d.rolling(20).std() / d.rolling(120).std()
    up = m20 > m20.shift(5)
    down = (m20 < m20.shift(5)).astype(float).shift().rolling(20).sum() >= 15
    s2 = up & down & ((E / m60 - 1).abs() <= .03)
    f5, f0 = (F >= .05, F > 0) if F is not None else (True, True)
    raw = {"S1": (v >= 1.5) & f5 & (r63 >= -.1) & (r63 < .1), "S2": s2, "S12": s2 & (v >= 1.2) & f0,
           "S3": (m20 > m60) & (m60 > m120) & (hi >= .9) & (r21 < .15),
           "S4": (r63.where(liq).rank(axis=1, pct=True) > .8) & (hi >= .95) & (r21 < .15),
           "S5": (r21 >= .2) & (v >= 2) & (vol >= 1.5)}
    out = {}
    for k, s in raw.items():
        s = s & liq
        out[k] = s & ~(s.shift().rolling(63, min_periods=1).max().fillna(0) > 0)
    return out


def pval(x, h, sign):
    x = np.asarray(x, float)
    k = math.ceil(h / 21)
    n = len(x) / k
    if n < 3 or x.std(ddof=1) == 0:
        return np.nan, 1.0
    t = x.mean() / (x.std(ddof=1) / len(x) ** .5) / k ** .5
    return float(t), float(tdist.sf(sign * t, n - 1))


def study(E, V, F, liq, idx, mkt, semi):
    fwd = {h: E.shift(-1 - h) / E.shift(-1) - 1 for h in HS}
    med = {h: f.where(liq).median(axis=1) for h, f in fwd.items()}
    b30 = (fwd[60].where(liq) >= .3).sum(axis=1) / fwd[60].where(liq).notna().sum(axis=1)
    mm = mkt / mkt.shift(63) - 1
    V20 = V.rolling(20).mean()
    A = E.values
    rows, evs = [], {}
    for k, s in signals(E, V, F, liq).items():
        i, j = np.nonzero(s.fillna(False).values.astype(bool))
        e = pd.DataFrame({"i": i, "j": j, "date": E.index[i], "code": E.columns[j], "v": V20.values[i, j]})
        e["idx"] = e.code.map(idx)
        e = e.sort_values("v", ascending=False).drop_duplicates(["date", "idx"]).sort_values("date")
        for h in HS:
            e[f"f{h}"] = fwd[h].values[e.i, e.j]
            e[f"x{h}"] = e[f"f{h}"] - med[h].values[e.i]
        e["ym"] = e.date.dt.strftime("%Y-%m")
        e["m"] = mm.reindex(E.index).values[e.i]
        e["b30"] = b30.values[e.i]
        e["semi"] = e.code.map(semi).astype(bool)
        evs[k] = e
        for h in HS:
            d = e.dropna(subset=[f"f{h}"])
            f, x = d[f"f{h}"], d[f"x{h}"]
            mae = np.array([np.nanmin(A[a + 1:a + 2 + h, b]) / A[a + 1, b] - 1 for a, b in zip(d.i, d.j)]) if len(d) else np.array([np.nan])
            g = d.groupby("ym")[f"x{h}"].mean()
            t, p = pval(g, h, SIGN[k])
            sub = lambda q: (round(float(d[q].groupby("ym")[f"x{h}"].mean().mean()), 4) if q.sum() >= 5 else None, int(q.sum()))      # noqa: E731
            rows.append(dict(sig=k, h=h, n=len(d), months=len(g), mean=f.mean(), win=(f > 0).mean(), payoff=f[f > 0].mean() / -f[f <= 0].mean() if (f <= 0).any() else None,
                             mae=float(np.nanmean(mae)), ex=g.mean(), exMed=x.median(), exWin=(x > 0).mean(), t=t, p=p,
                             hit30=(f >= .3).mean() if h == 60 else None, base30=d.b30.mean() if h == 60 else None,
                             up=sub(d.m > .05), flat=sub(d.m.abs() <= .05), down=sub(d.m < -.05),
                             **{n: sub((d.date >= a) & (d.date < b)) for n, a, b in sb.PER + [("~2009", "1990", "2010")]}, exSemi=sub(~d.semi)))
    return rows, evs


def kr(panel):
    adj, _, val, sh, names, idxn, _ = sb.load(panel)
    eq = ~names.str.contains(sb.LEV) & ~names.str.contains(sb.NOTEQ)
    E, V = adj.loc[:, eq], val.loc[:, eq]
    F = (sh.loc[:, eq] / sh.loc[:, eq].shift(20) - 1).clip(-.5, 1)
    liq = (V.rolling(20).mean() >= 1e8) & E.notna()
    return study(E, V, F, liq, idxn, adj["069500"], names.str.contains("반도체|AI|소부장|HBM|테크|IT"))


def us(cache):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)

    def get(c):
        f = cache / f"{c}.json"
        for k in range(4):
            if f.exists():
                break
            u = f"https://query1.finance.yahoo.com/v8/finance/chart/{c}?period1=880000000&period2=1793400000&interval=1d"
            try:
                f.write_bytes(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read())
            except OSError:
                time.sleep(1 + k)
        r = json.loads(f.read_text())["chart"]["result"][0]
        q = r["indicators"]
        ix = pd.to_datetime(r["timestamp"], unit="s").normalize()
        a, c0, v = (pd.Series(z, ix, dtype=float) for z in (q["adjclose"][0]["adjclose"], q["quote"][0]["close"], q["quote"][0]["volume"]))
        return a[~a.index.duplicated()], (c0 * v)[~a.index.duplicated()]
    with ThreadPoolExecutor(4) as ex:
        D = dict(zip(US + ["SPY"], ex.map(get, US + ["SPY"])))
    E = pd.DataFrame({c: D[c][0] for c in US})[:END]
    V = pd.DataFrame({c: D[c][1] for c in US}).reindex(E.index)
    liq = (V.rolling(20).mean() >= 1e6) & E.notna()
    liq = liq.where(liq.sum(axis=1) >= 8, False)                                # 비교할 ETF 가 8개는 있어야 한다
    return study(E, V, None, liq, pd.Series(US, US), D["SPY"][0], pd.Series([c in ("SMH", "SOXX") for c in US], US))


def selftest():
    t, p = pval(np.r_[np.ones(30) * .02 + np.random.default_rng(0).normal(0, .01, 30)], 20, 1)
    assert p < 1e-6 and pval(-np.r_[np.ones(30) * .02 + np.random.default_rng(0).normal(0, .01, 30)], 20, 1)[1] > .99
    ix = pd.bdate_range("2015-01-01", periods=700)
    rng = np.random.default_rng(1)
    E = pd.DataFrame(np.exp(np.cumsum(rng.normal(0, .01, (700, 30)), 0)), ix)
    V = pd.DataFrame(2e8 * np.exp(rng.normal(0, .3, (700, 30))), ix)
    liq = V.rolling(20).mean() >= 1e8
    a = signals(E, V, None, liq)
    E2 = E.copy()
    E2.iloc[500:] *= 3                                                          # 미래를 바꿔도 과거 신호는 그대로여야 한다
    b = signals(E2, V, None, liq)
    assert all((a[k].iloc[:500] == b[k].iloc[:500]).all().all() for k in a)
    rows, evs = study(E, V, None, liq, pd.Series(range(30)), E[0], pd.Series([False] * 30))
    assert len(rows) == 18
    e = evs["S3"].dropna(subset=["f20"]).iloc[0]
    assert abs(e.f20 - (E.iat[e.i + 21, e.j] / E.iat[e.i + 1, e.j] - 1)) < 1e-12
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for a in ("--panel", "--us-cache", "--out"):
        ap.add_argument(a)
    ap.add_argument("--selftest", action="store_true")
    o = ap.parse_args()
    if o.selftest:
        selftest()
        sys.exit()
    res = {}
    for name, (rows, _) in {"kr": kr(o.panel), "us": us(o.us_cache)}.items():
        adj, ok, m = trials.bh_with_prior([r["p"] for r in rows], name)
        for r, a, k in zip(rows, adj, ok):
            r["adj"], r["pass"] = a, bool(k)
        res[name] = {"familyK": m, "rows": rows}
        print(f"\n## {name} (가족 {m})\n| 신호·보유 | 사건(달) | 승률 | 평균 | 손익비 | 중간 최대하락 | 초과(달별) | 초과 승률 | t | p | BH 조정 | +30% 도달/기준 | 상승장/횡보/하락장 초과 | 2016~23/2024/2025~ | 반도체 제외 |")
        print("|" + "---|" * 15)
        s = lambda z: "-" if z[0] is None else f"{z[0]:+.1%}"                     # noqa: E731
        for r in rows:
            print(f"| {r['sig']} {r['h']} | {r['n']} ({r['months']}) | {r['win']:.0%} | {r['mean']:+.1%} | {r['payoff'] or 0:.2f} | {r['mae']:.1%} | {r['ex']:+.2%} | {r['exWin']:.0%} | "
                  f"{r['t']:+.2f} | {r['p']:.3f} | {r['adj']:.2f}{' 통과' if r['pass'] else ''} | {'' if r['hit30'] is None else format(r['hit30'], '.1%') + '/' + format(r['base30'], '.1%')} | "
                  f"{s(r['up'])} / {s(r['flat'])} / {s(r['down'])} | {s(r['2016~23'])} / {s(r['2024'])} / {s(r['2025~'])} | {s(r['exSemi'])} |")
    Path(o.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
