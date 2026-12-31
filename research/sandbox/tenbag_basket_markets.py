#!/usr/bin/env python
"""놀이터 — 같은 조건을 코스피·코스닥에 따로 대면 (판정 아님). 조건·문턱·중앙값은 tenbag_basket_kr 그대로, 새 조건 없음.

결과를 보기 전에 정한 것: 주된 비교는 '안전' − '아무거나' 의 (1) 3년 뒤 −70% 이하 비율, (2) 끝에 3배 비율, (3) 평균 수익.
해마다 차이를 내고 낮은(높은) 해 수를 센다. 코스피가 더 큰 회사라 생긴 차이인지 보려고 시총 절반(전체 시장 중앙값)으로도 나눈다.

  LAB_ROOT=... python -X utf8 research/sandbox/tenbag_basket_markets.py <tenbag_basket_kr.py --dump 로 만든 pkl> | --selftest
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


def stat(g):
    e = g.end
    return {"n": len(g), "mcap_med_억": round(float(g.mcap.median()) / 1e8) if len(g) else None, "delist%": round(g.off.mean() * 100, 2), "bad_delist%": round(g.bad_off.mean() * 100, 2),
            "loss70%": round((e <= .3).mean() * 100, 2), "loss%": round((e < 1).mean() * 100, 1), "end3%": round((e >= 3).mean() * 100, 2),
            "peak10%": round((g.peak >= 10).mean() * 100, 2), "mean%": round((e.mean() - 1) * 100, 1), "median%": round((e.median() - 1) * 100, 1)}


def gap(d, base, rule):
    """해마다 규칙 − 바탕. 해는 같은 비중."""
    r = {}
    for nm, f in {"loss70": lambda e: (e <= .3).mean(), "end3": lambda e: (e >= 3).mean(), "mean": lambda e: e.mean() - 1}.items():
        v = {int(y): round(float(f(d.end[rule & (d.y == y)]) - f(d.end[base & (d.y == y)])) * 100, 2) for y in sorted(d.y[rule].unique())}
        x = list(v.values())
        r[nm] = {"by_year_pp": v, "avg_pp": round(float(np.mean(x)), 2), "neg_years": sum(i < 0 for i in x), "pos_years": sum(i > 0 for i in x)}
    return r


def main():
    d = pd.read_pickle(sys.argv[1])
    dates = pd.DatetimeIndex(np.load(mb.LAB / ".cache/krx_daily_panel.npz", allow_pickle=True)["dates"])
    mk = {}
    for y in tb.YEARS:
        f = pd.read_parquet(mb.LAB / f"data/krx-daily-ext/{y}-04.parquet", columns=["BAS_DD", "ISU_CD", "market"])
        f = f[f.BAS_DD.astype(str) == f.BAS_DD.astype(str).max()]
        mk |= {(y, a): b for a, b in zip(f.ISU_CD.astype(str), f.market)}
    d["mk"] = [mk.get((y, t)) for y, t in zip(d.y, d.t)]
    assert d.mk.isin(["KOSPI", "KOSDAQ"]).all(), d.mk.value_counts(dropna=False)
    from decline_revgrowth_explore import semi_set
    semi = d.t.isin(semi_set())
    t = lambda c: d[c].eq(True)  # noqa: E731
    k = d.known
    safe = k & t("F3") & t("F4") & t("F5")
    rules = {"아무거나": k, "안전": safe, "안전+성장": safe & t("F2"), "안전+쌈": safe & t("F6"), "안전+쌈+작음(Q)": k & t("Q"),
             "눌림(-50%)": k & t("F1"), "빨리 큰 회사": k & t("F2"), "적자+증자": k & ~t("F5") & ~t("F4")}
    out = {}
    for m, sym in {"KOSPI": "^KS11", "KOSDAQ": "^KQ11"}.items():
        q, w = pd.read_parquet(mb.LAB / f"data/us-daily/{sym}.parquet")["close"].dropna(), d.mk == m
        ix = {}
        for y in tb.YEARS:
            a = dates[(dates.year == y) & (dates.month == 4)][-1]
            z = dates[dates.to_period("M") == a.to_period("M") + mb.HOLD][-1]
            ix[y] = round(float(q[:z].iloc[-1] / q[:dates[dates > a][0]].iloc[-1] - 1) * 100, 1)
        o = out[m] = {"지수 해별%": ix, "지수 평균%": round(float(np.mean(list(ix.values()))), 1)}
        for nm, r in rules.items():
            r = r & w
            o[nm] = stat(d[r]) | {"by_year_n": d[r].groupby("y").size().to_dict(), "by_year_mean%": ((d[r].groupby("y").end.mean() - 1) * 100).round(1).to_dict(), "basket": tb.basket(d, r, "end")}
        o["안전−아무거나"] = gap(d, k & w, safe & w)
        o["안전−아무거나 반도체 제외"] = gap(d, k & w & ~semi, safe & w & ~semi)
        for nm, h in {"작은 절반": t("F7"), "큰 절반": ~t("F7")}.items():
            o[nm] = {"아무거나": stat(d[k & w & h]), "안전": stat(d[safe & w & h])}
    (HERE / "tenbag-basket-markets-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for m, o in out.items():
        for a, b in o.items():
            print(m, a, json.dumps(b, ensure_ascii=False))


def selftest():
    d = pd.DataFrame({"y": [2017] * 4 + [2018] * 4, "end": [.2, 1, 1, 3, .1, .2, 1, 1]})
    g = gap(d, d.y > 0, d.end >= 1)
    assert g["loss70"]["by_year_pp"] == {2017: -25.0, 2018: -50.0} and g["loss70"]["neg_years"] == 2 and g["end3"]["pos_years"] == 1, g
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
