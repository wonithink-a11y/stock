#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build-events.py — 다가오는 일정 D-day → docs/data/events.json (대시보드 '일정' 탭 · VM 아침 텔레그램).

  python scripts/build-events.py              # 전 관심종목(Yahoo) + 거시 + 규칙 일정
  python scripts/build-events.py --limit 20   # 시험용
  python scripts/build-events.py --selftest

일정 종류와 출처(날짜의 성격을 섞지 않는다 — 각 일정에 status 를 단다):
  earnings  실적 발표   Yahoo(yfinance calendar). 날짜가 둘이면 '범위(range)' = 아직 미정. 미국은 Nasdaq 실적 캘린더에
                         같은 날 올라 있으면 confirmedBy='nasdaq'. Yahoo 는 확정/예상을 구분해 주지 않는다 → 기본 status='yahoo'
  exdiv     배당락일     Yahoo. 지난 날짜는 버린다
  fomc·bok  금리 결정   config/macro-calendar.json(공식 페이지에서 손으로 옮김, 확인일 기록) — status='official'
  usdata    미국 경제지표  Nasdaq 경제지표 캘린더(키 없음, 앞 21일) — 핵심 지표만(US_DATA). 예상(컨센서스)·직전값을 note 에. status='nasdaq'
                         비공식 엔드포인트라 값이 틀릴 수 있다 — 같은 지표의 월·연 값이 따로 줄을 이룬다(구분 표기 없음). scope='data'(알림·홈 카드 제외)
                         Nasdaq 에 없는 날은 config/macro-calendar.json 의 공식 발표일(노동부·상무부·통계국)로 메운다 — 예상·직전값 없음, status='official'
  usmarket  미국 증시 휴장·조기 마감  같은 파일(뉴욕거래소 공식 표) — status='official'
  expiry    국내 옵션 만기(매월 둘째 목요일) · 동시만기(3·6·9·12월) — 규칙 계산, 휴장이면 직전 영업일로 당겨질 수 있다 — status='rule'
