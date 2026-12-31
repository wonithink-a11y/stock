#!/usr/bin/env python
"""나스닥 소형주 '안전 거르기' — 사전등록 findings/nasdaq-safe-filter-preregistration-2026-12.md 의 실행 코드.

  --selftest      네트워크·자료 없이 계산 점검
  --rehearse      예행연습. 해마다 결과(수익)를 회사끼리 무작위로 섞은 뒤 끝까지 돌린다 → 찍히는 손실·수익은 모두 가짜다
  --open 1|2      진짜 결과. 코드가 커밋돼 있고 수집이 끝났을 때만, 한 번씩만
"""
import csv
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sandbox"))
import nasdaq_smallcap_collect as nc  # noqa: E402
import nasdaq_smallcap_price_pilot as pl  # noqa: E402

RAW = Path("C:/Users/User/projects/stock/research/strategy-lab/data/us-pit/raw")
PX = RAW / "tiingo_nasdaq_small"
IWM = RAW.parents[1] / "us-daily" / "IWM.parquet"
OUT = HERE / "findings"
END = {2021: "2024-04-30", 2022: "2025-04-30", 2023: "2026-04-30"}
END12 = {2021: "2022-04-29", 2022: "2023-04-28", 2023: "2024-04-30"}
ALPHA = {1: .01, 2: .04}
NPERM, NBOOT, COST, LOSS = 10_000, 5_000, .01, -.70
YEARS = (2021, 2022, 2023)


def nn(x):
    return None if x is None or x != x else float(x)


def ratio(r):
    for a, b in (("sh", "sh0"), ("wsh", "wsh0")):
        a, b = nn(r[a]), nn(r[b])
        if a and b and .67 <= a / b <= 20:
            return a / b
    return None


def conds(r):
    """(현금 버팀, 증자 적음, 영업흑자) — 판단 못 하면 None."""
    cfo, cash, op, q = nn(r["cfo"]), nn(r["cash"]), nn(r["op"]), ratio(r)
    c = None
    if cfo is not None:
        fcf = cfo - (nn(r["capex"]) or 0)
        c = True if fcf >= 0 else None if cash is None else (cash + (nn(r["sti"]) or 0)) / -fcf >= 2
    return c, None if q is None else q <= 1.05, None if op is None else op > 0


def fscore(r):
    """Piotroski 9점. 장기부채가 없으면 0, 매출총이익은 매출 − 원가로 메움. 그 밖에 하나라도 없으면 None. 자산은 기말 값(기초 2년 전 값이 10-K 에 없음)."""
    v = {k: nn(r[k]) for k in ("ni", "ni0", "cfo", "assets", "assets0", "ca", "ca0", "cl", "cl0", "rev", "rev0", "gp", "gp0", "cogs", "cogs0")}
    for z in ("", "0"):
        if v["gp" + z] is None and None not in (v["rev" + z], v["cogs" + z]):
            v["gp" + z] = v["rev" + z] - v["cogs" + z]
    q = ratio(r)
    need = [v[k] for k in ("ni", "ni0", "cfo", "assets", "assets0", "ca", "ca0", "cl", "cl0", "rev", "rev0", "gp", "gp0")]
    if q is None or None in need or min(v[k] for k in ("assets", "assets0", "cl", "cl0", "rev", "rev0")) <= 0:
        return None
    A, B = v["assets"], v["assets0"]
    return sum((v["ni"] > 0, v["cfo"] > 0, v["ni"] / A > v["ni0"] / B, v["cfo"] > v["ni"], (nn(r["ltd"]) or 0) / A <= (nn(r["ltd0"]) or 0) / B,
                v["ca"] / v["cl"] > v["ca0"] / v["cl0"], q <= 1.0, v["gp"] / v["rev"] > v["gp0"] / v["rev0"], v["rev"] / A > v["rev0"] / B))


def path(rows, y):
    """[(날짜, 수정 종가)] → 36개월·12개월 수익, 도중 최고 배수, 마지막 날. 명단일 뒤 10일 안에 거래가 없으면 None."""
    d0 = nc.DAYS[y][1]
    w = [x for x in rows if d0 < x[0] <= END[y]]
    if not w or (pd.Timestamp(w[0][0]) - pd.Timestamp(d0)).days > 10:
        return None
    b, w12 = w[0][1], [x for x in w if x[0] <= END12[y]]
    gap = max([(pd.Timestamp(q[0]) - pd.Timestamp(p[0])).days for p, q in zip(w, w[1:])] or [0])
    jump = max([max(q[1] / p[1], p[1] / q[1]) for p, q in zip(w, w[1:])] or [1])
    return {"ret": w[-1][1] / b - 1, "r12": w12[-1][1] / b - 1, "peak": max(x[1] for x in w) / b, "last": w[-1][0], "gap": gap, "jump": jump}


