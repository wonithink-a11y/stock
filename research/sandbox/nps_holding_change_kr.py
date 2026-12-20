#!/usr/bin/env python3
"""놀이터(S) — 국민연금 연도말 지분율 변화 → 공개일 이후 수익 IC (국내). 판정 아님, 사전등록 없음.

    python research/sandbox/nps_holding_change_kr.py [CSV 폴더]   # 기본 C:/Users/User/stock-backup/nps (저장소 밖)

자료: data.go.kr '국민연금공단_국내주식 투자정보' 연도말 CSV(cp949: 번호·종목명·평가액·비중·지분율) — 종목코드 없음.
  이름 → 코드: 그 해 마지막 거래일의 KRX 약칭(research/strategy-lab/data/krx-daily-ext/YYYY-12.parquet ISU_NM), 공백·(주) 무시, 1:1 만.
  '(무상)·(배당)·(신설)' 같은 미상장 신주 줄과 평가액 0 줄은 버린다.
신호일 = 포털 등록일(연도말 자료가 공개된 날, 보수적 PIT). 진입 = 등록일 다음 거래일 종가(A2a ∪ A2b, 분할 보정).
신호 = Δ지분율(올해 − 작년, 두 해 모두 있는 종목) · 지분율 수준 · 신규 편입/이탈 (모두 기록 전용 놀이터 칸).
모집단 = 신호일 직전 20거래일 평균 종가×거래량 ≥ 1억.
"""
from __future__ import annotations

import csv
import glob
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "research" / "strategy-lab"))
import run_quality_forward as qf  # noqa: E402
from run_decline_revgrowth_forward import liquid  # noqa: E402
import run_four_cluster_combo_forward as fc  # noqa: E402  (저PSR·ROE지속성·저변동60·1개월반전 원시 신호, 같은 PIT 식)

KRX = REPO / "research" / "strategy-lab" / "data" / "krx-daily-ext"
# 연도말 → (파일 꼬리, 포털 등록일). 2019 말은 '20201006' 파일(종목 행 1,093 — 2019-12-30 KRX 약칭 99% 연결로 2019 말로 본다).
FILES = {2017: ("2017", "2018-12-14"), 2018: ("2018", "2019-09-26"), 2019: ("2019x20201006", "2020-10-06"),
         2020: ("2020", "2021-09-27"), 2021: ("2021", "2022-09-29"), 2022: ("2022", "2023-09-27"),
         2023: ("2023", "2024-10-07"), 2024: ("2024", "2025-12-10"), 2025: ("2025", "2026-09-30")}
HORIZONS = (21, 63, 126, 252)


def nk(s):
    return re.sub(r"\s+|\(주\)|주식회사|㈜", "", s or "").upper()


def load_year(folder, y):
    tail, reg = FILES[y]
    raw = Path(folder, f"nps-{tail}.csv").read_bytes()
    rows = [r for r in csv.reader(io.StringIO(raw.decode("cp949")))][1:]
    d = pd.read_parquet(KRX / f"{y}-12.parquet", columns=["BAS_DD", "ISU_CD", "ISU_NM", "MKTCAP"])
    d = d[d.BAS_DD == d.BAS_DD.max()]
    by = {}
    for c, n in zip(d.ISU_CD, d.ISU_NM):
        by.setdefault(nk(n), set()).add(c)
    out, miss = {}, []
    for r in rows:
        if len(r) < 5 or not r[2] or float(r[2]) <= 0:
            continue
        cs = by.get(nk(r[1]), set())
        if len(cs) == 1:
            out[next(iter(cs))] = float(r[4])
        else:
            miss.append(r[1])
    cap = dict(zip(d.ISU_CD, d.MKTCAP))
    return out, miss, reg, hashlib.sha256(raw).hexdigest()[:12], cap


def fwd_returns(C, tickers, s):
    days = C.index
    i = days.searchsorted(s, side="right")           # 등록일 다음 거래일
    if i >= len(days):
        return {}, None
    entry = days[i]
    res = {}
    for h in HORIZONS:
        if i + h >= len(days):
            continue
        W = C.iloc[i:i + h + 1]
        rr = {}
        for t in tickers:
            x = W[t].dropna() if t in W.columns else pd.Series(dtype=float)
            if len(x) and x.index[0] == entry:
                rr[t] = float(x.iloc[-1] / x.iloc[0] - 1)   # 폐지·정지면 마지막 값
        res[h] = rr
    return res, entry


