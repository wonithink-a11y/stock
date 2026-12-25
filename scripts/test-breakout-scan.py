"""돌파 스캐너 회귀 — 네트워크 없음. 규칙(선·돌파·건너뜀·절반 매도·추세 이탈)과 장부(중복·동시 1건·따라잡기·못 쓰는 조건)."""
import importlib.util
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

HERE = Path(__file__).resolve().parent
sp = importlib.util.spec_from_file_location("bs", HERE / "breakout-scan.py")
bs = importlib.util.module_from_spec(sp)
sp.loader.exec_module(bs)

DAYS = [str(np.datetime64("2026-01-01") + np.timedelta64(i, "D")) for i in range(90)]


def series(n=41):
    """고점 110(10일째)·105(25일째) → 40일째 선 = 100. 40일째 종가 101 돌파, 저가 98."""
    c = np.full(90, 95.0)
    o, h, l, v = c - .5, c + 1.0, c - 1.0, np.full(90, 100.0)
    l[:40] += np.linspace(.3, 0, 40)                      # 저점이 계속 낮아져 가짜 저점이 안 생기게
    h[10], h[25] = 110, 105
    o[40], h[40], l[40], c[40], v[40] = 98.5, 102, 98, 101, 200
    return DAYS[:n], np.array([o, h, l, c, v])[:, :n].copy()


def put(a, t, o, h, l, c):
    a[0][t], a[1][t], a[2][t], a[3][t] = o, h, l, c


def rec_of(ds, a, prev=None):
    book = []
    bs.scan("us", {"AAA": (ds, a)}, {"AAA": "에이"}, book, prev)
    return book


# 1) 오늘 막 돌파 → 대기 1건, 선 값·거래량 배수
ds, a = series()
b = rec_of(ds, a)
assert len(b) == 1 and b[0]["status"] == "waiting" and abs(b[0]["line"] - 100) < 1e-9 and b[0]["volx"] == 2.0 and b[0]["stop"] == 98, b
# 2) 돌파가 아닌 것: 거래량 1.5배 이하 · 음봉 · 종가가 선 아래
for i, val in ((4, 150), (0, 101.5), (3, 99.9)):
    x = a.copy(); x[i][40] = val
    assert rec_of(ds, x) == [], i
# 3) 다음 날 시가가 +3% 넘게 뛰거나 손절폭이 8% 를 넘으면 건너뜀
ds, a = series(42)
put(a, 41, 104.1, 105, 104, 104.5)
assert rec_of(ds, a, DAYS[39])[0]["status"] == "skipped"
put(a, 41, 101, 102, 100, 101); a[2][40] = 92.5
assert rec_of(ds, a, DAYS[39])[0]["status"] == "skipped"
# 4) 손절: 매수 101 → 저가가 98 을 깨면 98 에서 끝. 갭으로 내려 열면 시가
ds, a = series(43)
put(a, 41, 101, 102, 100, 101); put(a, 42, 99, 99.5, 97, 97.5)
r = rec_of(ds, a, DAYS[39])[0]
assert r["status"] == "closed" and r["legs"] == [{"date": DAYS[42], "px": 98, "w": 1.0}] and r["target"] == 107, r
put(a, 42, 96, 97, 95, 96)
assert rec_of(ds, a, DAYS[39])[0]["legs"][0]["px"] == 96
# 5) 목표 107 → 절반, 손절선은 매수가로 올라간다
put(a, 42, 102, 108, 101.5, 107)
r = rec_of(ds, a, DAYS[39])[0]
assert r["status"] == "half" and r["legs"] == [{"date": DAYS[42], "px": 107, "w": 0.5}], r
ds, a2 = series(44); a2[:, :43] = a
put(a2, 43, 103, 104, 100.5, 102)
r = rec_of(ds, a2, DAYS[39])[0]
assert r["status"] == "closed" and r["legs"][-1]["px"] == 101 and abs(r["pct"] - 100 * .5 * 6 / 101) < .01, r
# 6) 장부: 같은 날 다시 돌려도 늘지 않는다 · 진행 중이면 새 신호를 받지 않는다 · 끝난 줄은 안 바뀐다
ds, a = series()
book = []
assert len(bs.scan("us", {"AAA": (ds, a)}, {"AAA": "에이"}, book, None)[1]) == 1
assert bs.scan("us", {"AAA": (ds, a)}, {"AAA": "에이"}, book, DAYS[40])[1] == [] and len(book) == 1
frozen = dict(book[0], status="closed", pct=1.23)
bs.scan("us", {"AAA": (ds, a)}, {"AAA": "에이"}, [frozen], DAYS[40])
assert frozen["pct"] == 1.23
busy = [dict(book[0], id="옛것", date="2025-12-01", status="held")]   # 자료 창 밖이라 다시 계산되지 않는다
assert bs.scan("us", {"AAA": (ds, a)}, {"AAA": "에이"}, busy, DAYS[39])[1] == []
# 7) 자료가 모자라거나 뒤로 가면 쓰지 않는다
for names, prev in (({"AAA": "에이", "BBB": "비"}, None), ({"AAA": "에이"}, DAYS[50])):
    try:
        bs.scan("us", {"AAA": (ds, a)}, names, [], prev)
        raise AssertionError("막지 못했다")
    except SystemExit:
        pass
# 8) 마감 전 오늘 봉은 버린다(국내 16:00 · 뉴욕 16:30), 빈 값·거래 없는 날도
row = lambda d, v=10: (d, 1, 2, 1, 2, v)
kst = lambda *x: datetime(*x, tzinfo=ZoneInfo("Asia/Seoul"))
rows = [row("2026-12-23"), row("2026-12-24"), row("2026-12-22", 0), ("2026-12-21", None, 2, 1, 2, 5)]
assert bs.clean(rows, "kr", kst(2026, 12, 24, 15, 59))[0] == ["2026-12-23"]
assert bs.clean(rows, "kr", kst(2026, 12, 24, 16, 0))[0] == ["2026-12-23", "2026-12-24"]
assert bs.clean(rows, "us", kst(2026, 12, 25, 6, 29))[0] == ["2026-12-23"]
assert bs.clean(rows, "us", kst(2026, 12, 25, 6, 30))[0] == ["2026-12-23", "2026-12-24"]
# 9) 알림 글
m = bs.message("us", DAYS[40], book)
assert "새 돌파 1종목" in m and "주문 없음" in m and "손절 $98.00(−3.0%)" in m, m
# 10) 격리: 점수·주문 쪽을 부르지 않는다
src = (HERE / "breakout-scan.py").read_text(encoding="utf-8")
assert "autotrader" not in src and "import pipeline" not in src
print("OK test-breakout-scan")
