#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""상장주식수 현재 스냅샷 → docs/data/shares-snapshot.json

시총가중 섹터강도(build-sector-strength.py)가 쓴다. DART 주식총수(A3c)는 분기 보고서 기준이라 그 뒤의 분할·소각·증자를 모른다
(2026-09-06 실측 최소 13종목, 최대 5.0배). 여기 없는 종목은 소비자가 A3c 로 내려간다.

2026-12-24 에 KRX 공매도 잔고(pykrx 로그인, 종목당 1회)에서 공공데이터포털로 옮겼다 — KRX 로그인이 막혀 11-11 자료에서 멈췄고,
옛 코드는 전 종목이 실패해도 성공으로 끝나 한 달 넘게 아무도 몰랐다. 옮긴 날 대조: 2026-11-11 168종목 주식수·시가총액 전부 일치.
그래서 이제는 못 받으면 실패로 끝낸다(notify-failure 가 다시 돌리고, 세 번째도 실패하면 알린다). 옛 파일은 덮지 않는다.

이력을 쌓지 않는다. krxMarketCap 은 검증용이고 CAP 계산은 조정주가(prices.json) × listedShares 단일 기준이다.

  python scripts/build-shares-snapshot.py [--selftest]
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "shares-snapshot.json"
KST = timezone(timedelta(hours=9))
LOOKBACK_DAYS = 12       # 달력일. 긴 연휴를 넘긴다


def load_universe():
    rows = json.loads((ROOT / "config" / "watchlist.json").read_text(encoding="utf-8"))["tickers"]
    return [r["code"] for r in rows if r.get("market") == "KR" and r.get("code")]


def latest_day(fetch, today):
    """자료가 있는 가장 최근 날의 전 종목 행. 코스피·코스닥이 둘 다 있어야 그날로 친다."""
    for i in range(LOOKBACK_DAYS):
        d = today - timedelta(days=i)
        if d.weekday() < 5:
            day = d.strftime("%Y%m%d")
            parts = [fetch(p, day) for p in ("sto/stk_bydd_trd", "sto/ksq_bydd_trd")]
            if all(parts):
                return day, parts[0] + parts[1]
    raise SystemExit(f"최근 {LOOKBACK_DAYS}일에 전 종목 시세가 없다 — 파일을 쓰지 않는다")


def build(tickers, day, rows):
    by = {r["ISU_CD"]: r for r in rows}
    shares = {t: {"listedShares": int(by[t]["LIST_SHRS"]), "krxMarketCap": int(by[t]["MKTCAP"]), "sourceDate": day}
              for t in sorted(tickers) if t in by and int(by[t].get("LIST_SHRS") or 0) > 0}     # 0 으로 지어내지 않는다
    missing = sorted(set(tickers) - set(shares))
    if len(missing) > len(tickers) * 0.05:
        raise SystemExit(f"상장주식수 없는 종목 {len(missing)}/{len(tickers)} — 파일을 쓰지 않는다: {missing[:10]}")
    return {
        "generatedAt": datetime.now(KST).isoformat(timespec="seconds"), "asOf": day,
        "source": "공공데이터포털 금융위원회 주식시세정보(lstgStCnt)", "status": "PARTIAL" if missing else "OK",
        "requestedCount": len(tickers), "okCount": len(shares), "failCount": len(missing),
        "marketCapNote": "krxMarketCap 은 검증용이다. CAP 계산은 조정주가(prices.json) × listedShares 단일 기준.",
        "shares": shares, "failures": missing,
    }


def selftest():
    def row(c, n):
        return {"ISU_CD": c, "LIST_SHRS": n, "MKTCAP": "1000"}
    asked = []

    def fetch(path, day):       # 24일(목)은 아직 없음, 23일은 코스닥만 늦음, 22일이 온전
        asked.append(day)
        return [] if day == "20261224" or (day == "20261223" and "ksq" in path) else [row("A" if "stk" in path else "B", "100")]
    day, rows = latest_day(fetch, datetime(2026, 12, 24).date())
    assert day == "20261222" and {r["ISU_CD"] for r in rows} == {"A", "B"}
    assert latest_day(lambda p, d: [row("A", "1")], datetime(2026, 12, 27).date())[0] == "20261225", "주말은 묻지 않는다"
    many = [f"{i:06d}" for i in range(100)]
    p = build(many, day, [row(c, "7") for c in many[1:]] + [row(many[0], "0")])
    assert p["status"] == "PARTIAL" and p["failures"] == [many[0]] and p["shares"][many[1]] == {"listedShares": 7, "krxMarketCap": 1000, "sourceDate": day}
    for bad in (lambda: build(many, day, [row(c, "7") for c in many[:90]]), lambda: latest_day(lambda p, d: [], datetime(2026, 12, 24).date())):
        try:
            bad()
        except SystemExit:
            continue
        raise AssertionError("못 받았으면 실패로 끝나야 한다")
    assert load_universe()
    print("selftest ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    from krx_rows import krx_rows
    day, rows = latest_day(krx_rows, datetime.now(KST).date())
    p = build(load_universe(), day, rows)
    OUT.write_text(json.dumps(p, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"status={p['status']} · {p['okCount']}/{p['requestedCount']} · 기준일 {day}")


if __name__ == "__main__":
    main()
