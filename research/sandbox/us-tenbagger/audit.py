"""선정 검수 — us_tenbagger.py 의 계산을 다른 길로 다시 해 본다. python audit.py 2026-12
가. 회사 수가 단계마다 맞는가  나. 가격 결측  다. 재무 누락률  라. 1년 합 ↔ SEC frames(다른 자료 경로)
마. 분할  바. 주식 수 증가  사. 규칙이 모든 회사에 똑같이 적용됐는가(표에서 다시 판정)  아. 비교군이 같은 집합에서 나왔는가
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import net
import us_tenbagger as U

HERE = Path(__file__).resolve().parent
sys.stdout.reconfigure(encoding="utf-8")
m = sys.argv[1]
D = json.loads((HERE / f"cohort-{m}.json").read_text(encoding="utf-8"))
S = list(csv.DictReader((HERE / f"screen-{m}.csv").open(encoding="utf-8")))
base, bad = D["base"], []
f = lambda v: None if v in ("", None) else float("inf") if v == "흑자" else float(v)  # noqa: E731


def ok(name, cond, note=""):
    print(("통과  " if cond else "실패  ") + name + (f" — {note}" if note else ""))
    if not cond:
        bad.append(name)


# 가. 수
n = Counter(s["stage"] for s in S)
ok("전 회사가 한 줄씩", len(S) == len({s["cik"] for s in S}) == D["log"][0][1], f"{len(S)}개, 단계별 {dict(n)}")
priced = [s for s in S if not s["stage"].startswith("0")]
ok("가격 있는 회사 = 1단계 이후 합", len(priced) == D["log"][3][1], f"{len(priced)}개")
# 나. 가격
print("      가격 결측:", dict(Counter(s["reason"][:12] for s in S if s["stage"] == "0 가격")))
gaps = pxs = nov = 0
for s in priced:
    t, y = U.quote(m, net.submission(m, int(s["cik"])))
    b = [x for x in y["bars"] if x[0] >= "2026-10-01"]
    pxs += 1
    gaps += len(b) < 60 and y["first"] < "2026-10-01"
    nov += any(v is None for *_, v in b)
print(f"      최근 석 달 봉이 빠진 회사 {gaps}/{pxs}, 거래량 빈 회사 {nov}")
# 다. 재무 누락률 (크기 판정을 지나 재무까지 본 회사)
fin = [s for s in S if s["stage"] in ("1", "2", "3~5", "4", "선정") and "시가총액" not in s["reason"]]
norev = sum("비교할 수 없" in s["reason"] for s in fin)
nosh = sum("주식 수 자료" in s["reason"] for s in fin)
print(f"      크기 통과 {len(fin)}개 중 매출 비교 불가 {norev}({norev / len(fin):.0%}), 주식 수 없음 {nosh}")
no_op = tot = 0
for s in fin:
    F = U.get_facts(m, int(s["cik"]), base)
    r = U.revenue(F, base)
    if r:
        tot += 1
        no_op += U.first_ttm(F, ["OperatingIncomeLoss"], r["end"]) is None
print(f"      매출 있는 {tot}개 중 영업이익 1년 합 누락 {no_op}({no_op / tot:.0%})")
# 라. TTM: frames 의 네 분기(연간 − 세 분기)와 대조. 달력 분기가 아닌 회사는 못 맞춰 보므로 따로 센다
def fr(tag, p):
    d = net.cached(m, f"frames/{tag}-{p}", f"{net.SEC}api/xbrl/frames/us-gaap/{tag}/USD/{p}.json")
    return {r["cik"]: (r["val"], r["end"]) for r in (d or {"data": []})["data"]}


T = {(t, p): fr(t, p) for t in U.REV for p in ("CY2025", "CY2025Q1", "CY2025Q2", "CY2025Q3", "CY2026Q1", "CY2026Q2", "CY2026Q3")}
same = diff = na = 0
for s in [s for s in S if s["stage"] in ("2", "4", "3~5", "선정")]:
    c, hit = int(s["cik"]), None
    if s["end"] != "2026-09-30":
        na += 1
        continue
    for t in U.REV:
        v = [T[t, p].get(c) for p in ("CY2025", "CY2025Q1", "CY2025Q2", "CY2025Q3", "CY2026Q1", "CY2026Q2", "CY2026Q3")]
        if None not in v and v[0][1] == "2025-12-31":
            a = v[0][0] - v[1][0] - v[2][0] - v[3][0] + v[4][0] + v[5][0] + v[6][0]
            hit = a if hit is None or abs(a - f(s["ttm"])) < abs(hit - f(s["ttm"])) else hit
    if hit is None:
        na += 1
    elif abs(hit / f(s["ttm"]) - 1) < .005:
        same += 1
    else:
        diff += 1
        print(f"      1년 합 차이: {s['ticker']} 계산 {f(s['ttm']) / 1e6:.1f} vs frames {hit / 1e6:.1f} 백만 달러 [{s['stage']}]")
ok("1년 매출 합이 frames 와 일치(0.5% 안)", diff <= .02 * (same + diff), f"일치 {same}, 차이 {diff}, 대조 불가 {na}")
# 라-2. 재무를 다시 고쳐 낸 회사: 4분기(연간 − 9개월)를 같은 때 나온 공시끼리 빼면 성장 통과가 바뀌는가(민감도 — 규칙은 그대로)
plain = U.quarters


def same_vintage(rows):
    d, q, by = U.dedupe(rows), plain(rows), {}
    for a, b in d:
        if a:
            by.setdefault(a, []).append(b)
    direct = {b for a, b in d if a and 75 <= U.days(a, b) <= 120}
    for a, es in by.items():
        es.sort()
        for e0, e1 in zip(es, es[1:]):
            if 75 <= U.days(e0, e1) <= 120 and e1 not in direct:
                first = d[(a, e1)][1]
                v1 = [r[2] for r in rows if (r[0], r[1], r[3]) == (a, e1, first)]
                v0 = [r[2] for r in sorted(rows, key=lambda r: r[3]) if (r[0], r[1]) == (a, e0) and r[3] <= first]
                if v0:
                    q[e1] = v1[-1] - v0[-1]
    return q


grow = lambda r: bool(r) and r["g1"] >= .25 and r["gq"] >= .20 and (r["g2"] or -1) >= .25  # noqa: E731
moved, flip = 0, []
for s in [s for s in S if s["stage"] in ("2", "4", "3~5", "선정")]:
    F = U.get_facts(m, int(s["cik"]), base)
    r0 = U.revenue(F, base)
    U.quarters = same_vintage
    r1 = U.revenue(F, base)
    U.quarters = plain
    moved += r1 is None or abs(r1["ttm"] / r0["ttm"] - 1) > .005
    if grow(r0) != grow(r1):
        flip.append(f"{s['ticker']}[{s['stage']}]")
print(f"      4분기 계산 민감도: 1년 합이 0.5% 넘게 달라지는 회사 {moved}, 성장 통과가 바뀌는 회사 {flip}")
# 마·바. 후보와 비교군: 분할, 주식 수
for x in D["candidates"] + D["controls"]:
    t, y = U.quote(m, net.submission(m, x["cik"]))
    if y["splits"]:
        print(f"      분할 있음: {x['ticker']} {y['splits']}")
    j = [round(b[1] / a[1], 2) for a, b in zip(y["bars"], y["bars"][1:]) if not .45 < b[1] / a[1] < 2.2]
    if j:
        print(f"      하루 2배 넘는 가격 변화: {x['ticker']} {j}")
for x in D["candidates"]:
    dei = sorted(U.dedupe(U.get_facts(m, x["cik"], base).get("dei", [])).items())
    d = [(k[1], v[0]) for k, v in dei if U.days(k[1], base) < 560]
    print(f"      주식 수 {x['ticker']}: " + " ".join(f"{e[2:7]}={v / 1e6:.1f}M" for e, v in d) + f" → {x['dil']}")
# 사. 표에서 규칙을 다시 적용
w = []
for s in S:
    if s["stage"] not in ("2", "4", "3~5", "선정"):
        continue
    g1, gq, g2 = f(s["g1"]), f(s["gq"]), f(s["g2"])
    s2 = g1 >= .25 and gq >= .20 and g2 is not None and g2 >= .25
    if s2 != (s["stage"] != "2") or not U.CAP[0] <= f(s["cap"]) <= U.CAP[1] or f(s["ttm"]) < U.MIN_REV:
        w.append(s["ticker"])
        continue
    if s["stage"] == "2":
        continue
    kill = (f(s["runway"]) is not None and f(s["runway"]) < 12) or (f(s["dil"]) is not None and f(s["dil"]) > .20)
    if kill != (s["stage"] == "4"):
        w.append(s["ticker"])
    if s["stage"] in ("3~5", "선정"):
        gm, op, o0, rw, dl, pp = (f(s[k]) for k in ("gm", "opm", "opm_prev", "runway", "dil", "price_pct"))
        c = [None if gm is None else gm >= (.7 if s["sic"] == "7372" else .5), None if None in (op, o0) else op > o0, None if op is None else g1 + op >= .4,
             None if rw is None else rw >= 24, None if dl is None else dl <= .05, None if pp is None else pp <= 2 / 3]
        elig = c.count(False) <= 1 and c.count(None) <= 2
        if elig != ("한도를 넘음" not in s["reason"]) or c.count(False) != len([z for z in s["fails"].split("|") if z]):
            w.append(s["ticker"])
ok("표에서 다시 판정해도 같은 결과", not w, ", ".join(w))
C = D["candidates"]
ok("후보 20개 이하·업종당 7개 이하·중복 없음", len(C) <= 20 and max(Counter(c["sic"][:2] for c in C).values()) <= 7 and len({c["cik"] for c in C}) == len(C), dict(Counter(c["branch"] for c in C)))
# 아. 비교군
one = {s["cik"]: s for s in S if s["stage"] in ("2", "4", "3~5", "선정")}
cap = {c["ticker"]: (c["cap"], c["sic"][:2]) for c in C}
e = [c["ticker"] for c in D["controls"] if str(c["cik"]) not in one or not .5 <= c["cap"] / cap[c["for"]][0] <= 2 or c["sic"][:2] != cap[c["for"]][1]]
ids = [c["cik"] for c in D["controls"]]
ok("비교군이 1단계 통과 집합·같은 업종·0.5~2배, 후보와 겹치지 않음", not e and len(set(ids)) == len(ids) and not set(ids) & {c["cik"] for c in C}, f"{len(ids)}개 {e or ''}")
sys.exit(f"실패 {bad}" if bad else 0)
