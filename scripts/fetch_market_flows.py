"""네이버 모바일 지수 API로 코스피/코스닥 '일별' 개인·외국인·기관 순매수 -> docs/data/market_flows.json

    { updatedAt, source, markets:{ KOSPI:{days:[{date, items:[{name,net,agg}]}, ...]}, KOSDAQ:{...} } }
    net = 그날 순매수 금액(원, 원자료가 억원 단위). items 는 |net| 큰 순.

2026-12-23 pykrx 에서 교체 — KRX 로그인이 막혀 11-13 뒤로 빈 파일을 쓰면서 성공으로 끝났다.
세부 주체(연기금·투신 등)는 네이버에 없다. 휴장일은 셋 다 0 으로 온다.
받지 못한 날이 있거나 빈 날이 너무 많으면 직전 산출물을 두고 실패한다.

  python scripts/fetch_market_flows.py [--selftest]
"""
import datetime
import json
import sys
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "data" / "market_flows.json"
KST = datetime.timezone(datetime.timedelta(hours=9))
LOOKBACK = 28    # 달력 28일 = 평일 20일
MAX_EMPTY = 5    # 이 기간에 있을 수 있는 평일 휴장일(명절 연휴). 넘으면 휴장이 아니라 소스 고장으로 본다
FIELDS = (("개인", "personalValue", False), ("외국인", "foreignValue", False), ("기관합계", "institutionalValue", True))


def weekdays(now):
    """받을 평일 목록. 오늘은 집계가 끝나는 18시 뒤에만 넣는다(장중 값은 잠정치)."""
    last = now.date() if now.hour >= 18 else now.date() - datetime.timedelta(days=1)
    ds = [last - datetime.timedelta(days=i) for i in range(LOOKBACK)]
    return [d.strftime("%Y%m%d") for d in reversed(ds) if d.weekday() < 5]


def parse(row, day):
    """응답 -> items. 휴장일(셋 다 0)은 None. 요청한 날짜가 아니면 오류."""
    if row.get("bizdate") != day:
        raise ValueError(f"요청 {day} 인데 응답 {row.get('bizdate')}")
    items = [{"name": n, "net": int(row[k].replace(",", "")) * 10**8, "agg": agg} for n, k, agg in FIELDS]
    return sorted(items, key=lambda x: -abs(x["net"])) if any(i["net"] for i in items) else None


def fetch(market, day):
    url = f"https://m.stock.naver.com/api/index/{market}/trend?bizdate={day}"
    for wait in (3, 10, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
                return parse(json.loads(r.read()), day)
        except Exception as e:
            if wait is None:
                raise SystemExit(f"[{market} {day}] 실패: {type(e).__name__}: {e} — 직전 산출물을 덮지 않는다")
            time.sleep(wait)


def check(markets, asked):
    """문제가 있으면 사유, 없으면 None."""
    dates = {m: [d["date"] for d in v["days"]] for m, v in markets.items()}
    if dates["KOSPI"] != dates["KOSDAQ"]:
        return "코스피·코스닥 날짜가 다르다"
    empty = len(asked) - len(dates["KOSPI"])
    return f"평일 {len(asked)}일 중 {empty}일이 비었다" if empty > MAX_EMPTY else None


def main():
    now = datetime.datetime.now(KST)
    asked, markets = weekdays(now), {}
    for m in ("KOSPI", "KOSDAQ"):
        days = []
        for day in asked:
            items = fetch(m, day)
            if items:
                days.append({"date": day, "items": items})
            time.sleep(0.1)
        markets[m] = {"days": days}
    bad = check(markets, asked)
    if bad:
        raise SystemExit(bad + " — 직전 산출물을 덮지 않는다")
    out = {"updatedAt": now.isoformat(timespec="seconds"), "source": "m.stock.naver.com/api/index/{시장}/trend (일별, 억원 단위)", "markets": markets}
    OUT.write_bytes((json.dumps(out, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"시장수급 {len(markets['KOSPI']['days'])}일, 마지막 {markets['KOSPI']['days'][-1]['date']}")


def selftest():
    T = lambda h: datetime.datetime(2026, 12, 23, h, tzinfo=KST)
    assert weekdays(T(17))[-1] == "20261222" and weekdays(T(18))[-1] == "20261223" and len(weekdays(T(18))) == 20
    row = {"bizdate": "20261221", "personalValue": "-8,689", "foreignValue": "-4,757", "institutionalValue": "+13,015"}
    it = parse(row, "20261221")
    assert [i["name"] for i in it] == ["기관합계", "개인", "외국인"] and it[0]["net"] == 1301500000000 and it[0]["agg"]
    assert parse({**row, "personalValue": "0", "foreignValue": "0", "institutionalValue": "0"}, "20261221") is None
    try:
        parse(row, "20261222")
        raise SystemExit("날짜 불일치를 통과시켰다")
    except ValueError:
        pass
    mk = lambda a, b: {"KOSPI": {"days": [{"date": d} for d in a]}, "KOSDAQ": {"days": [{"date": d} for d in b]}}
    q = list("abcdefgh")
    assert check(mk(q[:3], q[:3]), q) is None and check(mk(q[:2], q[:2]), q) and check(mk(q, q[1:]), q)
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
