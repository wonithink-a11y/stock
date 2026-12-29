"""놀이터(S) — 국내 상장 ETF 가 3개월에 크게 오른 뒤 어떻게 됐나 · 추세로 거를 수 있나 · 미리 고를 수 있나.

판정이 아니다. 자료 = research/strategy-lab/.cache/etf_panel.parquet(KRX, 폐지 ETF 포함), 2026-10-29 까지만 쓴다
(그 뒤는 업종 모멘텀 forward 사전등록 표본이라 열지 않는다).
  python research/sandbox/etf_surge_trend_kr.py <etf_panel.parquet>
"""
import json
import sys

import numpy as np
import pandas as pd

END = "2026-10-29"
LEV = r"레버리지|인버스|2X|롱|숏"
NOTEQ = (r"채권|국채|국고|통안|금리|CD|KOFR|SOFR|머니|단기|회사채|은행채|크레딧|혼합|TDF|TRF|TRS|달러|엔선물|엔화|커버드콜|골드|금현물|국제금|금액티브|KRX금|"
         r"은선물|원유|구리|팔라듐|농산|콩선물|WTI|천연가스|전단채|특수채|금융채|만기|하이일드|본드|액티브채|플러스금리|탄소배출권|리츠|자산배분|멀티에셋|물가채|스트립")
PER = [("2010~15", "2010", "2016"), ("2016~23", "2016", "2024"), ("2024", "2024", "2025"), ("2025~", "2025", "2027")]


def load(path):
    p = pd.read_parquet(path, columns=["date", "code", "name", "close", "open", "val", "idx", "idx_name", "nav", "mcap"])
    p = p[(p.date <= END) & (p.close > 0)]
    last = p.sort_values("date").groupby("code").last()
    w = {c: p.pivot(index="date", columns="code", values=c) for c in ("close", "open", "val", "idx", "mcap")}
    r = w["close"].pct_change(fill_method=None)
    ri = w["idx"].pct_change(fill_method=None)
    names = last["name"].reindex(r.columns)
    cap = np.where(names.str.contains("레버리지|2X"), .65, .32)
    bad = r.abs().gt(pd.Series(cap, index=r.columns), axis=1)                 # 분할·병합 — 그날만 기초지수 수익으로 바꾼다
    r = r.mask(bad, ri.where(ri.abs() < .32, 0))
    on = (w["open"] / w["close"].shift() - 1).where(~bad)                     # 밤사이(전일 종가→시가)
    adj = (1 + r.fillna(0)).cumprod().where(w["close"].notna())
    return adj, on, w["val"].fillna(0), w["mcap"] / w["close"], names, last["idx_name"], int(bad.sum().sum())


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / x.std(ddof=1) * len(x) ** .5) if len(x) > 2 and x.std() > 0 else np.nan


