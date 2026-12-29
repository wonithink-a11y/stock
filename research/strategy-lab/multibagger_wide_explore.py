#!/usr/bin/env python
"""몇 배 오른 종목 변수 확장 — E 탐색 (사전등록 findings/multibagger-wide-explore-prereg-2026-12.md).

  LAB_ROOT=<자료 저장소>/research/strategy-lab python -W ignore -X utf8 research/strategy-lab/multibagger_wide_explore.py [--selftest|--coverage]
"""
import json
import re
import sys

import numpy as np
import pandas as pd

import multibagger_3y_explore as b

OUT = b.HERE / "findings" / "multibagger-wide-explore-results-2026-12.json"
CONT = {"FCFY": 1, "CASH": 1, "DOPM": 1, "GM": 1, "DGM": 1, "AG": -1, "EY": 1, "BM": 1, "MOM": 1, "VOL": -1, "POS": -1, "ACC": 1, "IND": 1, "TURN": -1}
FLAGS = ["NAR", "TRN", "FUND", "USER", "USERF", "USERC"]
IN = re.compile(r"유상증자|주식의?발행|신주발행|전환사채|신주인수권부사채|교환사채|전환우선주")
NOT = re.compile(r"상환$|의상환|감소|비용|취득|처분|손실|이익|평가|상각|이자|수수료|환입|전환권")


