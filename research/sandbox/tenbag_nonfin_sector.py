#!/usr/bin/env python3
"""놀이터 — 업종으로 나누고 재무 밖 지표로 점수를 매기면 3년 3배가 더 잘 골라지나 (국내, 판정 아님).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -W ignore -X utf8 tenbag_nonfin_sector.py <결과 폴더>

점수 구성은 계산 전에 고정했다. 해마다 백분위 순위의 같은 비중 평균, 값 3개 미만이면 빈칸.
  비재무 = 외국인 120일 순매수/시총 ↑ · 기관 120일 순매수/시총 ↑ · 공매도 잔고 비율 ↓ · 250일 변동성 ↓ · 거래 회전 ↓ · 같은 업종 다른 종목의 1년 수익 ↑
  재무   = 잉여현금/시총 ↑ · 영업이익/시총 ↑ · 자본/시총 ↑ · 영업이익률 개선 ↑ · 매출총이익률 ↑
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "strategy-lab")]
from multiple_targets import sell, table  # noqa: E402

NONFIN = {"FRG": 1, "INST": 1, "SHORT": -1, "VOL": -1, "TURN": -1, "IND": 1}
FIN = {"FCFY": 1, "EY": 1, "BM": 1, "DOPM": 1, "GM": 1}
GROUP = [("반도체·전자부품", "반도체|전자부품|영상 및 음향|통신 및 방송 장비|컴퓨터 및 주변|사진장비|측정, 시험"), ("2차전지·전기장비", "전지|전동기|전기장비|절연선|전구"), ("바이오·의료", "의약|의료|자연과학"),
         ("소프트웨어·인터넷·게임", "소프트웨어|프로그래밍|정보|호스팅"), ("콘텐츠·광고", "영화|방송|광고|오디오|출판|창작"), ("자동차", "자동차"), ("조선·항공·방산", "선박|항공기|무기|철도장비"),
         ("기계", "기계"), ("화학·철강·소재", "화학|플라스틱|고무|철강|금속|시멘트|유리|펄프|종이|비금속|석유"), ("건설·부동산", "건물|건설|토목|건축|부동산|공사"),
         ("금융·지주", "금융|보험|신탁|투자|회사 본부|은행"), ("소비재·유통", "식품|사료|의복|섬유|직물|도매|소매|음료|가구|생활|곡물|낙농|도축|수산|담배|신발|가죽|여행|음식|숙박|교육")]


def group(s):
    return next((g for g, p in GROUP if re.search(p, str(s))), "그 밖")


def score(d, parts, by):
    r = pd.DataFrame({k: (d[k] * s).groupby([d[c] for c in by]).rank(pct=True) for k, s in parts.items()})
    return r.mean(axis=1).where(r.notna().sum(axis=1) >= 3).groupby([d[c] for c in by]).rank(pct=True)


def data():
    import multibagger_3y_explore as m
    import multibagger_wide_explore as w
    dates, P, last, d = w.build()
    X, peak = m.paths(dates, P, last, d)
    d = d.assign(peak=peak, end=X[:, m.HOLD], y1=X[:, 12] - 1)
    d = d[d.known].reset_index(drop=True)
    d = pd.concat([m.rules(g) for _, g in d.groupby("y")]).sort_index()          # 쌈·작음은 그해 중앙값 기준
    sig = {y: f"{dates[s]:%Y-%m-%d}" for y, s in d.groupby("y").s.first().items()}
    a = pd.read_parquet(m.LAB / "data/a4/a4-research-dataset.parquet", columns=["ticker", "date", "foreign_net", "inst_net"])
    a["date"] = a["date"].astype(str).str[:10]
    a = a[a.ticker.isin(set(d.t))].sort_values(["ticker", "date"])
    f = []
    for y, s in sig.items():
        x = a[(a.date <= s) & (a.date > f"{y - 1}-10-25")].groupby("ticker").tail(120).groupby("ticker")
        f.append(x[["foreign_net", "inst_net"]].sum()[x.size() >= 60].assign(y=y))
    d = d.merge(pd.concat(f).rename_axis("t").reset_index(), on=["t", "y"], how="left")
    d["FRG"], d["INST"] = d.foreign_net / d.mcap, d.inst_net / d.mcap
    q = pd.read_parquet(m.LAB / "data/factor-panel/kr-monthly-v1.parquet", columns=["ticker", "date", "short_balance_ratio"])
    q["date"] = q["date"].astype(str).str[:10]
    q = q[q.date.str[5:7].eq("04")]
    d = d.merge(q.assign(y=q.date.str[:4].astype(int)).rename(columns={"ticker": "t", "short_balance_ratio": "SHORT"}).drop(columns="date").drop_duplicates(["t", "y"]), on=["t", "y"], how="left")
    d["sec"] = d.sector.map(group).where(d.sector.notna())
    code = {r["ticker"]: str(r["induty_code"])[:3] for r in map(json.loads, open(m.LAB / "data/company-induty/induty.jsonl", encoding="utf-8")) if r.get("induty_code")}
    c3 = d.t.map(code)                                                            # 폐지 회사는 업종 이름이 없다 → 표준산업분류 앞 세 자리로 채운다
    by = d[d.sec.notna()].groupby(c3)["sec"].agg(lambda q: q.mode().iat[0])
    by2 = d[d.sec.notna()].groupby(c3.str[:2])["sec"].agg(lambda q: q.mode().iat[0])
    print("업종 이름 없음", int(d.sec.isna().sum()), end=" → ")
    d["sec"] = d.sec.fillna(c3.map(by)).fillna(c3.str[:2].map(by2))
    print(int(d.sec.isna().sum()))
    d["sec"] = d.sec.fillna("그 밖")
    g = d.groupby(["y", "sec"]).MOM
    n, q = g.transform("count"), g.transform("sum")
    d["IND"] = ((q - d.MOM) / (n - 1)).where((n >= 6) & d.MOM.notna())
    d["NF"], d["FN"], d["FNS"], d["NFS"] = score(d, NONFIN, ["y"]), score(d, FIN, ["y"]), score(d, FIN, ["y", "sec"]), score(d, NONFIN, ["y", "sec"])
    for k, s in NONFIN.items():
        d["r_" + k] = (d[k] * s).groupby(d.y).rank(pct=True)
    return d


def versus(d, F):
    """같은 해 전체와의 차이를 해마다 재서 평균(해 구성이 달라 생기는 착시 제거). y1 = 1년 수익, 2024·2025 출발 포함."""
    o = {}
    z = d.assign(hit3=(d.peak >= 3).astype(float).where(d.end.notna()), loss70=(d.end <= .3).astype(float).where(d.end.notna()),
                 sell3=pd.Series(sell(d.peak, d.end, 3, .00335), index=d.index).where(d.end.notna()), hold=d.end - 1)
    for k, m in F.items():
        m = m.fillna(False).astype(bool)
        r = {}
        for c in ("hit3", "loss70", "sell3", "hold", "y1"):
            a = z[m & z[c].notna()].groupby("y")[c].agg(["mean", "size"])
            x = (a["mean"] - z[z[c].notna()].groupby("y")[c].mean())[a["size"].reindex(z.y.unique()).fillna(0) >= 10].dropna()
            r[c] = round(float(x.mean()), 4)
            r[c + "_w"] = f"{int((x > 0).sum())}/{len(x)}"
            if c in ("sell3", "y1"):
                r[c + "_by"] = {int(i): round(float(v), 3) for i, v in x.items()}
        o[k] = r
    return o



def flags(d):
    safe, hi = d.F3 & d.F4 & d.F5, lambda c, q=.8: d[c] > q  # noqa: E731
    F = {"전체": d.y > 0, "안전": safe, "안전+쌈+작음": d.Q}
    F |= {f"{k} 상위 20%": hi("r_" + k) for k in NONFIN} | {"비재무 점수 상위 20%": hi("NF"), "비재무 점수 하위 20%": d.NF <= .2, "재무 점수 상위 20%": hi("FN"), "재무 하위 20%": d.FN <= .2,
          "재무(업종 안) 상위 20%": hi("FNS"), "비재무(업종 안) 상위 20%": hi("NFS"), "둘 다 상위 40%": hi("FN", .6) & hi("NF", .6), "안전+비재무 상위 40%": safe & hi("NF", .6),
          "안전+비재무 하위 40%": safe & (d.NF <= .4), "안전+쌈+작음+비재무 상위 40%": d.Q & hi("NF", .6), "안전+쌈+작음+비재무 하위 40%": d.Q & (d.NF <= .4)}
    return F


def sectors(d):
    """업종마다 도달 비율, 좋은 업종이 미리 보이는지."""
    safe = d.F3 & d.F4 & d.F5
    g = d.assign(h=d.peak >= 3, l=d.end <= .3, r=sell(d.peak, d.end, 3, .00335))
    t = g.groupby("sec").agg(n=("h", "size"), hit3=("h", "mean"), loss70=("l", "mean"), sell3=("r", "mean")).join(
        g[safe].groupby("sec").agg(safe_n=("h", "size"), safe_hit3=("h", "mean"), safe_loss70=("l", "mean"), safe_sell3=("r", "mean")))
    yr = g.groupby(["y", "sec"]).agg(n=("h", "size"), h=("h", "mean"), r=("r", "mean"), ind=("MOM", "median")).reset_index()
    yr = yr[(yr.n >= 15) & (yr.sec != "그 밖")]
    hit = yr.pivot(index="y", columns="sec", values="h")
    past = yr.pivot(index="y", columns="sec", values="ind")
    top = {int(y): [f"{s} {v:.0%}" for s, v in r.nlargest(3).items()] for y, r in hit.iterrows()}
    pick = lambda src: float(np.mean([hit.loc[y, src.loc[y].nlargest(3).index].mean() for y in hit.index if y in src.index and src.loc[y].notna().sum() >= 6]))  # noqa: E731
    old = hit.copy()
    old.index = old.index + 3                     # 3년 전 출발 묶음의 성적만 그때 알 수 있다
    o = old.reindex(hit.index).dropna(how="all")
    rho = lambda a: float(np.nanmean([hit.loc[y].corr(a.loc[y], method="spearman") for y in a.index if y in hit.index]))  # noqa: E731
    return t.round(4), {"해마다 3배가 많았던 업종": top, "업종 3배 비율 평균": float(np.nanmean(hit)), "미리 알았다면(그해 상위 3)": pick(hit),
                        "지난 1년 많이 오른 업종 3": pick(past), "3년 전 묶음에서 좋았던 업종 3": pick(o), "같은 해들의 평균": float(np.nanmean(hit.loc[o.index])),
                        "순위상관 지난 1년": rho(past), "순위상관 3년 전": rho(o), "업종 가장 좋은 해−나쁜 해 폭": (hit.max() - hit.min()).round(3).to_dict()}


def main(out):
    d0 = data()
    d = d0[d0.peak.notna() & d0.end.notna()].reset_index(drop=True)
    F = flags(d)
    t = table(d, F, .00335)
    V = versus(d0, flags(d0))
    k = d0[d0.FRG.notna()].reset_index(drop=True)          # 수급 자료가 있는 회사끼리만 — 자료 없는 쪽에 폐지 회사가 몰려 있다
    k["NF"] = score(k, NONFIN, ["y"])
    k["PX"] = score(k.assign(c=1.), {"VOL": -1, "TURN": -1, "c": 1}, ["y"])      # 주가·거래만(모든 회사에 값이 있다)
    k["FL"] = score(k.assign(c=1.), {"FRG": 1, "INST": 1, "c": 1}, ["y"])        # 수급만
    K = {n: F2 for n, F2 in flags(k).items() if "비재무 점수" in n or "안전+비재무" in n or n in ("안전", "FRG 상위 20%", "INST 상위 20%")}
    ks = k.F3 & k.F4 & k.F5
    K |= {"안전+주가·거래 상위 40%": ks & (k.PX > .6), "안전+주가·거래 하위 40%": ks & (k.PX <= .4), "안전+수급 상위 40%": ks & (k.FL > .6), "안전+수급 하위 40%": ks & (k.FL <= .4)}
    VK = versus(k, K)
    s, info = sectors(d)
    Path(out, "nonfin-sector-kr.json").write_text(json.dumps({"rules": t, "vsSameYear": V, "vsSameYearKnownFlow": VK, "sectors": json.loads(s.to_json(orient="index", force_ascii=False)), "sectorPick": info}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(d[[*NONFIN, *FIN, "NF", "FN"]].notna().mean().round(2).to_dict(), len(d))
    print(pd.DataFrame(t).T[["n", "loss70", "hit2", "hit3", "hit3_wins", "hit5", "sell3", "sell3_lose", "sell3_wins", "hold", "hold_med"]].to_string())
    print(pd.DataFrame(V).T.to_string())
    print("수급 자료 있는 회사끼리", len(k))
    print(pd.DataFrame(VK).T.to_string())
    print("외국인 자료 없음 −70%", d[d.FRG.isna()].end.le(.3).mean(), "업종 밖", d[d.sec == "그 밖"].end.le(.3).mean())
    print(s.sort_values("hit3", ascending=False).to_string())
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))


if __name__ == "__main__":
    assert group("일차전지 및 이차전지 제조업") == "2차전지·전기장비" and group("자동차 신품 부품 제조업") == "자동차" and group("기타 정보 서비스업") == "소프트웨어·인터넷·게임"
    main(sys.argv[1])
