#!/usr/bin/env python3
"""놀이터 — 3년 안 2·3·5배 도달과 '목표에 닿으면 판다'의 성적 (나스닥 소형주·국내, 판정 아님).

  python multiple_targets.py us <nasdaq_tenbag_anatomy.py 가 만든 폴더>
  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python multiple_targets.py kr <결과 폴더>
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "strategy-lab"))
T = (2, 3, 5)


def sell(peak, end, k, cost):
    """목표 k배에 닿으면 k배에 팔고, 아니면 3년 끝 값. 수익률(비용 뺌)."""
    return np.where(peak >= k, k, end) * (1 - cost) - 1


def table(d, flags, cost):
    """d: y, peak(최고 배수), end(끝 배수). 특징마다 도달 비율·큰 손실·매도 성적과 '전체보다 나은 해' 수."""
    out = {}
    for n, m in flags.items():
        m = m.fillna(False).astype(bool)
        x = d[m]
        r = {"n": len(x), "loss70": (x.end <= .3).mean(), "hold": x.end.mean() * (1 - cost) - 1, "hold_med": x.end.median() * (1 - cost) - 1}
        for k in T:
            s, a = sell(x.peak, x.end, k, cost), sell(d.peak, d.end, k, cost)
            ym, ya = pd.Series(s).groupby(x.y.to_numpy()).mean(), pd.Series(a).groupby(d.y.to_numpy()).mean()
            hm, ha = (x.peak >= k).groupby(x.y).mean(), (d.peak >= k).groupby(d.y).mean()
            r |= {f"hit{k}": (x.peak >= k).mean(), f"hit{k}_wins": f"{int((hm > ha[hm.index]).sum())}/{len(hm)}", f"sell{k}": s.mean(),
                  f"sell{k}_med": float(np.median(s)), f"sell{k}_lose": (s < 0).mean(), f"sell{k}_wins": f"{int((ym > ya[ym.index]).sum())}/{len(ym)}",
                  f"sell{k}_by_year": {int(a): round(float(b), 3) for a, b in ym.items()}}
        out[n] = {a: (round(float(b), 4) if isinstance(b, (float, np.floating)) else b) for a, b in r.items()}
    return out


def us(folder):
    g = pd.read_pickle(Path(folder) / "ten.pkl").reset_index(drop=True)
    g = g[g.ret.notna() & g.peak.notna()]
    num = lambda c: pd.to_numeric(g[c])  # noqa: E731
    g = g.assign(end=g.ret + 1)
    safe = g.safe.fillna(False).astype(bool) & g.judged.fillna(False).astype(bool)
    F = {"전체": g.y > 0, "안전": safe, "안전 아님(판단됨)": g.judged.fillna(False).astype(bool) & ~safe, "영업흑자": num("op") > 0, "영업적자": num("op") <= 0,
         "매출 +25%": num("rg") >= .25, "고점 대비 반토막": g.dd <= -.5, "고점 근처(-20% 이내)": g.dd >= -.2, "시총 1.5억 달러 미만": g.mcap < 1.5e8,
         "기술": g.sector.eq("Technology"), "건강": g.sector.eq("Health Care"), "기술·건강 아님": ~g.sector.isin(["Technology", "Health Care"])}
    F |= {"안전 + 매출 +25%": F["안전"] & F["매출 +25%"], "안전 + 반토막": F["안전"] & F["고점 대비 반토막"], "안전 + 고점 근처": F["안전"] & F["고점 근처(-20% 이내)"],
          "안전 + 작음": F["안전"] & F["시총 1.5억 달러 미만"]}
    return table(g, F, .01)


def kr(_):
    import multibagger_3y_explore as m
    dates, P, last, d = m.prepare()
    X, peak = m.paths(dates, P, last, d)
    d = d.assign(peak=peak, end=X[:, m.HOLD])
    d = d[d.known & d.peak.notna() & d.end.notna()]
    safe = d.F3 & d.F4 & d.F5
    F = {"전체": d.y > 0, "안전": safe, "안전 아님(판단됨)": ~safe.astype(bool), "영업흑자": d.op > 0, "영업적자": d.op <= 0, "매출 +25%": d.g >= .25,
         "고점 대비 반토막": d.dd <= -.5, "고점 근처(-20% 이내)": d.dd >= -.2, "작음(중앙 미만)": d.F7, "쌈(시총/매출 낮음)": d.F6}
    F |= {"안전 + 매출 +25%": safe & F["매출 +25%"], "안전 + 반토막": safe & F["고점 대비 반토막"], "안전 + 고점 근처": safe & F["고점 근처(-20% 이내)"],
          "안전 + 작음": safe & d.F7, "안전 + 쌈": safe & d.F6, "안전 + 쌈 + 작음": d.Q}
    return table(d, F, .00335)


if __name__ == "__main__":
    assert sell(np.array([5., 1.5]), np.array([.5, 1.2]), 3, 0).round(6).tolist() == [2.0, .2]
    r = {"us": us, "kr": kr}[sys.argv[1]](sys.argv[2])
    Path(sys.argv[2], f"targets-{sys.argv[1]}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    pd.set_option("display.width", 250, "display.max_columns", 40)
    t = pd.DataFrame(r).T
    print(t[[c for c in t if not c.endswith("by_year")]].to_string())
    print({k: [v[f"sell{j}_by_year"] for j in T] for k, v in r.items() if k in ("전체", "안전")})
