"""결정 메모 — 후보 한 종목을 한 장으로 모은다(순수 함수, 저장·주문 없음). 설계: docs/control/AI트레이더-설계-2026-12-25.md 3단계.

새 판단을 만들지 않는다: 신호는 코드가 센 조건 수, 계획은 stockcard.levels + plans.build_plan, 위험은 이미 있는 기록이다.
모르는 조건은 '아니오'가 아니라 '자료 없음'이고 분모에서 뺀다. 상태는 사거나 팔라는 말이 아니라 '무엇이 막혀 있나'다.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import List, Optional

from .plans import build_plan

BREAKOUT_DAYS = 7
STATUS = {"blocked": "계획 불가", "check": "확인 필요", "ready": "검토 가능"}


def _day(s) -> Optional[date]:
    s = str(s or "").replace("-", "")
    return datetime.strptime(s, "%Y%m%d").date() if len(s) == 8 and s.isdigit() else None


def weekdays_between(a: date, b: date) -> int:
    """a 뒤 b 앞의 평일 수(공휴일은 모른다 — 연휴에 하루 이틀 일찍 경고할 수 있다)."""
    return sum(1 for i in range(1, (b - a).days) if (a + timedelta(days=i)).weekday() < 5)


def signals(card: dict, review: Optional[dict], breakout: Optional[dict], today: date) -> List[tuple]:
    """[(이름, True|False|None)] — None = 자료 없음."""
    p, up = card.get("price"), lambda k: None if not (card.get("price") and card.get(k)) else card["price"] > card[k]
    asof = _day((breakout or {}).get("asOfKR"))
    brk = None
    if p and asof and weekdays_between(asof, today) <= 1:
        brk = any(r.get("market") == "kr" and r.get("symbol") == card["code"] and _day(r.get("date"))
                  and (asof - _day(r["date"])).days < BREAKOUT_DAYS for r in breakout.get("rows") or [])
    q = (review or {}).get("quarter")
    return [("20일 평균 위", up("ma20")), ("60일 평균 위", up("ma60")), ("최근 7일 안 추세선 돌파", brk),
            ("분기 이익 1년 전보다 증가", None if not q else q.endswith(("증가.", "흑자 전환.")))]


def build(row: dict, view: dict, card: Optional[dict], cfg: dict, breakout: Optional[dict], now: datetime) -> dict:
    """row = 오늘 후보 한 줄. → 화면에 그릴 값 한 벌."""
    ep = next((e for e in view.get("episodes") or [] if e.get("signalId") == row.get("episodeSignalId")), None) or {}
    rv = (view.get("reviews") or {}).get(row.get("episodeSignalId")) or {}
    bad = {f["id"] for f in rv.get("findings") or []}
    rb = ep.get("rebuttal") or {}
    inv = rb.get("invalidations") or []
    sig = signals(card, rv, breakout, now.date()) if card else []
    known = [v for _, v in sig if v is not None]
    form, plan, why = None, None, "가격·변동폭 자료가 없어 계획을 계산할 수 없다"
    if card and card.get("levels"):
        base = {k: str(card["levels"][k]) for k in ("entryLow", "entryHigh", "stop", "target")}
        base.update(symbol=card["code"], validDays="14", tag="후보", invalidation=" / ".join(i["text"] for i in inv)[:200])
        for risk in ("1", "0.5"):                               # 1% 로 주문 한도를 넘으면 절반으로 한 번 더
            form = {**base, "riskPct": risk}
            plan, why = build_plan(form, cfg, now, 0)
            if plan:
                break
    reasons = [f"무효 조건에 닿음: {i['text']}" for i in inv if i.get("triggeredAt")]
    if rb.get("flag") in ("caution", "thesis-weak"):
        reasons.append("AI 반증: " + ("일부 항목에 반박이 있다" if rb["flag"] == "caution" else "핵심 논리가 약하다"))
    if bad:
        reasons.append(f"검사관이 뺀 문장 {len(bad)}개")
    for what, d in (("후보", _day(view.get("asOf"))), ("가격", _day((card or {}).get("dailyAsOf")))):
        if d and weekdays_between(d, now.date()) > 1:
            reasons.append(f"{what} 자료가 {d:%m-%d} 것이다 — 새로 받은 뒤 결정")
    status = "blocked" if not plan else "check" if reasons else "ready"
    return {"signals": sig, "met": sum(known), "known": len(known), "quarter": rv.get("quarter"),
            "scenarios": [s for s in rv.get("scenarios") or [] if s["id"] not in bad], "plan": plan, "form": form if plan else None,
            "status": status, "statusKo": STATUS[status], "reasons": ([why] if not plan else []) + reasons,
            "orders": cfg.get("auto") == "execute"}
