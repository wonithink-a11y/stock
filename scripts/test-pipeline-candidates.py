#!/usr/bin/env python3
"""후보 규칙 CR-1.0 회귀 — 네트워크 없음. 기준: docs/VALIDATION.md §5 '후보 규칙'.

핀하는 것: 고정 입력 → 고정 20종목(동률은 ticker 순) · finalScore null 은 제외(0 취급 아님) · 위험 상태·낮은 신뢰도·
거래 불가 제외 · 낡은 dataCutoff → 후보 0 + 진단 사유 · 같은 날 재실행은 추가 0줄(중복 20).

    python scripts/test-pipeline-candidates.py
"""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import candidates as C                                           # noqa: E402
from pipeline import events as E                                               # noqa: E402

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 11, 16, 20, 45, 12, tzinfo=KST)
failed = 0


def ok(cond, label):
    global failed
    if not cond:
        failed += 1
        print(f"  FAIL {label}")


def row(ticker, score, market="KR", cutoff="20261116", **kw):
    res = {"ticker": ticker, "rawScore": score, "riskPenalty": 0, "finalScore": score, "tradeAllowed": True,
           "tradingState": "NORMAL", "flags": [], "confidence": {"coverage": 90.0}}
    res.update(kw)
    return {"market": market, "meta": {"dataCutoff": cutoff, "policies": {"criteria": "2.4"}}, "result": res,
            "price": {"finance": {"verified": True}}}


