"""check-data-health 회귀 — 실제로 있었던 '초록인데 멈춘' 사고가 잡히고 정상 자료엔 조용한지. 네트워크 없음."""
import importlib.util
from datetime import date, timedelta
from pathlib import Path

sp = importlib.util.spec_from_file_location("h", Path(__file__).with_name("check-data-health.py"))
h = importlib.util.module_from_spec(sp)
sp.loader.exec_module(h)

T = date(2026, 12, 24)
S = {T - timedelta(days=i) for i in range(90) if (T - timedelta(days=i)).weekday() < 5}
Y = "2026-12-23"


def data(**over):
    d = {f[0]: {} for f in h.FILES}
    for name, _, key, _ in h.FILES:
        if not callable(key):
            d[name][key] = Y
    d["market_flows"] = {"markets": {m: {"days": [{"date": "20261223", "items": [1]}]} for m in ("KOSPI", "KOSDAQ")}}
    d["stock-flows"] = {"byTicker": {"005930": [{"date": Y}], "000000": []}}
    d["events"]["counts"] = {"watchlist": 872, "yahooFail": 0, "nasdaqDates": "40/43", "usDataDays": "16/16"}
    d["latest"] = {"priceBasis": {"asOf": {"KOSPI": "20261223"}, "held": []}}
    d["macro"] = {"indicators": [{"key": k, "value": 1, "asOf": Y} for k in h.MACRO_NAMES]}
    d.update(over)
    return d


def run(**over):
    return h.problems(lambda n: data(**over)[n], T, S)


assert run() == {}, run()
flat = {"KOSPI": {"days": [{"date": "20261223", "items": []}]}, "KOSDAQ": {"days": [{"date": "20261223", "items": [1]}]}}
assert set(run(**{"market_flows": {"markets": flat}})) == {"market_flows"}, "11-13 빈 파일"
assert set(run(**{"shares-snapshot": {"asOf": "20261111"}})) == {"shares-snapshot"}, "11-11 부터 멈춤"
assert set(run(events={"generatedAtKST": "2026-12-24T09:19:23+09:00", "counts": {"watchlist": 872, "yahooFail": 0, "nasdaqDates": "0/43", "usDataDays": "0/16"}})) == {"events:nasdaqDates", "events:usDataDays"}
macro = [{"key": k, "value": None if k == "vix" else 1, "asOf": "2026-12-10"} for k in h.MACRO_NAMES if k != "buffett"]
got = run(macro={"indicators": macro})
assert "macro:buffett" in got and "사라짐" in got["macro:buffett"] and "비어" in got["macro:vix"] and "macro:kospi" in got
assert not {"macro:wti", "macro:cape", "macro:liquidity"} & set(got), "원래 늦게 나오는 것은 조용히"
stuck = {"updatedAt": "2026-12-24T15:00:00Z", "priceBasis": {"asOf": {"KOSPI": "20261215"}, "held": [{"name": "가", "market": "KR", "reason": "adjustment"}, {"name": "나", "market": "US", "reason": "date"}]}}
got = run(latest=stuck)
assert set(got) == {"latest", "price-held"} and "가 adjustment" in got["price-held"] and "나" not in got["price-held"], "오늘 돌았어도 가격일이 멈추면 알린다"
assert run(latest={"updatedAt": "2026-12-24T07:40:00Z"}) == {}, "전환 전 파일은 실행 시각으로"
assert set(h.problems(lambda n: {}[n], T, S)) >= {"latest", "macro", "events:counts"}, "파일이 없어도 죽지 않고 알린다"
assert h.lag(date(2026, 12, 23), date(2026, 12, 28), S - {date(2026, 12, 25)}) == 1 and h.to_date("2026-12-23T15:50:27Z") == T, "휴장일 제외 · UTC 는 KST 날짜로"

st, new, fixed, rem = h.step({}, {"a": "A"}, T)
assert new == ["A"] and not fixed and not rem
assert h.step(st, {"a": "A"}, T)[1:] == ([], [], []) and h.step(st, {"a": "A"}, T + timedelta(days=6))[1:] == ([], [], []), "같은 문제는 조용히"
st, new, _, _ = h.step(st, {"a": "A", "b": "B"}, T + timedelta(days=5))
st, _, _, rem = h.step(st, {"a": "A", "b": "B"}, T + timedelta(days=7))
assert len(rem) == 2 and "12-24부터" in rem[0] and not h.step(st, {"a": "A", "b": "B"}, T + timedelta(days=7))[3], "7일째 한 통에 묶고 같은 날 또 보내지 않는다"
assert h.step(st, {"b": "B"}, T + timedelta(days=8))[2] == ["A"]
assert h.message(["A"], ["B"], []).count("[") == 2 and h.message([], [], []) == ""
print("OK test-check-data-health")
