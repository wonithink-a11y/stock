"""ETF 횡단면 O2b·O3u(2026-09-22, REJECT)에 분배금을 더하면 수치가 얼마나 움직이나 — 진단 전용, 판정은 바꾸지 않는다.

    python research/strategy-lab/diag_etf_distribution.py [etf-ohlc 폴더]

분배금 추정: NAV 가 기초지수보다 분배금만큼 더 빠진 날을 찾는다. gap = 지수 수익 − NAV 수익.
  ★ KRX 의 NAV 는 분배락 **전 거래일**에 이미 분배금을 뺀 값이다. 시장 가격은 다음 거래일 시가에 떨어진다
    → gap 이 난 날 T 의 분배금은 T 종가→T+1 시가 수익에 더한다(첫 판은 하루 앞에 붙여 틀렸다, 2026-12-31 정정).
  추종형: gap > max(20bp, 그 ETF 평소 흔들림(MAD 환산 표준편차)의 6배) 이고 10% 미만인 날을 분배락 전 거래일로 본다(세 가지 문턱을 같이 낸다).
  액티브·지수값 없는 ETF 는 평소 흔들림이 커서 대부분 안 잡힌다 — 잡힌 비율을 함께 적는다.
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "futures")]
import etf_cross_section as ec  # noqa: E402
from short_horizon_study import tstat  # noqa: E402

if len(sys.argv) > 1:
    ec.DATA = Path(sys.argv[1])
sys.stdout.reconfigure(encoding="utf-8")
NUM = lambda s: pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")  # noqa: E731

dom = {r["code"] for r in csv.DictReader(ec.UNIV.open(encoding="utf-8")) if r["class"] == "국내주식형"}
rows, _ = ec.load_rows()
rows = {k: r for k, r in rows.items() if k[1] in dom}                    # 거래일 달력은 국내주식형만으로도 같다(아래 재현 검사가 확인)
ec.load_rows = lambda: (rows, {})
u, tdays, _ = ec.build_panel(dom)
x = pd.DataFrame([(d, c, r.get("ISU_NM"), r.get("NAV"), r.get("OBJ_STKPRC_IDX")) for (d, c), r in rows.items()],
                 columns=["date", "ticker", "name", "nav", "idx"])
x["nav"], x["idx"] = NUM(x.nav), NUM(x.idx)
x = x[x.date.isin(set(tdays))]
x["di"] = np.searchsorted(tdays, x.date)
x = x.sort_values(["ticker", "di"])
g = x.groupby("ticker")
ok = (g.di.shift(1) == x.di - 1) & (x.nav > 0) & (x.idx > 0) & (g.nav.shift(1) > 0) & (g.idx.shift(1) > 0)
x["gap"] = np.where(ok, x.idx / g.idx.shift(1) - x.nav / g.nav.shift(1), np.nan)
med = x.groupby("ticker").gap.transform("median")
x["sd"] = 1.4826 * (x.gap - med).abs().groupby(x.ticker).transform("median")
x["date"] = pd.to_datetime(x.date)

u = u[u.on.notna()].copy()
u["di"] = np.searchsorted(tdays, u.date.dt.strftime("%Y%m%d"))
split = lambda d: np.where(d.year <= 2020, "TRAIN", np.where(d.year <= 2022, "VALID", "TEST"))  # noqa: E731


def summarize(on, tag, dist_next=None, dist_today=None):
    v = u.assign(on2=on)
    mkt = v.groupby("date").on2.mean()
    dt_ = 0.0 if dist_today is None else dist_today
    pdh, ret = v.pdh - dt_ * v.pc, v.ret + dt_                            # 신호까지 보정하는 변형(분배락 당일의 전일 고가·수익률)
    out = {}
    for cid, cond in {"O0": v.ret.notna(), "O2b": (v.close > pdh) & (v.volr >= 1.5), "O3u": ret >= 0.05}.items():
        ev = v[cond & (ret < 0.28)]
        df = pd.DataFrame({"date": ev.date, "i": ev.on2 - ev.date.map(mkt), "g": ev.on2, "tk": ev.tk}).groupby("date").mean()
        s = split(df.index)
        oos = df[s != "TRAIN"]
        out[cid] = {**{f"info_{k}": round(float(df.i[s == k].mean()), 2) for k in ("TRAIN", "VALID", "TEST")},
                    "t_TRAIN": round(float(tstat(df.i[s == "TRAIN"].to_numpy())), 2),
                    "oos_gross": round(float(oos.g.mean()), 2), "oos_net": round(float(oos.g.mean() - ec.FIXED_BP), 2),
                    "oos_net_stress": round(float((oos.g - oos.tk).mean() - ec.FIXED_BP), 2)}
        if dist_next is not None:
            out[cid]["분배락_걸린_비율%"] = round(100 * float((dist_next[ev.index] > 0).mean()), 2)
    print(f"\n[{tag}]\n" + pd.DataFrame(out).T.to_string())
    return out


base = summarize(u.on, "원래 — 분배금 없음")
old = json.loads((HERE / "findings" / "etf-cross-section-close-open-results-2026-09.json").read_text(encoding="utf-8"))["stats"]
for c in ("O0", "O2b", "O3u"):
    assert abs(base[c]["oos_gross"] - old[c]["oos_gross_day_bp"]) < 0.02, f"{c} 기존 결과 재현 실패: {base[c]['oos_gross']} vs {old[c]['oos_gross_day_bp']}"
print("기존 결과 재현 OK")

k = x[x.ticker == "069500"]
hit = k[(k.gap > np.maximum(0.002, 6 * k.sd)) & (k.gap < 0.1)]
print("\n검산 KODEX 200 추정 분배(2023~):", [(d.strftime("%Y-%m-%d"), round(a * n)) for d, a, n in zip(hit.date, hit.gap, hit.nav) if d.year >= 2023])
for lo, mult in ((0.002, 6), (0.001, 5), (0.003, 10)):
    d = x.assign(dist=np.where((x.gap > np.maximum(lo, mult * x.sd)) & (x.gap < 0.1), x.gap, 0.0))
    m = {(t, i): v for t, i, v in zip(d.ticker, d.di, d.dist) if v}
    nxt = pd.Series([m.get((t, i), 0.0) for t, i in zip(u.ticker, u.di)], u.index)
    now = pd.Series([m.get((t, i - 1), 0.0) for t, i in zip(u.ticker, u.di)], u.index)
    month = d[d.dist > 0].date.dt.month.value_counts().sort_index().to_dict()
    print(f"\n### 문턱 {lo:.1%}·{mult}배 — 추정 분배 {len(m)}건, ETF {len({t for t, _ in m})}개, 월별 {month}")
    summarize(u.on + nxt * 1e4, "분배금 더함(세전)", nxt)
    if lo == 0.002:
        summarize(u.on + nxt * 1e4 * 0.846, "분배금 더함(15.4% 과세)", nxt)
        summarize(u.on + nxt * 1e4, "분배금 더함 + 신호도 보정", nxt, now)
cov = u.merge(x[["ticker", "date", "sd", "gap"]], on=["ticker", "date"], how="left")
print("\n잴 수 있는 종목일(평소 흔들림 6배 < 50bp):", round(100 * float((6 * cov.sd < 0.005).mean()), 1), "%")
