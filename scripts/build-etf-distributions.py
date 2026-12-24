#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build-etf-distributions.py — ETF별 분배금(배당) 현황 → docs/data/etf-distributions.json

네이버 증권 ETF 화면의 공개 JSON(종목당 1회, 키 없음). 2026-12-24 에 FunETF 에서 옮겼다 — 11-24 무렵부터 FunETF 가
GitHub 서버를 403 으로 거부한다. 옮긴 날 전수 대조에서 연 분배금·분배율이 968/968 종목 같았다.
종목 목록은 docs/data/etf-returns.json(같은 워크플로가 바로 앞에서 만든다).

분배금을 준 적 없는 ETF 는 행을 만들지 않는다 — 결측이 아니라 무배당이 관측된 사실이다.
조회에 실패한 종목이 5% 를 넘으면 파일을 쓰지 않고 실패로 끝낸다(빠진 종목이 '무배당'으로 읽힌다).

  python scripts/build-etf-distributions.py [--selftest]
"""
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
KST = timezone(timedelta(hours=9))
URL = "https://stock.naver.com/api/domestic/detail/%s/ETFDividend"


def fetch(code):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL % code, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
                j = json.loads(r.read())
            if j.get("itemCode") != code:
                raise ValueError("다른 종목의 답")
            return j
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(1 + i)
    return err


def num(v):
    return None if v in (None, "") else float(str(v).replace(",", ""))


def to_row(j, name, today):
    """최근 12개월에 분배가 없었으면 None."""
    now, last = ([int(x) for x in (j.get(k) or "").split(",") if x] for k in ("dividendMonthsThisYear", "dividendMonthsLastYear"))
    # 지난해 것 중 12개월 창에 남은 달. 이번 달은 올해 이미 줬으면 뺀다
    tail = [m for m in last if m > today.month or (m == today.month and m not in now)]
    n = int(j["dividendCountThisYear"]) + (round(int(j["dividendCountLastYear"]) * len(tail) / len(last)) if last else 0)
    if not n:
        return None
    paid = {today.year * 12 + m for m in now} | {today.year * 12 - 12 + m for m in tail}
    return {
        "code": j["itemCode"], "name": name,
        "latestDistRatePct": num(j.get("recentDividendYield")), "latestDistAmount": num(j.get("recentDividendAmount")),
        "distCountPerYear": n,
        "annualDistRatePct": num(j.get("dividendYieldTtm")), "annualDistAmount": num(j.get("dividendPerShareTtm")),
        "monthlyPay": all(max(paid) - i in paid for i in range(3)),   # 가장 최근 분배까지 석 달 내리 줬으면 월 분배(신규 상장 포함)
        "exDate": j.get("recentExDividendAt"),
    }


def selftest():
    def j(**k):
        return {"itemCode": "A", "dividendYieldTtm": "41.95", "dividendPerShareTtm": "4,073", "dividendCountThisYear": "0", "dividendMonthsThisYear": "",
                "dividendCountLastYear": "0", "dividendMonthsLastYear": "", "recentExDividendAt": None, "recentDividendAmount": None, "recentDividendYield": None, **k}
    dec, jan = datetime(2026, 12, 24), datetime(2027, 1, 5)
    year = ",".join(map(str, range(1, 13)))
    r = to_row(j(dividendCountThisYear="12", dividendMonthsThisYear=year, dividendCountLastYear="12", dividendMonthsLastYear=year), "x", dec)
    assert (r["distCountPerYear"], r["monthlyPay"], r["annualDistAmount"], r["latestDistRatePct"]) == (12, True, 4073.0, None)
    r = to_row(j(dividendCountLastYear="12", dividendMonthsLastYear=year), "x", jan)
    assert (r["distCountPerYear"], r["monthlyPay"]) == (12, True), "해가 바뀌어도 0회가 되지 않는다"
    q = to_row(j(dividendCountThisYear="4", dividendMonthsThisYear="1,4,7,10", dividendCountLastYear="4", dividendMonthsLastYear="1,4,7,10"), "x", dec)
    assert (q["distCountPerYear"], q["monthlyPay"]) == (4, False)
    assert to_row(j(dividendCountThisYear="3", dividendMonthsThisYear="9,10,11"), "x", dec)["monthlyPay"] is True, "갓 상장한 월 분배"
    assert to_row(j(), "x", dec) is None
    print("selftest OK")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    etfs = {r["code"]: r["name"] for r in json.loads((DATA / "etf-returns.json").read_text(encoding="utf-8"))["rows"]}
    now = datetime.now(KST)
    with ThreadPoolExecutor(5) as ex:
        got = dict(zip(etfs, ex.map(fetch, etfs)))
    bad = {c: v for c, v in got.items() if isinstance(v, Exception)}
    if not etfs or len(bad) > len(etfs) * 0.05:
        sys.exit(f"네이버 분배금 조회 실패 {len(bad)}/{len(etfs)} — 파일을 쓰지 않는다: {list(bad.items())[:3]}")
    rows = [x for c, v in sorted(got.items()) if c not in bad and (x := to_row(v, etfs[c], now))]
    (DATA / "etf-distributions.json").write_text(json.dumps({
        "generatedAtKST": now.isoformat(), "source": "네이버 증권 ETF 분배금", "count": len(rows), "failed": sorted(bad), "rows": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"분배 있는 ETF {len(rows)} / 조회 {len(etfs)} · 실패 {len(bad)}")


if __name__ == "__main__":
    main()
