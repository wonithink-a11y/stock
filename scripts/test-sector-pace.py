#!/usr/bin/env python3
"""섹터 분면 화면용 값(accelView)·시장별 기준일 회귀."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("sector", os.path.join(ROOT, "scripts", "build-sector-strength.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

# 2027-01-02 반도체: 3개월 -27.3, 1개월 -11.2 → 누적 차(accel)는 +16.1 이지만 직전 두 달보다 나빠졌다.
assert S.pace_change(-0.112, -0.165, 21, 42) < 0
assert S.pace_change(None, -0.1, 21, 42) is None


def rec(market, daily, last):
    c = [100.0]
    for _ in range(139):
        c.append(c[-1] * daily)
    d = [f"2026{i:04d}" for i in range(139)] + [last]
    return {"name": "x", "market": market, "d": d, "c": c, "v": [1] * 140}


P = {"byTicker": {f"{i}": rec("KR", 1.001 if i < 5 else 0.999, "20261230") for i in range(10)}}
P["byTicker"]["US"] = rec("US", 1.0, "20261231")
out = S.build(P, {f"{i}": "up" if i < 5 else "down" for i in range(10)})
assert out["asOf"] == "20261230", out["asOf"]
g = {x["group"]: x for x in out["groups"]}
# 속도가 일정하면 상대강도가 있어도 '최근 변화' 는 0 에 가깝다(누적 차는 크게 벌어진다).
assert abs(g["down"]["accelView"]) < 0.002 < abs(g["down"]["accel"]), (g["down"]["accelView"], g["down"]["accel"])
assert abs(g["up"]["accelShort"]) < 0.001
print("ok")