def sp(a, b):
    k = a.index.intersection(b.index)
    return float(a[k].rank().corr(b[k].rank())) if len(k) >= 30 else float("nan")


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "C:/Users/User/stock-backup/nps"
    C, V = qf.load_prices(2017)
    years = {y: load_year(folder, y) for y in FILES}
    a3, a3c = qf.load_a3(), fc.load_a3c()
    rows, meta = [], {}
    for y in sorted(FILES)[1:]:
        cur, miss, reg, sha, cap = years[y]
        prev = years[y - 1][0]
        liq = set(liquid(C.index[C.index.searchsorted(reg, side="right") - 1], C, V))
        both = [t for t in cur if t in prev and t in liq]
        dlt = pd.Series({t: cur[t] - prev[t] for t in both})
        lvl = pd.Series({t: cur[t] for t in cur if t in liq})
        new = [t for t in cur if t not in prev and t in liq]
        gone = [t for t in prev if t not in cur and t in liq]
        rest = [t for t in liq if t not in cur]
        logcap = pd.Series({t: np.log(cap[t]) for t in set(both) | set(lvl.index) if cap.get(t)})
        kl = lvl.index.intersection(logcap.index)
        lres = lvl[kl] - np.polyval(np.polyfit(logcap[kl], lvl[kl], 1), logcap[kl])
        lcap = logcap[kl]
        # 기존 무리 통제: 수준을 [log 시총, 저PSR·ROE지속성·저변동60·1개월반전 백분위 순위]에 OLS 회귀한 잔차 (네 신호 모두 있는 행만)
        sd = C.index[C.index.searchsorted(reg, side="right") - 1]
        raw, _ = fc.raw_signals(sd, C, V, a3, a3c)
        R = pd.DataFrame.from_dict(raw, orient="index", columns=list(fc.SIGS), dtype=float).rank(pct=True)
        X = pd.concat([lcap.rename("cap"), R], axis=1, join="inner").dropna()
        X = X[X.index.isin(lvl.index)]
        A = np.column_stack([np.ones(len(X)), X.values])
        beta = np.linalg.lstsq(A, lvl[X.index].values, rcond=None)[0]
        cres = pd.Series(lvl[X.index].values - A @ beta, index=X.index)
        c4 = fc.scores(raw).c4
        corr_c4 = sp(lvl[X.index], c4)
        fr, entry = fwd_returns(C, list(liq), reg)
        meta[y] = {"reg": reg, "entry": entry, "sha": sha, "matched": len(cur), "unmatched": len(miss),
                   "both_liquid": len(both), "new": len(new), "gone": len(gone), "ctrl_rows": len(X),
                   "ctrl_beta": dict(zip(["const", "cap"] + list(fc.SIGS), np.round(beta, 4).tolist())), "corr_level_c4": corr_c4}
        for h, rr in fr.items():
            r = pd.Series(rr, dtype=float)
            # 크기 통제: Δ지분율을 log 시총에 회귀한 잔차
            k = dlt.index.intersection(logcap.index)
            res = dlt[k] - np.polyval(np.polyfit(logcap[k], dlt[k], 1), logcap[k]) if len(k) > 30 else dlt
            q = pd.qcut(dlt.rank(method="first"), 5, labels=False)
            rb = r.reindex(both)
            rows.append({"year": y, "h": h, "n": int(rb.notna().sum()),
                         "ic_delta": sp(dlt, r), "ic_delta_sizeres": sp(res, r), "ic_level": sp(lvl, r), "ic_level_sizeres": sp(lres, r), "ic_logcap": sp(lcap, r), "ic_level_ctrl": sp(cres, r), "ic_level_same_rows": sp(lvl[X.index], r), "ic_c4_same_rows": sp(c4.reindex(X.index).dropna(), r),
                         "q5_minus_q1": float(rb[q == 4].mean() - rb[q == 0].mean()),
                         "new_minus_rest": float(r.reindex(new).mean() - r.reindex(rest).mean()) if new else None,
                         "gone_minus_rest": float(r.reindex(gone).mean() - r.reindex(rest).mean()) if gone else None})
    df = pd.DataFrame(rows)
    out = {"meta": meta, "rows": df.round(5).to_dict("records")}
    (HERE / "nps-holding-change-kr-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    for y, m in meta.items():
        print(y, m)
    pd.set_option("display.width", 200)
    print(df.round(4).to_string(index=False))
    g = df.groupby("h")[["ic_delta", "ic_delta_sizeres", "ic_level", "ic_level_sizeres", "ic_logcap", "ic_level_same_rows", "ic_level_ctrl", "ic_c4_same_rows", "q5_minus_q1", "new_minus_rest", "gone_minus_rest"]]
    print("\n평균(연도 동일 가중)\n", g.mean().round(4).to_string())
    print("\n통제 잔차 IC 양(+) 연도\n", df.assign(p=df.ic_level_ctrl > 0).groupby("h")["p"].agg(["sum", "count"]).to_string())
    print("\n양(+) 연도 수 / 전체\n", (df.assign(p=df.ic_delta > 0).groupby("h")["p"].agg(["sum", "count"])).to_string())


if __name__ == "__main__":
    main()
