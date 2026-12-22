"""산업지도 층 사이 돈의 흐름 — E 탐색. 정의·판정은 findings/layer-money-flow-explore-prereg-2026-12.md 가 정본.
사용: python layer_money_flow_explore.py [--selftest]   (네트워크 없음, 약 1분)"""
import json, math, sys
from pathlib import Path
import numpy as np, pandas as pd
import trials
HERE = Path(__file__).resolve().parent; ROOT = HERE.parents[1]
N, SEED, COST, MINOBS = 200_000, 20261223, 33.5e-4, 20
PERIODS = (("2016~23", "2016", "2023"), ("2024", "2024", "2024"), ("2025~", "2025", "2099"))


def layers():
    maps = json.loads((ROOT / "config/industryMap.json").read_text(encoding="utf-8"))["maps"]
    L, pairs = {}, []
    for m in maps:
        for i, l in enumerate(m["layers"]):
            L[(m["id"], i)] = [s["t"] for g in l["groups"] for s in g["stocks"] if s.get("t")]
        pairs += [((m["id"], i), (m["id"], i + 1)) for i in range(len(m["layers"]) - 1)
                  if len(L[(m["id"], i)]) >= 2 and len(L[(m["id"], i + 1)]) >= 2]
    return L, pairs


def growth(rows):
    """rows: panel dict 목록 → DataFrame(index=분기, columns=ticker) 전년비."""
    R = {}
    for d in rows:
        k = (d["ticker"], d["year"], d["reprt"])
        if k not in R or (d["fsDiv"] == "CFS" and R[k]["fsDiv"] != "CFS"):
            R[k] = d
    out = {}
    for (t, y, r), d in R.items():
        v = d.get("revenue") or {}
        c, p = v.get("cur"), v.get("prev")
        if r == "11011":
            q3 = R.get((t, y, "11014"))
            w = (q3 or {}).get("revenue") or {}
            if not q3 or q3["fsDiv"] != d["fsDiv"] or None in (c, p, w.get("cur_add"), w.get("prev_add")):
                continue
            c, p = c - w["cur_add"], p - w["prev_add"]
        if c is None or p is None or p <= 0:
            continue
        out[(pd.Period(year=y, quarter={"11013": 1, "11012": 2, "11014": 3, "11011": 4}[r], freq="Q"), t)] = min(max(c / p - 1, -1), 3)
    return pd.Series(out).unstack().sort_index()


def pcorr(u, d, k, sel=None):
    """corr(u_t, d_{t+k} | 통제). u·d 는 같은 색인의 연속 기간 Series."""
    y = d.shift(-k); c = d if k else d.shift(1)
    x = pd.concat([u, y, c], axis=1).dropna()
    if sel:
        yr = x.index.year.astype(str); x = x[(yr >= sel[0]) & (yr <= sel[1])]
    if len(x) < (8 if sel else MINOBS):
        return np.nan
    a = x.corr().to_numpy()
    den = math.sqrt(max((1 - a[0, 2] ** 2) * (1 - a[1, 2] ** 2), 0))
    return (a[0, 1] - a[0, 2] * a[1, 2]) / den if den > 1e-9 else np.nan


def cell(S, L, pairs, k, rng):
    ups = sorted({u for u, _ in pairs}); real, cand, used = [], [], []
    for u, d in pairs:
        r = pcorr(S[u], S[d], k)
        c = [pcorr(S[o], S[d], k) for o in ups if o[0] != d[0] and not set(L[o]) & set(L[d])]
        c = np.array([z for z in c if not np.isnan(z)])
        if not np.isnan(r) and len(c):
            real.append(r); cand.append(c); used.append((u, d))
    stat = float(np.mean(real)); tot = np.zeros(N)
    for c in cand:
        tot += c[rng.integers(len(c), size=N)]
    pl = tot / len(cand)
    mean = lambda xs: float(np.nanmean(xs)) if np.isfinite(xs).any() else np.nan
    return {"stat": stat, "p": float(((pl >= stat).sum() + 1) / (N + 1)), "placebo": float(pl.mean()), "p95": float(np.quantile(pl, .95)), "pairs": len(used),
            "by": {n: mean(np.array([pcorr(S[u], S[d], k, (a, b)) for u, d in used])) for n, a, b in PERIODS},
            "exSemi": mean(np.array([r for r, (u, _) in zip(real, used) if u[0] != "semi"])),
            "reverse": mean(np.array([pcorr(S[d], S[u], k) for u, d in used])),
            "maps": {m: round(mean(np.array([r for r, (u, _) in zip(real, used) if u[0] == m])), 3) for m in dict.fromkeys(u[0] for u, _ in used)}}


