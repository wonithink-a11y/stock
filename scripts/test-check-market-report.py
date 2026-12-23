#!/usr/bin/env python3
"""check-market-report 회귀(네트워크 없음) — 2026-12-23 처럼 하루가 빠진 등락률을 잡고, 맞는 리포트에는 조용한가."""
import copy
import importlib.util
from datetime import date
from pathlib import Path

sp = importlib.util.spec_from_file_location("c", Path(__file__).with_name("check-market-report.py"))
c = importlib.util.module_from_spec(sp)
sp.loader.exec_module(c)

N = {"^KS11": {date(2026, 12, 21): 5290.34, date(2026, 12, 22): 5173.41, date(2026, 12, 23): 5223.44}}
row = {"sym": "^KS11", "name": "KOSPI", "group": "지수", "kind": "regular", "close": 5223.44, "prevClose": 5173.41, "chgPct": 0.97,
       "barDate": "2026-12-23", "fresh": True}
good = {"series": [row, {"sym": "XLK", "name": "기술", "group": "섹터", "error": "HTTP 500"}]}
prev = {"series": [{**row, "close": 5173.41, "barDate": "2026-12-22"}]}
md, head = "· KOSPI 5,223.44 (+0.97%, 5일 +3.65%)", "코스피가 +1.0% 반등"


def run(f, m=md, h=head):
    return c.complete(f, m, {"headline": h}), c.vs_naver(f, N), c.vs_previous(f, prev), c.text_vs_facts(f, m, h)


assert run(good) == ([], [], [], []), run(good)
bad = copy.deepcopy(good)                                          # 12-22 가 빠져 12-21 과 비교한 실제 사고
bad["series"][0].update(prevClose=5290.34, chgPct=-1.26)
r = run(bad)
assert not r[0] and len(r[1]) == 1 and len(r[2]) == 1 and len(r[3]) == 2, r
assert len(run(good, "· KOSPI 5,223.44 (−1.26%)", "코스피 −1.26% 하락")[3]) == 2      # 본문만 틀린 경우
gone = copy.deepcopy(good)
gone["series"][0].update(chgPct=None)
assert run(gone, "", "")[0] == ["본문 파일이 없거나 비었음", "요약 파일이 없거나 비었음", "KOSPI 오늘 값이 비었거나 낡음"]
late = copy.deepcopy(good)
late["series"][0].update(barDate="2026-12-24")
assert "확인 못 함" in c.vs_naver(late, N)[0] and c.vs_naver(late, {"^KS11": {}})      # 네이버가 비어도 통과로 치지 않는다
print("OK")
