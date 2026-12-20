#!/usr/bin/env python3
"""놀이터(S) — 기업마다 맞는 가치평가 방법 찾기 (국내). 판정 아님, 사전등록 없음.

    python research/sandbox/valuation_fit_kr.py

질문: 한 기업을 PER·PBR·PSR·배당(P/D) 네 방법으로 볼 때, 이 기업은 어느 방법이 '맞는가'. 섹터별로는 어느 방법이 맞는가.
'맞는다'를 두 가지로 잰다 (종목 × 방법 × 기간):
  설명력  = 1 − var(log 배수) / var(log 시총)   — 시총의 움직임 중 그 기초값(이익·자본·매출·배당)이 따라간 몫. 1 에 가까울수록 '이 기초값으로 값이 매겨진다'.
  설명력(고침) = Spearman(12개월 Δlog 시총, 12개월 Δlog 기초값 총액) — 값이 그 기초값을 따라 움직였나.
  예측력  = Spearman(−(log 배수 − 직전 24개월 평균), 다음 12개월 시장 대비 초과 수익) — 자기 과거보다 쌀 때 이후 시장보다 더 올랐나(미래 정보 없음).
  지속성 = A 에서 고른 방법이 B 에서도 맞는가 — 기준선 둘(모든 종목에 한 방법 · 업종별 한 방법)과 비교.
기간 A = 2016-03~2020-12, B = 2021-01~2025-08(수익 12개월이 2026-08 까지). 종목·방법·기간마다 유효 달 ≥ 36 이어야 '적용 가능'.
자료: KRX 월말 PER·PBR·배당수익률(research/strategy-lab/data/krx-pbr-history/pbr) · 시총(krx-daily-ext 월 마지막 거래일)
      · 매출(A3 연간 PIT) → PSR = 시총/매출 · 수익 = A2a ∪ A2b 분할 보정 종가. 업종 = A1a 현재 업종(PIT 아님, 진단 전용).
PER 은 EPS ≤ 0 이면 결측(KRX 0 표기), 배당은 DPS 0 이면 결측 — 적자·무배당 기업은 그 방법이 '적용 불가'로 나온다.
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
LAB = REPO / "research" / "strategy-lab"
sys.path.insert(0, str(LAB))
import run_quality_forward as qf  # noqa: E402

PBR_DIR = LAB / "data" / "krx-pbr-history" / "pbr"
KRX = LAB / "data" / "krx-daily-ext"
METHODS = ("PER", "PBR", "PSR", "PDR")
WINDOWS = {"A": ("2016-03", "2020-08"), "B": ("2020-09", "2025-08")}
MIN_MONTHS = 24
START = "2014-01"            # 자기 과거 24개월 평균을 2016 부터 쓰려고 앞당겨 읽는다
TRAIL = 24


def month_panel():
    a3 = qf.load_a3()
    rows = []
    for f in sorted(glob.glob(str(PBR_DIR / "*.parquet"))):
        m = Path(f).stem
        if m < START:
            continue
        p = pd.read_parquet(f, columns=["date", "ticker", "PER", "PBR", "DIV"])
        k = KRX / f"{m}.parquet"
        if k.exists():                                  # 시총은 2016-02 부터 — 그 전 달은 PER·PBR·배당만
            d = pd.read_parquet(k, columns=["BAS_DD", "ISU_CD", "MKTCAP"])
            last = d.BAS_DD.max()
            d = d[d.BAS_DD == last].set_index("ISU_CD")["MKTCAP"]
            asof = f"{last[:4]}-{last[4:6]}-{last[6:]}"
            p["cap"] = p.ticker.map(d).astype(float)
        else:
            asof = str(p.date.iloc[0])[:10]
            p["cap"] = np.nan
        rev = []
        for t in p.ticker:
            r = qf.select_as_of(a3.get(t) or [], asof)
            rev.append(r[5] if r is not None and r[5] is not None and r[5] > 0 else np.nan)
        p["rev"] = rev
        p["month"], p["adate"] = m, asof
        rows.append(p)
    P = pd.concat(rows, ignore_index=True)
    P["lcap"] = np.log(P.cap.where(P.cap > 0))
    P["PER"] = np.log(P.PER.where(P.PER > 0))
    P["PBR"] = np.log(P.PBR.where(P.PBR > 0))
    P["PSR"] = np.log(P.cap / P.rev)
    P["PDR"] = np.log(100.0 / P.DIV.where(P.DIV > 0))
    return P


def add_forward(P):
    C, _ = qf.load_prices(2014)
    idx = C.index
    asofs = sorted(P.adate.unique())
    pos = {a: idx.searchsorted(a, side="right") - 1 for a in asofs}
    fwd = {}
    for a in asofs:
        i = pos[a]
        j = idx.searchsorted((pd.Timestamp(a) + pd.DateOffset(months=12)).strftime("%Y-%m-%d"), side="right") - 1
        if i < 0 or j <= i or j >= len(idx) or idx[j] < (pd.Timestamp(a) + pd.DateOffset(months=11, days=20)).strftime("%Y-%m-%d"):
            continue
        W = C.iloc[i:j + 1]
        first = W.iloc[0]
        lastv = W.ffill().iloc[-1]
        x = np.log(lastv / first)
        fwd[a] = x - x.mean()                        # 같은 달 전 종목 등가중 평균 대비 초과(시장 전체 등락 제거)
    P["fwd"] = [fwd[a].get(t, np.nan) if a in fwd else np.nan for a, t in zip(P.adate, P.ticker)]
    return P


def derive(P):
    """종목별 시계열: 12개월 변화(시총·기초값)와 자기 과거 24개월 평균 대비 이탈(이번 달 제외 — 미래 정보 없음)."""
    P = P.sort_values(["ticker", "month"]).copy()
    mi = {m: i for i, m in enumerate(sorted(P.month.unique()))}
    P["mi"] = P.month.map(mi)
    for col in ("lcap",) + METHODS:
        W = P.pivot(index="mi", columns="ticker", values=col)
        W = W.reindex(range(len(mi)))
        if col == "lcap":
            P = P.join(W.diff(12).stack().rename("d12_lcap"), on=["mi", "ticker"])
            continue
        trail = W.shift(1).rolling(TRAIL, min_periods=TRAIL).mean()
        P = P.join((W - trail).stack().rename(f"dev_{col}"), on=["mi", "ticker"])
        LF = P.pivot(index="mi", columns="ticker", values="lcap").reindex(range(len(mi))) - W   # log 기초값 총액 = log 시총 − log 배수
        P = P.join(LF.diff(12).stack().rename(f"d12f_{col}"), on=["mi", "ticker"])
    return P


def fit_table(P):
    out = []
    for w, (s, e) in WINDOWS.items():
        X = P[(P.month >= s) & (P.month <= e)]
        for t, g in X.groupby("ticker"):
            row = {"ticker": t, "win": w, "months": len(g)}
            for m in METHODS:
                a = g[["d12_lcap", f"d12f_{m}"]].dropna()
                row[f"anc_{m}"] = float(a.d12_lcap.rank().corr(a[f"d12f_{m}"].rank())) if len(a) >= MIN_MONTHS else np.nan
                z = g[[f"dev_{m}", "fwd"]].dropna()
                row[f"pre_{m}"] = float((-z[f"dev_{m}"]).rank().corr(z.fwd.rank())) if len(z) >= MIN_MONTHS else np.nan
            out.append(row)
    F = pd.DataFrame(out)
    for k in ("anc", "pre"):
        cols = [f"{k}_{m}" for m in METHODS]
        ok = F[cols].notna().sum(axis=1) >= 2
        F[f"best_{k}"] = None
        F.loc[ok, f"best_{k}"] = F.loc[ok, cols].idxmax(axis=1).str[4:]
    return F[F[[c for c in F.columns if c[:4] in ("anc_", "pre_")]].notna().any(axis=1)]


def persistence(F, k):
    A = F[F.win == "A"].set_index("ticker")
    B = F[F.win == "B"].set_index("ticker")
    both = A.index.intersection(B.index)
    a, b = A.loc[both, f"best_{k}"], B.loc[both, f"best_{k}"]
    ok = a.notna() & b.notna()
    a, b = a[ok], b[ok]
    agree = float((a == b).mean())
    pa, pb = a.value_counts(normalize=True), b.value_counts(normalize=True)
    chance = float(sum(pa.get(m, 0) * pb.get(m, 0) for m in METHODS))
    # 방법별: 종목 간 순위 상관 (A 점수 vs B 점수), 그리고 '종목 안에서 상대 점수'(점수 − 그 종목 평균) 상관
    cols = [f"{k}_{m}" for m in METHODS]
    rel_A = A.loc[both, cols].sub(A.loc[both, cols].mean(axis=1), axis=0)
    rel_B = B.loc[both, cols].sub(B.loc[both, cols].mean(axis=1), axis=0)
    per = {}
    for m in METHODS:
        c = f"{k}_{m}"
        per[m] = {"raw": float(A.loc[both, c].rank().corr(B.loc[both, c].rank())),
                  "within_stock": float(rel_A[c].rank().corr(rel_B[c].rank()))}
    # A 에서 고른 방법이 B 에서 그 종목의 다른 방법보다 나은가
    gain = []
    for t in a.index:
        m = a[t]
        sb = B.loc[t, cols]
        if pd.notna(sb.get(f"{k}_{m}")) and sb.notna().sum() >= 2:
            gain.append(float(sb[f"{k}_{m}"] - sb.drop(f"{k}_{m}").mean()))
    # 기준선: A 전체에서 평균이 가장 높은 방법 하나를 모든 종목에 쓸 때 / A 의 그 종목 업종 최고 방법을 쓸 때
    glob_m = max(METHODS, key=lambda m: A[f"{k}_{m}"].mean())
    secA = {sname: max(METHODS, key=lambda m: G[f"{k}_{m}"].mean()) for sname, G in A.groupby("sector") if len(G) >= 25}
    vs_glob, vs_sec = [], []
    for t in a.index:
        own = B.loc[t, f"{k}_{a[t]}"]
        g_ = B.loc[t, f"{k}_{glob_m}"]
        if pd.notna(own) and pd.notna(g_):
            vs_glob.append(own - g_)
        sm = secA.get(A.loc[t, "sector"])
        if sm and pd.notna(own) and pd.notna(B.loc[t, f"{k}_{sm}"]):
            vs_sec.append(own - B.loc[t, f"{k}_{sm}"])
    tt = lambda x: float(np.mean(x) / (np.std(x, ddof=1) / np.sqrt(len(x)))) if len(x) > 2 else None  # noqa: E731
    return {"n": int(len(a)), "agree": agree, "chance": chance, "per_method": per, "global_method": glob_m,
            "own_minus_global_in_B": float(np.mean(vs_glob)), "own_minus_global_t": tt(vs_glob), "n_glob": len(vs_glob),
            "own_minus_sector_in_B": float(np.mean(vs_sec)) if vs_sec else None, "own_minus_sector_t": tt(vs_sec), "n_sec": len(vs_sec),
            "chosen_in_A_minus_others_in_B": float(np.mean(gain)) if gain else None,
            "chosen_gain_t": float(np.mean(gain) / (np.std(gain, ddof=1) / np.sqrt(len(gain)))) if len(gain) > 2 else None,
            "n_gain": len(gain)}


def main():
    P = derive(add_forward(month_panel()))
    F = fit_table(P)
    uni = {}
    for line in open(REPO / "data" / "backfill" / "universe" / "a1a" / "current.jsonl", encoding="utf-8"):
        r = json.loads(line)
        uni[r["ticker"]] = (r.get("name"), r.get("sector"), r.get("market"))
    F["name"] = F.ticker.map(lambda t: uni.get(t, (None,))[0])
    F["sector"] = F.ticker.map(lambda t: uni.get(t, (None, None))[1])
    res = {"panel_rows": int(len(P)), "months": int(P.month.nunique())}
    for w in WINDOWS:
        G = F[F.win == w]
        res[w] = {"stocks": int(len(G)),
                  "applicable": {m: float(G[f"anc_{m}"].notna().mean()) for m in METHODS},
                  "anc_mean": {m: float(G[f"anc_{m}"].mean()) for m in METHODS},
                  "pre_mean": {m: float(G[f"pre_{m}"].mean()) for m in METHODS},
                  "best_anc_share": G.best_anc.value_counts(normalize=True).round(3).to_dict(),
                  "best_pre_share": G.best_pre.value_counts(normalize=True).round(3).to_dict()}
    res["persist_anc"] = persistence(F, "anc")
    res["persist_pre"] = persistence(F, "pre")
    B = F[(F.win == "B") & F.sector.notna()]
    top = B.sector.value_counts()
    sec = {}
    for s in top[top >= 25].index:
        G = B[B.sector == s]
        sec[s] = {"n": int(len(G)),
                  "anc_mean": {m: round(float(G[f"anc_{m}"].mean()), 3) for m in METHODS},
                  "pre_mean": {m: round(float(G[f"pre_{m}"].mean()), 3) for m in METHODS},
                  "best_anc": G.best_anc.value_counts(normalize=True).round(2).to_dict(),
                  "best_pre": G.best_pre.value_counts(normalize=True).round(2).to_dict()}
    res["sector_B"] = sec
    # 섹터 지속성: A·B 의 섹터별 방법 평균 순위가 같은가
    A_ = F[(F.win == "A") & F.sector.isin(sec)]
    res["sector_best_anc_A_vs_B"] = {s: [A_[A_.sector == s][[f"anc_{m}" for m in METHODS]].mean().idxmax()[4:],
                                         max(sec[s]["anc_mean"], key=sec[s]["anc_mean"].get)] for s in sec}
    res["sector_best_pre_A_vs_B"] = {s: [A_[A_.sector == s][[f"pre_{m}" for m in METHODS]].mean().idxmax()[4:],
                                         max(sec[s]["pre_mean"], key=sec[s]["pre_mean"].get)] for s in sec}
    # 업종 단면 적합: 같은 달·같은 업종 안에서 log 시총 vs log 기초값 총액 Spearman (네 방법 모두 있는 종목만 — 같은 행 비교), 달 평균
    P["sector"] = P.ticker.map(lambda t: uni.get(t, (None, None))[1])
    cs = {}
    for w, (s0, e0) in WINDOWS.items():
        X = P[(P.month >= s0) & (P.month <= e0) & P.sector.isin(list(sec))].copy()
        for m in METHODS:
            X[f"lf_{m}"] = X.lcap - X[m]
        X = X.dropna(subset=["lcap"] + [f"lf_{m}" for m in METHODS])
        for (sname, mo), G in X.groupby(["sector", "month"]):
            if len(G) < 10:
                continue
            for m in METHODS:
                cs.setdefault((w, sname, m), []).append(float(G.lcap.rank().corr(G[f"lf_{m}"].rank())))
    res["sector_xs_fit"] = {}
    for sname in sec:
        res["sector_xs_fit"][sname] = {w: {m: round(float(np.mean(cs[(w, sname, m)])), 3) for m in METHODS if (w, sname, m) in cs} for w in WINDOWS}
    (HERE / "valuation-fit-kr-2026-12.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    F.round(4).to_csv(HERE / "valuation_fit_kr_stocks.csv", index=False, encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k not in ("sector_B",)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
