#!/usr/bin/env python
"""성장주 매도 방법 비교 — E 탐색 (사전등록 findings/growth-exit-explore-prereg-2026-12.md, be3c9f44).

M0 손절 없음 · M1 손절 3ATR + 목표 1.5배 전부 · M2 손절만 · M3 목표에서 절반 + 20일 평균 이탈. 판 돈 = cash(현금) / re(같은 조에 재투자).

  python -X utf8 research/strategy-lab/growth_exit_explore.py --selftest
  python -X utf8 research/strategy-lab/growth_exit_explore.py --prep     # 일봉·매출 → 캐시(수 분, 성적은 안 낸다)
  python -X utf8 research/strategy-lab/growth_exit_explore.py            # 실행
자료가 다른 체크아웃에 있으면 LAB_ROOT=<그 저장소>/research/strategy-lab
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get("LAB_ROOT") or HERE)
sys.path.insert(0, str(LAB))
OUT = HERE / "findings" / "growth-exit-explore-results-2026-12.json"
CACHE = LAB / ".cache" / "growth_exit_panel.npz"
COST, ATR_K, RR, G_MIN, MIN_VAL, END = 33.5e-4 / 2, 3.0, 1.5, 0.30, 1e8, "2026-08-31"
METHODS, ACCTS = ["M0", "M1", "M2", "M3"], ["cash", "re"]
FIRST = "2017-05"


def wilder_atr(H, L, C, n=14):
    """유효한 날만 이어서 계산(정지일은 건너뛴다)."""
    out = np.full_like(C, np.nan)
    for j in range(C.shape[1]):
        k = np.flatnonzero(~np.isnan(C[:, j]))
        if len(k) <= n:
            continue
        h, l, c = H[k, j], L[k, j], C[k, j]
        tr = np.fmax(h[1:] - l[1:], np.fmax(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
        out[k[1:], j] = pd.Series(np.r_[np.full(n - 1, np.nan), tr[:n].mean(), tr[n:]]).ewm(alpha=1 / n, adjust=False, ignore_na=True).mean().to_numpy()
    return out


def ma20(C):
    out = np.full_like(C, np.nan)
    for j in range(C.shape[1]):
        k = np.flatnonzero(~np.isnan(C[:, j]))
        if len(k) >= 20:
            out[k, j] = pd.Series(C[k, j]).rolling(20).mean().to_numpy()
    return out


def prep():
    import factor_discovery_kr as fd
    import krx_daily_panel as kp
    from combined_rank_model import load_dense
    dates, tick, C, O, H, L, _, common, _ = load_dense()
    keep = (dates >= "2016-06-01") & (dates <= END)
    dates, C, O, H, L = dates[keep], C[keep], O[keep], H[keep], L[keep]
    for a in (C, H, L):
        a[np.isnan(O)] = np.nan
    kd, kt, M, _, _ = kp.build()
    di = pd.Index(kd.strftime("%Y-%m-%d")).get_indexer(dates)
    ti = pd.Index(kt).get_indexer(tick)
    grab = lambda A: np.where((di[:, None] >= 0) & (ti[None, :] >= 0), A[di][:, ti], np.nan)  # noqa: E731
    val20 = pd.DataFrame(grab(M["VAL"])).rolling(20, min_periods=20).mean().to_numpy()
    Rk = grab(M["R"])
    ri = np.vstack([np.full((1, C.shape[1]), np.nan), C[1:] / C[:-1] - 1])
    ok = ~np.isnan(ri) & ~np.isnan(Rk)
    print("일봉 vs KRX 등락률 차이 >2%p 비율", float((abs(ri - Rk)[ok] > .02).mean()), "건", int((abs(ri - Rk)[ok] > .02).sum()), "비교", int(ok.sum()))
    ms = pd.Series(range(len(dates)), index=dates).groupby(lambda d: d[:7]).first()
    ms = ms[ms.index >= FIRST]
    REV = fd.build_a3_maps()[0]
    G = np.full((len(ms), len(tick)), np.nan)
    for a, s in enumerate(ms):
        for j, t in enumerate(tick):
            r = REV.get(t)
            c = fd.select_as_of(r, dates[s]) if r else None
            p = fd.select_fiscal_year(r, c[1] - 1, dates[s]) if c else None
            if p and p[2] > 0 and c[2] > 0:
                G[a, j] = c[2] / p[2] - 1
    np.savez(CACHE, dates=dates.astype(str), tick=tick.astype(str), C=C, O=O, H=H, L=L, val20=val20, common=common,
             ms=ms.to_numpy(), G=G, atr=wilder_atr(H, L, C), ma=ma20(C))
    print("saved", CACHE, "달", len(ms), "성장주 평균", float((G >= G_MIN).sum(1).mean()))


def cohort(P, s, x, J, target_first=False):
    """신호 행 s → 시가 매수 s+1, 행 x 종가까지. 돌려줌: {(방법, 회계): 일간 수익 배열}, 거래표."""
    e = s + 1
    O, H, L, C, MA = (P[k][e:x + 1][:, J] for k in ("O", "H", "L", "C", "ma"))
    E, A = O[0], P["atr"][s, J]
    S, T, n = E - ATR_K * A, E + RR * ATR_K * A, len(J)
    mark = pd.DataFrame(np.vstack([E, C])).ffill().to_numpy()[1:]
    out, trades = {}, []
    for m in METHODS:
        u = np.full(n, (1 - COST) / n) / E
        u0, cash = u.copy(), 0.0
        half, pend = np.zeros(n, bool), np.zeros(n, bool)
        why, day, got = np.full(n, "교체", dtype=object), np.full(n, len(O)), np.zeros(n)
        prev_v, prev_inv, rc, rr = 1.0, 1.0, [], []
        for i in range(len(O)):
            o, h, l = O[i], H[i], L[i]
            v, freed = ~np.isnan(o), 0.0

            def sell(mask, px, frac, reason):
                nonlocal freed
                mask = mask & (u > 0)
                if not mask.any():
                    return
                q = np.where(mask, u * frac, 0.0)
                amt = q * np.where(mask, px, 0.0) * (1 - COST)
                got[:] += amt
                freed += amt.sum()
                u[:] = np.where(mask & (frac == 1.0), 0.0, u - q)
                if frac == 1.0:
                    why[mask], day[mask] = reason, i + 1

            if m == "M3":
                sell(v & pend, o, 1.0, "추세")
            if m != "M0":
                sell(v & (o <= S), o, 1.0, "손절")

                def target(mask, px):
                    if m == "M1":
                        sell(mask, px, 1.0, "목표")
                    elif m == "M3":
                        mk = mask & ~half & (u > 0)
                        sell(mk, px, 0.5, "")
                        half[mk] = True
                target(v & (o >= T), o)
                if target_first:
                    target(v & (h >= T), T)
                sell(v & (l <= S), S, 1.0, "손절")
                target(v & (h >= T), T)
            if m == "M3":
                pend = pend | (v & half & (C[i] < MA[i]))
            if i == len(O) - 1:
                sell(np.ones(n, bool), mark[i], 1.0, "교체")
            inv = float((u * mark[i]).sum())
            cash += freed
            rc.append((inv + cash) / prev_v - 1)
            prev_v = inv + cash
            if prev_inv > 0:
                r = (inv + freed) / prev_inv - 1
                rr.append((1 + r) * (1 - COST * freed / (inv + freed)) - 1 if inv > 0 and freed > 0 else r)
            else:
                rr.append(0.0)
            prev_inv = inv
        out[m, "cash"], out[m, "re"] = np.array(rc), np.array(rr)
        trades.append(pd.DataFrame({"m": m, "j": J, "s": s, "net": got * n - 1, "gross": got * n / (1 - COST) ** 2 - 1, "days": day, "why": why}))
    return out, pd.concat(trades)


def simulate(P, member, hold=3, target_first=False):
    ms, D = P["ms"], len(P["dates"])
    R = {(m, a): np.full((hold, D), np.nan) for m in METHODS for a in ACCTS}
    tr = []
    for k in range(len(ms)):
        s = ms[k]
        x = ms[k + hold] if k + hold < len(ms) else D - 1
        if x <= s + 1:
            continue
        o, c, a = P["O"][s + 1], P["C"][s], P["atr"][s]
        with np.errstate(invalid="ignore"):
            J = np.flatnonzero(member[k] & P["common"] & (P["val20"][s] >= MIN_VAL) & ~np.isnan(o) & (o < c * 1.295) & (ATR_K * a < 0.5 * c) & (a > 0))
        if len(J) == 0:
            continue
        r, t = cohort(P, s, x, J, target_first)
        for key, v in r.items():
            R[key][k % hold, s + 1:x + 1] = v
        tr.append(t)
    ok = ~np.isnan(R["M0", "cash"]).any(0)
    dates = pd.DatetimeIndex(P["dates"][ok])
    daily = pd.DataFrame({f"{m}_{a}": R[m, a][:, ok].mean(0) for m in METHODS for a in ACCTS}, index=dates)
    daily = daily[daily.index >= ("2017-11-01" if hold == 6 else "2017-08-01")]
    return daily, pd.concat(tr)


def stats(m):
    """월 수익 배열 → 연수익·최대하락(월말)·샤프·비율."""
    m = np.asarray(m, float)
    nav = np.cumprod(1 + m)
    cagr = nav[-1] ** (12 / len(m)) - 1
    mdd = (nav / np.maximum.accumulate(np.r_[1, nav])[1:] - 1).min()
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 2), "sharpe": round(m.mean() / m.std(ddof=1) * 12 ** .5, 3),
            "calmar": round(cagr / -mdd, 3) if mdd < 0 else None, "months": len(m)}


def monthly(daily):
    return (1 + daily).groupby(daily.index.to_period("M")).prod() - 1


PERIODS = {"전체": ("2017-08", "2026-08"), "2017~23": ("2017-08", "2023-12"), "2024": ("2024-01", "2024-12"), "2025~": ("2025-01", "2026-08"), "최근32개월": ("2024-01", "2026-08")}


def table(daily):
    m = monthly(daily)
    return {c: {p: stats(m.loc[a:b, c]) for p, (a, b) in PERIODS.items()} for c in m}


def boot(m, a, b, n=2000, block=3, seed=7):
    """블록 부트스트랩: 샤프(a) > 샤프(b) 비율."""
    rng, x, y, N = np.random.default_rng(seed), m[a].to_numpy(), m[b].to_numpy(), len(m)
    st = rng.integers(0, N, (n, -(-N // block)))
    ix = ((st[:, :, None] + np.arange(block)) % N).reshape(n, -1)[:, :N]
    sh = lambda z: z[ix].mean(1) / z[ix].std(1, ddof=1)  # noqa: E731
    return round(float((sh(x) > sh(y)).mean()), 3)


def trade_table(t):
    return {m: {"건": len(g), "순수익%": round(g.net.mean() * 100, 2), "비용전%": round(g.gross.mean() * 100, 2), "중앙%": round(g.net.median() * 100, 2),
                "승률%": round((g.net > 0).mean() * 100, 1), "보유일": round(g.days.mean(), 1), "사유%": (g.why.value_counts(normalize=True) * 100).round(1).to_dict()} for m, g in t.groupby("m")}


def badge(T, sens, bt):
    """사전등록 9절. 방법별 다섯 조건 → 추천 하나 또는 None."""
    res, ps = {}, ["2017~23", "2024", "2025~"]
    better = lambda X, m, a: all(X[f"{m}_{a}"]["전체"][k] > X[f"M0_{a}"]["전체"][k] for k in ("sharpe", "calmar"))  # noqa: E731
    for m in METHODS[1:]:
        c = [all(T[f"{m}_cash"][p]["mdd"] > T["M0_cash"][p]["mdd"] for p in ps), better(T, m, "cash"),
             better(T, m, "re") and T[f"{m}_re"]["전체"]["mdd"] > T["M0_re"]["전체"]["mdd"], all(better(X, m, "cash") for X in sens), bt[m] >= .8]
        res[m] = [bool(v) for v in c]
    win = [m for m in res if all(res[m])]
    return res, max(win, key=lambda m: T[f"{m}_cash"]["전체"]["sharpe"]) if win else None


def run():
    from decline_revgrowth_explore import one_sided, semi_set
    from trials import bh_with_prior, count
    z = np.load(CACHE)
    P = {k: z[k] for k in z.files}
    grow = P["G"] >= G_MIN
    daily, tr = simulate(P, grow)
    m = monthly(daily)
    T = table(daily)
    prior = count("kr")
    cells, pv = {}, []
    for a in ACCTS:
        for x in METHODS[1:]:
            d = m[f"{x}_{a}"] - m[f"M0_{a}"]
            t, p = one_sided(d)
            b = np.random.default_rng(3).choice(d.to_numpy(), (2000, len(d))).mean(1) * 1e4
            cells[f"{x}_{a}"] = {"월차bp": round(d.mean() * 1e4, 1), "ci95": [round(v, 1) for v in np.percentile(b, [2.5, 97.5])], "t": t, "p": p,
                                 "시기bp": {q: round(d.loc[u:v].mean() * 1e4, 1) for q, (u, v) in PERIODS.items()}}
            pv.append(p)
    adj, ok, fam = bh_with_prior(pv, prior=prior)
    for c, q, o in zip(cells.values(), adj, ok):
        c["adjP"], c["pass"] = q, bool(o)
    sens = {h: table(simulate(P, grow, h)[0]) for h in (1, 6)}
    bt = {x: boot(m, f"{x}_cash", "M0_cash") for x in METHODS[1:]}
    checks, pick = badge(T, sens.values(), bt)
    semis = np.isin(P["tick"], list(semi_set()))
    allj = np.ones_like(grow)
    dA, trA = simulate(P, allj)
    nav = (1 + daily).cumprod()
    res = {"prereg": "be3c9f44", "family": fam, "verdict": "EXPLORE_PASS" if any(ok) else "REJECT", "cells": cells, "table": T,
           "badge": {"checks": checks, "boot": bt, "pick": pick}, "dailyMDD": ((nav / nav.cummax() - 1).min() * 100).round(2).to_dict(),
           "trades": trade_table(tr), "namesAvg": round(len(tr) / 4 / tr.s.nunique(), 1),
           "sens": {str(h): {c: X[c]["전체"] for c in X} for h, X in sens.items()},
           "exSemis": {c: v["전체"] for c, v in table(simulate(P, grow & ~semis)[0]).items()},
           "targetFirst": {c: v["전체"] for c, v in table(simulate(P, grow, target_first=True)[0]).items()},
           "byYear": {str(y): (((1 + g).prod() - 1) * 100).round(1).to_dict() for y, g in m.groupby(m.index.year)},
           "allStocks": {"table": table(dA), "trades": trade_table(trA), "namesAvg": round(len(trA) / 4 / trA.s.nunique(), 1),
                         "boot": {x: boot(monthly(dA), f"{x}_cash", "M0_cash") for x in METHODS[1:]}}}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("verdict", "family", "cells", "badge", "trades", "dailyMDD", "namesAvg")}, ensure_ascii=False, indent=1))


def selftest():
    # 매수가 100, ATR 2 → 손절 94, 목표 109. 5종목을 손으로 계산한다.
    n, days = 5, 30
    C = np.full((days, n), 100.0)
    O, H, L = C.copy(), C + 1, C - 1
    L[23, 0] = 90                                    # A: 장중 손절 → 94
    O[23, 1], L[23, 1], C[23, 1] = 90, 89, 91        # B: 갭 하락 → 시가 90
    H[24, 2] = 110                                   # C: 목표 109, 뒤에 종가 95 → 다음 시가 96
    C[25, 2], O[26:, 2], C[26:, 2], L[26:, 2], L[25, 2] = 95, 96, 96, 95, 95
    L[24, 3], H[24, 3] = 90, 120                     # D: 같은 날 둘 다 → 손절 먼저
    O[25:, 4] = H[25:, 4] = L[25:, 4] = C[25:, 4] = np.nan      # E: 상장폐지 → 마지막 종가 100
    P = {"O": O, "H": H, "L": L, "C": C, "ma": np.full((days, n), 99.0), "atr": np.full((days, n), 2.0)}
    r, t = cohort(P, 20, 29, np.arange(n))
    g = {m: (x.set_index("j").gross * 100).round(6).tolist() for m, x in t.groupby("m")}
    assert g["M0"] == [0, 0, -4, 0, 0], g["M0"]
    # B 는 종가 91 뒤 100 으로 돌아온다 → M0 0%
    assert g["M1"] == [-6, -10, 9, -6, 0], g["M1"]
    assert g["M2"] == [-6, -10, -4, -6, 0], g["M2"]
    assert g["M3"] == [-6, -10, 2.5, -6, 0], g["M3"]  # 절반 +9, 절반 −4
    for m in METHODS:                                # 현금 회계 끝값 = 거래 순수익 평균
        assert abs(np.prod(1 + r[m, "cash"]) - 1 - t[t.m == m].net.mean()) < 1e-12
    assert np.allclose(r["M0", "cash"], r["M0", "re"])
    t2 = cohort(P, 20, 29, np.arange(n), True)[1]
    assert round(t2[(t2.m == "M1") & (t2.j == 3)].gross.iloc[0] * 100, 6) == 9
    # 재투자: 두 종목, 하나는 첫날 손절 94, 다른 하나는 그 뒤 +10% → 판 돈도 +10%
    O = np.full((4, 2), 100.0); C = O.copy(); H, L = O + 1, O - 1
    L[1, 0] = 90; C[3, 1] = H[3, 1] = 108
    P = {"O": O, "H": H, "L": L, "C": C, "ma": O, "atr": np.full((4, 2), 2.0)}
    r, _ = cohort(P, 0, 3, np.arange(2))
    want = (1 - COST) * (.5 * .94 * (1 - COST) + .5) * (1 - COST * (.47 * (1 - COST)) / (.47 * (1 - COST) + .5)) * 1.08 * (1 - COST)
    assert abs(np.prod(1 + r["M2", "re"]) - want) < 1e-12
    a = wilder_atr(np.full((20, 1), 11.0), np.full((20, 1), 9.0), np.full((20, 1), 10.0))
    assert np.isnan(a[13, 0]) and abs(a[14, 0] - 2) < 1e-12 and abs(a[19, 0] - 2) < 1e-12
    assert stats([.1, -.5, .1])["mdd"] == -50.0 and stats([-.1, .2])["mdd"] == -10.0
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else prep() if "--prep" in sys.argv else run()