def account(w):
    """재무 행 → 필요한 값. 없으면 None."""
    p = b.pick
    cash = p(w, "BS", ["CashAndCashEquivalents"])
    dep = p(w, "BS", ["ShortTermDepositsNotClassifiedAsCashEquivalents", "ShorttermDepositsNotClassifiedAsCashEquivalents"])
    debt = [p(w, "BS", [k]) for k in ("ShorttermBorrowings", "CurrentPortionOfLongtermBorrowings", "CurrentPortionOfConvertibleBonds")]
    cfo, capex = p(w, "CF", ["CashFlowsFromUsedInOperatingActivities"]), p(w, "CF", ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"])
    isv = lambda n: next((v for v in (p(w, s, n) for s in ("IS", "CIS")) if v is not None), None)  # noqa: E731
    fund = sum(r[3] for r in w if r[0] == "CF" and r[3] and r[3] > 0 and IN.search(str(r[2]).replace(" ", "")) and not NOT.search(str(r[2]).replace(" ", "")))
    return {"cash": None if cash is None else cash + (dep or 0), "debt": sum(x or 0 for x in debt), "cfo": cfo, "capex": abs(capex or 0), "gp": isv(["GrossProfit"]),
            "rev": isv(["Revenue"]), "op": isv(["OperatingIncomeLoss"]), "assets": p(w, "BS", ["Assets"]), "eq": p(w, "BS", ["Equity"]), "fund": fund}


def load():
    F = {}
    for l in open(b.LAB / "data/fundamentals-full/annual-full.jsonl", encoding="utf-8"):
        r = json.loads(l)
        k, rk = (r["ticker"], r["fiscalYear"]), r["fsDiv"] != "CFS"
        if k not in F or rk < F[k][0]:
            F[k] = (rk, r["availableFrom"], account(r["rows"]))
    return F


def build():
    dates, P, last, d = b.cohorts()
    F = load()
    pan = pd.read_parquet(b.LAB / "data/factor-panel/kr-monthly-v1.parquet", columns=["ticker", "sector"]).dropna().drop_duplicates("ticker", keep="last")
    d["sector"] = d.t.map(dict(zip(pan.ticker, pan.sector)))
    import krx_daily_panel as kp
    kd, _, M, _, _ = kp.build()
    kp0 = (kd >= "2016-02-01") & (kd <= b.END)
    R, VAL = b_clean(M["R"][kp0]), M["VAL"][kp0]
    div = lambda x, y: x / y if x is not None and y is not None and y > 0 else np.nan  # noqa: E731
    out = []
    for r in d.itertuples():
        ds = f"{dates[r.s]:%Y%m%d}"
        ok = lambda f: f[2] if f and f[1] <= ds else {}  # noqa: E731
        x, y, z = (ok(F.get((r.t, r.y - k))) for k in (1, 2, 3))
        g = x.get
        fcf = g("cfo") - g("capex") if g("cfo") is not None else None
        w = max(0, r.s - 249)
        o = {"FCFY": div(fcf, r.mcap), "CASH": div(g("cash") - g("debt") if g("cash") is not None else None, r.mcap), "GM": div(g("gp"), g("rev")),
             "DOPM": div(g("op"), g("rev")) - div(y.get("op"), y.get("rev")), "DGM": div(g("gp"), g("rev")) - div(y.get("gp"), y.get("rev")),
             "AG": div(g("assets"), y.get("assets")) - 1, "EY": div(g("op"), r.mcap), "BM": div(g("eq"), r.mcap), "MOM": P[r.s, r.j] / P[w, r.j] - 1 if np.isfinite(r.iss) else np.nan,
             "VOL": float(np.nanstd(R[w:r.s + 1, r.j])), "POS": r.pos, "ACC": div(g("rev"), y.get("rev")) - div(y.get("rev"), z.get("rev")),
             "TURN": float(np.nanmean(VAL[r.s - 19:r.s + 1, r.j]) / r.mcap)}
        a, c = g("op"), y.get("op")
        two = a is not None and c is not None
        o["NAR"] = (a < 0 and c < 0 and a >= .8 * c) if two else None
        o["TRN"] = (a > 0 and c < 0) if two else None
        o["FUND"] = (g("fund") + y.get("fund", 0)) >= .05 * r.mcap if x else None
        run = None if fcf is None or g("cash") is None else True if fcf >= 0 else (g("cash") - g("debt")) / -fcf >= 3
        o["USER"] = None if run is None or not two else bool(run and (o["NAR"] or o["TRN"]) and r.dd <= -.3)
        out.append(o)
    d = pd.concat([d, pd.DataFrame(out)], axis=1).loc[:, lambda q: ~q.columns.duplicated()]
    grp = d.groupby(["y", "sector"]).MOM
    n, s = grp.transform("count"), grp.transform("sum")
    d["IND"] = ((s - d.MOM) / (n - 1)).where((n >= 6) & d.MOM.notna())
    med = d.groupby("y").psr.transform("median")
    nz = lambda q: q.map(lambda v: np.nan if v is None else float(v)).astype(float)  # noqa: E731
    for f in ("NAR", "TRN", "FUND", "USER"):
        d[f] = nz(d[f])
    d["USERF"] = (d.USER * d.FUND)
    d["USERC"] = (d.USER * (d.psr <= med)).where(d.psr.notna())
    for k, s in CONT.items():
        d["r_" + k] = (d[k] * s).groupby(d.y).rank(pct=True)
    return dates, P, last, d


def b_clean(R):
    import krx_daily_panel as kp
    return kp.clean_returns(R)


def model(d, X):
    """해마다 끝난 묶음으로만 학습 → 예측 순위(시험 2020~)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    Z = d[["r_" + k for k in CONT]].fillna(.5).to_numpy()
    yv = pd.Series(X[:, 12], index=d.index).groupby(d.y).rank(pct=True)
    for c, mk in (("MR", lambda: Ridge(alpha=10)), ("MG", lambda: HistGradientBoostingRegressor(max_depth=3, max_iter=200, learning_rate=.05, random_state=7))):
        d["r_" + c] = np.nan
        for y in range(2020, 2026):
            tr, te = ((d.y < y) & yv.notna()).to_numpy(), (d.y == y).to_numpy()
            d.loc[te, "r_" + c] = pd.Series(mk().fit(Z[tr], yv[tr]).predict(Z[te])).rank(pct=True).to_numpy()
    return d


def cell(d, X, peak, name, hold):
    """한 칸: 규칙 − 값이 있는 전체. X 는 hold 까지 자른다."""
    r = d["r_" + name] if "r_" + name in d else d[name]
    known, pick, anti = r.notna(), (r > .8) if "r_" + name in d else (r == 1), (r <= .2) if "r_" + name in d else (r == 0)
    x = X[:, :hold + 1]
    U, A = b.calendar(d, x, known), b.calendar(d, x, pick)
    df = (A - U).dropna()
    t, p = b.nw(df)
    e, up, dn = pd.Series(x[:, hold], index=d.index), (3 if hold == 12 else 5), (.5 if hold == 12 else .3)
    fin = e.notna()

    def hit(m):
        m = m & fin
        return {"n": int(m.sum()), "up": round((peak[hold][m] >= up).mean() * 100, 2), "down": round((e[m] <= dn).mean() * 100, 2), "mean": round((e[m].mean() - 1) * 100, 1), "median": round((e[m].median() - 1) * 100, 1)}
    c = {int(y): [int((pick & fin & (d.y == y)).sum()), round((e[pick & (d.y == y)].mean() - 1) * 100, 1), round((e[known & (d.y == y)].mean() - 1) * 100, 1)] for y in sorted(d.y[known & fin].unique())}
    h, u = hit(pick), hit(known)
    per = {k: round(df[a:z].mean() * 1e4, 1) for k, (a, z) in b.PERIODS.items()}
    win = sum(v[0] >= 5 and v[1] > v[2] for v in c.values())
    need = 5 if hold == 36 else 4 if name in ("MR", "MG") else 6
    return {"name": name, "hold": hold, "months": len(df), "ann": round(((1 + A).prod() ** (12 / len(A)) - 1) * 100, 2), "diff_bp": round(df.mean() * 1e4, 1), "t": round(t, 2), "p": p, "periods_bp": per, "hit": h, "all": u, "anti": hit(anti),
            "cohorts": c, "wins": f"{win}/{len(c)}", "forward_candidate": bool(all(v > 0 for v in per.values()) and win >= need and h["up"] >= u["up"] and h["down"] <= u["down"])}


def cells(d, X, peak):
    return [cell(d, X, peak, n, h) for h in (12, 36) for n in [*CONT, *FLAGS]] + [cell(d, X, peak, n, 12) for n in ("MR", "MG")]


def run():
    from decline_revgrowth_explore import semi_set
    from trials import bh_with_prior, count
    dates, P, last, d = build()
    X, p36 = b.paths(dates, P, last, d)
    p12 = np.full(len(d), np.nan)
    per = dates.to_period("M")
    me = pd.Series(range(len(dates)), index=per).groupby(level=0).last()
    for i, (s, j) in enumerate(zip(d.s, d.j)):
        z = me.get(per[s] + 12)
        if z is not None:
            p12[i] = P[s + 1:z + 1, j].max() / P[s + 1, j]
    peak = {12: pd.Series(p12), 36: pd.Series(p36)}
    d = model(d, X)
    res = cells(d, X, peak)
    adj, ok, m = bh_with_prior([r["p"] for r in res], prior=count("kr"))
    ns = (~d.t.isin(semi_set())).to_numpy()
    ex = cells(d[ns].reset_index(drop=True), X[ns], {k: v[ns].reset_index(drop=True) for k, v in peak.items()})
    for r, a, o, e in zip(res, adj, ok, ex):
        r |= {"bh_p": round(float(a), 4), "pass": bool(o), "ex_semi_bp": e["diff_bp"]}
    OUT.write_text(json.dumps({"family": m, "cells": res}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("가족", m, "통과", [f"{r['name']}{r['hold']}" for r in res if r["pass"]], "forward 후보", [f"{r['name']}{r['hold']}" for r in res if r["forward_candidate"]])
    for r in res:
        print(r["hold"], r["name"], r["ann"], r["diff_bp"], "t", r["t"], f"{r['p']:.4f}", list(r["periods_bp"].values()), r["wins"], "|", list(r["hit"].values()), "전체", list(r["all"].values())[1:], "반대", list(r["anti"].values())[1:], "반도체제외", r["ex_semi_bp"])


def selftest():
    w = [["BS", "ifrs-full_CashAndCashEquivalents", "현금", 10.0], ["CF", "ifrs-full_CashFlowsFromUsedInOperatingActivities", "영업", -4.0], ["IS", "ifrs-full_Revenue", "매출", 8.0],
         ["CF", "x_1", "유상증자", 5.0], ["CF", "x_2", "전환사채의 발행", 3.0], ["CF", "x_3", "전환사채의 상환", 9.0], ["CF", "x_4", "자기주식의 처분", 2.0], ["CF", "x_5", "전환사채평가손실", 7.0]]
    a = account(w)
    assert a["fund"] == 8.0 and a["cash"] == 10.0 and a["rev"] == 8.0 and a["gp"] is None
    # 학습에 시험 해가 섞이지 않는다: 2020 결과를 바꿔도 2020 예측은 같다
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"y": np.repeat(range(2017, 2026), 60)})
    for k in CONT:
        d["r_" + k] = rng.random(len(d))
    X = rng.random((len(d), 37))
    X2 = X.copy()
    X2[d.y >= 2020] = rng.random(X2[d.y >= 2020].shape)
    u, v = model(d.copy(), X), model(d.copy(), X2)
    q = d.y == 2020
    assert np.allclose(u.r_MR[q], v.r_MR[q]) and np.allclose(u.r_MG[q], v.r_MG[q]) and not np.allclose(u.r_MR[d.y == 2022], v.r_MR[d.y == 2022])
    print("selftest 통과")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--coverage" in sys.argv:
        q = build()[3]
        print(q.groupby("y")[list(CONT)].agg(lambda s: s.notna().mean()).round(2).to_string())
        print(q.groupby("y")[FLAGS].sum().astype(int).to_string())
    else:
        run()