def dstat(g, lab, y="bad"):
    """해마다 표시 참 − 거짓의 y 평균 차이."""
    return {t: float(g.loc[(g.y == t) & g[lab], y].mean() - g.loc[(g.y == t) & ~g[lab], y].mean()) for t in YEARS}


def tests(g, alpha, seed=20270101):
    """회사 묶음 순열 p, 회사 묶음 부트스트랩 (1−α) 상한. g = cik, y, safe, bad."""
    rng = np.random.default_rng(seed)
    ids = {c: i for i, c in enumerate(sorted(g.cik.unique()))}
    n = len(ids)
    S, B, M = (np.zeros((n, 3)) for _ in range(3))
    for c, t, s, b in zip(g.cik, g.y, g.safe, g.bad):
        i, j = ids[c], YEARS.index(t)
        assert not M[i, j], "같은 회사가 한 해에 두 번"
        S[i, j], B[i, j], M[i, j] = s, b, 1
    U = M - S

    def D(s, u, b, w=None):
        w = np.ones(n) if w is None else w
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.mean((w @ (s * b)) / (w @ s) - (w @ (u * b)) / (w @ u))
    obs = D(S, U, B)
    pat = M @ [1, 2, 4]
    grp = [np.flatnonzero(pat == p) for p in np.unique(pat)]
    hit = 0
    for _ in range(NPERM):
        o = np.arange(n)
        for q in grp:
            o[q] = rng.permutation(q)
        hit += D(S[o], U[o], B) <= obs + 1e-12
    boot = np.array([D(S, U, B, np.bincount(rng.integers(0, n, n), minlength=n)) for _ in range(NBOOT)])
    return {"D": float(obs), "p": (1 + hit) / (1 + NPERM), "upper": float(np.nanquantile(boot, 1 - alpha)), "bootNaN": int(np.isnan(boot).sum())}


def verdict(look, t, by, worst):
    ok = [bool(x) for x in (t["p"] <= ALPHA[look], t["upper"] < 0, all(v < 0 for v in by.values()), worst < 0)]
    v = "PASS" if all(ok) else "REJECT" if look == 2 or t["D"] >= 0 else "2차로"
    return v, ok


def insider():
    """{(cik, 접수일)} — 임원·이사의 장내매수(코드 P) Form 4."""
    out = []
    for p in sorted((RAW / "sec_insider").glob("*.zip")):
        z = zipfile.ZipFile(p)
        rd = lambda n, c: pd.read_csv(z.open(n), sep="\t", dtype=str, usecols=c)  # noqa: E731,B023
        a = rd("NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "TRANS_CODE"]).query("TRANS_CODE=='P'").ACCESSION_NUMBER
        o = rd("REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNER_RELATIONSHIP"])
        o = o[o.RPTOWNER_RELATIONSHIP.fillna("").str.contains("Director|Officer")].ACCESSION_NUMBER
        s = rd("SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK"])
        out.append(s[s.DOCUMENT_TYPE.eq("4") & s.ACCESSION_NUMBER.isin(a) & s.ACCESSION_NUMBER.isin(o)])
    d = pd.concat(out)
    return pd.DataFrame({"cik": d.ISSUERCIK.astype(int), "filed": pd.to_datetime(d.FILING_DATE, format="%d-%b-%Y")})


def cached():
    """예행연습용: 이미 받은 파일만으로 만든 일치표(네트워크 없음). 수집 중에는 _match.json 이 덜 차 있을 수 있다."""
    al, m = json.loads((PX / "_alias.json").read_text(encoding="utf-8")), {}
    for s, yr in nc.union(PX / "_lists"):
        if not (PX / f"{s}.csv").exists():
            continue
        ok, via = dict.fromkeys(map(str, yr), False), {}
        for k in (s, s + "Q", *al.get(s, ())):
            if not all(ok.values()) and (PX / f"{k}.csv").exists():
                with open(PX / f"{k}.csv", encoding="utf-8") as h:
                    for y, v in nc.match([q for q in csv.DictReader(h) if q.get("close")], yr).items():
                        if v and not ok[str(y)]:
                            ok[str(y)], via[str(y)] = True, k
        m[s] = {"ok": ok, "via": via}
    return m


