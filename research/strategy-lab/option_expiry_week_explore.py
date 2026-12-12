"""옵션 만기 주 효과 — E 탐색 (findings/option-expiry-week-explore-preregistration-2026-12.md 그대로).
  python research/strategy-lab/option_expiry_week_explore.py [--selftest]"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from quarter_slot_wti_explore import COST, END, expiry_test
from trials import bh_with_prior, count

QUARTER = (3, 6, 9, 12)


def expiry_dates(days, weekday, nth):
    """달마다 nth 번째 weekday(월=0). 휴장이면 직전 거래일."""
    out = []
    for p in days.to_period("M").unique():
        first = p.to_timestamp()
        target = first + pd.Timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))
        ref = days[days <= target]
        if len(ref) and days[-1] >= target:
            out.append(ref[-1])
    return pd.DatetimeIndex(out)


def mask(days, exp, kind):
    """kind: week(그 주 월~만기일) · day · next(다음 주 전체)."""
    if kind == "day":
        return days.isin(exp)
    f = np.zeros(len(days), bool)
    week = days.to_period("W")
    for e in exp:
        if kind == "week":
            f |= (week == e.to_period("W")) & (days <= e)
        else:
            f |= week == e.to_period("W") + 1
    return f


def cell(name, smp, r, f, sign):
    v = r.to_numpy()
    x = expiry_test(v, f)                       # p = '대상일이 더 낮다' 단측
    p = x["p"] if sign < 0 else 1 - x["p"]
    h = len(v) // 2
    half = all(sign * (a[m].mean() - a[~m].mean()) > 0 for a, m in ((v[:h], f[:h]), (v[h:], f[h:])))
    block = np.cumsum(f & ~np.r_[False, f[:-1]])
    net = sign * pd.Series(v[f]).groupby(block[f]).sum().mean() - COST
    y = r.index.year
    per = " · ".join(f"{k} {(v[f & m].mean() - v[~f & m].mean()) * 1e4:+.1f}" for k, m in
                     (("2016~23", (y >= 2016) & (y <= 2023)), ("2024", y == 2024), ("2025~", y >= 2025)))
    return {"name": name, "smp": smp, "p": p, "dir": sign * (x["a"] - x["b"]) > 0, "half": half,
            "txt": f"대상일 {x['a']*1e4:+.1f}bp(n={x['n']}) vs {x['b']*1e4:+.1f}bp · 구간당 net {net*1e4:+.1f}bp | 차이bp {per}"}


def run():
    from us_daily_yahoo import load
    cells = []
    for name, sym in (("코스피", "^KS11"), ("코스닥", "^KQ11")):
        r = load(sym)["close"].dropna().loc[:END].pct_change().dropna().loc["1997-07-01":]
        exp = expiry_dates(r.index, 3, 2)
        q = exp[exp.month.isin(QUARTER)]
        cells += [cell(f"{name} 만기 주", "kr", r, mask(r.index, exp, "week"), -1),
                  cell(f"{name} 분기 만기 주", "kr", r, mask(r.index, q, "week"), -1),
                  cell(f"{name} 만기일", "kr", r, mask(r.index, exp, "day"), -1)]
    r = load("^GSPC")["close"].dropna().loc[:END].pct_change().dropna().loc["1983-04-01":]
    exp = expiry_dates(r.index, 4, 3)
    q = exp[exp.month.isin(QUARTER)]
    cells += [cell("S&P500 만기 주", "us", r, mask(r.index, exp, "week"), +1),
              cell("S&P500 분기 만기 주", "us", r, mask(r.index, q, "week"), -1),
              cell("S&P500 만기 다음 주", "us", r, mask(r.index, exp, "next"), -1)]
    for smp in ("kr", "us"):
        cs = [x for x in cells if x["smp"] == smp]
        adj, ok, m = bh_with_prior([x["p"] for x in cs], q=0.10, prior=count(smp))
        for x, a, o in zip(cs, adj, ok):
            v = "탐색 통과" if o and x["dir"] and x["half"] else "REJECT"
            print(f"[{smp}] {x['name']}: p {x['p']:.4f} · BH {a:.3f}(m={m}) · 방향 {'O' if x['dir'] else 'X'} · 절반 {'일치' if x['half'] else '불일치'} → {v} | {x['txt']}")


def selftest():
    days = pd.bdate_range("2026-01-01", "2026-02-27")
    kr, us = expiry_dates(days, 3, 2), expiry_dates(days, 4, 3)
    assert list(kr) == [pd.Timestamp("2026-01-08"), pd.Timestamp("2026-02-12")], kr
    assert list(us) == [pd.Timestamp("2026-01-16"), pd.Timestamp("2026-02-20")], us
    assert mask(days, kr[:1], "week").sum() == 4 and mask(days, us[:1], "next").sum() == 5
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
