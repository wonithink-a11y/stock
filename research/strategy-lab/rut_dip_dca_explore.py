#!/usr/bin/env python3
"""러셀2000 하락 조건 적립 vs 매일 적립 — E 탐색 (사전등록 findings/rut-dip-dca-explore-prereg-2026-12.md).
  python research/strategy-lab/rut_dip_dca_explore.py            # 9칸 판정 (부트스트랩 500회, 몇 분)
  python research/strategy-lab/rut_dip_dca_explore.py --selftest
"""
import sys
from math import erf, sqrt
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trials  # noqa: E402

D = HERE / "data" / "us-daily"
START, N, STEP, BLOCK, B, SEED = "1990-01-02", 2520, 21, 252, 500, 20261205
PRIOR_US = 427          # 등록 시점 trials.py count us (사전등록 ⑤)
CELLS = [("res", f, d) for f in (0.2, 0.5) for d in (0.10, 0.20, 0.30)] + [("vix", 1.0, t) for t in (20, 25, 30)]


def name(cell):
    k, f, x = cell
    return f"예비금 f{int(f * 100)}·D{int(x * 100)}" if k == "res" else f"VIX≥{x}"


def ratio(c, r, m, f):
    """한 창: 매일 1달러, 비배치일엔 (1−f) 매수·f 현금(이자 r), 배치일엔 쌓인 현금+1달러 전부 매수.
    반환 = 평가액 / 매일 전부 매수 평가액 − 1. 놀이터 루프와 같은 값(selftest)."""
    G = np.cumprod(1 + r)
    A = np.cumsum(np.where(m, 0.0, f / G))                     # 비배치일 적립의 '현재가치 역수' 누적
    di = np.flatnonzero(m)
    dA = np.diff(np.r_[0.0, A[di]])
    sh = ((1 - f) / c[~m]).sum() + ((1 + G[di] * dA) / c[di]).sum()
    left = G[-1] * (A[-1] - (A[di[-1]] if len(di) else 0.0))
    return (sh * c[-1] + left) / ((1 / c).sum() * c[-1]) - 1


def S(c, r, vprev, cell, detail=False):
    k, f, x = cell
    out, starts = [], range(0, len(c) - N, STEP)
    for s in starts:
        cw = c[s:s + N]
        m = cw <= np.maximum.accumulate(cw) * (1 - x) if k == "res" else vprev[s:s + N] >= x
        out.append(ratio(cw, r[s:s + N], m, f))
    out = np.array(out)
    return (out, list(starts)) if detail else out.mean()


def events(c, vprev, cell):
    k, _, x = cell
    m = c <= np.maximum.accumulate(c) * (1 - x) if k == "res" else vprev >= x
    return int((m[1:] & ~m[:-1]).sum() + m[0])


def load(sym="^RUT", adj=False):
    d = pd.read_parquet(D / f"{sym}.parquet").dropna(subset=["close"])
    px = d["adjclose"] if adj else d["close"]
    px = px[px.index >= START]
    irx = (pd.read_parquet(D / "^IRX.parquet")["close"] / 100 / 252).reindex(px.index).ffill().fillna(0)
    vix = pd.read_parquet(D / "^VIX.parquet")["close"].reindex(px.index).ffill()
    df = pd.DataFrame({"c": px, "r": irx, "vp": vix.shift(1)}).dropna()
    return df