def load(m=None):
    """시험에 쓸 줄(해 × 회사)과 빠진 수."""
    m = m or json.loads((PX / "_match.json").read_text(encoding="utf-8"))
    f = pd.read_parquet(RAW / "nasdaq_small_fin2.parquet")
    order = {s: i for i, s in enumerate(m)}
    f = f[f.s.isin(order)].assign(o=lambda d: d.s.map(order)).sort_values(["y", "o"])
    n = {"받은 회사": len(m), "해×회사": len(f)}
    f = f[~(pd.to_numeric(f.sic, errors="coerce").between(6000, 6999) | f.sector.eq("Finance"))]
    n["금융 제외"] = len(f)
    dup = f.cik.notna() & f.duplicated(["y", "cik"])
    n["같은 회사 다른 기호로 뺌"] = int(dup.sum())
    f = f[~dup].copy()
    cache, rec = {}, []
    for r in f.itertuples():
        x = m[r.s]
        p = None
        if x["ok"].get(str(r.y)):
            sym = x["via"].get(str(r.y), r.s)
            if sym not in cache:
                with open(PX / f"{sym}.csv", encoding="utf-8") as h:
                    cache[sym] = [(q["date"][:10], float(q["adjClose"])) for q in csv.DictReader(h) if q.get("close") and float(q["adjClose"] or 0) > 0]
            p = path(cache[sym], r.y)
        rec.append(p or {})
    f = f.reset_index(drop=True).join(pd.DataFrame(rec, columns=["ret", "r12", "peak", "last", "gap", "jump"]))
    c = [conds(r) for r in f.to_dict("records")]
    for i, k in enumerate(("c1", "c2", "c3")):
        f[k] = pd.Series([x[i] for x in c], dtype=object)
    f["fs"] = [nn(fscore(r)) for r in f.to_dict("records")]
    f["judged"] = f[["c1", "c2", "c3"]].notna().all(axis=1)
    f["safe"] = [bool(j and a and b and d) for j, a, b, d in zip(f.judged, f.c1, f.c2, f.c3)]
    f["priced"] = f.ret.notna()
    f["cik"] = pd.to_numeric(f.cik)
    return f, n


def why(f):
    """중간에 끊긴 줄의 이유(값은 모두 마지막 거래 값이라 이유는 기록용). 파산 > 인수 > 모름."""
    e = pd.read_parquet(RAW / "nasdaq_small_events.parquet")
    e = e.assign(cik=e.cik.astype(int), filed=pd.to_datetime(e.filed))
    b = pd.read_parquet(RAW / "us_bankruptcy/bankruptcy_events.parquet")
    b = pd.DataFrame({"cik": pd.to_numeric(b.cik), "filed": pd.to_datetime(b.event_date)}).dropna()
    bk = pd.concat([b, e[e["items"].fillna("").str.contains("1.03", regex=False)][["cik", "filed"]]])
    mg = e[e.form.str.match(r"DEFM14A|SC 14D9|SC 13E3")]
    dn = e[e["items"].fillna("").str.contains("2.01", regex=False)]   # 인수 완료 8-K 가 마지막 거래 무렵이면 팔린 것
    out = []
    for r in f.itertuples():
        if not r.priced or (pd.Timestamp(END[r.y]) - pd.Timestamp(r.last)).days <= 10:
            out.append("")
            continue
        t = pd.Timestamp(r.last)
        near = lambda d, a, z: ((d.cik == r.cik) & (d.filed >= t - pd.Timedelta(a, "D")) & (d.filed <= t + pd.Timedelta(z, "D"))).any()  # noqa: E731,B023
        out.append("파산" if near(bk, 400, 90) else "인수" if near(mg, 400, 30) or near(dn, 5, 10) else "모름")
    return out


