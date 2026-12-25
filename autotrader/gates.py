"""위험 관문 3개 — 새 매수만 막는다(파는 것은 절대 막지 않는다). 순수 함수, 모의 계획 카드(plan_trader) 전용.

설정은 프로필 params.gates — 적은 것만 켜진다. 없으면 관문 없음(지금까지와 같다).
    max_exposure_pct   계획들이 들고 있는 금액 + 이번 매수 ≤ 자본의 N%
    max_drawdown_pct   계획 손익이 최고점에서 N% 이상 줄면 멈춤. 다 팔고 나면 저절로 안 풀린다 — 사람이 보고 drawdown_reset 날짜를 적어 푼다
    max_vol_pct        코스피 20일 변동성(연율)이 N% 이상이면 멈춤
★ 모르면 막는다: 보유 종목 시세나 지수 자료가 없거나 묵으면 '괜찮다'가 아니라 '모른다'다.
★ 손익은 점검 때 본 가격으로 잰 근사다(수수료·세금·체결 밀림 없음). 성과 판정은 실제 체결가를 쓰는 plans.outcome 이 한다.
★ 계좌가 아니라 **계획만** 센다 — 모의 계좌를 다른 전략과 같이 쓸 수 있다.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

LIMITS = ("max_exposure_pct", "max_drawdown_pct", "max_vol_pct")
VOL_DAYS = 20
MAX_AGE_WEEKDAYS = 3        # 지수·일봉의 마지막 날 뒤로 지난 평일이 이보다 많으면 묵은 자료(공휴일은 모른다)


def config_errors(params: dict) -> List[str]:
    out, g = [], params.get("gates")
    if g is not None and not isinstance(g, dict):
        out.append("params.gates 는 객체")
    for k, v in (g.items() if isinstance(g, dict) else ()):
        if k == "drawdown_reset":
            if not (isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)):
                out.append("params.gates.drawdown_reset 는 YYYY-MM-DD")
        elif k not in LIMITS:
            out.append(f"params.gates.{k} 는 알 수 없는 키")
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 100:
            out.append(f"params.gates.{k} 는 0 초과 100 이하")
    if params.get("exit_rule", "all") not in ("all", "half_trend"):
        out.append("params.exit_rule 는 all|half_trend")
    return out


def weekdays_after(d: date, today: date) -> int:
    return sum(1 for i in range(1, (today - d).days + 1) if (d + timedelta(days=i)).weekday() < 5)


def fresh(day: str, today: date) -> bool:
    """day = YYYYMMDD 또는 YYYY-MM-DD. 미래 날짜도 못 믿는다."""
    try:
        d = datetime.strptime(str(day).replace("-", ""), "%Y%m%d").date()
    except ValueError:
        return False
    return d <= today and weekdays_after(d, today) <= MAX_AGE_WEEKDAYS


def kospi_vol(macro: Optional[dict], today: date) -> Optional[float]:
    """ui/data/macro.json 의 코스피 종가 → 최근 20일 일간 변동의 표준편차 × √252 (%). 자료가 모자라거나 묵으면 None."""
    h = ((((macro or {}).get("series") or {}).get("krKospi") or {}).get("history") or [])[-(VOL_DAYS + 1):]
    if len(h) < VOL_DAYS + 1 or not fresh(h[-1].get("asOf") or "", today):
        return None
    c = [x.get("value") for x in h]
    if any(not isinstance(x, (int, float)) or not x > 0 for x in c):
        return None
    r = [math.log(b / a) for a, b in zip(c, c[1:])]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 252) * 100


def book(plans: List[dict], st: Dict[str, dict], px: Dict[str, float]) -> Dict[str, Optional[float]]:
    """계획 장부 — {"exposure": 들고 있는 금액, "pnl": 실현 + 평가 손익}. 보유 종목 시세를 하나라도 모르면 둘 다 None."""
    exposure, pnl = 0.0, sum(float(s.get("realized") or 0) for s in st.values())
    for p in plans:
        s = st.get(p["id"]) or {}
        if s.get("status") == "entering":
            exposure += int(p["qty"]) * float(s.get("entryRef") or p["entryHigh"])
        elif s.get("status") in ("held", "exiting"):
            last = px.get(p["symbol"])
            if not last:
                return {"exposure": None, "pnl": None}
            q = int(s.get("heldQty") or 0)
            exposure += q * last
            pnl += q * (last - float(s.get("entryRef") or p["entryHigh"]))
    return {"exposure": exposure, "pnl": pnl}


def drawdown(state: dict, pnl: Optional[float], capital: float, reset: str = "") -> Optional[float]:
    """최고점 대비 줄어든 %. 최고 **손익**을 state 에 남긴다(자본 숫자를 바꿔도 가짜 낙폭이 안 생긴다)."""
    if pnl is None or not capital:
        return None
    if reset and reset != state.get("ddReset"):
        state.update(ddReset=reset, peakPnl=pnl)
    peak = state["peakPnl"] = max(float(state.get("peakPnl", 0.0)), pnl)      # 시작은 손익 0
    base = capital + peak
    return (peak - pnl) / base * 100 if base > 0 else 100.0


def block_reason(g: dict, capital: float, exposure: Optional[float], add: float, dd: Optional[float], vol: Optional[float]) -> Optional[str]:
    """새 매수 하나를 막는 이유(첫 번째). None = 통과. 노출은 한도까지 허용(초과만 막음), 낙폭·변동성은 닿으면 막는다."""
    if "max_exposure_pct" in g:
        if exposure is None or not capital:
            return "총 노출을 잴 수 없다(보유 종목 시세 없음)"
        pct = (exposure + add) / capital * 100
        if pct > g["max_exposure_pct"] + 1e-9:
            return f"총 노출 {pct:.0f}% 가 한도 {g['max_exposure_pct']:g}% 를 넘는다"
    if "max_drawdown_pct" in g:
        if dd is None:
            return "낙폭을 잴 수 없다(보유 종목 시세 없음)"
        if dd >= g["max_drawdown_pct"] - 1e-9:
            return f"낙폭 {dd:.1f}% 가 한도 {g['max_drawdown_pct']:g}% 에 닿았다"
    if "max_vol_pct" in g:
        if vol is None:
            return "출렁임을 잴 수 없다(코스피 자료가 없거나 묵음)"
        if vol >= g["max_vol_pct"]:
            return f"코스피 변동성 {vol:.0f}% 가 한도 {g['max_vol_pct']:g}% 이상"
    return None
