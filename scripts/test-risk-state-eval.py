#!/usr/bin/env python3
"""위험 상태 평가 코드 회귀 — 지어낸 자료만 쓴다.

실제 재무·원장·거래소·지수 자료를 열거나 git 으로 꺼내려 하면 감사 훅이 그 자리에서 죽인다(맨 끝에서 훅이 살아 있는지도 확인한다).
"""
import contextlib
import copy
import functools
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy-lab"))
REAL = ("krx-daily-ext", "index-kr", "fundamentals/a3", "risk-event-ledger/", "trial-log")
touched = []


def guard(event, args):
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        p = os.fsdecode(args[0]).replace("\\", "/")
        if "rse-fake-" not in p and any(k in p for k in REAL):
            touched.append(p); raise RuntimeError(f"실제 자료에 닿았다: {p}")
    if event == "subprocess.Popen" and "rse-fake-" not in str(args[1]):
        touched.append(str(args[1])); raise RuntimeError(f"허용하지 않은 실행: {args[1]}")


import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pyarrow.parquet  # noqa: E402,F401
import platform  # noqa: E402
platform.platform()                                                 # 윈도우 판 확인 결과를 미리 담아 둔다
import risk_state_eval as E  # noqa: E402
sys.addaudithook(guard)
n = 0


def ok(c, why):
    global n
    n += 1
    if not c:
        print("FAIL", why); sys.exit(1)


def stops(f, word):
    try:
        f()
    except E.Stop as e:
        return ok(word in str(e), f"멈춘 까닭이 다르다: {word} ≠ {e}")
    ok(False, f"멈추지 않았다: {word}")


THR = E.threshold(0)
FAST = 20_000                                                       # p 의 최솟값 1/20,001 < 문턱

# ── 1. 검정: 초기하 · 직접 섞기 · 정확 계산
CASES = {"보통": [(10, 3, 3), (8, 1, 1), (12, 0, 0), (0, 0, 0), (15, 6, 4), (20, 5, 5), (6, 2, 1)], "차이 없음": [(10, 4, 2), (9, 2, 1)],
         "신호가 낮음": [(10, 4, 1), (9, 3, 0)], "문턱 근처": [(30, 8, 8), (25, 5, 4), (30, 4, 4)], "사건 0": [(10, 0, 0), (5, 0, 0)], "모두 겹침": [(0, 0, 0)] * 3}
for name, L in CASES.items():
    ex, mc = E.p_exact(L), E.p_draws(L)
    se = float(ex * (1 - ex) / E.DRAWS) ** .5
    ok(abs(float(mc - ex)) <= 4 * se + 1e-6, f"{name}: 초기하 추출이 정확 계산과 4 표준오차 밖")
    g, R = np.random.default_rng(7), 100_000; T = np.zeros(R, np.int64)
    for m, ev, _ in L:                                              # 다른 구현: 이름표를 실제로 섞는다
        if m:
            lab = np.array([1] * ev + [0] * (2 * m - ev)); T += 2 * lab[np.argsort(g.random((R, 2 * m)), 1)[:, :m]].sum(1) - ev
    d = (T >= E.observed(L)).mean(); se2 = float(ex * (1 - ex) / R) ** .5
    ok(abs(d - float(ex)) <= 4 * se2 + 1e-9, f"{name}: 직접 섞기가 정확 계산과 4 표준오차 밖")
    ok(abs(d - float(mc)) <= 4 * (se ** 2 + se2 ** 2) ** .5 + 1e-6, f"{name}: 두 추출의 차이가 오차로 설명되지 않는다")
    print(f"  {name}: 정확 {float(ex):.6f} · 초기하 {float(mc):.6f} · 직접 섞기 {d:.6f}")
L = CASES["보통"]
ok(round(float(E.p_draws(L)), 6) == .003854 and E.p_draws(L) == E.p_draws(L), "사전등록에 적은 값(.003854)이 다시 나오지 않는다")
ok(E.p_exact([(1, 1, 1)]) == Fraction(1, 2) and E.p_exact([(2, 2, 2)]) == Fraction(1, 6) and E.p_exact([(1, 1, 1), (1, 1, 1)]) == Fraction(1, 4), "손으로 센 정확 p")
ok(E.p_exact(CASES["사건 0"]) == 1 == E.p_draws(CASES["사건 0"]), "사건이 없으면 p = 1 (같은 값도 센다)")
seed = E.SEED; E.SEED = 1; ok(E.p_draws(L) != Fraction(3854, 1_000_001), "씨앗을 바꿔도 같은 값이 나왔다")
stops(E.check_env, "확인값"); E.SEED = seed
E.check_env()
stops(lambda: E.check_env({**E.ENV, "numpy": "2.5.0"}), "실행 환경")
ok(E.threshold(1358) == Fraction(1, 13590) == E.threshold(1000) and E.threshold(2000) == Fraction(1, 20010), "문턱은 엄격한 쪽으로만 바뀐다")


_exact = functools.lru_cache(None)(E.p_exact); E.p_exact = lambda L: _exact(tuple(L))        # 같은 층을 여러 번 재므로 시험에서만 담아 둔다

