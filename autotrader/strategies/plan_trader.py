"""직접매매 계획 카드 실행 — 웹에서 적은 계획(진입 구간·손절·목표)대로 **모의투자 계좌에서** 사고판다.

설계: docs/control/직접매매-계획카드-설계-2026-09-27.md §10. 상태 전이는 autotrader/plans.py 의 step().

★ 모의투자 전용이다. 실계좌(mode=live)면 주문 없이 오류로 끝난다 — 실계좌 전환은 별도 결정(코드 변경 + 사용자 GO).
★ 국내(KR)만. 주문은 시장가(진입·손절·목표 모두) — 체결이 확실한 대신 5분 점검 간격만큼 늦고, 갭은 못 막는다.
   ponytail: 서버 쪽 스톱 주문이 없어서 5분 폴링으로 흉내 낸다. 스톱 체결가가 계획보다 얼마나 밀리는지를 모의에서 잰 뒤 판단.
★ 장중(09:05~15:15 KST)에만 움직인다. 예약은 프로필 run_at 에 "09:05-15:15/5" 처럼 둔다.

params(프로필 파일):
    capital   자본(원) — 1회 손실 한도(riskPct)로 수량을 계산하는 기준. 없으면 웹이 계획을 안 받는다.
    gates     위험 관문 3개(autotrader/gates.py) — 새 매수만 막는다. 없으면 꺼짐.
    exit_rule "half_trend" 면 **새로 저장하는** 계획이 목표에서 절반, 나머지는 일봉 종가가 20일 평균 아래일 때 판다. 없으면 목표에서 전부.
"""
from __future__ import annotations

import copy
import os
from datetime import time as dtime
from pathlib import Path
from typing import List, Optional

from autotrader import gates, stockcard
from autotrader.config import REPO_ROOT, plan_only
from autotrader.models import Intent
from autotrader.plans import TREND_MA, exit_pending, load_plans, met_today, not_sent, reason_tag, step
from autotrader.strategy import Context, Strategy

OPEN, CLOSE = dtime(9, 5), dtime(15, 15)
ROOT = Path(os.environ.get("AUTOTRADER_DATA_ROOT") or REPO_ROOT)     # 지수·일봉 파일. 태블릿은 저장소 일부만 있어 따로 받아 둔 폴더를 쓴다(termux/repo-data.sh)


def trend_broken(symbol: str, since: str, today) -> Optional[bool]:
    """절반 판 날(since) 이후의 마지막 일봉 종가가 20일 평균 아래인가. 자료가 없거나 묵었거나 그 전 날짜면 None."""
    x = ((stockcard._load("docs/data/prices.json", ROOT) or {}).get("byTicker") or {}).get(symbol) or {}
    c, d = x.get("c") or [], x.get("d") or []
    if len(c) < TREND_MA or not d or not gates.fresh(d[-1], today) or str(d[-1]).replace("-", "") < since.replace("-", ""):
        return None
    return c[-1] < sum(c[-TREND_MA:]) / TREND_MA


class PlanTrader(Strategy):
    name = "plan_trader"
    markets = ["KR"]

    def decide(self, ctx: Context) -> List[Intent]:
        if ctx.mode != "paper":
            raise RuntimeError("plan_trader 는 모의투자 전용이다 — 실계좌 전환은 별도 결정")
        if not (OPEN <= ctx.now.time() < CLOSE):
            return []
        today = ctx.now.strftime("%Y-%m-%d")
        st = ctx.state.setdefault("plans", {})
        pos = ctx.positions("KR")
        out: List[Intent] = []
        g, capital = ctx.params.get("gates") or {}, float(ctx.params.get("capital") or 0)
        plans = [p for p in load_plans(ctx.state_dir) if p.get("market", "KR") == "KR"]
        # 가진 것부터 — 팔고 난 뒤의 노출·낙폭으로 새 매수를 잰다
        plans.sort(key=lambda p: (st.get(p["id"]) or {}).get("status", "wait") == "wait")
        px, seen, locked = {}, {}, plan_only()          # 계획만 — 주문이 안 나가므로 '진입 주문'·'청산 주문'으로 적지 않는다

        def gate(p, last):
            if not g:
                return None
            if not seen:                                # 첫 매수 후보에서 한 번만 잰다
                seen.update(self._measure(ctx, g, plans, st, px, capital))
                if locked and seen["exposure"] is not None:      # 오늘 조건이 맞은 다른 계획도 산 것으로 치고 한도를 잰다(화면의 노출은 실제 값)
                    seen["exposure"] += sum(int(q["qty"]) * m["px"] for q in plans for m in [met_today(st.get(q["id"]) or {}, today)] if m and m["side"] == "BUY")
            add = int(p["qty"]) * last
            why = gates.block_reason(g, capital, seen["exposure"], add, seen["dd"], seen["vol"])
            if why is None and seen["exposure"] is not None:
                seen["exposure"] += add                 # 같은 점검에서 뒤에 오는 매수도 센다
            elif why and (st[p["id"]].get("blocked") or {}).get("day") != today:
                ctx.notes.append(f"새 매수 막음 {p['symbol']}: {why}")       # 계획마다 하루 한 번만 알린다
            return why

        for p in plans:
            s = st.setdefault(p["id"], {"status": "wait"})
            if s["status"] in ("done", "expired", "cancelled"):
                continue
            try:
                last = ctx.quote(p["symbol"], "KR")
            except Exception:                           # noqa: BLE001 — 시세를 모르면 그 계획은 이번에 건너뛴다
                continue
            if last <= 0:
                continue
            px[p["symbol"]] = last
            held = pos[p["symbol"]].qty if p["symbol"] in pos else 0
            old = copy.deepcopy(s)
            if locked and s["status"] == "wait" and met_today(s, today) and not p.get("cancel"):      # 진입은 하루 한 번만 센다(주문할 때와 같다)
                continue
            act = step(p, s, held, last, today, gate, lambda q, since: trend_broken(q["symbol"], since, ctx.now.date()) is True)
            if act:
                side, qty, why = act
                if locked and side == "SELL" and exit_pending(old, held, today):
                    st[p["id"]] = old
                    continue
                it = Intent(p["symbol"], side, qty, market="KR", order_type="market", reason=reason_tag(p["id"], why))
                if ctx.held_back(it):                   # 못 낼 주문이면 냈다고 적지 않는다 — 하루 청산 횟수를 다 써서 풀린 뒤 손절이 막힌다
                    st[p["id"]] = old
                    continue
                if locked and not not_sent(s, old, side, why, last, ctx.now):
                    continue
                out.append(it)
        if g and not seen:
            self._measure(ctx, g, plans, st, px, capital)      # 살 것이 없어도 최고점과 화면 값은 갱신한다
        return out

    @staticmethod
    def _measure(ctx, g, plans, st, px, capital) -> dict:
        b = gates.book(plans, st, px)
        dd = gates.drawdown(ctx.state, b["pnl"], capital, g.get("drawdown_reset", ""))
        vol = gates.kospi_vol(stockcard._load("ui/data/macro.json", ROOT), ctx.now.date()) if "max_vol_pct" in g else None
        ctx.state["gate"] = {"at": ctx.now.isoformat(timespec="minutes"), "vol": vol, "dd": dd,
                             "exposurePct": b["exposure"] / capital * 100 if capital and b["exposure"] is not None else None}
        return {"exposure": b["exposure"], "dd": dd, "vol": vol}


STRATEGY = PlanTrader
