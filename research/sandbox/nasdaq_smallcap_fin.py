#!/usr/bin/env python
"""나스닥 소형주 명단 ↔ SEC 재무(Financial Statement Data Sets) 연결과 '안전' 재료의 빈칸 비율. 수익률은 보지 않는다.

연결 = 신호일(4월 말)까지 400일 안에 접수된 가장 최근 10-K(정정본 제외). 기호는 제출 파일 이름 앞부분(당시 기호), 안 되면 회사 이름.
재료: 매출·전기 매출, 영업이익, 영업현금, 설비투자, 현금+단기투자, 주식 수(올해·작년). 없는 값은 비워 둔다(0 으로 읽지 않는다).

  python -X utf8 research/sandbox/nasdaq_smallcap_fin.py <명단 폴더> <sec_fsds 폴더> <출력 parquet>
"""
import io
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nasdaq_smallcap_collect as nc  # noqa: E402

SIG = {2021: 20210429, 2022: 20220429, 2023: 20230428}
TAGS = {"rev": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense"],
        "op": ["OperatingIncomeLoss"], "pre": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
        "ni": ["NetIncomeLoss", "ProfitLoss"],
        "cfo": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
        "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
        "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
        "sti": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
        "sh": ["CommonStockSharesOutstanding", "CommonStockSharesIssued"], "wsh": ["WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],
        # F-Score 비교용
        "assets": ["Assets"], "ca": ["AssetsCurrent"], "cl": ["LiabilitiesCurrent"], "ltd": ["LongTermDebtNoncurrent", "LongTermDebt"],
        "gp": ["GrossProfit"], "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"]}
PREV = ("rev", "sh", "wsh", "ni", "assets", "ca", "cl", "ltd", "gp", "cogs")
WANT = {t for v in TAGS.values() for t in v}
FLOW = {"rev", "op", "pre", "ni", "cfo", "capex", "wsh", "gp", "cogs"}


def norm(s):
    s = re.sub(r"\b(class [a-z]|common (stock|shares?)|ordinary shares?)\b.*", "", s.lower())
    s = re.sub(r"[^a-z0-9 ]", "", s.replace("&", " and "))
    return " ".join(w for w in s.split() if w not in {"inc", "corp", "corporation", "co", "company", "ltd", "limited", "the", "de", "nv", "plc", "holdings", "holding", "group"} and not re.fullmatch(r"[a-z]{2}", w) or w in {"us"})


def quarter(p):
    z = zipfile.ZipFile(p)
    s = pd.read_csv(z.open("sub.txt"), sep="\t", dtype=str, usecols=["adsh", "cik", "name", "sic", "form", "period", "filed", "instance"], encoding="utf-8", encoding_errors="replace", quoting=3)
    s = s[s.form.isin(["10-K", "10-KT"])]
    ids, out = set(s.adsh), []
    with io.TextIOWrapper(z.open("num.txt"), encoding="utf-8", errors="replace") as f:
        h = f.readline().rstrip("\n").split("\t")
        i = {c: h.index(c) for c in h}
        for l in f:
            a = l.split("\t", 2)
            if a[1] in WANT and a[0] in ids:
                x = l.rstrip("\n").split("\t")
                if (x[i["segments"]] if "segments" in i else "") == "" and x[i["coreg"]] == "" and x[i["value"]]:
                    out.append((x[0], x[1], int(x[i["ddate"]]), int(x[i["qtrs"]]), float(x[i["value"]])))
    return s, pd.DataFrame(out, columns=["adsh", "tag", "ddate", "qtrs", "v"])


def pick(g, k, period, prev=False):
    """그 회계연도 말(±20일, 전기는 1년 전) 값. 흐름은 4개 분기 합."""
    d0 = pd.Timestamp(str(period)) - pd.DateOffset(years=int(prev))
    for t in TAGS[k]:
        x = g.get(t)
        for dd, q, v in x or ():
            if q == (4 if k in FLOW else 0) and abs((pd.Timestamp(str(dd)) - d0).days) <= 20:
                return v
    return None


def main():
    uni, zdir, dst = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    with ProcessPoolExecutor(4) as ex:
        S, N = zip(*ex.map(quarter, sorted(zdir.glob("*.zip"))))
    s, n = pd.concat(S), pd.concat(N)
    s["filed"], s["period"] = s.filed.astype(int), s.period.astype(int)
    s["tk"] = s.instance.fillna("").str.extract(r"^([A-Za-z]+)[-_]?\d")[0].str.upper()
    s["nm"] = s.name.map(norm)
    G = {}
    for a, t, d, q, v in n.itertuples(index=False):
        G.setdefault(a, {}).setdefault(t, []).append((d, q, v))
    rows = []
    for y, sig in SIG.items():
        lo = int((pd.Timestamp(str(sig)) - pd.DateOffset(days=400)).strftime("%Y%m%d"))
        w = s[(s.filed <= sig) & (s.filed >= lo)].sort_values(["filed", "period"])
        byt, byn = w[w.tk.notna()].groupby("tk").tail(1).set_index("tk"), w[w.nm != ""].groupby("nm").tail(1).set_index("nm")
        for sym, yrs in nc.union(uni):
            if y not in yrs:
                continue
            u, nm = yrs[y], norm(yrs[y]["name"])
            r = byn.loc[nm] if nm in byn.index else None
            how = "이름" if r is not None else None
            if r is None and sym in byt.index:
                c = byt.loc[sym]
                if set(nm.split()[:1]) & set(norm(c["name"]).split()):   # 기호 재사용을 거른다
                    r, how = c, "기호"
            d = {"y": y, "s": sym, "name": u["name"], "mcap": u["mcap"], "px": u["px"], "sector": u["sector"], "how": how}
            if r is not None:
                g = G.get(r["adsh"], {})
                d |= {"cik": r["cik"], "sic": r["sic"], "filed": int(r["filed"]), "period": int(r["period"])}
                d |= {k: pick(g, k, r["period"]) for k in TAGS} | {k + "0": pick(g, k, r["period"], True) for k in PREV}
            rows.append(d)
    d = pd.DataFrame(rows)
    d.to_parquet(dst)
    fin = pd.to_numeric(d.sic, errors="coerce").between(6000, 6999) | d.sector.eq("Finance")
    for nm, m in {"전체": d.y > 0, "금융 제외": ~fin, "금융": fin}.items():
        for y in SIG:
            g = d[m & (d.y == y)]
            print(nm, y, "곳", len(g), "연결%", round(g.how.notna().mean() * 100, 1), {k: round(g[k].notna().mean() * 100) for k in ("rev", "rev0", "op", "pre", "ni", "cfo", "capex", "cash", "sti", "sh", "sh0", "wsh", "wsh0")})
    miss = d[d.how.isna()]
    print("못 이은 예", miss.sample(min(25, len(miss)), random_state=1)[["y", "s", "name"]].to_string(index=False, header=False))


if __name__ == "__main__":
    main()