# ── 2. 표로 직접 만든 비교 대상: 겹침 · 최소 사건 · 시나리오 · 판정
def table(rows):
    """rows: (코호트, 신호?, 비교군?, 구분, 개수). 한 층(KOSPI, 구간 0)에 넣는다."""
    out = [dict(cohort=y, ticker=f"{i:05d}0", market="KOSPI", m=0, size=0, sig=s, cmp=c, kind=k, start=f"{y}0601")
           for i, (y, s, c, k) in enumerate(r[:4] for r in rows for _ in range(r[4]))]
    return pd.DataFrame(out)


def even(sig, cmp, extra=(), K=200, both=0):  # noqa: A002
    """코호트마다 신호 사건 sig, 비교군 사건 cmp, 겹친 종목 both(사건 없음)."""
    r = []
    for y in E.COHORTS:
        r += [(y, True, False, "A", sig), (y, True, False, "", K - sig - both), (y, False, True, "A", cmp), (y, False, True, "", K - cmp - both), (y, True, True, "", both), (y, False, False, "", 5)]
    return table(r + list(extra))


an = lambda U: E.analyse(U, THR, FAST)
r = an(even(20, 4))
ok(r["판정"] == "탐색 통과" and not r["소표본"], "신호가 뚜렷이 높으면 통과")
ok(an(even(4, 20))["판정"] == "미통과" and an(even(4, 20))["시나리오"]["최악"]["p"] > .99, "신호가 낮으면 미통과 (단측)")
r = an(even(6, 6)); ok(r["판정"] == "미통과" and r["시나리오"]["확인만"]["차이"] == 0, "비율이 같으면 미통과")
r = an(even(6, 0)); ok(r["판정"] == "판정 불가" and r["시나리오"]["최악"]["배수"] == "계산 불가", "비교군 사건 0 → 판정 불가, 무한대로 바꾸지 않는다")
for k, want, small in ((0, "판정 불가", False), (4, "판정 불가", False), (5, "미통과", True), (9, "미통과", True), (10, "미통과", False)):
    y = 2018; r = an(table([(y, True, False, "A", k - k // 2), (y, False, True, "A", k // 2), (y, True, False, "", 50 - k + k // 2), (y, False, True, "", 50 - k // 2)]))
    ok((r["판정"], r["소표본"], r["두 무리의 확인 사건"]) == (want, small, k), f"확인 사건 {k}건의 처리")

base = even(20, 4)
for both in (0, 60, 200):                                            # 겹침 0% · 일부 · 100%
    U = even(0, 0, K=200, both=both); lab = (U.index % 7 == 0) & (U.sig | U.cmp)
    M = E.measure(U, lab, THR, FAST); L = E.layers(U, lab)
    ok(M["K"] == 1600 and all(m == 200 - both for m, _, _ in L), "겹친 종목은 분모에 남고 추출에서는 빠진다")
    o = U.sig & U.cmp
    M2 = E.measure(U, lab & ~o, THR, FAST)
    ok((M["차이"], M["p"]) == (M2["차이"], M2["p"]), "겹친 종목의 사건은 차이와 p 를 바꾸지 않는다")
    if both == 200:
        ok(M["차이"] == 0 and M["p"] == 1 and M["정확 p"] == 1 and M["신호 사건"] == M["비교군 사건"] > 0, "모두 겹치면 차이 0 · p 1")
bad = base.copy(); bad.loc[bad[bad.sig].index[0], "sig"] = False
stops(lambda: an(bad), "다르다")

# 시나리오: 문서 §7-1 의 예 (신호 20 · 비교군 10, 불확실 신호 2 · 비교군 15)
y = 2018
U = table([(y, True, False, "A", 20), (y, True, False, "C", 2), (y, True, False, "", 78), (y, False, True, "A", 10), (y, False, True, "C", 15), (y, False, True, "", 75)])
gap = {s: int(E.label(U, s)[U.sig].sum() - E.label(U, s)[U.cmp].sum()) for s in E.SCENARIOS}
ok(gap == {"최악": -5, "최선": 12, "확인만": 10, "확인+추정": 10, "모두 위험": -3}, f"문서 예와 다르다 {gap}")
U.loc[U.kind == "C", "kind"] = "B"; ok(int(E.label(U, "확인+추정")[U.sig].sum()) == 22 and int(E.label(U, "확인만").sum()) == 30, "추정(B)은 '확인+추정'에서만 사건")
r = an(even(20, 4, [(2018, True, False, "C", 100), (2018, False, True, "D", 100)])); ok(r["판정"] == "판정 불가", "최악 미통과 · 최선 통과 → 판정 불가")

# 관문의 경계 (반올림 없음)
g = lambda a, b, K=1000: E.measure(table([(2018, True, False, "A", a), (2018, True, False, "", K - a), (2018, False, True, "A", b), (2018, False, True, "", K - b)]), None or pd.Series([True] * a + [False] * (K - a) + [True] * b + [False] * (K - b)), THR, FAST)
ok(g(30, 20)["크기"] and not g(29, 20)["크기"] and not g(31, 21)["크기"] and not g(15, 6)["크기"] and g(16, 6)["크기"], "차이 1.0%p 와 1.5배의 경계")
ok(g(90, 61)["통계"] is False or g(90, 61)["크기"] is False, "크기나 통계가 모자라면 통과하지 않는다")
big = E.measure(even(30, 21, K=2000), E.label(even(30, 21, K=2000), "확인만"), Fraction(1, 5), FAST)
ok(big["통계"] and not big["크기"] and big["메모"] == "차이는 있으나 작다" and not big["통과"], "통계만 통과하면 미통과로 두고 메모")
one = E.measure(U1 := table([(2018, True, False, "A", 60), (2018, True, False, "", 140), (2018, False, True, "A", 10), (2018, False, True, "", 190)] + [x for y in E.COHORTS[1:] for x in ((y, True, False, "", 200), (y, False, True, "", 200))]), U1.kind == "A", THR, FAST)
ok(one["통계"] and one["크기"] and not one["한 해 의존 없음"] and not one["통과"], "한 해에만 몰리면 미통과")
six = lambda k: E.measure(T := table([x for i, y in enumerate(E.COHORTS) for x in ((y, True, False, "A", 20 if i < k else 4), (y, True, False, "", 180 if i < k else 196), (y, False, True, "A", 4), (y, False, True, "", 196))]), T.kind == "A", THR, FAST)["한 해 의존 없음"]
ok(six(6) and not six(5), "여덟 해 중 여섯 해 이상")

# 문서에 없는 경우는 멈춘다
U = table([(y, True, True, "C", 1), (y, True, False, "A", 3), (y, True, False, "", 6), (y, False, True, "A", 1), (y, False, True, "", 8)])
z = {s: E.measure(U, E.label(U, s), THR, FAST) for s in ("최악", "최선")}
ok([(z[s]["신호 사건"], z[s]["비교군 사건"], z[s]["배수"]) for s in z] == [(4, 2, 2.0), (3, 1, 3.0)] and z["최악"]["차이"] == z["최선"]["차이"] and z["최악"]["p"] == z["최선"]["p"], "보충: 양쪽에 다 든 불확실은 최악에서 사건, 최선에서 사건 아님")
r = an(even(60, 40, [(2018, True, True, "C", 1)])); ok(r["시나리오"]["최악"]["크기"] is False and r["시나리오"]["최선"]["크기"] is True and r["판정"] == "판정 불가", "보충: 배수 1.5 경계에서 최악과 최선이 갈리면 판정 불가")
real = E.measure
E.measure = lambda U, lab, thr, draws: {**real(U, lab, thr, draws), "통과": bool(lab.sum() != (U.kind == "A").sum())}
stops(lambda: an(even(20, 4, [(2018, False, True, "C", 1), (2018, True, False, "", 1)])), "판정표에 없는 조합"); E.measure = real

P_, X_, Q_ = "탐색 통과", "미통과", "판정 불가"
ok([E.final(a, b) for a, b in ((P_, P_), (X_, X_), (P_, X_), (X_, P_), (P_, Q_), (Q_, Q_))] ==
   [(P_, ""), (X_, ""), (Q_, "규정에 의존"), (Q_, ""), (Q_, "규정에 의존"), (Q_, "")], "두 분석을 합친 판정표")

U = even(3, 1); hit = U[(U.kind == "A") & U.sig].index[:8]
for i, (t, s) in zip(hit, sorted(E.RULE8)):
    U.loc[i, ["ticker", "start"]] = [t, s]
V, k = E.drop_rule8(U)
ok(k == 8 and len(V) == len(U) and (V[["sig", "cmp", "ticker"]] == U[["sig", "cmp", "ticker"]]).all().all() and (U.kind == "A").sum() - (V.kind == "A").sum() == 8, "8건은 라벨만 빠지고 종목과 분모는 그대로")
W = table([(2018, True, False, "A", 1), (2020, True, False, "A", 1), (2021, False, True, "A", 1), (2022, True, False, "C", 1)]); W["ticker"] = ["000010", "000010", "000020", "000010"]
ok(list(E.first_only(W)) == [True, False, True, False], "회사당 가장 이른 코호트의 확인 사건만")

# ── 3. 입력 오류는 고치지 않고 멈춘다
row = dict(BAS_DD="20200102", ISU_CD="000010", ISU_NM="가", FLUC_RT=1.0, ACC_TRDVAL=10, MKTCAP=10, market="KOSPI")
K = lambda **k: pd.DataFrame([{**row, **k}])
E.check_krx(K(), "2020-01")
for d, w in ((pd.concat([K(), K()]), "중복 행"), (K(FLUC_RT=np.nan), "누락값"), (K(BAS_DD="20200231"), "잘못된 날짜"), (K(BAS_DD="20200203"), "잘못된 날짜"), (K(ISU_CD="10"), "종목코드"), (K(market="KONEX"), "모르는 시장"), (K(ACC_TRDVAL=-1), "범위")):
    stops(lambda: E.check_krx(d, "2020-01"), w)
fr = dict(ticker="000010", fiscalYear=2017, availableFrom="2018-03-30", opProfit=-1, sicCode="26")
for x, w in (([fr, fr], "겹친 행"), ([{**fr, "availableFrom": "2018-13-01"}], "공시일"), ([{**fr, "availableFrom": None}], "공시일"), ([{**fr, "opProfit": "-1"}], "영업이익"), ([{**fr, "opProfit": float("nan")}], "영업이익")):
    stops(lambda: E.check_fin(x), w)
lr = dict(type="halt", ticker="000010", start="2020-01-02", end=None, days=30, cause="risk", status="confirmed", eventClass="risk", market="main")
for x, w in (([lr, lr], "중복 행"), ([{**lr, "start": "2020-02-30"}], "날짜"), ([{**lr, "type": "x"}], "유형"), ([{**lr, "eventClass": "x"}], "분류")):
    stops(lambda: E.check_ledger(x), w)

# 원장 행의 구분 (§4-2)
for ch, want in ((dict(), "A"), (dict(status="confirmed-doc"), "A"), (dict(status="estimated"), "?"), (dict(days=19), "?"), (dict(market="outside"), "O"),
                 (dict(eventClass="unresolved", status="inferred"), "B"), (dict(eventClass="unresolved", status="inferred", cause="none"), "?"), (dict(eventClass="unresolved", status="check", cause="none"), "C"),
                 (dict(eventClass="unresolved", status="estimated"), "?"), (dict(type="delist", eventClass="unresolved", cause="UNKNOWN", status="check"), "C"), (dict(type="delist", eventClass="unresolved", cause="LIQUIDATION", status="confirmed-doc"), "C"),
                 (dict(eventClass="listing-rule", status="check"), "L"), (dict(type="delist", eventClass="voluntary-or-merger", cause="MERGED"), "M"), (dict(eventClass="technical", cause="tech"), None), (dict(eventClass="not-event", status="merged"), None)):
    ok(E.kind({**lr, **ch}) == want, f"원장 구분 {ch} → {want}")

# ── 4. 지어낸 시장 전체: 모집단 → 층 → 비교군 → 사건 → 평가
CAL = [d.strftime("%Y%m%d") for i in range(3080) if (d := date(2018, 1, 1) + timedelta(i)).weekday() < 5 and d <= date(2026, 5, 29)]
POS = {d: i for i, d in enumerate(CAL)}; ND = len(CAL)
iso = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:]}"
g = np.random.default_rng(3); NORMAL = [f"{i:05d}0" for i in range(1, 61)]            # 60종목: 앞 30 코스피, 뒤 30 코스닥
stock = {}
for i, t in enumerate(NORMAL):
    stock[t] = dict(name=f"가상{i}", market=E.MARKETS[i // 30], cap=1000 + i, amp=1 + i % 30 * .1, value=np.full(ND, 5e8), first=0, last=ND, sic="26", loss=i % 10 == 0)
r8 = sorted(E.RULE8)
for i, (t, s) in enumerate(r8):
    stock[t] = dict(stock[NORMAL[0]], name=f"규정{i}", market="KOSDAQ", cap=5000 + i, amp=.5, value=np.full(ND, 5e8), loss=True)
    a = POS[s]; stock[t]["value"][a:a + 40] = 0
special = {"100010": dict(name="가상스팩1호"), "100020": dict(sic="64110"), "100030": dict(sic="64992"), "100040": dict(sic="64992", name="KB금융"), "100050": dict(small=True), "100060": dict(nofin=True),
           "100070": dict(thin=True), "100080": dict(halted=True), "100090": dict(late=True), "100105": dict(), "100110": dict(sic=None), "100120": dict(miss=True)}
for t, c in special.items():
    stock[t] = {**stock[NORMAL[5]], "name": f"특수{t}", "value": np.full(ND, 5e8), "loss": False, "cap": 9000, "amp": .1, **c}
B18, B19 = "20180416", "20190416"
b = POS[B18]
stock["100050"]["value"][:] = 9.9e7; stock["100070"]["value"][b - 59:b - 48] = 0; stock["100080"]["value"][b] = 0; stock["100120"]["first"] = b - 10
ledger = [dict(type="halt", ticker=t, start=iso(s), end=iso(CAL[POS[s] + 39]), days=40, cause="risk", status="confirmed-doc", eventClass="risk", market="main") for t, s in r8]


def halt(t, s, k=30, rec=None, **c):
    stock[t]["value"][POS[s]:POS[s] + k] = 0
    if rec is not False:
        ledger.append({**dict(type="halt", ticker=t, start=iso(s), end=iso(CAL[POS[s] + k - 1]), days=k, cause="risk", status="confirmed", eventClass="risk", market="main"), **c})


halt(NORMAL[1], "20180417"); halt(NORMAL[2], B19); halt(NORMAL[3], "20190417")                       # 첫날 · 마지막 날(포함) · 다음 코호트
halt(NORMAL[4], "20210601", status="check", cause="none", eventClass="unresolved")                  # C
halt(NORMAL[6], "20210601", status="inferred", eventClass="unresolved")                             # B
halt(NORMAL[7], "20210601", rec=False)                                                               # D
halt(NORMAL[8], "20210601", cause="tech", status="confirmed", eventClass="technical")               # 기술적 정지는 사건도 D 도 아님
halt(NORMAL[9], "20210601", 19, rec=False)                                                           # 19거래일은 사건 아님
stock[NORMAL[11]]["last"] = POS["20220701"]                                                         # 기록 없이 사라짐 → C
stock[NORMAL[12]]["last"] = POS["20220701"]; ledger.append(dict(type="delist", ticker=NORMAL[12], start="2022-07-01", cause="MERGED", status="confirmed-doc", eventClass="voluntary-or-merger", market="main"))
halt(NORMAL[13], "20230601"); ledger.append(dict(type="delist", ticker=NORMAL[13], start="2023-12-01", cause="LIQUIDATION", status="confirmed-doc", eventClass="risk", market="main"))   # 정지 뒤 폐지 = 하나
halt(NORMAL[14], "20230601", status="check", cause="none", eventClass="unresolved"); halt(NORMAL[14], "20231002")        # C 와 A 가 겹치면 A
halt(NORMAL[15], "20230601", cause="listing", status="check", eventClass="listing-rule")            # 주식분산: 어느 쪽도 아님


def krx():
    out = []
    for t, s in stock.items():
        i = np.arange(s["first"], s["last"]); sign = np.where(i % 2, 1, -1)
        out.append(pd.DataFrame(dict(BAS_DD=np.array(CAL)[i], ISU_CD=t, ISU_NM=s["name"], FLUC_RT=np.where(s["value"][i] > 0, sign * s["amp"], 77.7), ACC_TRDVAL=s["value"][i], MKTCAP=float(s["cap"]), market=s["market"])))
    return pd.concat(out, ignore_index=True)


def fins():
    return [dict(ticker=t, fiscalYear=y, availableFrom="2018-04-17" if s.get("late") and y == 2017 else f"{y + 1}-03-31", opProfit=-1.0 if s["loss"] else 1.0, sicCode=s["sic"])
            for t, s in stock.items() if not s.get("nofin") for y in range(2015, 2026)]


IDX = {m: pd.Series(np.linspace(100, 200, ND), index=CAL).drop(["20220103", "20190416"]) for m in E.MARKETS}
D = dict(krx=E.check_krx(krx()), fin=E.check_fin(fins()), ledger=E.check_ledger(ledger), index=IDX)
P, pop, ev, side = E.build(D)
p18 = pop[pop.cohort == 2018].set_index("ticker")
ok(P.window(2018) == (B18, B19, B19) and P.window(2022)[:2] == ("20220418", "20230418"), "기준일과 관찰 끝")
ok(set(special) & set(p18.index) == {"100030", "100060", "100070", "100090", "100110"}, "스팩·금융·금융지주·거래대금 미달·기준일 정지·우선주·20일 미만은 모집단이 아니고 일반 지주회사는 들어간다")
ok(p18.loc["100070", "n"] == 49 and not p18.loc["100070", "use"] and p18.loc["100070", "fin"], "유효 거래일 49일은 자료 부족")
ok(not p18.loc["100060", "fin"] and not p18.loc["100090", "fin"] and pop[(pop.cohort == 2019) & (pop.ticker == "100090")].fin.all(), "기준일 뒤에 나온 재무는 그해에 쓰지 않는다")
stock["100070"]["value"][b - 59] = 5e8; ok(E.cohort(E.Prices(krx()), *E.fin_index(D["fin"]), 2018).set_index("ticker").loc["100070", "use"], "50일이면 포함"); stock["100070"]["value"][b - 59] = 0
ok(abs(p18.loc[NORMAL[9], "vol"] - pd.Series([1.9, -1.9] * 30).std()) < 1e-9, "변동성은 n − 1 표준편차")
pr = {("X", 2017): ("20180416", -1), ("X", 2016): ("20170331", -1), ("X", 2015): ("20160331", -1)}
ok(E.losses(pr, "X", 2018, B18) is True and E.losses({**pr, ("X", 2016): ("20170331", 0)}, "X", 2018, B18) is False and E.losses({**pr, ("X", 2016): ("20170331", None)}, "X", 2018, B18) is None and E.losses(pr, "X", 2018, "20180413") is None, "3년 모두 0 미만 · 0 은 적자 아님 · 모르면 None · 기준일과 같은 날은 안다")

# 보충 2: 스팩 이름이던 날은 쓰지 않는다
def spac(t, d0, d1):
    k = D["krx"].copy(); k.loc[(k.ISU_CD == t) & k.BAS_DD.between(d0, d1), "ISU_NM"] = "옛스팩"; return E.cohort(E.Prices(k), *E.fin_index(D["fin"]), 2018)


T20 = NORMAL[20]; row = lambda *a: (lambda d: d[d.ticker == T20])(spac(T20, *a))
ok(row(CAL[b - 19], CAL[b - 19]).empty and row(CAL[0], B18).empty and len(row(CAL[b - 20], CAL[b - 20])) == 1, "직전 20거래일 안에 스팩 이름이던 날이 있으면 모집단이 아니다")
r1, r2, r3 = row(CAL[b - 59], CAL[b - 50]).iloc[0], row(CAL[b - 59], CAL[b - 49]).iloc[0], row(CAL[0], CAL[b - 60]).iloc[0]
ok((r1.n, bool(r1.use), r2.n, bool(r2.use), r3.n) == (50, True, 49, False, 60), "변동성의 유효 거래일에서도 빠진다: 50일이면 비교 대상, 49일이면 아니다")

A = E.assign(pop)
ok(A.groupby(["cohort", "m", "size"]).ngroups == 48, "48개 층")
z = A[(A.cohort == 2018) & (A.market == "KOSPI")].sort_values("cap"); N = len(z)
ok(list(z["size"]) == [3 * i // N for i in range(N)], "시가총액 작은 순서로 ⌊3r ÷ n⌋")
for _, h in A.groupby(["cohort", "m", "size"]):
    want = set(h.sort_values(["vol", "ticker"], ascending=[False, True]).ticker[:h.sig.sum()])
    ok(set(h[h.cmp].ticker) == want and h.cmp.sum() == h.sig.sum(), "비교군 = 층 전체(신호 포함)에서 변동성 큰 순서로 신호 수만큼")
q = pd.DataFrame(dict(cohort=2018, ticker=["000030", "000010", "000020"], market="KOSPI", cap=1.0, fin=True, loss3=[True, False, False], n=60, vol=1.0, use=True))
ok(list(E.assign(q)["ticker"]) == ["000010", "000020", "000030"] and list(E.assign(q)["size"]) == [0, 1, 2], "시가총액이 같으면 종목코드 순")
q2 = pd.concat([q.assign(cap=1.0 + 10 * i, ticker=[f"{i}{j}" for j in ("c", "a", "b")]) for i in range(3)]); tie = E.assign(q2.assign(loss3=[t[1] == "c" for t in q2.ticker]))
ok(set(tie[tie.cmp].ticker) == {"0a", "1a", "2a"}, "변동성이 같으면 종목코드 순")

e = lambda y, i: ev.get((y, NORMAL[i] if isinstance(i, int) else i))
ok(e(2018, 1) == ("A", "20180417") and e(2018, 2) == ("A", B19) and e(2019, 2) is None and e(2018, 3) is None and e(2019, 3) == ("A", "20190417"), "관찰 기간의 양 끝")
ok([e(2021, i) for i in (4, 6, 7, 8, 9)] == [("C", "20210601"), ("B", "20210601"), ("D", "20210601"), None, None], "B · C · D · 기술적 정지 · 19거래일")
ok(e(2022, 11)[0] == "C" and e(2022, 12) is None and side[2022]["M"] == 1, "기록 없이 사라지면 C, 합병은 사건 아님")
ok(e(2023, 13) == ("A", "20230601") and sum(t == NORMAL[13] for _, t in ev) == 1 and e(2023, 14) == ("A", "20231002") and e(2023, 15) is None and side[2023]["L"] == 1, "정지 뒤 폐지는 하나 · A 가 먼저 · 주식분산은 따로")

cnt = E.counts(pop, ev, side)
# 손으로 센 값. 변동성 부족 8 = 2018년 49일짜리 1 + 40일 정지가 기준일 직전 60일에 걸린 규정 종목 2020년 6 · 2021년 1
ok(list(cnt["확인 사건"].values()) == [2, 7, 1, 1, 0, 2, 0, 0] and list(cnt["불확실"].values()) == [0, 0, 0, 3, 1, 0, 0, 0], "코호트별 사건 수")
ok((cnt["합"]["변동성 부족"], cnt["합"]["변동성 부족 중 신호"], cnt["합"]["층"], cnt["합"]["사건 회사"]) == (8, 7, 48, 13), "따로 센 수")
E.compare(cnt, cnt); w = copy.deepcopy(cnt); w["합"]["신호"] += 1; stops(lambda: E.compare(cnt, w), "문서와 다르다"); stops(lambda: E.compare(cnt), "문서와 다르다")
bad = {**ev, (2018, NORMAL[20]): ("?", "20180601")}; stops(lambda: E.counts(pop, bad, side), "문서에 없는 원장 상태")
s2 = {**side, 2018: {**side[2018], "O": {NORMAL[20]}}}; stops(lambda: E.counts(pop, ev, s2), "두 시장 밖")
lost = {k: v for k, v in ev.items() if k[1] != r8[0][0]}; stops(lambda: E.counts(pop, lost, side), "8건")

R1 = E.evaluate(D, (P, pop, ev, side), cnt, 1358, FAST); R2 = E.evaluate(D, (P, pop, ev, side), cnt, 1358, FAST)
ok(json.dumps(R1, ensure_ascii=False) == json.dumps(R2, ensure_ascii=False), "두 번 돌리면 같은 결과")
ok(len(R1["겹침"]["층별"]) == 48 and set(R1["8건을 사건으로 둠"]["시나리오"]) == set(E.SCENARIOS) and R1["8건을 사건으로 둠"]["두 무리의 확인 사건"] - R1["8건의 라벨만 뺌"]["두 무리의 확인 사건"] == 8, "결과에 48개 층 겹침 · 다섯 시나리오 · 8건 차이")
ok("통과" not in R1["회사당 첫 사건(기록)"]["8건을 둠"] and "절대" not in json.dumps(R1, ensure_ascii=False), "첫 사건 분석은 통과 여부를 내지 않는다")

# 2차 사건: 끝점 한 번, 거래대금 0 인 날은 0, 지수 빈 날은 직전 값
mini = pd.concat([pd.DataFrame(dict(BAS_DD=CAL, ISU_CD=t, ISU_NM="가", FLUC_RT=0.0, ACC_TRDVAL=5.0, MKTCAP=1.0, market="KOSPI")) for t in ("000010", "000020", "000030", "000040")])
flat = {"KOSPI": pd.Series(100.0, index=CAL)}


def fall(t, d, pct, value=5.0):
    mini.loc[(mini.ISU_CD == t) & (mini.BAS_DD == d), ["FLUC_RT", "ACC_TRDVAL"]] = [pct, value]


fall("000010", "20180601", -50.0); fall("000020", "20180601", -60.0); fall("000020", "20180801", 50.0); fall("000030", "20180601", -60.0, 0.0); fall("000040", B18, -60.0)
MP = E.Prices(mini); f2 = lambda t, idx=flat: E.second_event(MP, idx, t, "KOSPI", 2018)
ok([f2(t)[0] for t in ("000010", "000020", "000030", "000040")] == [True, False, False, False], "−50% 포함 · 끝점만 · 정지일 0 · 기준일 당일은 안 센다")
up = {"KOSPI": pd.Series([100.0 if d <= B18 else 130.0 for d in CAL], index=CAL).drop(B19)}
ok(f2("000020", up)[0] is True, "시장 대비로 잰다 (.6 ÷ 1.3) · 지수 빈 날은 직전 값")
MP = E.Prices(mini[~((mini.ISU_CD == "000010") & (mini.BAS_DD > "20180701"))]); ok(f2("000010") == (True, True), "폐지되면 마지막 거래일까지")
use = pd.DataFrame(dict(cohort=2018, ticker=["000010"], market="KOSPI", use=True)); E.check_endpoint(MP, flat, use)
m2 = mini[~((mini.ISU_CD == "000010") & (mini.BAS_DD > "20181001"))].copy(); m2.loc[(m2.ISU_CD == "000010") & (m2.BAS_DD > "20180701"), "ACC_TRDVAL"] = 0
drop = {"KOSPI": pd.Series([100.0 if d <= "20180801" else 90.0 for d in CAL], index=CAL)}; E.check_endpoint(E.Prices(m2), flat, use)
stops(lambda: E.check_endpoint(E.Prices(m2), drop, use), "끝점의 두 읽기")

# ── 5. 파일로 끝까지: 해시 · git tree · 한 번만 실행
tmp = Path(tempfile.mkdtemp(prefix="rse-fake-"))
try:
    git = lambda *x: subprocess.run(["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *x], capture_output=True, text=True, check=True).stdout.strip()
    put = lambda rel, b: ((tmp / rel).parent.mkdir(parents=True, exist_ok=True), (tmp / rel).write_bytes(b), (rel, hashlib.sha256(b).hexdigest()))[2]
    lines = lambda rows: "\n".join(json.dumps(x, ensure_ascii=False) for x in rows).encode()
    pins = {"doc": put(E.PINS["doc"][0], b"doc"), "ledger": put(E.PINS["ledger"][0], lines(ledger)),
            "supplement": put(E.PINS["supplement"][0], b"sup"), "adjudication": put(E.PINS["adjudication"][0], lines([dict(ticker=t, eventDate=iso(s), cause="연속 영업손실", verdict="risk") for t, s in r8]))}
    MS = E.MONTHS[:5] + ["2020-02"]; full = D["krx"]; full = full[(full.BAS_DD.str[:4] + "-" + full.BAS_DD.str[4:6]).isin(MS)]; hs = []   # 여섯 달만 파일로 쓴다
    for m, d in full.groupby(full.BAS_DD.str[:4] + "-" + full.BAS_DD.str[4:6]):
        f = E.RL + f"data/krx-daily-ext/{m}.parquet"; (tmp / f).parent.mkdir(parents=True, exist_ok=True); d.to_parquet(tmp / f); hs.append(f"{hashlib.sha256((tmp / f).read_bytes()).hexdigest()}  {m}.parquet")
    pins["krxList"] = put(E.PINS["krxList"][0], ("\n".join(hs) + "\n").encode())
    for m in E.MARKETS:
        f = tmp / E.PINS[m][0]; f.parent.mkdir(parents=True, exist_ok=True); pd.DataFrame(dict(date=[iso(x) for x in IDX[m].index], close=IDX[m].to_numpy())).to_parquet(f); pins[m] = (E.PINS[m][0], hashlib.sha256(f.read_bytes()).hexdigest())
    for y in range(2015, 2026):
        put(f"a3/{y}.jsonl.gz", gzip.compress(lines([r for r in D["fin"] if r["fiscalYear"] == y])))
    git("init", "-q"); git("add", "a3"); git("commit", "-q", "-m", "x"); pins["a3tree"] = git("rev-parse", "HEAD:a3")
    LD = E.load(tmp, tmp, pins, MS); key = ["BAS_DD", "ISU_CD"]
    ok(LD["krx"].sort_values(key, ignore_index=True)[list(full)].equals(full.sort_values(key, ignore_index=True)) and LD["ledger"] == ledger and all(LD["index"][m].equals(IDX[m]) for m in E.MARKETS)
       and sorted(map(str, LD["fin"])) == sorted(map(str, D["fin"])), "파일에서 읽은 입력이 원래 자료와 같다")
    stops(lambda: E.load(tmp, tmp, pins, ["2019-01"]), "해시 목록에 없는 달")
    for k in ("doc", "supplement", "ledger", "adjudication", "krxList", "KOSPI"):
        stops(lambda: E.load(tmp, tmp, {**pins, k: (pins[k][0], "0" * 64)}, ["2020-02"]), "해시가 다르다")
    stops(lambda: E.load(tmp, tmp, {**pins, "a3tree": "0" * 40}, ["2020-02"]), "tree")
    f = tmp / E.RL / "data/krx-daily-ext/2020-02.parquet"; keep = f.read_bytes(); f.write_bytes(keep + b"x"); stops(lambda: E.load(tmp, tmp, pins, ["2020-02"]), "해시가 다르다")
    f.unlink(); stops(lambda: E.load(tmp, tmp, pins, ["2020-02"]), "입력이 없다"); f.write_bytes(keep)
    # main: 커밋된 코드로만, 한 번만, 멈추면 까닭만 남긴다 (계산은 가짜로 바꿔 순서만 본다)
    import types
    sys.modules["trials"] = types.SimpleNamespace(count=lambda k: 1358)
    old = {k: getattr(E, k) for k in ("HERE", "load", "build", "counts", "compare", "check_endpoint", "evaluate")}
    E.HERE = tmp / "research/strategy-lab"; E.load = lambda *a: {"index": 0}; E.check_endpoint = lambda *a: None; E.build = lambda D: (0, 0, 0, 0); E.counts = lambda *a: {}; E.compare = lambda c: None
    E.evaluate = lambda *a: {"판정": "가짜", "판정 메모": ""}
    out = tmp / "out/result.json"; sys.argv = ["x", "evaluate", "--data-root", str(tmp), "--out", str(out)]
    for f in ("risk_state_eval.py", "reconcile_risk_event_ledger.py"):
        put(E.RL + f, b"x")
    stops(E.main, "커밋돼 있지 않다"); ok(not out.exists(), "커밋 전에는 결과 파일을 만들지 않는다")
    git("add", E.RL + "risk_state_eval.py", E.RL + "reconcile_risk_event_ledger.py"); git("commit", "-q", "-m", "y")
    put(E.RL + "risk_state_eval.py", b"y"); stops(E.main, "커밋돼 있지 않다"); put(E.RL + "risk_state_eval.py", b"x")

    def boom(*a):
        raise E.Stop("다르다")
    E.compare = boom; stops(E.main, "다르다"); ok(not out.exists(), "수가 다르면 결과 파일을 열기 전에 멈춘다"); E.compare = lambda c: None
    with contextlib.redirect_stdout(None):
        E.main()
    done = json.loads(out.read_text(encoding="utf-8"))
    ok(done["판정"] == "가짜" and done["코드 커밋"] == git("rev-parse", "HEAD") and done["환경"]["numpy"] == "2.5.1", "커밋 · 환경을 함께 적는다")
    stops(E.main, "이미 실행했다"); ok(json.loads(out.read_text(encoding="utf-8")) == done, "두 번째 실행은 결과를 건드리지 않는다")
    sys.argv[-1] = str(tmp / "out/stop.json"); E.evaluate = boom; stops(E.main, "다르다")
    ok(set(json.loads((tmp / "out/stop.json").read_text(encoding="utf-8"))) == {"사전등록 커밋", "코드 커밋", "환경", "입력", "멈춤"}, "중간에 멈추면 까닭만 남긴다")
    for k, v in old.items():
        setattr(E, k, v)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ── 6. 실제 자료에 닿지 않았는가
ok(not touched, f"실제 자료에 닿았다: {touched}")
try:
    open(ROOT / E.PINS["ledger"][0]); alive = False
except RuntimeError:
    alive = True
ok(alive, "감사 훅이 죽어 있다 — 위 확인은 뜻이 없다")
print(f"test-risk-state-eval: {n}건 통과 · 실제 자료 접근 0")