def main():
    # 30종목: 점수 100, 99, … — 그중 일부를 깨뜨린다
    rows = [row(f"{i:06d}", 100 - i) for i in range(1, 31)]
    rows[0]["result"]["finalScore"] = None                      # 000001 null — 1위였을 종목
    rows[1]["result"]["tradeAllowed"] = False                   # 000002
    rows[2]["result"]["flags"] = ["LOW_CONFIDENCE"]             # 000003
    rows[3]["result"]["tradingState"] = "HALTED"                # 000004
    rows[5]["meta"]["dataCutoff"] = "20261113"                  # 000006 혼자 낡음
    rows[6]["result"]["confidence"] = {"coverage": None}        # 000007 커버리지 모름
    rows[8]["result"]["finalScore"] = rows[7]["result"]["finalScore"]      # 000009 = 000008 동률
    rows.append(row("AAPL", 999, market="US"))
    rows.append(row("0218L0", 50.5))                            # 영숫자 코드
    states = {"000005": {"riskStates": ["MEZZANINE_ACTIVE"]}, "000010": {"riskStates": []}}
    pb = {"id": C.BASIS, "held": []}
    data = {"results": rows, "priceBasis": pb}

    evs, d = C.select(data, "ab" * 32, states, NOW)
    tick = [e["ticker"] for e in evs]
    ok(len(evs) == 20 and d["candidates"] == 20, "20종목")
    ok(not {"000001", "000002", "000003", "000004", "000005", "000006", "000007", "AAPL"} & set(tick), "부적격 제외")
    ok(tick[:3] == ["000008", "000009", "000010"], f"점수 내림차순·동률은 ticker 순: {tick[:3]}")
    ok(d["excluded"] == {"low-confidence": 2, "null-score": 1, "risk-state": 1, "stale": 1, "trade-not-allowed": 1,
                         "trading-state": 1}, f"제외 사유 집계: {d['excluded']}")
    ok(d["universe"] == 31 and d["eligible"] == 24 and d["asOf"] == "20261116", "유니버스·적격 수")
    e = evs[0]
    ok(e["eventId"] == "cand:20261116:CR-1.0:000008" == e["signalId"] and e["payload"]["rank"] == 1
       and e["payload"]["of"] == 20 and e["payload"]["eligible"] == 24 and e["contextOnly"] is False, "후보 기록 모양")
    ok(e["evidenceIds"] == ["score:20261116:000008", "state:000008"], "근거 id")
    ok([x["payload"]["rank"] for x in evs] == list(range(1, 21)), "순위 1..20")
    evs2, _ = C.select({"results": list(reversed(rows)), "priceBasis": pb}, "ab" * 32, states, NOW)
    ok([x["eventId"] for x in evs2] == [x["eventId"] for x in evs], "입력 순서와 무관(결정적)")
    ok("0218L0" in [x["ticker"] for x in C.select(data, "s", states, NOW, n=30)[0]], "영숫자 ticker 가 후보가 된다")

    # 낡은 점수
    evs3, d3 = C.select(data, "s", states, NOW + timedelta(days=5))
    ok(evs3 == [] and d3["staleScoreSkip"] and "낡은" in d3["why"], "5일 낡은 점수 → 후보 0 + 사유")
    ok(len(C.select(data, "s", states, NOW + timedelta(days=3))[0]) == 20, "주말을 낀 3일은 통과")
    evs4, d4 = C.select({"results": []}, "s", {}, NOW)
    ok(evs4 == [] and d4["staleScoreSkip"], "빈 점수 파일 → 후보 0")
    ok(C.select(data, "s", states, NOW - timedelta(days=2))[1]["staleScoreSkip"], "기준일이 실행일보다 미래 → 거부")

    # 가격 확정 관문(임시 기준, 2026-12-28 승인)
    def stop(held, ref=None, alt=None, **kw):
        h = [{"ticker": t, "market": m, "sectorType": "bio", "reason": "date"} for t, m in held]
        e, g = C.select({"results": rows, "priceBasis": {"id": C.BASIS, "held": h}, "finalWithHeld": alt or {}}, "s", states, NOW, ref=ref, **kw)
        ok(bool(e) is not bool(g.get("gateStop")) and bool(e) is ("top40" in g), "막히면 후보 0·비교 기준 갱신 없음")
        return " / ".join(g.get("gateStop") or [])
    ref = {"asOf": "20261113", "basis": C.BASIS, "rows": [["000008", 92], ["000031", 60]]}
    out3 = [("900001", "KR"), ("900002", "KR"), ("900003", "KR")]
    ok(d["top40"]["asOf"] == "20261116" and d["top40"]["rows"][0] == ["000008", 92] and len(d["top40"]["rows"]) == 24
       and d["priceBasis"] == C.BASIS and e["payload"]["priceBasis"] == C.BASIS, "통과하면 상위 40·점수·기준일을 남긴다")
    ok(stop([]) == "", "보류 0 → 비교 기준이 없어도 통과(첫 실행)")
    ok("직전 상위 40 기록이 없다" in stop(out3[:1]), "보류가 있는데 비교 기준이 없으면 중단")
    ok(stop(out3, ref) == "", "상위 40 밖 3종목 → 후보 생성")
    ok("4종목" in stop(out3 + [("900004", "KR")], ref), "4종목 → 중단")
    ok("000031" in stop([("000031", "KR")], ref) and "20261113" in stop([("000031", "KR")], ref), "직전 상위 40 안 1종목 → 중단")
    ok(stop([(f"U{i}", "US") for i in range(9)], ref) == "", "미국 보류는 한국 후보를 막지 않는다")
    ok("업종 중간값" in stop(out3[:1], ref, {"000020": 10.0}), "보류 1종목이라도 연쇄로 상위 20 이 바뀌면 중단")
    ok(stop(out3[:1], ref, {"000008": 91.7}) == "", "연쇄가 있어도 상위 20 이 그대로면 통과")
    ok("이미 기록" in stop([], ref, legacy_days=frozenset({"20261116"})), "옛 정의로 기록된 기준일에 새 정의를 섞지 않는다")
    # 재무 공시일 관문: 미확인 종목은 후보가 되지 못하고, 보류와 같은 기준으로 센다
    def fin(ts, ref=ref, drop=False):
        rs = [{**x, "price": {} if drop else {"finance": {"verified": False}}} if x["result"]["ticker"] in ts else x for x in rows]
        return C.select({"results": rs, "priceBasis": pb}, "s", states, NOW, ref=ref)
    e, g = fin({"000030"})
    ok(len(e) == 20 and g["excluded"]["finance-unverified"] == 1 and g["held"] == [{"ticker": "000030", "sector": None, "reason": "finance"}], "상위권 밖 1종목 → 그 종목만 제외")
    ok("000008" in " ".join(fin({"000008"})[1]["gateStop"]) and "4종목" in " ".join(fin({"000027", "000028", "000029", "000030"})[1]["gateStop"]), "직전 상위 40 안 · 4종목 → 중단")
    ok(fin({x["result"]["ticker"] for x in rows}, drop=True)[0] == [], "재무 상태가 없는 점수 파일 → 후보 0")
    old, dold = C.select({"results": rows}, "s", states, NOW)
    ok(old == [] and dold["gateStop"] and not dold["staleScoreSkip"], "가격 정의 표시가 없는 점수 파일 → 후보 0")

    # 재실행 멱등
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ok(E.append(evs, root) == {"written": 20, "duplicates": 0}, "첫 실행 20줄")
        again, _ = C.select(data, "ab" * 32, states, NOW + timedelta(hours=1))
        ok(E.append(again, root) == {"written": 0, "duplicates": 20}, "같은 날 재실행 → 추가 0, 중복 20")

    print(f"test-pipeline-candidates: {'FAIL ' + str(failed) if failed else 'ok'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
