"""유니콘·텐배거·가치 가상 장부 9개(PB-1.0) — 주문 없음, 기록 전용. 사용자 GO 2026-12-26.

  python scripts/picks_paper.py            # 장부 갱신 → research/company-reports/picks/paper.json
  python scripts/picks_paper.py judge      # 12개월 뒤 한 번. 그 전에는 닫힌 달 수만 낸다
  python scripts/picks_paper.py --selftest

규칙(결과를 보고 고치지 않는다 — research/strategy-lab/findings/picks-paper-forward-preregistration-2026-12.md):
  장부   갈래 3개 × {Claude 5, Gemini 5, 규칙 후보 25 전체}, 각 1,000만 원, 2027-01 첫 거래일 시작
  교체   매월 첫 거래일 시가. 종목 = 그날 전에 나온 가장 최근 선택. 같은 금액씩, 한 달 보유
  비용   사고판 금액의 11.77bp(왕복 23.54bp, 시가 단일가). 배당은 뺀다(지수도 같다)
  손절   손절 = 산 값 − 3×ATR14, 목표 = 산 값 + 1.5×손절폭(autotrader/stockcard.py 와 같은 값). 본 장부는 쓰지 않고,
         '손절·목표 적용' 값을 따로 계산해 나란히 둔다. 같은 날 둘 다 닿으면 손절로 본다. 판 돈은 다음 교체까지 현금
수익은 매번 새로 받은 수정주가의 비율로 잰다(액면분할에 안 깨진다). 닫힌 달은 다시 계산하지 않는다.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import picks  # noqa: E402

_s = importlib.util.spec_from_file_location("trade_levels", Path(__file__).resolve().parent / "build-trade-levels.py")
_tl = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_tl)

OUT = picks.PICKS / "paper.json"
START, CAPITAL, COST = "2027-01", 10_000_000, 0.001177
STOP_ATR, REWARD = 3.0, 1.5
WHO = ("claude", "gemini", "rule")
JUDGE_MONTHS, JUDGE_T = 12, 2.593                     # 양측 5% 를 두 모델로 나눈 t(자유도 11)


def bars_of(kind, code, since, now):
    """[(YYYY-MM-DD, 시, 고, 저, 종)]. 시가 0(거래정지)인 날은 뺀다. 장이 안 끝난 오늘은 뺀다."""
    raw = picks.get(f"https://api.stock.naver.com/chart/domestic/{kind}/{code}/day?startDateTime={since.replace('-', '')}0000"
                    f"&endDateTime={now:%Y%m%d}2359")
    out = [(f"{b['localDate'][:4]}-{b['localDate'][4:6]}-{b['localDate'][6:]}", b["openPrice"], b["highPrice"], b["lowPrice"], b["closePrice"])
           for b in raw if b["openPrice"]]
    return [b for b in out if b[0] < f"{now:%Y-%m-%d}" or now.strftime("%H%M") >= "1540"]


def levels(bars, base):
    """(손절, 목표) — ATR 을 모르거나 손절이 0 이하면 (None, None)."""
    atr = _tl.atr_wilder([b[2] for b in bars], [b[3] for b in bars], [b[4] for b in bars], 14)
    if not atr or base - STOP_ATR * atr <= 0:
        return None, None
    return base - STOP_ATR * atr, base + REWARD * STOP_ATR * atr


def select(before, who, cat):
    """→ (선택일, [코드], {코드: 이름}) — before 보다 앞선 가장 최근 선택."""
    for d in sorted((p for p in picks.PICKS.glob("20*") if p.name < before), reverse=True):
        f = d / ("pool.json" if who == "rule" else f"{who}.json")
        if not f.exists() or not (d / "pool.json").exists():
            continue
        pool = json.loads((d / "pool.json").read_text(encoding="utf-8"))
        codes = pool["pools"].get(cat, []) if who == "rule" else picks.clean(json.loads(f.read_text(encoding="utf-8")), pool["pools"])[cat]
        if codes:
            return d.name, codes, pool["names"]
    return None, [], {}


def leg_path(leg, bars, entry, days):
    """산 날 시가 = 1. → ([보유 비율], [손절·목표 적용 비율], 닿은 날과 이유). 자료가 없는 날은 마지막 값을 잇는다."""
    by = {b[0]: b for b in bars}
    if not leg["filled"] or entry not in by:           # 못 산 종목은 현금, 상장폐지로 자료가 사라지면 마지막 값
        r = leg.get("r", 1.0)
        return [r] * len(days), [leg.get("rx", r)] * len(days), leg.get("hit")
    o0, r, out, outx, hit, rx = by[entry][1], 1.0, [], [], None, None
    for d in days:
        b = by.get(d)
        if b:
            r = b[4] / o0
            if rx is None and leg["stopR"]:
                if b[3] / o0 <= leg["stopR"]:
                    rx, hit = min(b[1] / o0, leg["stopR"]) * (1 - COST), [d, "손절"]
                elif b[2] / o0 >= leg["targetR"]:
                    rx, hit = max(b[1] / o0, leg["targetR"]) * (1 - COST), [d, "목표"]
        out.append(r)
        outx.append(r if rx is None else rx)
    return out, outx, hit


def traded(new, old):
    return sum(abs(new.get(c, 0) - old.get(c, 0)) for c in set(new) | set(old))


def open_month(state, entry, bars, chosen):
    """새 달을 연다. 앞 달이 있으면 entry 시가로 닫는다."""
    prev = state["months"][-1] if state["months"] else None
    if prev:
        close_month(prev, entry, bars)
    m = {"month": entry[:7], "entry": entry, "books": {}, "bench": {k: {"start": prev["bench"][k]["end"] if prev else 1.0} for k in ("KOSPI", "KOSDAQ")}}
    for key, (sig, codes, names) in chosen.items():
        legs = []
        for c in codes:
            b = bars[c]
            o = next((x[1] for x in b if x[0] == entry), None)
            st, tg = levels([x for x in b if x[0] < entry], o) if o else (None, None)
            legs.append({"code": c, "name": names.get(c, c), "filled": bool(o), "px": o, "stopR": st and st / o, "targetR": tg and tg / o})
        old = prev["books"][key] if prev else {"end": 1.0, "endX": 1.0, "w": {}, "wX": {}}
        w = {l["code"]: 1 / len(legs) for l in legs if l["filled"]}
        m["books"][key] = {"signal": sig, "legs": legs, "start": old["end"], "startX": old["endX"],
                           "net": old["end"] * (1 - COST * traded(w, old["w"])), "netX": old["endX"] * (1 - COST * traded(w, old["wX"]))}
    state["months"].append(m)


def mark(m, bars, days):
    """열린 달을 days(산 날부터 마지막 거래일)까지 다시 잰다."""
    m["days"] = days
    for b in m["books"].values():
        paths = [leg_path(l, bars[l["code"]], m["entry"], days) for l in b["legs"]]
        for l, (r, rx, hit) in zip(b["legs"], paths):
            l.update(r=round(r[-1], 6), rx=round(rx[-1], 6), hit=hit)
        n = len(paths)
        b["nav"] = [round(b["net"] * sum(p[0][i] for p in paths) / n, 6) for i in range(len(days))]
        b["navX"] = [round(b["netX"] * sum(p[1][i] for p in paths) / n, 6) for i in range(len(days))]
    for k, v in m["bench"].items():
        by = {x[0]: x for x in bars[k]}
        v["nav"] = [round(v["start"] * by[d][4] / by[m["entry"]][1], 6) for d in days]


def close_month(m, exit_day, bars):
    """앞 달을 다음 교체일 시가로 닫고 고정한다."""
    days = [x[0] for x in bars["KOSPI"] if m["entry"] <= x[0] < exit_day]
    mark(m, bars, days)
    for b in m["books"].values():
        val = {}
        for l in b["legs"]:
            by = {x[0]: x for x in bars[l["code"]]}
            r = by[exit_day][1] / by[m["entry"]][1] if l["filled"] and exit_day in by and m["entry"] in by else l["r"]
            l["stuck"] = l["filled"] and exit_day not in by       # 거래정지·상장폐지 — 마지막 값은 실제로 판 값이 아니다(미확정)
            val[l["code"]] = (r, l["rx"] if l["hit"] else r, l["filled"], bool(l["hit"]))
        n = len(val)
        b["stuckW"] = b["net"] * sum(val[l["code"]][0] for l in b["legs"] if l["stuck"]) / n      # end 가운데 미확정 금액
        b["end"], b["endX"] = b["net"] * sum(v[0] for v in val.values()) / n, b["netX"] * sum(v[1] for v in val.values()) / n
        stuck = {l["code"] for l in b["legs"] if l["stuck"]}                # 판 것이 아니므로 다음 달 매도 비용을 매기지 않는다
        b["w"] = {c: b["net"] * v[0] / n / b["end"] for c, v in val.items() if v[2] and c not in stuck}
        b["wX"] = {c: b["netX"] * v[1] / n / b["endX"] for c, v in val.items() if v[2] and not v[3] and c not in stuck}
    for k, v in m["bench"].items():
        by = {x[0]: x for x in bars[k]}
        v["end"] = v["start"] * by[exit_day][1] / by[m["entry"]][1]


def update(state, now, start=START, opens=None):
    """opens 는 시험용 — 교체일을 직접 준다."""
    since = f"{now - dt.timedelta(days=150):%Y-%m-%d}"
    bars = {k: bars_of("index", k, since, now) for k in ("KOSPI", "KOSDAQ")}
    days = [b[0] for b in bars["KOSPI"]]
    if opens is None:                                  # since 가 달 중간이면 그 달 첫 거래일을 모른다 — 첫 달은 버린다
        opens = [d for a, d in zip(days, days[1:]) if a[:7] != d[:7]]
    done = {m["entry"] for m in state["months"]}
    todo = [d for d in opens if d[:7] >= start and d not in done and (not done or d > max(done))]
    chosen = {d: {f"{k}-{w}": select(d, w, k) for k in picks.CORE for w in WHO} for d in todo}
    nxt = {f"{k}-{w}": select("9999", w, k) for k in picks.CORE for w in WHO}
    codes = {c for ch in [*chosen.values(), nxt] for _, cs, _ in ch.values() for c in cs}
    codes |= {l["code"] for m in state["months"][-1:] for b in m["books"].values() for l in b["legs"]}
    with ThreadPoolExecutor(4) as ex:
        bars.update(zip(sorted(codes), ex.map(lambda c: bars_of("item", c, since, now), sorted(codes))))
    for d in todo:
        open_month(state, d, bars, chosen[d])
    if state["months"]:
        m = state["months"][-1]
        mark(m, bars, [d for d in days if d >= m["entry"]])
    state["next"] = {}                                 # 지금 선택과 규칙 계산값 — 다음 교체일까지 매일 바뀐다
    for key, (sig, cs, names) in nxt.items():
        if key.endswith("-rule"):
            continue
        state["next"][key] = {"signal": sig, "legs": [
            {"code": c, "name": names.get(c, c), "px": bars[c][-1][4] if bars[c] else None,
             **dict(zip(("stop", "target"), levels(bars[c], bars[c][-1][4]) if bars[c] else (None, None)))} for c in cs]}
    state.update(rules="PB-1.0", asOf=days[-1])
    return state


def judge(state):
    closed = [m for m in state["months"] if "end" in next(iter(m["books"].values()))]
    if len(closed) < JUDGE_MONTHS:
        return f"닫힌 달 {len(closed)}/{JUDGE_MONTHS} — 아직 판정하지 않는다"
    ret = lambda m, key: m["books"][key]["end"] / m["books"][key]["start"] - 1
    stuck = [f"{m['month']} {key} {l['name']}" for m in closed[:JUDGE_MONTHS] for key, b in m["books"].items() for l in b.get("legs", []) if l.get("stuck")]
    out = [f"미확정(거래정지·상장폐지, 마지막 값으로 계산됨) {len(stuck)}건: {', '.join(stuck)} — 실제 회수금액을 확인해 판정문에 함께 적는다"] if stuck else []
    for w in ("claude", "gemini"):
        x = [statistics.mean(ret(m, f"{k}-{w}") - ret(m, f"{k}-rule") for k in picks.CORE) for m in closed[:JUDGE_MONTHS]]
        t = statistics.mean(x) / (statistics.stdev(x) / len(x) ** 0.5)
        out.append(f"{w}: 규칙 25 대비 월 {statistics.mean(x) * 100:+.2f}%p · t {t:.2f} → "
                   + ("규칙보다 낫다" if t >= JUDGE_T else "규칙보다 못하다" if t <= -JUDGE_T else "구분 안 됨"))
    return "\n".join(out)


def selftest():
    near = lambda a, b: abs(a - b) < 1e-6
    D = [f"2027-01-{i:02d}" for i in range(4, 8)] + ["2027-02-01"]
    flat = [(f"2026-12-{i:02d}", 100, 101, 99, 100) for i in range(1, 21)]        # ATR 2 → 손절 94, 목표 109
    A = flat + [(D[0], 100, 105, 99, 104), (D[1], 104, 110, 103, 106), (D[2], 106, 107, 100, 101), (D[3], 101, 102, 100, 102), (D[4], 110, 111, 109, 110)]
    B = flat + [(D[0], 100, 101, 98, 99), (D[1], 90, 91, 88, 90), (D[2], 90, 92, 89, 91), (D[3], 91, 92, 90, 90), (D[4], 95, 96, 94, 95)]
    I = [(d, 100, 100, 100, 100 + i) for i, d in enumerate(D)]
    bars = {"A": A, "B": B, "C": flat, "KOSPI": I, "KOSDAQ": I}
    st = {"months": []}
    open_month(st, D[0], bars, {"value-claude": ("2026-12-30", ["A", "B"], {}), "value-rule": ("2026-12-30", ["A", "C"], {})})
    m = st["months"][0]
    mark(m, bars, D[:4])
    b, r = m["books"]["value-claude"], m["books"]["value-rule"]
    assert near(b["legs"][0]["stopR"], .94) and near(b["legs"][0]["targetR"], 1.09), b["legs"]
    assert b["legs"][0]["hit"] == [D[1], "목표"] and b["legs"][1]["hit"] == [D[1], "손절"], b["legs"]
    assert near(b["nav"][-1], round((1 - COST) * (1.02 + .90) / 2, 6))
    assert near(b["navX"][-1], round((1 - COST) ** 2 * (1.09 + .90) / 2, 6))      # 갭 하락은 손절가 94 가 아니라 시가 90 에 판다
    assert not r["legs"][1]["filled"] and near(r["net"], 1 - COST / 2) and near(r["nav"][-1], round(r["net"] * (1.02 + 1) / 2, 6))   # 거래 없는 종목은 현금
    before = json.dumps(m["books"]["value-claude"]["legs"][0]["stopR"])
    open_month(st, D[4], bars, {"value-claude": ("2027-01-29", ["A"], {}), "value-rule": ("2027-01-29", ["A"], {})})
    assert near(b["end"], (1 - COST) * (1.10 + .95) / 2) and b["wX"] == {} and json.dumps(b["legs"][0]["stopR"]) == before
    assert not b["legs"][0]["stuck"] and b["stuckW"] == 0
    s2 = {"months": []}
    open_month(s2, D[0], {**bars, "A": A[:-1]}, {"value-claude": ("2026-12-30", ["A"], {})})
    close_month(s2["months"][0], D[4], {**bars, "A": A[:-1]})
    assert s2["months"][0]["books"]["value-claude"]["legs"][0]["stuck"] and s2["months"][0]["books"]["value-claude"]["w"] == {} and near(s2["months"][0]["books"]["value-claude"]["stuckW"], (1 - COST) * 1.02)
    n = st["months"][1]["books"]["value-claude"]
    wa = 1.10 / 2.05
    assert near(n["net"], b["end"] * (1 - COST * ((1 - wa) + (1 - wa)))) and near(n["netX"], b["endX"] * (1 - COST)), n
    assert near(m["bench"]["KOSPI"]["end"], 1.0) and "아직" in judge(st)
    gone = {"filled": True, "r": .5, "rx": .6, "hit": ["x", "손절"], "stopR": None}
    assert leg_path(gone, [], D[0], D[:2]) == ([.5, .5], [.6, .6], ["x", "손절"])
    book = lambda i, w: {"start": 1, "end": {"claude": 1.02 + .001 * (i % 2), "gemini": 1.009 + .002 * (i % 2), "rule": 1.01}[w]}
    j = judge({"months": [{"books": {f"{k}-{w}": book(i, w) for k in picks.CORE for w in WHO}} for i in range(12)]}).splitlines()
    assert j[0].endswith("규칙보다 낫다") and j[1].endswith("구분 안 됨"), j
    print("selftest ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    state = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"months": []}
    if "judge" in sys.argv:
        return print(judge(state))
    update(state, dt.datetime.now(picks.KST))
    OUT.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(OUT, state["asOf"], "달", len(state["months"]))


if __name__ == "__main__":
    main()