def tstat(x):
    x = np.asarray(x); t = x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))
    return t, 0.5 * math.erfc(t / math.sqrt(2))


def links(px, amt, freq, sup):
    """고객 잔차 → 공급사 다음 기간 상위−하위 1/3."""
    per = px.index.to_period(freq); last = pd.Series(px.index, index=per).groupby(level=0).max()
    last = last.iloc[:-1]                                  # 마지막 미완성 기간 제외
    liq = amt.groupby(per).mean().loc[last.index] >= 1e8
    end = px.loc[last.values].set_axis(last.index)
    r = end.pct_change(fill_method=None); res = r.sub(r.where(liq).median(axis=1), axis=0)
    pos = px.index.get_indexer(last.values) + 1            # 다음 거래일 종가
    ent = px.iloc[pos].set_axis(last.index); fwd = ent.shift(-1) / ent - 1
    rows, prev = [], (set(), set())
    sig = pd.DataFrame({s: res[[c for c in cs if c in res]].mean(axis=1) for s, cs in sup.items() if s in px})
    for t in sig.index[1:-1]:
        x = pd.concat([sig.loc[t], fwd.loc[t, sig.columns]], axis=1, keys=["s", "f"]).dropna()
        if len(x) < 15:
            continue
        x = x.sort_index().sort_values("s", kind="stable")   # 같은 고객이면 신호가 같다 — 동점은 종목코드 순
        n = len(x) // 3
        lo, hi = set(x.index[:n]), set(x.index[-n:])
        turn = (len(hi - prev[0]) + len(lo - prev[1])) / n; prev = (hi, lo)
        rows.append((t, x.iloc[-n:, 1].mean() - x.iloc[:n, 1].mean(), turn, len(x)))
    return pd.DataFrame(rows, columns=["t", "g", "turn", "n"]).set_index("t")


def selftest():
    ix = pd.period_range("2010Q1", periods=60, freq="Q"); g = np.random.default_rng(1)
    u = pd.Series(g.normal(size=60), ix); d = u.shift(1) + 0.1 * pd.Series(g.normal(size=60), ix)
    assert pcorr(u, d, 1) > .9 and abs(pcorr(d, u, 1)) < .4
    f = lambda r, c, p, ca=None, pa=None: {"ticker": "A", "year": 2020, "reprt": r, "fsDiv": "CFS", "revenue": {"cur": c, "prev": p, "cur_add": ca, "prev_add": pa}}
    s = growth([f("11014", 30, 20, 90, 60), f("11011", 130, 80)])["A"]
    assert abs(s.iloc[0] - .5) < 1e-9 and abs(s.iloc[1] - 1) < 1e-9      # Q4 = 40/20 − 1
    days = pd.bdate_range("2020-01-01", periods=260); tk = [f"C{i}" for i in range(6)] + [f"S{i}" for i in range(18)]
    m = pd.Series(range(260), days).index.to_period("M"); mon = {p: g.normal(0, .003, 6) for p in m.unique()}; ps = list(mon)
    R = np.array([np.r_[mon[p], np.repeat(mon[ps[max(ps.index(p) - 1, 0)]], 3)] for p in m])
    px = pd.DataFrame(100 * np.cumprod(1 + R, axis=0), days, tk)
    b = links(px, px * 0 + 1e9, "M", {f"S{i}": [f"C{i // 3}"] for i in range(18)})
    assert b.g.mean() > 0.03 and tstat(b.g)[1] < .01, b
    print("selftest OK")


