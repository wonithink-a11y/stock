#!/usr/bin/env python3
"""놀이터 — SNS 카드 '튼튼한데 싼 주식' 체크리스트 (국내, 판정 아님). 방법은 checklist-quality-cheap-2027-01.md.

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -W ignore -X utf8 checklist_quality_cheap.py <결과 폴더>
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "strategy-lab")]
import multibagger_3y_explore as m  # noqa: E402
from tenbag_nonfin_sector import group  # noqa: E402

NOW = 2026      # 이 해만 마지막 거래일에 판단(지금 통과하는 종목 수)


def account(w):
    isv = lambda n: next((v for s in ("IS", "CIS") if (v := m.pick(w, s, n)) is not None), None)  # noqa: E731
    bs = lambda *n: m.pick(w, "BS", n)  # noqa: E731
    return {"ca": bs("CurrentAssets"), "cl": bs("CurrentLiabilities"), "li": bs("Liabilities"), "eq": bs("Equity"), "eqp": bs("EquityAttributableToOwnersOfParent", "Equity"),
            "ni": isv(["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"]), "rev": isv(["Revenue"]), "op": isv(["OperatingIncomeLoss"])}


def fin(out):
    f = Path(out, "checklist-fin.pkl")
    if f.exists():
        return pd.read_pickle(f)
    F = {}
    for l in open(m.LAB / "data/fundamentals-full/annual-full.jsonl", encoding="utf-8"):
        r = json.loads(l)
        k, rk = (r["ticker"], r["fiscalYear"]), r["fsDiv"] != "CFS"
        if k not in F or rk < F[k][0]:
            F[k] = (rk, r["availableFrom"], account(r["rows"]))
    pd.to_pickle((F, m.load_fin()), f)
    return F, m.load_fin()


def krx(ym):
    f = m.LAB / f"data/krx-pbr-history/pbr/{ym}.parquet"
    return pd.read_parquet(f).set_index("ticker") if f.exists() else None


def build(out):
    sys.path.insert(0, str(m.LAB))
    import krx_daily_panel as kp
    F, (A, B) = fin(out)
    dates, tick, M, _, mk = kp.build()
    keep = dates >= "2014-05-01"
    dates, R, VAL, MC = dates[keep], M["R"][keep], M["VAL"][keep], M["MCAP"][keep].astype(float)
    tr = ~np.isnan(R)
    P = np.exp(np.cumsum(np.log1p(np.clip(np.nan_to_num(kp.clean_returns(R)), -.9999, None)), 0))
    last = np.where(tr.any(0), len(dates) - 1 - tr[::-1].argmax(0), -1)
    pan = pd.read_parquet(m.LAB / "data/factor-panel/kr-monthly-v1.parquet", columns=["ticker", "sector"]).dropna().drop_duplicates("ticker", keep="last")
    sec = {t: group(s) for t, s in zip(pan.ticker, pan.sector)}
    code = {r["ticker"]: str(r["induty_code"]) for r in map(json.loads, open(m.LAB / "data/company-induty/induty.jsonl", encoding="utf-8")) if r.get("induty_code")}
    c2 = pd.DataFrame({"s": sec, "c": code}).dropna()
    by3, by2 = (c2.groupby(c2.c.str[:n]).s.agg(lambda q: q.mode().iat[0]).to_dict() for n in (3, 2))
    rows = []
    for y in range(2017, NOW + 1):
        s = len(dates) - 1 if y == NOW else int(np.flatnonzero((dates.year == y) & (dates.month == 5))[-1])
        ds, nm = f"{dates[s]:%Y%m%d}", m.names_at(dates[s])
        kx = [krx(f"{y}-08" if y == NOW else f"{y}-05")] + [krx(f"{y - i}-05") for i in (1, 2)]
        q = [s if y != NOW else int(np.flatnonzero((dates.year == y) & (dates.month == 8))[-1])] + [int(np.flatnonzero((dates.year == y - i) & (dates.month == 5))[-1]) for i in (1, 2)]
        v20 = np.nanmean(np.where(tr[s - 19:s + 1], VAL[s - 19:s + 1], np.nan), 0)
        w = s - 249
        for j in np.flatnonzero(tr[s] & (MC[s] >= 5e10) & (v20 >= 1e8)):
            t, n = tick[j], nm.get(tick[j], "")
            if not t.endswith("0") or "스팩" in n or "기업인수목적" in n or n.endswith("리츠") or (y != NOW and not tr[s + 1, j]):
                continue
            ok = lambda f: f if f and f[1] <= ds else None  # noqa: E731
            x, x1, x3 = ((ok(F.get((t, y - k))) or (0, 0, {}))[2].get for k in (1, 2, 4))
            a, b = ok(A.get((t, y - 1))), ok(B.get((t, y - 1)))
            div = lambda p, r: p / r if p is not None and r and r > 0 else np.nan  # noqa: E731
            eps = [k.EPS.get(t, np.nan) if k is not None else np.nan for k in kx]
            dv = [k.DIV.get(t, np.nan) / 100 * MC[i, j] if k is not None else np.nan for k, i in zip(kx, q)]
            old = np.isfinite(MC[w, j]) and MC[w, j] > 0
            c = code.get(t, "")
            rows.append({"y": y, "s": s, "j": j, "t": t, "name": n, "mk": mk.get(t), "mcap": MC[s, j], "gone": last[j] < len(dates) - 11,
                         "sec": sec.get(t) or by3.get(c[:3]) or by2.get(c[:2]) or "그 밖", "roe": div(x("ni"), x("eqp")), "debt": div(x("li"), x("eq")), "debt3": div(x3("li"), x3("eq")),
                         "cur": div(x("ca"), x("cl")), "dy": dv[0] / MC[s, j], "eps": eps, "dv": dv, "ni": np.nan if x("ni") is None else x("ni"), "ni1": np.nan if x1("ni") is None else x1("ni"),
                         "opm": div(x("op"), x("rev")), "op": a[4] if a and a[4] is not None else np.nan, "run": m.runway_ok(*b[2:]) if b else None,
                         "iss": np.log(MC[s, j] / MC[w, j]) - np.log(P[s, j] / P[w, j]) if old else np.nan})
    return dates, P, last, pd.DataFrame(rows)


def flags(d):
    """조건 열. 값이 없으면 통과 못 함(기본 점수를 주지 않는다)."""
    pos = d[d.ni > 0]
    g = [pos.y, pos.sec]
    agg = (pos.groupby(g).mcap.sum() / pos.groupby(g).ni.sum()).rename("iper")
    med = (pos.mcap / pos.ni).groupby(g).median().rename("iper_med")
    om = d[d.opm.between(-1, 1)].groupby(["y", "sec"]).opm.mean().rename("iopm")
    d = d.join(agg, on=["y", "sec"]).join(med, on=["y", "sec"]).join(om, on=["y", "sec"])
    d["per"] = (d.mcap / d.ni).where(d.ni > 0)
    E, D = np.array(d.eps.tolist(), float), np.array(d.dv.tolist(), float)
    C = {"ROE>15%": d.roe > .15, "부채비율<50%": d.debt < .5, "유동비율>200%": d.cur > 2, "배당>1%": d.dy > .01, "3년 흑자": pd.Series((E > 0).all(1), d.index), "영업이익률≥업종": d.opm >= d.iopm,
         "PER≤업종 75%": d.per <= .75 * d.iper, "이익 안 줄어듦": (d.ni >= d.ni1) & (d.ni > 0), "부채 3년 전보다 안 늘어남": d.debt <= d.debt3,
         "배당 안 줄임": pd.Series((D[:, 0] > 0) & (D[:, 0] >= .95 * D[:, 1]) & (D[:, 1] >= .95 * D[:, 2]) & (D[:, 2] > 0), d.index)}
    k = list(C)
    a = lambda *q: np.logical_and.reduce([C[i] for i in q])  # noqa: E731
    s1, s2, s3 = k[:4], k[4:6], k[6]
    safe = d.run.eq(True) & (d.iss <= np.log(1.05)) & (d.op > 0)
    G = {"①튼튼": a(*s1), "②튼튼+좋음": a(*s1, *s2), "③튼튼+좋음+쌈": a(*s1, *s2, s3), "④카드 전체": a(*s1, *s2, s3, k[7]), "④에서 배당 뺌": a(*s1[:3], *s2, s3, k[7]),
         "④ + 4쪽 두 조건": a(*k), "④ (업종 중앙값 PER)": a(*s1, *s2, k[7]) & (d.per <= .75 * d.iper_med), "④에서 쌈 뺌": a(*s1, *s2, k[7]),
         "안전": safe, "안전 + 쌈": safe & C[s3], "안전 + 쌈 + 이익 안 줄어듦": safe & C[s3] & C[k[7]], "안전 + ROE>15%": safe & C[k[0]], "안전 + ④": safe & a(*s1, *s2, s3, k[7])}
    G = {n: pd.Series(np.asarray(v, bool), d.index) for n, v in G.items()}
    return d, {n: v.fillna(False) for n, v in C.items()}, G


def measure(d, F):
    z = d[d.y < NOW]
    base = {c: z[z[c].notna()].groupby("y")[c].mean() for c in ("r1", "half1", "hit3", "loss70", "r3")}
    o = {}
    for n, f in F.items():
        x = z[f.reindex(z.index)]
        r = {"n": len(x), "peryear": x.groupby("y").size().reindex(range(2017, NOW), fill_value=0).to_dict()}
        for c in base:
            v = x[x[c].notna()].groupby("y")[c].mean()
            e = v - base[c].reindex(v.index)
            r |= {c: round(float(v.mean()), 4), c + "_ex": round(float(e.mean()), 4), c + "_win": f"{int((e > 0).sum())}/{len(e)}"}
            if c in ("r1", "r3"):
                r[c + "_by"] = {int(i): round(float(q), 3) for i, q in e.items()}
        r["r1_med_ex"] = round(float((x.groupby("y").r1.median() - z.groupby("y").r1.median()).mean()), 4)
        rng = np.random.default_rng(7)      # 해마다 같은 수를 무작위로 뽑아 얼마나 드문지(1년 차이 평균)
        cnt = x[x.r1.notna()].groupby("y").size()
        pool = {y: z[(z.y == y) & z.r1.notna()].r1.to_numpy() for y in cnt.index}
        sim = np.mean([[rng.choice(pool[y], c, replace=False).mean() - pool[y].mean() for _ in range(2000)] for y, c in cnt.items()], axis=0)
        r["rand_p"] = round(float((sim >= r["r1_ex"]).mean()), 4)
        o[n] = r
    return o


def main(out):
    dates, P, last, d = build(out)
    X, peak = m.paths(dates, P, last, d[d.y < NOW].reset_index(drop=True))
    i = d.y < NOW
    d.loc[i, "x12"], d.loc[i, "x36"], d.loc[i, "peak"] = X[:, 12], X[:, m.HOLD], peak
    d["r1"] = d.x12 - 1 + d.dy.fillna(0)
    d["half1"] = (d.x12 <= .5).astype(float).where(d.x12.notna())
    full = d.x36.notna()
    d["hit3"], d["loss70"], d["r3"] = (d.peak >= 3).astype(float).where(full), (d.x36 <= .3).astype(float).where(full), d.x36 - 1 + 3 * d.dy.fillna(0)
    d, C, G = flags(d)
    known = d[["roe", "debt", "cur", "opm", "ni1"]].notna().all(axis=1)
    print("자료 있음", d.assign(k=known).groupby("y").k.agg(["size", "mean"]).round(3).T.to_string())
    d, C, G = d[known], {k: v[known] for k, v in C.items()}, {k: v[known] for k, v in G.items()}
    res = measure(d, {"전체": d.y > 0, **C, **G})
    now = d[d.y == NOW]
    nowc = {k: {"n": int(v[now.index].sum()), **now[v[now.index]].mk.value_counts().to_dict()} for k, v in {"전체": d.y > 0, **C, **G}.items()}
    a, s = G["④카드 전체"], G["안전"]
    extra = {"④ 중 안전 비율": round(float(s[a].mean()), 3), "안전 중 ④ 비율": round(float(a[s].mean()), 4), "지금 단계별": nowc, "지금 업종 평균 PER": now.groupby("sec").iper.first().round(1).to_dict(),
             "④ 업종 분포": d[a].sec.value_counts().to_dict(), "판단일": {int(y): f"{dates[g.s.iat[0]]:%Y-%m-%d}" for y, g in d.groupby("y")}}
    Path(out, "checklist-kr.json").write_text(json.dumps({"rules": res, **extra}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    now[a[now.index]].to_pickle(Path(out, "checklist-now.pkl"))
    pd.set_option("display.width", 260, "display.max_columns", 40)
    t = pd.DataFrame(res).T
    print(t.drop(columns=["peryear", "r1_by", "r3_by"]).to_string())
    print(t[["peryear", "r1_by", "r3_by"]].loc[[*G]].to_json(orient="index", force_ascii=False, indent=0))
    print(json.dumps(extra, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main(sys.argv[1])