관찰용 — 점수·추천에 넣지 않는다. 일정이 목록에 없다는 것은 '일정이 없다'가 아니다(출처가 모를 뿐).
Yahoo 조회가 절반 넘게 실패하면 events.json 을 덮어쓰지 않고 exit 1(빈 목록을 '일정 없음'으로 내보내지 않는다).
"""
import argparse
import json
import os
import ssl
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from krx_rows import krx_rows  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "docs" / "data" / "events.json"
KST = timezone(timedelta(hours=9))
HORIZON = 90
US_DATA_DAYS = 21   # Nasdaq 경제지표는 3주 앞까지만 값이 있다(그 뒤는 data=null)
US_DATA = {"cpi", "core cpi", "ppi", "core ppi", "pce price index", "core pce price index", "gdp", "retail sales",
           "core retail sales", "nonfarm payrolls", "unemployment rate", "jolts job openings", "adp nonfarm employment change",
           "ism manufacturing pmi", "ism non-manufacturing pmi", "cb consumer confidence", "michigan consumer sentiment"}


def today_kst():
    return datetime.now(KST).date()


def second_thursday(y, m):
    d = date(y, m, 1)
    first_thu = d + timedelta(days=(3 - d.weekday()) % 7)
    return first_thu + timedelta(days=7)


def rule_events(t0, horizon=HORIZON):
    out = []
    y, m = t0.year, t0.month
    for _ in range(5):
        d = second_thursday(y, m)
        if t0 <= d <= t0 + timedelta(days=horizon):
            quad = m in (3, 6, 9, 12)
            out.append({"date": d.isoformat(), "kind": "expiry", "scope": "macro", "status": "rule",
                        "title": "국내 선물·옵션 동시만기" if quad else "국내 옵션 만기",
                        "note": "매월 둘째 목요일(휴장이면 직전 영업일)" + (" · 주가지수 선물·옵션·개별주식 동시만기" if quad else "")})
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def macro_events(t0, cal, horizon=HORIZON):
    out, warn = [], []
    end = t0 + timedelta(days=horizon)
    for mt in cal["fomc"]["meetings"]:
        d = date.fromisoformat(mt["date"])
        if t0 <= d <= end:
            out.append({"date": d.isoformat(), "kind": "fomc", "scope": "macro", "status": "official",
                        "title": "FOMC 금리 결정" + (" (경제전망 포함)" if mt.get("sep") else ""),
                        "note": f"회의 {mt['days']} · 한국시간 {(d + timedelta(days=1)).strftime('%m-%d')} 새벽 발표", "source": cal["fomc"]["source"]})
    for mt in cal["bok"]["meetings"]:
        d = date.fromisoformat(mt["date"])
        if t0 <= d <= end:
            out.append({"date": d.isoformat(), "kind": "bok", "scope": "macro", "status": "official",
                        "title": "한국은행 금통위 기준금리 결정", "note": "오전 발표", "source": cal["bok"]["source"]})
    for k, label in (("fomc", "FOMC"), ("bok", "금통위")):
        if not any(date.fromisoformat(x["date"]) > t0 for x in cal[k]["meetings"] if date.fromisoformat(x["date"]) <= t0 + timedelta(days=120)):
            warn.append(f"{label}: 앞으로 120일 안의 일정이 macro-calendar.json 에 없다 — 공식 페이지에서 추가 필요")
    return out, warn


def et_label(d, hhmm):
    """미 동부 시각 → '한국 MM-DD HH:MM'(서머타임 반영)."""
    t = datetime.combine(d, datetime.strptime(hhmm, "%H:%M").time(), tzinfo=ZoneInfo("America/New_York")).astimezone(KST)
    return f"한국 {t:%m-%d %H:%M}"


def us_market_events(t0, cal, horizon=HORIZON):
    m, end = cal["usmarket"], t0 + timedelta(days=horizon)
    rows = [(x["date"], "미국 증시 휴장", x["name"]) for x in m["holidays"]]
    rows += [(x, "미국 증시 조기 마감", et_label(date.fromisoformat(x), "13:00") + " 마감(평소보다 3시간 일찍)") for x in m["earlyClose"]]
    return [{"date": d, "kind": "usmarket", "scope": "macro", "status": "official", "title": t, "note": n, "source": m["source"]}
            for d, t, n in rows if t0 <= date.fromisoformat(d) <= end]


def official_us_data(t0, cal, have, days=US_DATA_DAYS):
    """Nasdaq 목록(have)에 없는 공식 발표일만 → (일정, 경고). 같은 날 같은 지표가 이미 있으면 예상치가 있는 Nasdaq 것을 둔다."""
    seen = {(e["date"], e["title"].casefold()) for e in have}
    out = [{"date": d, "kind": "usdata", "scope": "data", "status": "official", "title": f"미국 {x['title']}",
            "note": et_label(date.fromisoformat(d), x["time"]), "source": x["source"]}
           for x in cal["usdata"]["releases"] for d in x["dates"]
           if t0 <= date.fromisoformat(d) <= t0 + timedelta(days=days) and (d, f"미국 {x['title']}".casefold()) not in seen]
    short = [x["title"] for x in cal["usdata"]["releases"] if max(x["dates"]) < (t0 + timedelta(days=45)).isoformat()]
    return out, [f"미국 지표 공식 일정이 45일 안에 끝난다({', '.join(short)}) — macro-calendar.json 에 다음 해를 추가 필요"] if short else []


def kospi_codes(fetch=krx_rows):
    """코스피 종목 코드(Yahoo 접미사 .KS/.KQ 구분용)와 출처. 공공데이터포털이 막히면 저장소의 상장 목록(A1a)을 쓴다.
    빈 집합으로 넘기면 코스피 종목이 전부 .KQ 로 조회돼 일정이 조용히 빠진다."""
    d = today_kst()
    try:
        for _ in range(10):
            d -= timedelta(days=1)
            rows = fetch("sto/stk_bydd_trd", f"{d:%Y%m%d}")
            if rows:
                return {r["ISU_CD"] for r in rows}, "공공데이터"
    except (Exception, SystemExit) as e:      # krx_rows 는 한 번도 답을 못 받으면 SystemExit 를 낸다
        print(f"코스피 코드 조회 실패 {d}: {e}", flush=True)
    a1a = REPO / "data" / "backfill" / "universe" / "a1a" / "current.jsonl"
    listed = map(json.loads, a1a.read_text(encoding="utf-8").splitlines())
    return {r["ticker"] for r in listed if r["market"] == "KOSPI"}, "저장 목록(A1a)"


def yahoo_symbol(t, kospi):
    if t.get("market") == "US":
        return t["code"].replace(".", "-")
    return t["code"] + (".KS" if t["code"] in kospi else ".KQ")


def parse_calendar(cal, t0):
    """yfinance Ticker.calendar(dict) → [(kind, date, dateEnd|None)] (오늘 이후만)."""
    out = []
    ed = cal.get("Earnings Date") or []
    ed = [d for d in ed if isinstance(d, date)]
    if ed and max(ed) >= t0:
        out.append(("earnings", min(ed), max(ed) if len(ed) > 1 and max(ed) != min(ed) else None))
    xd = cal.get("Ex-Dividend Date")
    if isinstance(xd, date) and xd >= t0:
        out.append(("exdiv", xd, None))
    return out


NASDAQ_MAX_FAILS = 3
_nasdaq_fails = 0   # 연속 실패 수


def nasdaq_get(path):
    """Nasdaq 캘린더 응답(dict) 또는 None(실패). 연속 3번 실패하면 이번 실행에서는 더 부르지 않는다 —
    2026-12-18 부터 Actions 에서 응답이 없어 61회 × 30초로 작업 제한 30분을 넘겼다."""
    global _nasdaq_fails
    if _nasdaq_fails >= NASDAQ_MAX_FAILS:
        return None
    req = urllib.request.Request(f"https://api.nasdaq.com/api/calendar/{path}",
                                 headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        out = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
    except Exception as e:
        _nasdaq_fails += 1
        print(f"Nasdaq 실패 {_nasdaq_fails}/{NASDAQ_MAX_FAILS} {path}: {e!r}", flush=True)
        return None
    _nasdaq_fails = 0
    return out


def nasdaq_symbols(d):
    res = nasdaq_get(f"earnings?date={d}")
    if res is None:
        return None
    return {r.get("symbol") for r in ((res.get("data") or {}).get("rows") or [])}


def nasdaq_econ(d):
    data = (nasdaq_get(f"economicevents?date={d}") or {}).get("data")
    return data.get("rows") if data else None


def kst_label(d, hhmm):
    """Nasdaq 'gmt' 열은 UTC-4 고정 시각이다(서머타임이 끝나도 안 바뀐다: 11월 CPI 가 08:30 이 아니라 09:30 으로 나온다).
    그래서 한국 시각 = 열 값 + 13시간이다. 실패하면 빈 문자열."""
    try:
        t = datetime.combine(d, datetime.strptime(hhmm, "%H:%M").time(), tzinfo=timezone(timedelta(hours=-4))).astimezone(KST)
        return f"한국 {t:%m-%d %H:%M}"
    except Exception:
        return ""


def us_data_events(t0, days=US_DATA_DAYS, fetch=nasdaq_econ):
    out, ok, n = [], 0, 0
    for i in range(days + 1):
        d = t0 + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        n += 1
        rows = fetch(d)
        if rows is None:
            continue
        ok += 1
        seen = set()
        for r in rows:
            name = (r.get("eventName") or "").strip()
            if r.get("country") != "United States" or name.casefold() not in US_DATA:
                continue
            cons, prev, act = (r.get(k, "").replace("&nbsp;", "").strip() for k in ("consensus", "previous", "actual"))
            if (name, cons, prev) in seen:
                continue
            seen.add((name, cons, prev))
            note = " · ".join(x for x in (kst_label(d, r.get("gmt", "")), f"발표 {act}" if act else "",
                                         f"예상 {cons}" if cons else "", f"직전 {prev}" if prev else "") if x)
            out.append({"date": d.isoformat(), "kind": "usdata", "scope": "data", "status": "nasdaq",
                        "title": f"미국 {name}", "note": note, "source": "nasdaq:economicevents"})
        time.sleep(0.3)
    return out, ok, n


def build(limit=None):
    import yfinance as yf
    t0 = today_kst()
    wl = json.loads((REPO / "config" / "watchlist.json").read_text(encoding="utf-8"))["tickers"]
    held = {h["code"] for h in json.loads((REPO / "config" / "holdings.json").read_text(encoding="utf-8")).get("holdings", [])}
    cal = json.loads((REPO / "config" / "macro-calendar.json").read_text(encoding="utf-8"))
    kospi, kospi_from = kospi_codes()
    events, fail, n = [], 0, 0
    for t in wl[:limit] if limit else wl:
        n += 1
        sym = yahoo_symbol(t, kospi)
        try:
            c = yf.Ticker(sym).calendar or {}
        except Exception:
            fail += 1
            continue
        for kind, d, d2 in parse_calendar(c, t0):
            if d > t0 + timedelta(days=HORIZON):
                continue
            e = {"date": d.isoformat(), "kind": kind, "scope": "held" if t["code"] in held else "watch", "code": t["code"],
                 "name": t["name"], "market": t.get("market", "KR"), "status": "range" if d2 else "yahoo", "source": f"yahoo:{sym}",
                 "title": "실적 발표" if kind == "earnings" else "배당락일"}
            if d2:
                e["dateEnd"] = d2.isoformat()
            events.append(e)
        time.sleep(0.25)
    if n and fail / n > 0.5:
        raise SystemExit(f"Yahoo 조회 실패 {fail}/{n} — 절반 넘게 실패해 events.json 을 덮어쓰지 않는다")
    # 미국 실적: Nasdaq 캘린더 교차 확인
    us_dates = sorted({e["date"] for e in events if e["kind"] == "earnings" and e["market"] == "US" and e["status"] != "range"})
    nasdaq_ok = 0
    for d in us_dates:
        syms = nasdaq_symbols(d)
        if syms is None:
            continue
        nasdaq_ok += 1
        for e in events:
            if e["date"] == d and e["kind"] == "earnings" and e["market"] == "US" and e["code"].replace("-", ".") in {s.replace("-", ".") for s in syms if s}:
                e["confirmedBy"] = "nasdaq"
        time.sleep(0.3)
    macro, warn = macro_events(t0, cal)
    if us_dates and nasdaq_ok == 0:
        warn.append("미국 실적: Nasdaq 교차 확인 전부 실패 — 날짜는 Yahoo 값만 있다")
    usd, usd_ok, usd_n = us_data_events(t0)
    if usd_ok == 0:
        warn.append("미국 경제지표: Nasdaq 조회 전부 실패 — 공식 발표일만 있다(예상치 없음, ISM·ADP·소비자심리는 빠짐)")
    official, w2 = official_us_data(t0, cal, usd)
    warn += w2
    events += macro + rule_events(t0) + usd + official + us_market_events(t0, cal)
    events.sort(key=lambda e: (e["date"], {"held": 0, "macro": 1, "data": 1, "watch": 2}[e["scope"]], e.get("name", "")))
    return {"generatedAtKST": datetime.now(KST).isoformat(timespec="seconds"), "asOf": t0.isoformat(), "horizonDays": HORIZON,
            "counts": {"watchlist": n, "yahooFail": fail, "kospiCodes": len(kospi), "kospiFrom": kospi_from, "nasdaqDates": f"{nasdaq_ok}/{len(us_dates)}", "usDataDays": f"{usd_ok}/{usd_n}", "usDataOfficial": len(official)},
            "warnings": warn, "events": events}


def selftest():
    assert second_thursday(2026, 10) == date(2026, 10, 8) and second_thursday(2026, 12) == date(2026, 12, 10)
    r = rule_events(date(2026, 9, 26), 90)
    assert [e["date"] for e in r] == ["2026-10-08", "2026-11-12", "2026-12-10"] and "동시만기" in r[-1]["title"]
    t0 = date(2026, 9, 26)
    p = parse_calendar({"Earnings Date": [date(2026, 10, 28)], "Ex-Dividend Date": date(2026, 6, 29)}, t0)
    assert p == [("earnings", date(2026, 10, 28), None)], "지난 배당락은 버린다"
    p = parse_calendar({"Earnings Date": [date(2026, 10, 27), date(2026, 11, 2)]}, t0)
    assert p == [("earnings", date(2026, 10, 27), date(2026, 11, 2))], "두 날짜 = 범위(미정)"
    cal = {"fomc": {"source": "x", "meetings": [{"date": "2026-10-28", "days": "10-27~28"}]}, "bok": {"source": "y", "meetings": []}}
    ev, warn = macro_events(t0, cal)
    assert ev[0]["note"].endswith("10-29 새벽 발표") and any("금통위" in w for w in warn)
    assert yahoo_symbol({"code": "BRK.B", "market": "US"}, set()) == "BRK-B" and yahoo_symbol({"code": "005930", "market": "KR"}, {"005930"}) == "005930.KS"
    rows = [{"country": "United States", "eventName": "CPI", "gmt": "08:30", "actual": "&nbsp;", "consensus": " ", "previous": "0.6%"},
            {"country": "United States", "eventName": "CPI", "gmt": "08:30", "actual": "&nbsp;", "consensus": " ", "previous": "3.7%"},
            {"country": "United States", "eventName": "CPI", "gmt": "08:30", "actual": "&nbsp;", "consensus": " ", "previous": "3.7%"},
            {"country": "United States", "eventName": "Redbook", "gmt": "08:55", "actual": "", "consensus": "", "previous": "9%"},
            {"country": "Japan", "eventName": "GDP", "gmt": "03:00", "actual": "", "consensus": "1%", "previous": "2%"}]
    ev, ok, n = us_data_events(date(2026, 11, 9), 0, lambda d: rows)   # 월요일 하루
    assert (ok, n) == (1, 1) and [e["note"].split("직전 ")[-1] for e in ev] == ["0.6%", "3.7%"], "핵심 지표만·같은 값 줄은 한 번·타국 제외"
    assert ev[0]["scope"] == "data" and "예상" not in ev[0]["note"] and kst_label(date(2026, 11, 9), "09:30") == "한국 11-09 22:30" and kst_label(date(2026, 11, 9), "") == ""
    assert us_data_events(date(2026, 11, 9), 0, lambda d: None) == ([], 0, 1), "조회 실패는 빈 목록이 아니라 실패로 센다"
    real_cal = json.loads((REPO / "config" / "macro-calendar.json").read_text(encoding="utf-8"))
    t1 = date(2026, 12, 24)
    ev, w = official_us_data(t1, real_cal, [])
    assert [(e["date"], e["title"]) for e in ev if "CPI" in e["title"]] == [("2027-01-13", "미국 CPI")] and not w and ev[0]["note"] == "한국 01-13 22:30"
    assert len(official_us_data(t1, real_cal, [{"date": "2027-01-13", "title": "미국 cpi"}])[0]) == len(ev) - 1, "Nasdaq 에 있으면 겹치지 않는다"
    assert et_label(date(2027, 7, 14), "08:30") == "한국 07-14 21:30", "서머타임"
    assert official_us_data(date(2027, 12, 1), real_cal, [])[1], "해가 끝나 가면 경고"
    assert all(x["title"].casefold() in US_DATA and len(set(x["dates"])) == 12 and all(date.fromisoformat(d).weekday() < 5 for d in x["dates"]) for x in real_cal["usdata"]["releases"])
    m = us_market_events(t1, real_cal, 10)
    assert [(e["date"], e["title"]) for e in m] == [("2026-12-25", "미국 증시 휴장"), ("2027-01-01", "미국 증시 휴장"), ("2026-12-24", "미국 증시 조기 마감")] and "한국 12-25 03:00" in m[-1]["note"]
    global _nasdaq_fails
    calls, real = [], urllib.request.urlopen
    def dead(*a, **k):
        calls.append(1)
        raise TimeoutError
    urllib.request.urlopen = dead
    try:
        assert all(nasdaq_symbols(t0) is None and nasdaq_econ(t0) is None for _ in range(20)) and len(calls) == NASDAQ_MAX_FAILS, "연속 실패 뒤엔 안 부른다"
    finally:
        urllib.request.urlopen, _nasdaq_fails = real, 0
    def blocked(*a):
        raise SystemExit("시간 초과")
    for f in (blocked, lambda *a: []):
        codes, src = kospi_codes(f)
        assert "005930" in codes and "247540" not in codes and len(codes) > 700 and src.startswith("저장"), "포털이 막혀도 코스피 구분은 남는다"
    assert kospi_codes(lambda *a: [{"ISU_CD": "005930"}]) == ({"005930"}, "공공데이터")
    print("build-events selftest OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    out = build(a.limit)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    c = out["counts"]
    print(f"events: {len(out['events'])}건 · 관심 {c['watchlist']} · Yahoo 실패 {c['yahooFail']} · 코스피 코드 {c['kospiCodes']}({c['kospiFrom']}) · "
          f"Nasdaq {c['nasdaqDates']} · 미국지표 {c['usDataDays']} · 경고 {out['warnings']}")


if __name__ == "__main__":
    sys.exit(main())
