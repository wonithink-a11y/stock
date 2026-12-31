#!/usr/bin/env python
"""놀이터 — 50만원씩 10종목을 사서 3년 두면 손익이 어떻게 갈리나 (판정 아님, 국내, 폐지 종목 포함).

무리·규칙·문턱은 multibagger_3y_explore.py 그대로(새 문턱 없음). 결과를 보기 전에 정한 것:
  출발 2017~2023 년 4월 말(36개월이 끝난 7묶음), 해마다 무작위 10종목 5,000번, 해는 같은 비중.
  매도 두 가지: 3년 그대로 / 처음 3배(+200%) 넘긴 다음 거래일에 팔고 현금.
  상장폐지 = 3년 안에 KRX 일별 자료에서 사라짐(합병·자진폐지 포함), 부실 폐지 = 그중 마지막 값이 절반 이하.
  나쁜 가정 = 사라졌거나, 거래정지로 3년 끝을 맞고 나중에 사라진 종목을 0원으로 본다(합병까지 0원이라 지나치게 나쁜 쪽).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 research/sandbox/tenbag_basket_kr.py [--selftest]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "strategy-lab"))
import multibagger_3y_explore as mb  # noqa: E402

YEARS, DRAWS, WON, N = range(2017, 2024), 5000, 50, 10
BINS = [-1, .3, .5, 1, 2, 3, 1e9]
LAB = ["-70% 이하", "-70~-50%", "-50~0%", "0~+100%", "+100~200%", "+200% 이상"]


def sell3(path):
    """처음 3배를 넘긴 다음 거래일 값. 없으면 마지막 값."""
    k = np.flatnonzero(path >= 3)
    return path[min(k[0] + 1, len(path) - 1)] if len(k) else path[-1]


def draw(g, rng, n=N):
    """(DRAWS, n) 행 번호 — 바구니마다 중복 없는 추첨."""
    return np.argsort(rng.random((DRAWS, len(g))), axis=1)[:, :n]


def outcomes(dates, P, last, d, VAL):
    per = dates.to_period("M")
    me = pd.Series(range(len(dates)), index=per).groupby(level=0).last()
    rows = []
    for s, j, gone in zip(d.s, d.j, d.gone):
        e, z = s + 1, me[per[s] + mb.HOLD]
        p = P[e:z + 1, j] / P[e, j]
        off = bool(gone and last[j] < z)
        halted = bool(gone and not off and not np.nansum(VAL[z - 19:z + 1, j]) > 0)
        rows.append((p[-1], sell3(p), p.max(), off, off and p[-1] <= .5, halted))
    d[["end", "s3", "peak", "off", "bad_off", "halted"]] = rows
    for c in ("off", "bad_off", "halted"):
        d[c] = d[c].astype(bool)
    d[["end", "s3", "peak"]] = d[["end", "s3", "peak"]].astype(float)
    d["wipe"] = np.where(d.off | d.halted, 0, d.end)
    return d


def basket(d, mask, col, n=N, seed=1):
    rng, V, F, by = np.random.default_rng(seed), [], [], {}
    for y in YEARS:
        g = d[mask & (d.y == y)]
        if len(g) < 2 * n:
            continue
        ix = draw(g, rng, n)
        V.append(g[col].to_numpy()[ix].mean(1) * (1 - mb.COST))
        F.append(np.stack([(g.end.to_numpy() >= 3)[ix].any(1), (g.peak.to_numpy() >= 10)[ix].any(1), g.off.to_numpy()[ix].any(1), g.bad_off.to_numpy()[ix].any(1)], 1))
        by[y] = round(float(np.median(V[-1]) - 1) * 100, 1)
    if not V:
        return None
    v, f = np.concatenate(V), np.concatenate(F)
    q = np.percentile(v, [10, 50, 90])
    w = lambda x: round(float(x - 1) * WON * n, 0)  # noqa: E731  만원 손익
    return {"years": len(V), "p10": w(q[0]), "median": w(q[1]), "p90": w(q[2]), "mean": w(v.mean()), "loss%": round((v < 1).mean() * 100, 1), "double%": round((v >= 2).mean() * 100, 1),
            "has3x%": round(f[:, 0].mean() * 100, 1), "has10x_peak%": round(f[:, 1].mean() * 100, 1), "has_off%": round(f[:, 2].mean() * 100, 1), "has_bad_off%": round(f[:, 3].mean() * 100, 1), "by_year_median%": by}


def run():
    load = lambda sym: pd.read_parquet(mb.LAB / "data/us-daily" / f"{sym}.parquet")  # noqa: E731
    dates, P, last, d = mb.prepare()
    import krx_daily_panel as kp
    ad, _, M, _, _ = kp.build()
    VAL = M["VAL"][(ad >= "2016-02-01") & (ad <= mb.END)]
    d = d[d.y <= max(YEARS)].reset_index(drop=True)
    d = outcomes(dates, P, last, d, VAL)
    t = lambda c: d[c].eq(True)  # noqa: E731
    k = d.known
    safe = k & t("F3") & t("F4") & t("F5")
    rules = {"아무거나(자료 없는 회사 포함)": k | ~k, "아무거나(자료 있는 회사)": k, "빨리 큰 회사(매출 +25%)": k & t("F2"), "크게 빠진 회사(-50%)": k & t("F1"),
             "안전 거르기(현금·증자 없음·흑자)": safe, "안전+성장": safe & t("F2"), "안전+성장+쌈": safe & t("F2") & t("F6"), "안전+쌈+작음(Q)": k & t("Q"),
             "반대: 적자이면서 증자": k & ~t("F5") & ~t("F4")}
    out = {}
    for nm, m in rules.items():
        g = d[m]
        c = pd.cut(g.end, BINS, labels=LAB, right=False)
        out[nm] = {"n": len(g), "per_year": g.groupby("y").size().to_dict(),
                   "delist%": round(g.off.mean() * 100, 2), "bad_delist%": round(g.bad_off.mean() * 100, 2), "halted%": round(g.halted.mean() * 100, 2),
                   "peak10%": round((g.peak >= 10).mean() * 100, 2), "end3%": round((g.end >= 3).mean() * 100, 2),
                   "buckets": {b: [round((c == b).mean() * 100, 1), round(float((g.end[c == b] - 1).sum() / len(g)) * WON * N, 1)] for b in LAB},
                   "hold": basket(d, m, "end"), "sell3": basket(d, m, "s3"), "wipe": basket(d, m, "wipe")}
    out["종목 수"] = {n: basket(d, safe, "end", n) for n in (5, 10, 20, 30)}
    ix = {}
    for nm, sym in {"코스피": "^KS11", "코스닥": "^KQ11"}.items():
        c = load(sym)["close"].dropna()
        r = {}
        for y in YEARS:
            s = int(d.s[d.y == y].iloc[0])
            z = dates[dates.to_period("M") == dates.to_period("M")[s] + mb.HOLD][-1]
            r[y] = round(float(c[:z].iloc[-1] / c[:dates[s + 1]].iloc[-1] - 1) * 100, 1)
        ix[nm] = {"by_year%": r, "mean_won": round(np.mean(list(r.values())) / 100 * WON * N)}
    out["지수"] = ix
    out["표본 끝"] = str(dates[-1].date())
    (HERE / "tenbag-basket-kr-2026-12.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    d.drop(columns=["wipe"]).to_pickle(Path(sys.argv[sys.argv.index("--dump") + 1])) if "--dump" in sys.argv else None
    for a, b in out.items():
        print(a, json.dumps(b, ensure_ascii=False))


def selftest():
    assert sell3(np.array([1, 2, 3.1, 2.9, 9])) == 2.9 and sell3(np.array([1, .5])) == .5 and sell3(np.array([1, 4.])) == 4
    ix = draw(range(25), np.random.default_rng(0))
    assert ix.shape == (DRAWS, 10) and all(len(set(r)) == 10 for r in ix[:50])
    d = pd.DataFrame({"y": 2017, "end": [0.] + [1.] * 18 + [3.], "peak": 1., "off": [True] + [False] * 19, "bad_off": False})
    b = basket(d, d.y > 0, "end")
    assert abs(b["has_off%"] - 50) < 3 and abs(b["mean"] - (1.05 * (1 - mb.COST) - 1) * 500) < 15, b
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else run()