def report(f, n, look):
    f = f.copy()
    f["bad"] = (f.ret <= LOSS).astype(float)
    g = f[f.judged & f.priced].copy()
    a = f[f.judged].copy()
    a["bad"] = np.where(a.priced, a.bad, a.safe.astype(float))
    by, t = dstat(g, "safe"), tests(g[["cik", "y", "safe", "bad"]], ALPHA[look])
    assert abs(np.mean(list(by.values())) - t["D"]) < 1e-9
    worst = float(np.mean(list(dstat(a, "safe").values())))
    v, ok = verdict(look, t, by, worst)
    R = {"look": look, "verdict": v, "ok[순열,상한,세 해,불리하게]": ok, **t, "해마다 D": by, "불리하게 D": worst, "수": n}
    R["건수"] = {y: {k: int(((g.y == y) & (g.safe == s)).sum()) for k, s in (("안전", True), ("아님", False))} | {"가격 없음": int(((f.y == y) & f.judged & ~f.priced).sum()), "재무 판단 못 함": int(((f.y == y) & ~f.judged).sum())} for y in YEARS}
    R["큰 손실 비율"] = {y: {k: float(g.loc[(g.y == y) & (g.safe == s), "bad"].mean()) for k, s in (("안전", True), ("아님", False))} for y in YEARS}
    x = f[~f.judged & f.priced]
    R["판단 못 해 뺀 줄의 큰 손실"] = [len(x), float(x.bad.mean())]
    h = dstat(g[g.sector != "Health Care"], "safe")
    R["건강 제외 D"] = h
    R["바이오 회피와 구분"] = "구분 안 됨" if max(h.values()) >= 0 else "구분됨"
    R["조건 하나씩 D"] = {k: dstat(g.assign(z=g[k].astype(bool)), "z") for k in ("c1", "c2", "c3")}
    q = g[g.fs.notna()].assign(z=lambda d: d.fs >= 7)
    R["F점수 7+ D"] = {"n": int(q.z.sum()), "전체": len(q)} | dstat(q, "z")
    pilot = {x["s"] for x in pl.universe(json.loads((PX / "_lists/nq2021.json").read_text(encoding="utf-8")))[:pl.N]}
    R["시험 50곳 뺀 D"] = dstat(g[~g.s.isin(pilot)], "safe")
    R["수익"] = {y: {k: {"끝 3배": float((w.ret >= 2).mean()), "도중 10배": float((w.peak >= 10).mean()), "평균": float(w.ret.mean() - COST), "중앙": float(w.ret.median() - COST)}
                    for k, w in (("안전", g[(g.y == y) & g.safe]), ("아님", g[(g.y == y) & ~g.safe]))} for y in YEARS}
    i = pd.read_parquet(IWM).adjclose
    R["IWM"] = {y: float(i[:END[y]].iloc[-1] / i[i.index > nc.DAYS[y][1]].iloc[0] - 1) for y in YEARS}
    u, k = insider(), f[f.priced & f.cik.notna()].copy()
    k["buy"] = False
    for y in YEARS:
        d = pd.Timestamp(nc.DAYS[y][1])
        k.loc[(k.y == y) & k.cik.isin(u.cik[(u.filed > d - pd.Timedelta(365, "D")) & (u.filed <= d)]), "buy"] = True
    k["rk"] = k.groupby("y").r12.rank(pct=True) * 100
    R["임원 매수 12개월 순위차(기록)"] = {"매수 있음": {y: int(((k.y == y) & k.buy).sum()) for y in YEARS}, "차이": dstat(k, "buy", "rk")}
    return R


def health(f):
    """결과를 열지 않고 볼 수 있는 자료 상태(전체 합만)."""
    p = f[f.priced].copy()
    p["why"] = why(p)
    return {"가격 있음/없음": [int(f.priced.sum()), int((~f.priced).sum())], "중간에 끊긴 이유": p.why[p.why != ""].value_counts().to_dict(), "거래 공백 60일 초과": p[p.gap > 60].s.tolist(),
            "하루 5배 넘게 뜀": p[p.jump > 5].s.tolist(), "안전 수": f[f.judged].groupby("y").safe.agg(["sum", "size"]).to_dict("index")}


def scramble(f, seed):
    """해마다 가격 있는 줄끼리 결과를 통째로 섞는다."""
    f, rng, c = f.copy(), np.random.default_rng(seed), ["ret", "r12", "peak"]
    for y in YEARS:
        i = f.index[(f.y == y) & f.priced]
        f.loc[i, c] = f.loc[rng.permutation(i), c].to_numpy()
    return f


