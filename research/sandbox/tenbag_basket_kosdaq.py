#!/usr/bin/env python
"""놀이터 — tenbag_basket_kr 의 코스닥판 (판정 아님). 신호일에 코스닥이던 종목만 남긴다. 조건·문턱은 그대로(무리 중앙값도 전체 시장 기준 그대로).
더한 것은 '눌림(고점 대비 −50% 이하) ∧ 안전' 하나 — 사용자 질문(많이 눌린 종목).

  LAB_ROOT=... python -X utf8 research/sandbox/tenbag_basket_kosdaq.py <tenbag_basket_kr.py --dump 로 만든 pkl>
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tenbag_basket_kr as tb  # noqa: E402
mb = tb.mb


def main():
    d = pd.read_pickle(sys.argv[1])
    dates = pd.DatetimeIndex(np.load(mb.LAB / ".cache/krx_daily_panel.npz", allow_pickle=True)["dates"])
    mk = {}
    for y in tb.YEARS:
        f = pd.read_parquet(mb.LAB / f"data/krx-daily-ext/{y}-04.parquet", columns=["BAS_DD", "ISU_CD", "market"])
        f = f[f.BAS_DD.astype(str) == f.BAS_DD.astype(str).max()]
        mk |= {(y, a): b for a, b in zip(f.ISU_CD.astype(str), f.market)}
    d["mk"] = [mk.get((y, t)) for y, t in zip(d.y, d.t)]
    assert d.mk.notna().all(), d.mk.isna().sum()
    q = pd.read_parquet(mb.LAB / "data/us-daily/^KQ11.parquet")["close"].dropna()
    d = d[d.mk == "KOSDAQ"].reset_index(drop=True)
    t = lambda c: d[c].eq(True)  # noqa: E731
    k = d.known
    safe = k & t("F3") & t("F4") & t("F5")
    rules = {"아무거나": k, "안전": safe, "안전+성장": safe & t("F2"), "안전+쌈+작음(Q)": k & t("Q"), "안전+쌈": safe & t("F6"), "눌림(-50%)": k & t("F1"), "눌림+안전": safe & t("F1"),
             "눌림+안전 아님": k & t("F1") & ~safe, "빨리 큰 회사": k & t("F2"), "적자+증자": k & ~t("F5") & ~t("F4")}
    ix = {}
    for y in tb.YEARS:
        a = dates[(dates.year == y) & (dates.month == 4)][-1]
        z = dates[dates.to_period("M") == a.to_period("M") + mb.HOLD][-1]
        ix[y] = round(float(q[:z].iloc[-1] / q[:dates[dates > a][0]].iloc[-1] - 1) * 100, 1)
    out = {"코스닥 지수 해별%": ix}
    for nm, m in rules.items():
        g = d[m]
        out[nm] = {"n": len(g), "per_year": g.groupby("y").size().to_dict(), "bad_delist%": round(g.bad_off.mean() * 100, 2), "loss70%": round((g.end <= .3).mean() * 100, 1), "loss%": round((g.end < 1).mean() * 100, 1),
                   "end3%": round((g.end >= 3).mean() * 100, 1), "peak10%": round((g.peak >= 10).mean() * 100, 2), "mean%": round((g.end.mean() - 1) * 100, 1), "median%": round((g.end.median() - 1) * 100, 1),
                   "by_year_mean%": ((g.groupby("y").end.mean() - 1) * 100).round(1).to_dict(), "basket": tb.basket(d, m, "end")}
    (HERE / "tenbag-basket-kosdaq-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for a, b in out.items():
        print(a, json.dumps(b, ensure_ascii=False))


main()
