#!/usr/bin/env python
"""미국: 버틸 현금 + 적자 축소·흑자 전환 + 주가 하락 회사의 이후 비율 (SANDBOX, 판정 아님).

지금도 거래되는 회사만 있어(상장폐지 빠짐) 손실 비율은 실제보다 낮게 나온다. 조건은 결과를 보기 전에 정했다:
  신호 2023·2024·2025 년 5월 첫 거래일, 재무 = 직전 달력연도(SEC frames 연간 — 이후 정정값일 수 있음), 종가 ≥ 1달러·20일 거래대금 ≥ 100만 달러
  적자 축소 = 두 해 영업적자·손실 20%+ 감소 / 흑자 전환 = 적자→흑자 / 버팀 = 잉여현금 ≥ 0 또는 (현금+단기투자)/소모 ≥ 3년 / 하락 = 52주 고점 대비 −30% / 투자 유치 = 신주+전환사채 유입 ≥ 총자산 5%(그 해 또는 전 해)
  시총은 분할 보정 주식 수가 없어 쓰지 않는다.
  python -X utf8 research/sandbox/us_turnaround_base_rate.py <sub 캐시> <가격 폴더(us_2022dec_base_rate.py 가 받은 것)> <frames 저장 폴더>
"""
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

SUB, PX, FR = map(Path, sys.argv[1:4])
FR.mkdir(parents=True, exist_ok=True)


def frame(tag, per):
    f = FR / f"{tag}-{per}.json"
    if not f.exists():
        q = urllib.request.Request(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{per}.json", headers={"User-Agent": "generic-client", "Accept-Encoding": "gzip"})
        try:
            b = urllib.request.urlopen(q, timeout=60).read()
            d = json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
            f.write_text(json.dumps({r["cik"]: r["val"] for r in d["data"]}))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            f.write_text("{}")
        time.sleep(.2)
    return pd.Series({int(k): float(v) for k, v in json.loads(f.read_text()).items()}, dtype=float)


def first(tags, per):
    s = pd.Series(dtype=float)
    for t in tags:
        s = s.combine_first(frame(t, per)) if len(s) else frame(t, per)
    return s


def year(y):
    a, i = f"CY{y}", f"CY{y}Q4I"
    d = {"rev": first(["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax"], a), "op": frame("OperatingIncomeLoss", a),
         "cfo": first(["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], a), "capex": first(["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"], a),
         "cash": first(["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"], i), "sti": first(["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], i),
         "assets": frame("Assets", i)}
    inn = [frame(t, a) for t in ("ProceedsFromIssuanceOfCommonStock", "ProceedsFromIssuanceInitialPublicOffering", "ProceedsFromIssuanceOfPrivatePlacement", "ProceedsFromConvertibleNotesPayable", "ProceedsFromConvertibleDebt")]
    d["fund"] = pd.concat(inn, axis=1).clip(lower=0).sum(axis=1)
    return pd.DataFrame(d)


tick = {}
for p in SUB.glob("*.json*"):
    s = json.loads(gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes())
    for t in (s.get("tickers") or [] if isinstance(s, dict) else []):
        if (PX / f"{t}.json").exists():
            tick.setdefault(int(p.name.split(".")[0].replace("CIK", "")), t)
bars = {c: b for c, t in tick.items() if (b := json.loads((PX / f"{t}.json").read_text()))}
Y = {y: year(y) for y in (2021, 2022, 2023, 2024)}
print("회사", len(bars))
R = []
for sy in (2023, 2024, 2025):
    a, p = Y[sy - 1], Y[sy - 2]
    for c, b in bars.items():
        if c not in a.index or c not in p.index or b[-1][0] < "2026-12-18":
            continue
        d = np.array([x[0] for x in b])
        i = int(np.searchsorted(d, f"{sy}-05-01"))
        px, v = np.array([x[1] for x in b], float), np.array([x[2] for x in b], float)
        if i < 252 or i >= len(d) or d[i] > f"{sy}-05-07" or px[i] < 1 or (px * v)[i - 19:i + 1].mean() < 1e6:
            continue
        x, z = a.loc[c], p.loc[c]
        if np.isnan(x.op) or np.isnan(z.op) or np.isnan(x.cfo) or np.isnan(x.cash):
            continue
        j = min(int(np.searchsorted(d, f"{sy + 1}-05-01")), len(d) - 1)
        fcf = x.cfo - np.nan_to_num(x.capex)
        run = fcf >= 0 or (x.cash + np.nan_to_num(x.sti)) / -fcf >= 3
        nar, trn = x.op < 0 and z.op < 0 and x.op >= .8 * z.op, x.op > 0 > z.op
        fund = max(np.nan_to_num(x.fund), np.nan_to_num(z.fund)) >= .05 * x.assets
        dd = px[i] / px[i - 251:i + 1].max() - 1 <= -.3
        g = z.rev > 0 and x.rev / z.rev >= 1.1
        R.append({"y": sy, "t": tick[c], "적자 축소": nar, "흑자 전환": trn, "버팀": run, "하락 -30%": dd, "투자 유치": fund, "요청 조건": run and (nar or trn) and dd, "요청+매출 +10%": run and (nar or trn) and dd and g,
                  "요청+투자 유치": run and (nar or trn) and dd and fund, "r1": px[j] / px[i], "p1": px[i:j + 1].max() / px[i], "r": px[-1] / px[i], "p": px[i:].max() / px[i]})
D = pd.DataFrame(R)
D.insert(2, "전체", True)
f = lambda s: f"{s.mean() * 100:.1f}%"  # noqa: E731
for sy, g in [("셋 합", D), *D.groupby("y")]:
    print(f"\n[{sy}] 묶음 | n | 1년 최고 3배 | 1년 뒤 -50% | 1년 평균/중앙" + (" | 2026-12 까지 최고 5배 | 최고 10배 | 지금 -70% | 평균/중앙" if sy != "셋 합" else ""))
    for k in D.columns[2:11]:
        q = g[g[k].astype(bool)]
        s = f"{k} | {len(q)} | {f(q.p1 >= 3)} | {f(q.r1 <= .5)} | {q.r1.mean() * 100 - 100:+.0f}/{q.r1.median() * 100 - 100:+.0f}%"
        print(s + ("" if sy == "셋 합" else f" | {f(q.p >= 5)} | {f(q.p >= 10)} | {f(q.r <= .3)} | {q.r.mean() * 100 - 100:+.0f}/{q.r.median() * 100 - 100:+.0f}%"))