def main():
    L, pairs = layers(); rng = np.random.default_rng(SEED); out = {}
    files = [HERE / f"data/quarterly-multi/quarterly-multi-panel-{r}.jsonl" for r in ("11013", "11012", "11014", "11011")] + [HERE / "data/quarterly-multi/recent-2026/panel-recent.jsonl"]
    G = growth(json.loads(l) for f in files for l in open(f, encoding="utf-8")); G = G[G.index >= pd.Period("2016Q1")]
    mk = G.median(axis=1); S = {}
    for k, ts in L.items():
        x = G.reindex(columns=ts); S[k] = x.median(axis=1).where(x.notna().sum(axis=1) >= 2) - mk
    for k in (0, 1, 2):
        out[f"A{k}"] = cell(S, L, pairs, k, rng)
    D = pd.read_parquet(HERE / "data/a4/a4-research-dataset.parquet", columns=["ticker", "date", "foreign_net", "inst_net", "total_amount", "close"])
    D["date"] = pd.to_datetime(D["date"]); D["net"] = D.foreign_net + D.inst_net
    px, net, amt = (D.pivot(index="date", columns="ticker", values=c) for c in ("close", "net", "total_amount")); px = px.where(px > 0)
    sup = {}
    for e in json.loads((ROOT / "config/supplyChain.json").read_text(encoding="utf-8"))["edges"]:
        if e["from"][:1].isdigit() and e["to"][:1].isdigit() and e["conf"] == "명시":
            sup.setdefault(e["from"], []).append(e["to"])
    semi = {t for k, ts in L.items() if k[0] == "semi" for t in ts}
    for nm, fq in (("1w", "W-FRI"), ("1m", "M")):
        b = links(px, amt, fq, sup); t, p = tstat(b.g); bs = np.random.default_rng(SEED).choice(b.g.to_numpy(), (5000, len(b))).mean(axis=1)
        yr = b.index.year.astype(str); x = links(px, amt, fq, {s: c for s, c in sup.items() if s not in semi})
        out["B" + nm] = {"stat": b.g.mean(), "t": t, "p": p, "ci": np.quantile(bs, [.025, .975]).tolist(), "net": float((b.g - COST * b.turn).mean()), "breakevenBp": float(b.g.mean() / b.turn.mean() * 1e4), "turn": b.turn.mean(), "n": len(b), "suppliers": b.n.mean(),
                         "by": {n: float(b.g[(yr >= a) & (yr <= z)].mean()) for n, a, z in PERIODS}, "exSemi": float(x.g.mean()) if len(x) else None, "exSemiN": len(x)}
        pr = net.index.to_period(fq); F = {}
        a, v = net.groupby(pr).sum().iloc[:-1], amt.groupby(pr).sum().iloc[:-1]; m0 = a.sum(axis=1) / v.sum(axis=1)
        for k, ts in L.items():
            c = [z for z in ts if z in a]; F[k] = (a[c].sum(axis=1) / v[c].sum(axis=1).replace(0, np.nan) - m0) if c else m0 * np.nan
        out["C" + nm] = cell(F, L, pairs, 1, rng)
    names = list(out); a, _, K = trials.bh_with_prior([out[n]["p"] for n in names], sample="kr"); adj = dict(zip(names, a))
    for n in names:
        out[n]["adjP"] = adj[n]; out[n]["pass"] = bool(adj[n] <= .10 and out[n]["stat"] > 0 and out[n].get("net", 1) > 0)
    doc = {"K": K, "quarters": [str(G.index[0]), str(G.index[-1])], "last": str(px.index[-1].date()), "edges": sum(map(len, sup.values())), "cells": out}
    (HERE / "findings/layer-money-flow-explore-results-2026-12.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(doc, ensure_ascii=False, indent=1, default=float))


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