def selftest():
    b = dict(cfo=-10., capex=None, cash=15., sti=5., op=1., sh=105., sh0=100., wsh=None, wsh0=None)
    assert conds(b) == (True, True, True) and conds(b | {"cash": 14.9})[0] is False and conds(b | {"cash": None})[0] is None and conds(b | {"cfo": float("nan")})[0] is None
    assert conds(b | {"sh": 106.})[1] is False and conds(b | {"sh": 5.})[1] is None and conds(b | {"sh": 5., "wsh": 9., "wsh0": 9.})[1] is True and conds(b | {"op": 0.})[2] is False
    r = [("2021-04-29", 9.), ("2021-04-30", 10.), ("2022-04-29", 100.), ("2024-04-30", 3.), ("2024-05-01", 99.)]
    p = path(r, 2021)
    assert (round(p["ret"], 6), round(p["r12"], 6), p["peak"], p["last"]) == (-.7, 9., 10., "2024-04-30") and path(r[2:], 2021) is None and path([], 2021) is None
    z = dict(ni=1, ni0=0, cfo=2, assets=10, assets0=10, ca=3, ca0=2, cl=1, cl0=1, rev=10, rev0=9, gp=None, gp0=2, cogs=5, cogs0=None, ltd=None, ltd0=None, sh=1, sh0=1, wsh=None, wsh0=None)
    assert fscore(z) == 9 and fscore(z | {"cogs": None}) is None and fscore(z | {"sh": 1.01}) == 8
    global NPERM, NBOOT
    keep, NPERM, NBOOT = (NPERM, NBOOT), 500, 500
    rng, ps = np.random.default_rng(1), []
    for eff in (.25, 0, 0, 0, 0, 0, 0, 0, 0):
        g = pd.DataFrame([(c, y, c % 2 == 0) for c in range(300) for y in YEARS if (c + y) % 3], columns=["cik", "y", "safe"])
        g["bad"] = (rng.random(len(g)) < np.where(g.safe, .3 - eff, .3)).astype(float)
        t = tests(g, .01)
        assert abs(t["D"] - np.mean(list(dstat(g, "safe").values()))) < 1e-9
        ps.append(t["p"])
        if eff:
            assert t["upper"] < 0
    assert ps[0] < .01 and min(ps[1:]) > .01 and .2 < np.mean(ps[1:]) < .8, ps
    NPERM, NBOOT = keep
    t = {"D": -.1, "p": .005, "upper": -.01}
    neg = dict.fromkeys(YEARS, -.1)
    assert verdict(1, t, neg, -.1)[0] == "PASS" and verdict(1, t, neg, .1)[0] == "2차로" and verdict(2, t, neg, .1)[0] == "REJECT" and verdict(1, t | {"D": .1, "p": .9}, neg, .1)[0] == "REJECT"
    print("selftest 통과")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    f, n = load(cached() if "--rehearse" in sys.argv else None)
    if "--rehearse" in sys.argv:
        h = health(f)
        print("자료 상태(진짜)", json.dumps(h, ensure_ascii=False, indent=1, default=str))
        print("⚠ 아래 손실·수익은 결과를 섞은 가짜다", json.dumps(report(scramble(f, 7), n, 1), ensure_ascii=False, indent=1))
        return
    look = int(sys.argv[sys.argv.index("--open") + 1])
    dst = OUT / f"nasdaq-safe-filter-look{look}.json"
    assert look in ALPHA and not dst.exists(), "이미 연 결과다"
    if look == 2:
        assert json.loads((OUT / "nasdaq-safe-filter-look1.json").read_text(encoding="utf-8"))["verdict"] == "2차로", "1차에서 끝났다"
    me = [str(Path(__file__)), nc.__file__, str(HERE.parent / "sandbox/nasdaq_smallcap_fin.py"), str(HERE.parent / "sandbox/nasdaq_smallcap_alias.py")]
    assert not subprocess.run(["git", "status", "--porcelain", "--", *me], capture_output=True, text=True, cwd=HERE, check=True).stdout.strip(), "코드를 먼저 커밋"
    u, all_ = json.loads(pl.USAGE.read_text()), len(nc.union(PX / "_lists"))
    assert n["받은 회사"] == all_ or (look == 1 and len(u.get(nc.LAST, [])) >= pl.CAP), "수집이 안 끝났다"
    R = {"자료 상태": health(f)} | report(f, n, look) | {"commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE, check=True).stdout.strip()}
    dst.write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(R, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
