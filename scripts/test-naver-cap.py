#!/usr/bin/env python3
"""네이버 일봉 요청 수 상한 회귀 — 네트워크 없음. 가짜 pykrx 로 감싸기만 확인한다."""
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import naver_cap  # noqa: E402

seen = []


class Sise:
    def fetch(self, ticker, count, timeframe="day"):
        seen.append((ticker, count, timeframe))


for name in ("pykrx", "pykrx.website", "pykrx.website.naver", "pykrx.website.naver.core"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["pykrx.website.naver.core"].Sise = Sise

naver_cap.cap_pykrx()
naver_cap.cap_pykrx()
Sise().fetch("005930", 4618)
Sise().fetch("005930", 3000, "week")
Sise().fetch("005930", 5)
assert seen == [("005930", 3000, "day"), ("005930", 3000, "week"), ("005930", 5, "day")], seen

# 수집기가 실제로 부르는지, 숫자로 박은 요청이 상한을 넘지 않는지
for f in ("build-calendar.py", "build-price-a2a.py"):
    assert "cap_pykrx()" in open(os.path.join(HERE, f), encoding="utf-8").read(), f
lab = os.path.join(ROOT, "research", "strategy-lab")
for f in ("build_macro_layer_backfill.py", "build_fred_extended_backfill.py",
          "compute_benchmark_analysis.py", "compute_benchmark_final.py"):
    nums = [int(n) for n in re.findall(r"(?:_COUNT = |&count=)(\d+)",
                                       open(os.path.join(lab, f), encoding="utf-8").read())]
    assert nums and max(nums) <= naver_cap.NAVER_MAX_COUNT, (f, nums)
print("OK 네이버 요청 수 상한")
