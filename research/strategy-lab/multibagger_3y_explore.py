#!/usr/bin/env python
"""몇 배 오른 종목의 출발점 — 3년 보유 E 탐색 (사전등록 findings/multibagger-3y-explore-prereg-2026-12.md).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 research/strategy-lab/multibagger_3y_explore.py [--selftest]
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get("LAB_ROOT") or HERE)
OUT = HERE / "findings" / "multibagger-3y-explore-results-2026-12.json"
RULES = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "V", "Q", "QL"]
COST, HOLD, END = 33.5e-4, 36, "2026-11-30"
PERIODS = {"2017~23": ("2017-05", "2023-12"), "2024": ("2024-01", "2024-12"), "2025~": ("2025-01", "2026-11")}


def pick(rows, sj, names):
    """첫 일치 계정 값. 접두사(ifrs_/ifrs-full_/dart_) 무시."""
    d = {}
    for r in rows:
        if r[0] == sj and r[3] is not None:
            d.setdefault(r[1].split("_", 1)[-1], r[3])
    for n in names:
        if n in d:
            return float(d[n])
    return None


def load_fin():
    """(ticker, 회계연도) → [접수일, 매출, 전기 매출, 영업이익] / [접수일, 영업현금, 투자, 현금]. 연결 우선."""
    A, B = {}, {}
    rank = lambda r: 0 if r["fsDiv"] == "CFS" else 1  # noqa: E731
    for l in open(LAB / "data/quarterly-multi/quarterly-multi-panel-11011.jsonl", encoding="utf-8"):
        r = json.loads(l)
        rv, op = r.get("revenue") or {}, r.get("op_income") or {}
        if rv.get("cur") is None:
            continue
        k = (r["ticker"], r["year"])
        if k not in A or rank(r) < A[k][0]:
            A[k] = (rank(r), r["availableFrom"], rv["cur"], rv.get("prev"), op.get("cur"))
    for l in open(LAB / "data/fundamentals-full/annual-full.jsonl", encoding="utf-8"):
        r = json.loads(l)
        k = (r["ticker"], r["fiscalYear"])
        if k in B and B[k][0] <= rank(r):
            continue
        w = r["rows"]
        cash = pick(w, "BS", ["CashAndCashEquivalents"])
        dep = pick(w, "BS", ["ShortTermDepositsNotClassifiedAsCashEquivalents", "ShorttermDepositsNotClassifiedAsCashEquivalents"])
        capex = pick(w, "CF", ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"])
        B[k] = (rank(r), r["availableFrom"], pick(w, "CF", ["CashFlowsFromUsedInOperatingActivities"]),
                abs(capex) if capex is not None else 0.0, None if cash is None else cash + (dep or 0.0))
    return A, B


def runway_ok(cfo, capex, cash):
    if cfo is None:
        return None
    burn = cfo - capex
    return True if burn >= 0 else None if cash is None else cash / -burn >= 2


def names_at(date):
    f = pd.read_parquet(LAB / f"data/krx-daily-ext/{date:%Y-%m}.parquet", columns=["BAS_DD", "ISU_CD", "ISU_NM"])
    f = f[f["BAS_DD"].astype(str) == f"{date:%Y%m%d}"]
    return dict(zip(f["ISU_CD"].astype(str), f["ISU_NM"].astype(str)))


def rules(u):
    """무리 u(일곱 값 모두 있음)에 규칙 열을 붙인다."""
    u = u.copy()
    u["F1"], u["F2"], u["F3"] = u.dd <= -.5, u.g >= .25, u.run.astype(bool)
    u["F4"], u["F5"] = u.iss <= np.log(1.05), u.op > 0
    u["F6"], u["F7"] = u.psr < u.psr.median(), u.mcap < u.mcap.median()
    u["V"] = u.F1 & u.F2 & u.F3 & u.F4
    u["Q"] = u.F3 & u.F4 & u.F5 & u.F6 & u.F7
    u["QL"] = u.Q & (u.pos <= 1 / 3)
    return u


def cohorts(late=False):
    sys.path.insert(0, str(LAB))
    import krx_daily_panel as kp
    dates, tick, M, _, _ = kp.build()
    keep = (dates >= "2016-02-01") & (dates <= END)
    dates, R, VAL, MC = dates[keep], M["R"][keep], M["VAL"][keep], M["MCAP"][keep].astype(float)
    trade = ~np.isnan(R)
    LG = np.log1p(np.clip(np.nan_to_num(kp.clean_returns(R)), -.9999, None))
    P = np.exp(np.cumsum(LG, 0))
    A, B = load_fin()
    last = np.where(trade.any(0), len(dates) - 1 - trade[::-1].argmax(0), -1)
    out = []
    for y in range(2017, 2026):
        s = int(np.flatnonzero((dates.year == y) & (dates.month == 4))[-1])
        nm, ds, e = names_at(dates[s]), f"{dates[s]:%Y%m%d}", s + 1
        v20 = np.nanmean(np.where(trade[s - 19:s + 1], VAL[s - 19:s + 1], np.nan), 0) if s >= 19 else None
        w = max(0, s - 249)
        PP = np.where(trade[w:s + 1], P[w:s + 1], np.nan)
        for j in np.flatnonzero(trade[s] & trade[e] & (MC[s] >= 5e10) & (MC[s] <= 1e12) & (v20 >= 1e8)):
            t, n = tick[j], nm.get(tick[j], "")
            if not t.endswith("0") or "스팩" in n or "기업인수목적" in n or n.endswith("리츠"):
                continue
            a, b = A.get((t, y - 1)), B.get((t, y - 1))
            a = a if a and (late or a[1] <= ds) else None
            b = b if b and (late or b[1] <= ds) else None
            hi, lo = np.nanmax(PP[:, j]), np.nanmin(PP[:, j])
            old = np.isfinite(MC[w, j]) and MC[w, j] > 0 and s - w >= 200
            out.append({"y": y, "s": s, "j": j, "t": t, "name": n, "mcap": MC[s, j], "dd": P[s, j] / hi - 1,
                        "pos": (P[s, j] - lo) / (hi - lo) if hi > lo else np.nan,
                        "iss": np.log(MC[s, j] / MC[w, j]) - np.log(P[s, j] / P[w, j]) if old else np.nan,
                        "g": a[2] / a[3] - 1 if a and a[3] and a[3] > 0 and a[2] > 0 else np.nan,
                        "op": a[4] if a and a[4] is not None else np.nan,
                        "psr": MC[s, j] / a[2] if a and a[2] > 0 else np.nan,
                        "run": runway_ok(*b[2:]) if b else None, "gone": last[j] < len(dates) - 11})
    d = pd.DataFrame(out)
    d["known"] = d[["g", "op", "psr", "iss", "dd", "pos"]].notna().all(axis=1) & d["run"].notna()
    return dates, P, last, d


def paths(dates, P, last, d, wipe=False):
    """종목별 월말 배수(진입일 종가 = 1) (행, 월 0..36)와 일별 최고 배수. 끝나지 않은 달은 NaN."""
    per = dates.to_period("M")
    me = pd.Series(range(len(dates)), index=per).groupby(level=0).last()
    X, peak = np.full((len(d), HOLD + 1), np.nan), np.full(len(d), np.nan)
    for i, (s, j) in enumerate(zip(d.s, d.j)):
        e = s + 1
        m0 = per[s]
        X[i, 0] = 1.0
        for k in range(1, HOLD + 1):
            q = me.get(m0 + k)
            if q is None:
                break
            X[i, k] = 0.0 if wipe and d.gone.iat[i] and last[j] < q else P[q, j] / P[e, j]
        z = me.get(m0 + HOLD)
        if z is not None:
            peak[i] = P[e:z + 1, j].max() / P[e, j]
    return X, peak


def calendar(d, X, mask):
    """달력 월 → 살아 있는 묶음 수익의 평균. 묶음당 5종목 미만이면 그 해를 뺀다."""
    r = {}
    for y, ix in d[mask].groupby("y").groups.items():
        ix = np.asarray(ix)
        if len(ix) < 5:
            continue
        v = X[ix].mean(0)
        m = v[1:] / v[:-1] - 1
        m[0] = (1 + m[0]) * (1 - COST) - 1
        for k, x in enumerate(m):
            if np.isfinite(x):
                r.setdefault(pd.Period(f"{y}-05", "M") + k, []).append(x)
    return pd.Series({k: np.mean(v) for k, v in sorted(r.items())})


def nw(x, lag=6):
    from scipy import stats
    x = np.asarray(x, float)
    n, e = len(x), x - x.mean()
    s = e @ e / n + sum(2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n for k in range(1, lag + 1))
    t = x.mean() / np.sqrt(s / n)
    return float(t), float(stats.t.sf(t, n - 1))


def measure(d, X, peak, full):
    """기록·판정 표. d 는 0..n-1 인덱스."""
    U = calendar(d, X, d.known)
    done = d.known & np.isfinite(peak)
    end = pd.Series(X[:, HOLD], index=d.index)
    pk = pd.Series(peak, index=d.index)

    def hit(m):
        e, p = end[m & done], pk[m & done]
        return {"n": int(len(e)), "peak5": round((p >= 5).mean() * 100, 2), "peak10": round((p >= 10).mean() * 100, 2), "end3": round((e >= 3).mean() * 100, 2),
                "loss70": round((e <= .3).mean() * 100, 2), "loss": round((e < 1).mean() * 100, 1), "mean": round((e.mean() - 1) * 100, 1), "median": round((e.median() - 1) * 100, 1)}
    res = {"U": {"hit": hit(d.known), "ann": round(((1 + U).prod() ** (12 / len(U)) - 1) * 100, 2)}}
    if not full:
        res = {}
    for r in RULES:
        m = d.known & d[r].fillna(False).astype(bool)
        x = calendar(d, X, m)
        df = (x - U).dropna()
        t, p = nw(df)
        res[r] = {"months": len(df), "diff_bp": round(df.mean() * 1e4, 1), "t": round(t, 2), "p": p}
        if full:
            c = {}
            for y in range(2017, 2024):
                a, b = end[m & (d.y == y)], end[d.known & (d.y == y)]
                c[y] = [int(len(a)), round((a.mean() - 1) * 100, 1) if len(a) else None, round((b.mean() - 1) * 100, 1)]
            res[r] |= {"ann": round(((1 + x).prod() ** (12 / len(x)) - 1) * 100, 2), "hit": hit(m), "cohorts": c,
                       "periods_bp": {k: round(df[a:b].mean() * 1e4, 1) for k, (a, b) in PERIODS.items()}}
    return res


def prepare(late=False):
    dates, P, last, d = cohorts(late)
    d = pd.concat([rules(g) if len(g) else g for _, g in d[d.known].groupby("y")] + [d[~d.known]]).sort_index()
    return dates, P, last, d.reset_index(drop=True)


def run():
    sys.path.insert(0, str(HERE))
    from trials import bh_with_prior, count
    dates, P, last, d = prepare()
    X, peak = paths(dates, P, last, d)
    main = measure(d, X, peak, True)
    prior = count("kr")
    adj, ok, m = bh_with_prior([main[r]["p"] for r in RULES], prior=prior)
    for r, a, o in zip(RULES, adj, ok):
        h, u, c = main[r]["hit"], main["U"]["hit"], main[r]["cohorts"]
        win = sum(1 for v in c.values() if v[0] >= 5 and v[1] > v[2])
        main[r] |= {"bh_p": round(float(a), 4), "pass": bool(o), "cohort_wins": win,
                    "forward_candidate": bool(all(v > 0 for v in main[r]["periods_bp"].values()) and win >= 5 and h["peak5"] >= u["peak5"] and h["loss70"] <= u["loss70"])}
    un = ~d.known & np.isfinite(peak)
    miss = {"n": int(un.sum()), "mean": round((X[un, HOLD].mean() - 1) * 100, 1), "median": round((np.median(X[un, HOLD]) - 1) * 100, 1), "loss70": round((X[un, HOLD] <= .3).mean() * 100, 2)}
    Xw, pw = paths(dates, P, last, d, wipe=True)
    from decline_revgrowth_explore import semi_set
    ns = d[~d.t.isin(semi_set())]
    ix = ns.index.to_numpy()
    d2 = prepare(late=True)
    X2, p2 = paths(*d2)
    top = d[d.known & (peak >= 10)].assign(peak=peak[(d.known & (peak >= 10)).to_numpy()], end=X[(d.known & (peak >= 10)).to_numpy(), HOLD])
    out = {"family": m, "end": str(dates[-1].date()), "n_by_year": d.groupby("y").known.agg(["size", "sum"]).astype(int).to_dict("index"), "main": main, "missing": miss,
           "wipe": measure(d, Xw, pw, False), "ex_semi": measure(ns.reset_index(drop=True), X[ix], peak[ix], False), "late": measure(d2[3], X2, p2, False),
           "tenbaggers": [{"y": int(r.y), "t": r.t, "name": r["name"], "peak": round(r.peak, 1), "end": round(r.end, 1), "dd": round(r.dd, 2), "g": round(r.g, 2),
                           "rules": [k for k in RULES if r[k] is True or r[k] == True]} for _, r in top.iterrows()]}  # noqa: E712
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "tenbaggers"}, ensure_ascii=False))
    print("10배 도달", len(out["tenbaggers"]))


def selftest():
    assert runway_ok(10, 5, 0) is True and runway_ok(-10, 0, 25) is True and runway_ok(-10, 5, 25) is False and runway_ok(None, 0, 1) is None
    assert pick([["CF", "ifrs_X", "", 3.0], ["CF", "dart_X", "", 9.0]], "CF", ["Y", "X"]) == 3.0
    d = pd.DataFrame({"y": [2017] * 5, "known": True})
    X = np.ones((5, HOLD + 1))
    X[0, 1:] = 6.0                      # 5종목 중 하나가 6배 → 첫 달 묶음 +100%, 이후 0
    c = calendar(d, X, d.known)
    assert len(c) == 36 and abs(c.iloc[0] - (2 * (1 - COST) - 1)) < 1e-12 and abs(c.iloc[1:]).max() == 0
    dates = pd.bdate_range("2017-04-28", "2020-06-30")
    P = np.ones((len(dates), 1)) * 2.0
    P[0], P[100:] = 1.0, 20.0            # 신호일 1 → 진입일 2(기준) → 20 = 10배
    x, pk = paths(dates, P, np.array([len(dates) - 1]), pd.DataFrame({"s": [0], "j": [0], "gone": [False]}))
    assert x[0, 1] == 1 and x[0, HOLD] == 10 and pk[0] == 10
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