def boot_paths(df, rng):
    lr = np.log(df["c"]).diff().to_numpy()[1:]
    r, vp = df["r"].to_numpy()[1:], df["vp"].to_numpy()[1:]
    n = len(lr)
    starts = rng.integers(0, n, size=n // BLOCK + 1)
    idx = (starts[:, None] + np.arange(BLOCK)).ravel()[:n] % n
    return 100 * np.exp(np.cumsum(lr[idx])), r[idx], vp[idx]


def run():
    df = load()
    c, r, vp = (df[k].to_numpy() for k in ("c", "r", "vp"))
    rng = np.random.default_rng(SEED)
    boots = np.empty((B, len(CELLS)))
    for b in range(B):
        bc, br, bv = boot_paths(df, rng)
        boots[b] = [S(bc, br, bv, cell) for cell in CELLS]
    iwm = load("IWM", adj=True)
    ic, ir, iv = (iwm[k].to_numpy() for k in ("c", "r", "vp"))
    res = []
    for j, cell in enumerate(CELLS):
        w, st = S(c, r, vp, cell, detail=True)
        s_obs, sd = float(w.mean()), float(boots[:, j].std(ddof=1))
        z = s_obs / sd
        years = df.index[st].year
        per = {lab: float(w[(years >= lo) & (years <= hi)].mean()) for lab, lo, hi in
               (("1990~99", 1990, 1999), ("2000~09", 2000, 2009), ("2010~16", 2010, 2016))}
        res.append({"cell": name(cell), "S": s_obs, "sdBoot": sd, "z": z, "p": 0.5 * (1 - erf(z / sqrt(2))),
                    "events": events(c, vp, cell), "windows": len(w), "median": float(np.median(w)),
                    "worst": float(w.min()), "best": float(w.max()), "winRate": float((w > 0).mean()),
                    "S_noInterest": float(S(c, np.zeros_like(r), vp, cell)), "S_IWM": float(S(ic, ir, iv, cell)),
                    "periods": per})
    adj, ok, fam = trials.bh_with_prior([x["p"] for x in res], prior=PRIOR_US, q=0.10)
    for x, q, o in zip(res, adj, ok):
        x["pBH"], x["pass"] = q, bool(o and x["S"] > 0 and x["events"] >= 5)
    return res, fam, (str(df.index[0].date()), str(df.index[-1].date()))


def selftest():
    def loop(c, r, m, f):                                      # 놀이터 reserve_crash_deploy_us.sim / invest 와 같은 루프
        sh = res = 0.0
        for i in range(len(c)):
            res *= 1 + r[i]
            if m[i]:
                sh += (res + 1.0) / c[i]
                res = 0.0
            else:
                sh += (1 - f) / c[i]
                res += f
        return (sh * c[-1] + res) / ((1 / c).sum() * c[-1]) - 1
    rng = np.random.default_rng(1)
    for _ in range(20):
        n = 300
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
        r = rng.uniform(0, 2e-4, n)
        m = rng.random(n) < rng.uniform(0, 0.5)
        f = rng.choice([0.2, 0.5, 1.0])
        assert abs(ratio(c, r, m, f) - loop(c, r, m, f)) < 1e-10
    c = np.linspace(100, 50, 50)
    assert abs(ratio(c, np.zeros(50), np.zeros(50, bool), 0.0)) < 1e-12     # f=0 → 기준과 같다
    assert events(np.array([10, 8, 9, 7, 10, 11, 8.]), None, ("res", 0.2, 0.2)) == 3   # 8·7·8 세 번 진입
    df = pd.DataFrame({"c": 100 * 1.001 ** np.arange(600), "r": 0.0, "vp": 15.0})
    bc, br, bv = boot_paths(df, np.random.default_rng(0))
    assert len(bc) == 599 and np.isclose(bc[-1], 100 * 1.001 ** 599) and (bv == 15).all()   # 일정 수익 → 재배열해도 같다
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit()
    res, fam, (a, z) = run()
    print(f"^RUT {a}~{z} · 가족 {fam} (이번 {len(CELLS)} + 누적 us {PRIOR_US}), BH 10% · 부트스트랩 {B}회 블록 {BLOCK}")
    for x in res:
        print(f"\n== {x['cell']} · 사건 {x['events']} · 창 {x['windows']}")
        print(f"  S {x['S']:+.2%} · sd {x['sdBoot']:.2%} · z {x['z']:.2f} · p {x['p']:.2e} · BH p {x['pBH']:.3f} · 통과 {x['pass']}")
        print(f"  창 중앙 {x['median']:+.2%} · 최악 {x['worst']:+.2%} · 최고 {x['best']:+.2%} · 이긴 {x['winRate']:.0%}"
              f" · 이자0 S {x['S_noInterest']:+.2%} · IWM S {x['S_IWM']:+.2%}")
        print("  시기 " + " · ".join(f"{k} {v:+.2%}" for k, v in x["periods"].items()))
