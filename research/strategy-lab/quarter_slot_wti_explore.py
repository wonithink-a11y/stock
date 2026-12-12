"""분기 월 위치 규칙 · WTI 만기 효과 — E 탐색 (findings/quarter-slot-wti-expiry-explore-preregistration-2026-12.md 그대로).
  python research/strategy-lab/quarter_slot_wti_explore.py [--selftest]"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trials import bh_with_prior

END, SEED, PERMS, COST = "2026-11-30", 20261212, 20000, 5e-4
PRIOR = {"kr": 578, "us": 436}
# (대상 달의 분기 내 위치, 신호가 몇 달 전인가, 주장 방향)
RULES = {"R1": (1, 3, +1), "R2": (2, 1, +1), "R3": (1, 2, -1)}


def monthly(close):
    return close.resample("ME").last().pct_change().dropna()


def slot_rule(m, rule):
    slot, lag, sign = RULES[rule]
    d = pd.DataFrame({"y": m, "s": m.shift(lag)}).dropna()
    d = d[(((d.index.month - 1) % 3) + 1 == slot) & (d["s"] != 0)]
    return d["y"].to_numpy(), np.sign(d["s"].to_numpy()) == sign, d.index  # flag = 주장상 좋은 쪽


def diff(y, f):
    return y[f].mean() - y[~f].mean()


def perm_p(y, f, rng):
    obs, g = diff(y, f), f.copy()
    hit = 0
    for _ in range(PERMS):
        rng.shuffle(g)
        hit += diff(y, g) >= obs
    return (hit + 1) / (PERMS + 1)


def halves_agree(y, f):
    h = len(y) // 2
    return (diff(y[:h], f[:h]) > 0) == (diff(y[h:], f[h:]) > 0)


def expiry_days(days):
    """매월 25일 전 3번째 영업일. 25일이 휴장이면 직전 영업일이 기준."""
    out = []
    for p in days.to_period("M").unique():
        ref = days[days <= pd.Timestamp(p.year, p.month, 25)]
        if len(ref) < 4 or ref[-1].to_period("M") != p:
            continue
        i = len(ref) - 1
        out.append(ref[i - 3])
    return pd.DatetimeIndex(out)


def expiry_mask(r, us_days, kr):
    targets = []
    for d in expiry_days(us_days):
        i = us_days.get_loc(d)
        for u in us_days[i:i + 2]:
            if kr:
                nxt = r.index[r.index > u]
                if len(nxt):
                    targets.append(nxt[0])
            else:
                targets.append(u)
    return r.index.isin(targets)


def expiry_test(r, f):
    a, b = r[f], r[~f]
    t, p2 = stats.ttest_ind(a, b, equal_var=False)
    return {"a": a.mean(), "b": b.mean(), "p": p2 / 2 if t < 0 else 1 - p2 / 2, "n": int(f.sum())}


def periods(y, f, idx):
    out = []
    for k, s, e in (("2016~23", "2016", "2023"), ("2024", "2024", "2024"), ("2025~", "2025", "2100")):
        m = (idx.year >= int(s)) & (idx.year <= int(e))
        ok = f[m].any() and (~f[m]).any()
        out.append(f"{k} {diff(y[m], f[m]) * 100:+.2f}%p" if ok else f"{k} -")
    return " · ".join(out)


def run():
    from us_daily_yahoo import load
    c = {n: load(s)["close"].dropna().loc[:END] for n, s in (("S&P500", "^GSPC"), ("코스피", "^KS11"), ("코스닥", "^KQ11"))}
    rng = np.random.default_rng(SEED)
    cells = []
    samples = [("코스피", "kr", c["코스피"]), ("코스닥", "kr", c["코스닥"]), ("S&P500 1928~92", "us", c["S&P500"].loc[:"1992-12-31"])]
    for name, smp, close in samples:
        m = monthly(close)
        for rule in RULES:
            y, f, idx = slot_rule(m, rule)
            cells.append({"smp": smp, "name": f"{rule} {name}", "p": perm_p(y, f, rng), "dir": diff(y, f) > 0,
                          "half": halves_agree(y, f),
                          "txt": f"좋은 쪽 {y[f].mean()*100:+.2f}%(n={f.sum()}) vs 반대 {y[~f].mean()*100:+.2f}%(n={(~f).sum()}) · net {(y[f].mean()-COST)*100:+.2f}%"
                                 + (f" | {periods(y, f, idx)}" if smp == "kr" else "")})
    us_days = c["S&P500"].index
    for name, smp, close in [("S&P500 1983~97", "us", c["S&P500"].loc["1983-04-01":"1997-12-31"]), ("코스피", "kr", c["코스피"]), ("코스닥", "kr", c["코스닥"])]:
        r = close.pct_change().dropna()
        f = expiry_mask(r, us_days, smp == "kr")
        x = expiry_test(r.to_numpy(), f)
        h = len(r) // 2
        v = r.to_numpy()
        half = ((v[:h][f[:h]].mean() - v[:h][~f[:h]].mean()) < 0) == ((v[h:][f[h:]].mean() - v[h:][~f[h:]].mean()) < 0)
        net = -2 * x["a"] - COST
        per = " | " + periods(v, f, r.index) if smp == "kr" else ""
        cells.append({"smp": smp, "name": f"만기 {name}", "p": x["p"], "dir": x["a"] < x["b"], "half": half,
                      "txt": f"대상일 {x['a']*1e4:+.1f}bp(n={x['n']}) vs 나머지 {x['b']*1e4:+.1f}bp · 2일 숏 net {net*1e4:+.1f}bp · 손익분기 {-2*x['a']*1e4:.1f}bp{per}"})
    for smp in ("kr", "us"):
        cs = [x for x in cells if x["smp"] == smp]
        adj, ok, m = bh_with_prior([x["p"] for x in cs], q=0.10, prior=PRIOR[smp])
        for x, a_, o in zip(cs, adj, ok):
            verdict = "탐색 통과" if o and x["dir"] and x["half"] else "REJECT"
            print(f"[{smp}] {x['name']}: p {x['p']:.4f} · BH {a_:.3f}(m={m}) · 방향 {'O' if x['dir'] else 'X'} · 절반 {'일치' if x['half'] else '불일치'} → {verdict} | {x['txt']}")
    print("--- 기록 전용(원 글 표본 재현, 판정 불사용)")
    m = monthly(c["S&P500"].loc["1992-09-01":])
    for rule in RULES:
        y, f, _ = slot_rule(m, rule)
        print(f"{rule} S&P500 1993~: 좋은 쪽 {y[f].mean()*100:+.2f}% vs 반대 {y[~f].mean()*100:+.2f}% (n={f.sum()}/{(~f).sum()})")
    r = c["S&P500"].loc["1998-01-01":].pct_change().dropna()
    x = expiry_test(r.to_numpy(), expiry_mask(r, us_days, False))
    print(f"만기 S&P500 1998~: 대상일 {x['a']*1e4:+.1f}bp vs 나머지 {x['b']*1e4:+.1f}bp · 단측 p {x['p']:.3f}")


def selftest():
    days = pd.bdate_range("2026-01-01", "2026-03-31")
    e = expiry_days(days)
    # 2026-01-25 는 일요일 → 기준 01-23(금), 3영업일 전 01-20. 02-25(수) → 02-20.
    assert list(e[:2]) == [pd.Timestamp("2026-01-20"), pd.Timestamp("2026-02-20")], e
    idx = pd.date_range("2025-12-31", periods=13, freq="ME")
    m = pd.Series([0, .1, -.1, 0, -.1, .2, 0, .1, .1, 0, .1, .1, 0], idx)
    y, f, i = slot_rule(m, "R2")          # M2 대상, 직전 달 부호
    assert list(i.month) == [2, 5, 8, 11] and list(f) == [True, False, True, True], (list(i.month), list(f))
    y, f, i = slot_rule(m, "R3")          # M1 대상, 두 달 전(M2) 음수가 좋은 쪽
    assert list(i.month)[:2] == [4, 7] and f[0] and not f[1], (list(i.month), list(f))
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