def summ(e, h):
    d = e.dropna(subset=[f"f{h}"])
    if len(d) < 5:
        return dict(n=len(d))
    m = d.groupby("ym")[f"x{h}"].mean()
    k = max(1, h // 21)                                                       # 보유가 겹치는 달은 유효 표본에서 나눈다
    return dict(n=len(d), months=len(m), mean=d[f"f{h}"].mean(), med=d[f"f{h}"].median(), win=(d[f"f{h}"] > 0).mean(),
                exMean=m.mean(), exMed=d[f"x{h}"].median(), exWin=(d[f"x{h}"] > 0).mean(), t=tstat(m) / k ** .5)


def line(tag, s):
    if "mean" not in s:
        return f"| {tag} | {s['n']} | | | | | | | |"
    return (f"| {tag} | {s['n']} ({s['months']}) | {s['mean']:+.1%} | {s['med']:+.1%} | {s['win']:.0%} | {s['exMean']:+.1%} | {s['exMed']:+.1%} | "
            f"{s['exWin']:.0%} | {s['t']:+.2f} |")


HEAD = "| 조건 | 사건(달) | 평균 | 중앙 | 승률 | 초과 평균(달별) | 초과 중앙 | 초과 승률 | t |\n|---|---|---|---|---|---|---|---|---|"


def main(path):
    adj, on, val, sh, names, idxn, nbad = load(path)
    lev = names.str.contains(LEV)
    eq = ~lev & ~names.str.contains(NOTEQ)
    E = adj.loc[:, eq]
    liq = (val.rolling(20).mean() >= 1e8).loc[:, eq] & E.notna()
    r63, r21 = E / E.shift(63) - 1, E / E.shift(21) - 1
    ent = E * (1 + 0)                                                          # 신호 = t 종가, 진입 = t+1 종가(보수적으로 하루 늦게)
    fwd = {h: ent.shift(-1 - h) / ent.shift(-1) - 1 for h in (21, 63, 126)}
    base = {h: fwd[h].where(liq).median(axis=1) for h in fwd}                  # 같은 날 주식형 ETF 중앙값
    ma20, ma60 = E.rolling(20).mean(), E.rolling(60).mean()
    out = {"end": END, "etf": int(eq.sum()), "splitFix": nbad}
    print(f"주식형 ETF {eq.sum()}개(폐지 포함), 분할 보정 {nbad}일")

    ev = {}
    for th in (.3, .5):
        up = (r63 >= th) & liq
        first = up & ~(up.shift().rolling(63, min_periods=1).max().fillna(0) > 0)    # 최근 63일 안에 넘은 적 없는 첫 날
        s = first.stack()
        s = s[s].index
        e = pd.DataFrame({"date": s.get_level_values(0), "code": s.get_level_values(1)})
        e["val"] = [val.at[d, c] for d, c in s]
        e["idxn"] = e.code.map(idxn)
        e = e.sort_values("val", ascending=False).drop_duplicates(["date", "idxn"])      # 같은 지수면 거래대금 큰 것 하나
        g = lambda f: np.array([f.at[d, c] for d, c in zip(e.date, e.code)], float)      # noqa: E731
        for h in fwd:
            e[f"f{h}"] = g(fwd[h])
            e[f"x{h}"] = e[f"f{h}"] - e.date.map(base[h]).values
        e["ym"] = e.date.dt.strftime("%Y-%m")
        e["late"] = g(r21) / g(r63)                                            # 3개월 상승 중 최근 1개월 몫
        e["gap20"] = g(E / ma20 - 1)
        e["semi"] = e.code.map(names).str.contains("반도체|AI|소부장|HBM|테크|IT")
        ev[th] = e
        print(f"\n### 3개월 +{th:.0%} 를 처음 넘은 뒤\n{HEAD}")
        for h in fwd:
            out[f"surge{int(th*100)}_{h}"] = x = summ(e, h)
            print(line(f"{h}일 보유 전체", x))
        for n, a, b in PER:
            print(line(f"63일 · {n}", summ(e[(e.date >= a) & (e.date < b)], 63)))
        print(line("63일 · 반도체·AI 제외", summ(e[~e.semi], 63)))
        print(line("63일 · 최근 1개월에 몰아 오름(몫≥60%)", summ(e[e.late >= .6], 63)))
        print(line("63일 · 고르게 오름(몫<40%)", summ(e[e.late < .4], 63)))
        print(line("63일 · 20일선 위 10% 이상", summ(e[e.gap20 >= .1], 63)))
        print(line("63일 · 20일선 위 10% 미만", summ(e[e.gap20 < .1], 63)))
    b = {h: fwd[h].where(liq) for h in (21, 63, 126)}
    print("\n기준(아무 주식형 ETF, 아무 날):", {h: f"평균 {np.nanmean(v.values):+.1%} · 승률 {np.nanmean((v.values > 0)[~np.isnan(v.values)]):.0%}" for h, v in b.items()})

    print("\n### 추세 이탈 청산 — +30% 첫 돌파 매수, 최대 126일\n| 청산 | 사건 | 평균 | 중앙 | 승률 | 하위10% | 상위10% | 평균 보유일 |\n|---|---|---|---|---|---|---|---|")
    e = ev[.3].dropna(subset=["f126"])
    A = {c: E[c].values for c in set(e.code)}
    pos = {d: i for i, d in enumerate(E.index)}
    M = {k: {c: m[c].values for c in A} for k, m in (("20", ma20), ("60", ma60))}
    for rule in ("보유", "20일선 이탈", "60일선 이탈", "고점 −10%", "고점 −20%"):
        res, days = [], []
        for d, c in zip(e.date, e.code):
            i = pos[d] + 1
            v = A[c]; k = i + 126
            if rule != "보유":
                hi = v[i]
                for j in range(i, i + 126):
                    hi = max(hi, v[j])
                    out_ = v[j] < M["20"][c][j] if rule[:2] == "20" else v[j] < M["60"][c][j] if rule[:2] == "60" else v[j] <= hi * (.9 if "10" in rule else .8)
                    if out_:
                        k = j + 1                                              # 신호 다음 날 종가에 판다
                        break
            res.append(v[k] / v[i] - 1); days.append(k - i)
        res = np.array(res)
        out["exit_" + rule] = dict(mean=float(np.nanmean(res)), med=float(np.nanmedian(res)), win=float((res > 0).mean()))
        print(f"| {rule} | {len(res)} | {np.nanmean(res):+.1%} | {np.nanmedian(res):+.1%} | {(res > 0).mean():.0%} | {np.nanpercentile(res, 10):+.1%} | {np.nanpercentile(res, 90):+.1%} | {np.mean(days):.0f} |")

    print("\n### 미리 고르기 — 21거래일마다, 신호 상위 10% ETF 의 다음 63일\n| 신호 | 관측 | IC | t | 상위10% 초과 | 초과 승률 | 다음 3개월 상위10% 적중(무작위 10%) | IC 2016~23 / 2024 / 2025~ |\n|---|---|---|---|---|---|---|---|")
    vE, shE = val.loc[:, eq], sh.loc[:, eq]
    sig = {"1개월 수익": r21, "3개월 수익": r63, "6개월 수익": E / E.shift(126) - 1, "12-1개월": E.shift(21) / E.shift(252) - 1,
           "가속(1개월 − 3개월/3)": r21 - r63 / 3, "52주 고점 근접": E / E.rolling(252).max(), "거래대금 20/120일": vE.rolling(20).mean() / vE.rolling(120).mean(),
           "좌수 증가 20일(자금 유입)": shE / shE.shift(20) - 1, "변동성 축소 20/120일": -(E.pct_change(fill_method=None).rolling(20).std() / E.pct_change(fill_method=None).rolling(120).std())}
    ds = E.index[252::21]
    dup = idxn[E.columns]
    for n, s in sig.items():
        ics, ex, wins, hits, yr = [], [], [], [], []
        for d in ds:
            x = pd.DataFrame({"s": s.loc[d], "f": fwd[63].loc[d], "v": val.loc[d, E.columns]})[liq.loc[d]].dropna()
            x = x.replace([np.inf, -np.inf], np.nan).dropna().sort_values("v", ascending=False)
            x = x[~dup[x.index].duplicated()]
            if len(x) < 30:
                continue
            ics.append(x.s.corr(x.f, method="spearman")); yr.append(d.year)
            t = x[x.s >= x.s.quantile(.9)]
            ex.append(t.f.mean() - x.f.median()); wins.append((t.f > x.f.median()).mean()); hits.append((t.f >= x.f.quantile(.9)).mean())
        ics, yr = np.array(ics), np.array(yr)
        t = tstat(ics) / 3 ** .5                                               # 63일 보유를 21일마다 재 3겹 겹침
        p = [ics[(yr >= a) & (yr <= b)] for a, b in ((2016, 2023), (2024, 2024), (2025, 2026))]
        out["ic_" + n] = dict(n=len(ics), ic=float(ics.mean()), t=float(t), ex=float(np.mean(ex)), hit=float(np.mean(hits)))
        print(f"| {n} | {len(ics)} | {ics.mean():+.3f} | {t:+.2f} | {np.mean(ex):+.1%} | {np.mean(wins):.0%} | {np.mean(hits):.0%} | {' / '.join(f'{q.mean():+.2f}' if len(q) else '-' for q in p)} |")

    print("\n### 인버스 2배(KODEX 200선물인버스2X 252670)가 3개월 +40% 를 처음 넘은 뒤")
    a = adj["252670"].dropna(); r = a / a.shift(63) - 1; u = r >= .4
    f = u & ~(u.shift().rolling(63, min_periods=1).max().fillna(0) > 0)
    for d in a.index[f]:
        i = a.index.get_loc(d) + 1
        print(d.date(), f"3개월 {r[d]:+.0%}", {h: f"{a.iloc[i + h] / a.iloc[i] - 1:+.0%}" if i + h < len(a) else None for h in (21, 63, 126)})
    return out


if __name__ == "__main__":
    o = main(sys.argv[1])
    print("\nJSON", json.dumps(o, ensure_ascii=False, default=float)[:200])
