"""S2 후보 선별 — 규칙 CR-1.0 (docs/AGENT_SPEC.md §3.1, 사용자 GO 2026-11-15). 순수 함수.

입력은 점수 엔진 산출물(latest-v2.json)과 공시 위험 상태뿐이다. LLM 주석·관찰용 순위는 읽지 않는다
(scripts/test-pipeline-isolation.py 가 이 파일을 검사한다).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from . import events as E

RULE = "CR-1.0"
N = 20
MAX_AGE_DAYS = 4          # ponytail: 달력일 기준(주말+휴일 하루). 긴 연휴 뒤 첫날은 후보를 건너뛴다 — 거래일 달력이 생기면 교체
BAD_FLAGS = {"MISSING_DATA", "PARTIAL_CALCULATION", "LOW_CONFIDENCE", "VERY_LOW_CONFIDENCE"}   # 엔진이 판정한 결과만 읽는다
BASIS = "regular_session_close_v2"      # lib/priceBasis.js BASIS_ID — 이 정의로 만든 점수에서만 후보를 낸다
HELD_STOP = 4                          # 임시(2026-12-28 승인, 10거래일 검증 뒤 확정): 한국 보류가 이만큼이면 중단
TOP_REF = 40                           # 직전 확정 실행의 상위 이만큼 안에 보류 종목이 있으면 중단
PRODUCER = {"kind": "code", "name": "pipeline.candidates", "version": RULE}


def _flags(result: dict) -> set:
    return {f if isinstance(f, str) else str((f or {}).get("code")) for f in (result.get("flags") or [])}


def _finance(r: dict) -> dict:
    return (r.get("price") or {}).get("finance") or {}


def gate(held: List[dict], ref: Optional[dict], rows: List[tuple], with_held: Dict[str, float], n: int) -> List[str]:
    """보류 때문에 순위를 믿을 수 없는 이유들(없으면 빈 목록). rows: 적격 종목 (점수, ticker) 를 순위대로.

    ref = 직전에 관문을 통과한 실행의 상위 40 {asOf, basis, rows}. 관문이 막힌 날은 갱신되지 않으므로
    상위권 종목이 며칠째 보류여도 계속 막힌다. with_held = 보류 종목을 넣은 업종 중간값으로 다시 잰 점수.
    """
    if not held:
        return []
    why = []
    if len(held) >= HELD_STOP:
        why.append(f"한국 보류 {len(held)}종목(기준 {HELD_STOP})")
    if ref is None:
        why.append("보류가 있는데 비교할 직전 상위 40 기록이 없다")
    else:
        top = sorted({t for t, _ in ref["rows"]} & {h["ticker"] for h in held})
        if top:
            why.append(f"직전({ref['asOf']}) 상위 {TOP_REF} 안의 보류 {top}")
    alt = sorted(rows, key=lambda x: (-with_held.get(x[1], x[0]), x[1]))
    moved = {t for _, t in rows[:n]} ^ {t for _, t in alt[:n]}
    if moved:
        why.append(f"보류로 업종 중간값이 움직여 상위 {n} 이 달라진다 {sorted(moved)}")
    return why


def select(latest_v2: dict, input_sha256: str, states: Dict[str, dict], now: datetime, n: int = N,
           commit: str = "", ref: Optional[dict] = None, legacy_days: frozenset = frozenset()) -> Tuple[List[dict], dict]:
    """→ (CANDIDATE_SELECTED 기록들, 진단). states: ticker → data/state 의 상태(없으면 위험 없음).
    ref: gate() 참고. legacy_days: 옛 가격 정의로 이미 후보를 기록한 기준일들(같은 날에 두 정의를 섞지 않는다)."""
    kr = [r for r in latest_v2.get("results") or [] if r.get("market") == "KR"]
    cutoffs = Counter(str((r.get("meta") or {}).get("dataCutoff")) for r in kr)
    diag = {"ruleVersion": RULE, "universe": len(kr), "eligible": 0, "candidates": 0, "asOf": None,
            "staleScoreSkip": False, "excluded": {}}
    as_of = max((c for c in cutoffs if c.isdigit() and len(c) == 8), default=None)
    if not as_of:
        diag["staleScoreSkip"] = True
        diag["why"] = "점수 파일에 dataCutoff 가 없다"
        return [], diag
    diag["asOf"] = as_of
    pb = latest_v2.get("priceBasis") or {}
    diag["priceBasis"] = pb.get("id")
    # 재무 공시일이 미확인인 종목도 보류와 같이 센다 — 순위에서 빠지고 업종 중간값도 움직인다
    held = [h for h in pb.get("held") or [] if h.get("market") == "KR"] + [
        {"ticker": (r.get("result") or {}).get("ticker"), "sectorType": None, "reason": "finance"} for r in kr if _finance(r).get("verified") is not True]
    diag["held"] = [{"ticker": h["ticker"], "sector": h.get("sectorType"), "reason": h["reason"]} for h in held]
    stop = (["점수 파일에 확정 가격 정의 표시가 없다"] if pb.get("id") != BASIS
            else [f"기준일 {as_of} 은 옛 가격 정의로 이미 기록됐다"] if as_of in legacy_days else [])
    if stop:
        diag["gateStop"] = stop
        return [], diag
    age = (now.date() - datetime.strptime(as_of, "%Y%m%d").date()).days
    if age > MAX_AGE_DAYS or age < 0:
        diag["staleScoreSkip"] = True
        diag["why"] = f"점수 기준일 {as_of} 이 실행일보다 {age}일 앞 — 낡은 점수로 후보를 내지 않는다"
        return [], diag

    excluded: Counter = Counter()
    rows = []
    for r in kr:
        res, meta = r.get("result") or {}, r.get("meta") or {}
        t, st = res.get("ticker"), states.get(res.get("ticker")) or {}
        fs = res.get("finalScore")
        why = ("ticker" if not (isinstance(t, str) and E.TICKER["KR"].match(t))
               else "stale" if str(meta.get("dataCutoff")) != as_of
               else "finance-unverified" if _finance(r).get("verified") is not True   # 가격 확정과 별개의 계약
               else "null-score" if not E._num(fs)                      # 모르는 것은 0 이 아니다
               else "trade-not-allowed" if res.get("tradeAllowed") is not True
               else "trading-state" if res.get("tradingState") != "NORMAL"
               else "risk-state" if (st.get("riskStates") or st.get("tradingState", "NORMAL") != "NORMAL"
                                     or st.get("listingStatus", "NORMAL") != "NORMAL")
               else "low-confidence" if (_flags(res) & BAD_FLAGS
                                         or not E._num((res.get("confidence") or {}).get("coverage")))
               else None)
        if why:
            excluded[why] += 1
        else:
            rows.append((res, meta))
    rows.sort(key=lambda x: (-x[0]["finalScore"], x[0]["ticker"]))      # 동률은 ticker 오름차순 — 결정적
    ranked = [(res["finalScore"], res["ticker"]) for res, _ in rows]
    stop = gate(held, ref, ranked, latest_v2.get("finalWithHeld") or {}, n)
    if stop:
        diag.update(gateStop=stop, eligible=len(rows), excluded=dict(sorted(excluded.items())),
                    reference=ref and {"asOf": ref["asOf"], "basis": ref["basis"]})
        return [], diag
    diag["top40"] = {"asOf": as_of, "basis": BASIS, "rows": [[t, s] for s, t in ranked[:TOP_REF]]}   # 다음 실행의 비교 기준
    picked = rows[:n]
    at = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")
    producer = {**PRODUCER, **({"commit": commit} if commit else {})}
    out = []
    for i, (res, meta) in enumerate(picked, 1):
        t = res["ticker"]
        sid = E.cand_id(as_of, RULE, t)
        out.append(E.make("CANDIDATE_SELECTED", event_id=sid, ticker=t, market="KR", occurred_at=at, as_of=as_of,
                          producer=producer, signal_id=sid, evidence_ids=[f"score:{as_of}:{t}", f"state:{t}"],
                          payload={"ruleVersion": RULE, "rank": i, "of": len(picked), "eligible": len(rows),
                                   "finalScore": res["finalScore"], "rawScore": res.get("rawScore"),
                                   "riskPenalty": res.get("riskPenalty"), "coverage": res["confidence"]["coverage"],
                                   "enginePolicies": meta.get("policies") or {}, "inputSha256": input_sha256,
                                   "priceBasis": BASIS}))
    diag.update(eligible=len(rows), candidates=len(out), excluded=dict(sorted(excluded.items())))
    return out, diag
