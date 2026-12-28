"""실험실 규칙 바구니 — 매달 정해지는 종목표대로 **모의투자 계좌에서** 같은 금액씩 사고, 표에서 빠지면 판다.

종목표는 여기서 고르지 않는다. 연구 쪽이 매달 만드는 selection.json(refresh-selections.yml)을 읽기만 한다 — 규칙은 research/strategy-lab/strategies/<이름>/policy.json.
원 규칙과 같은 것: 새 종목은 (이 규칙의 평가금액 ÷ 30)만큼 사고, 남아 있는 종목은 비중을 다시 맞추지 않고, 빠진 종목은 전량 판다.
다른 것: 시가 단일가가 아니라 장중 시장가(09:10 뒤 5분마다 5건씩), 종목표가 늦게 나오면 그만큼 늦게 산다.

★ 모의투자 전용이다. 실계좌(mode=live)면 주문 없이 오류로 끝난다 — 실계좌 전환은 별도 결정(코드 변경 + 사용자 GO).
★ **이 규칙이 직접 체결한 수량만** 센다(원장 주문번호 ↔ 스냅샷이 쌓은 fills.json). 같은 계좌의 직접매매 계획과 섞지 않는다.
   살아 있는 계획이 있는 종목은 사지 않고, 이 규칙이 가진 종목에는 새 계획을 못 적는다(plans.build_plan) — 계획 쪽은 계좌 수량 차이로 체결을 세기 때문이다.
★ 한 종목은 하루 한 번만 주문한다. 지난 주문의 체결을 확인하지 못했으면 그 종목은 건너뛴다(모르는 것은 0이 아니다 — 두 번 사지 않게).
ponytail: 액면분할·감자로 수량이 바뀌는 것은 다루지 않는다. 계좌 수량이 더 적으면 있는 만큼만 팔고 알린다.

params(프로필 파일): rule "pbr" · capital 투자금(원)
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from autotrader import stockcard
from autotrader.config import REPO_ROOT
from autotrader.engine import Ledger, unresolved
from autotrader.models import Intent
from autotrader.strategy import Context, Strategy

RULES = {"pbr": {"ko": "PBR 결합", "slots": 30, "file": "research/strategy-lab/strategies/pbr_value_v1_combined/selection.json",
                 "about": "자산에 비해 싼 국내 종목을 매달 골라 같은 금액씩 삽니다. 최근 급등이 심했던 종목은 뺍니다."}}
OPEN, CLOSE = dtime(9, 10), dtime(15, 15)
ENTER_DAYS = 14          # 종목표 기준일부터 이 날수 안에만 새로 산다(월 중간에 켜면 다음 달부터)
PER_RUN = 5              # 한 번에 5건 — 주문이 길어지면 같은 반복 안의 긴급 정지 확인과 계획 손절이 늦는다
SETTLED = "15:40"        # 이 시각 뒤의 체결 조회면 그날 주문은 확정
ROOT = Path(os.environ.get("AUTOTRADER_DATA_ROOT") or REPO_ROOT)


def _selection(rule: str) -> Dict[str, list]:
    return (stockcard._load(RULES[rule]["file"], ROOT) or {}).get("selection") or {}


def latest(rule: str) -> Optional[Tuple[str, List[str]]]:
    """가장 최근 종목표 (기준일, 종목). 파일이 없거나 비면 None."""
    sel = _selection(rule)
    day = max((x["date"] for v in sel.values() for x in v), default=None)
    return (day, sorted(t for t, v in sel.items() if any(x["date"] == day for x in v))) if day else None


def universe(rule: str) -> List[str]:
    """허용 종목 = 종목표에 한 번이라도 나온 종목(팔아야 할 옛 종목 포함)."""
    return sorted(_selection(rule))


def config_errors(cfg: dict) -> List[str]:
    p, out = cfg.get("params") or {}, []
    if cfg.get("mode") != "paper":
        out.append("rule_basket 은 모의투자(mode paper) 전용이다")
    if p.get("rule") not in RULES:
        out.append(f"params.rule 은 {'|'.join(RULES)}")
    if not isinstance(p.get("capital"), (int, float)) or isinstance(p.get("capital"), bool) or p["capital"] <= 0:
        out.append("params.capital(투자금)은 양수")
    return out


def account(rows: List[dict], book: Optional[dict], settled: set, today: str) -> dict:
    """이 규칙의 장부. own {종목: {qty, cost}} · flow 현금 증감 · hold 오늘 주문에 묶인 돈 · unsure 체결을 확인하지 못한 종목 · settled 확정 주문번호."""
    fills, sync = (book or {}).get("fills") or {}, (book or {}).get("sync") or {}
    at, back = str(sync.get("at") or ""), int(sync.get("lookbackDays") or 0)
    since = (date.fromisoformat(at[:10]) - timedelta(days=back)).isoformat() if at else "9999"
    out = {"own": {}, "flow": 0.0, "hold": 0.0, "unsure": set(), "settled": set(settled)}
    for r in unresolved(rows):                              # 보냈는지 모르는 주문 — 엔진이 증권사 내역과 맞출 때까지 그 돈은 쓴 것으로 본다
        out["unsure"].add(r["symbol"])
        out["hold"] += float(r.get("value") or 0) if r["side"] == "BUY" else 0
    for r in rows:
        if r.get("kind") != "order" or not r.get("executed"):
            continue
        no, s, day, f = r.get("orderNo"), r["symbol"], str(r.get("day")), fills.get(r.get("orderNo") or "") or {}
        q, px, want = int(float(f.get("qty") or 0)), float(f.get("price") or 0), int(r.get("qty") or 0)
        # 나중에 되찾은 주문은 되찾은 뒤의 체결 조회라야 안다 — 그 전 조회에 없는 것을 '0주 체결'로 읽으면 또 산다
        if no and (q >= want or (not sync.get("errors") and at[:16] >= f"{day}T{SETTLED}" and at >= str(r.get("recovered") or "") and day >= since)):
            out["settled"].add(no)
        if no not in out["settled"]:
            if day != today:
                out["unsure"].add(s)
            elif r["side"] == "BUY":
                out["hold"] += max(0, want - q) * float(r.get("price") or 0)
        o = out["own"].setdefault(s, {"qty": 0, "cost": 0.0})
        if r["side"] == "BUY":
            o["qty"] += q; o["cost"] += q * px; out["flow"] -= q * px
        elif o["qty"]:
            o["cost"] -= o["cost"] * min(q, o["qty"]) / o["qty"]; o["qty"] -= min(q, o["qty"]); out["flow"] += q * px
    out["own"] = {s: o for s, o in out["own"].items() if o["qty"] > 0}
    return out


def equity(acc: dict, capital: float, px: Dict[str, float]) -> float:
    """투자금 + 실현·평가손익(수수료·세금 전). 시세를 모르는 종목은 산 값으로 센다."""
    return capital + acc["flow"] + sum(o["qty"] * (px.get(s) or o["cost"] / o["qty"]) for s, o in acc["own"].items())


def read_json(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def snap_prices(sdir: Path) -> Dict[str, float]:
    kr = ((read_json(sdir / "snapshot.json") or {}).get("markets") or {}).get("KR") or {}
    return {x["symbol"]: float(x["price"]) for x in kr.get("positions") or [] if x.get("price")}


def plan_symbols(profiles: Path) -> set:
    """같은 계좌의 직접매매 계획 중 살아 있는 종목."""
    from autotrader.plans import CLOSED, load_plans
    out = set()
    for d in (x.parent for x in profiles.glob("*/plans.json")):
        st = (read_json(d / "strategy_plan_trader.json") or {}).get("plans") or {}
        out |= {p["symbol"] for p in load_plans(d) if (st.get(p["id"]) or {}).get("status", "wait") not in CLOSED}
    return out


def rule_symbols(profiles: Path) -> set:
    """규칙들이 가졌거나 오늘 주문한 종목."""
    return {s for f in profiles.glob("*/strategy_rule_basket.json") for s in (read_json(f) or {}).get("own") or []}


def too_late(day: str) -> str:
    return f"{int(day[5:7])}월 종목표는 시작할 때가 지났습니다. 다음 달 종목표부터 삽니다."


class RuleBasket(Strategy):
    name = "rule_basket"
    markets = ["KR"]

    def decide(self, ctx: Context) -> List[Intent]:
        if ctx.mode != "paper":
            raise RuntimeError("rule_basket 은 모의투자 전용이다 — 실계좌 전환은 별도 결정")
        if not (OPEN <= ctx.now.time() < CLOSE):
            return []
        rule, capital, st, sdir = ctx.params["rule"], float(ctx.params["capital"]), ctx.state, Path(ctx.state_dir)
        today, slots = ctx.now.strftime("%Y-%m-%d"), RULES[rule]["slots"]

        def note(key: str, text: str) -> None:              # 알림은 노트마다 텔레그램으로 간다 — 같은 말은 하루 한 번
            seen = st.setdefault("noted", {})
            if seen.get(key) != today:
                seen[key] = today
                ctx.notes.append(text)

        book, cyc = read_json(sdir / "fills.json"), latest(rule)
        st["why"] = "체결 기록을 준비하는 중입니다" if book is None else "종목표를 아직 받지 못했습니다" if cyc is None else ""
        if st["why"]:                                       # 체결 원장이 생기기 전에 낸 주문은 원장이 세지 않는다 — 스냅샷이 먼저다
            return []
        rows = Ledger(sdir).rows()
        acc = account(rows, book, set(st.get("settled") or []), today)
        own, st["settled"] = acc["own"], sorted(acc["settled"])
        day, names = cyc
        age = lambda d: (ctx.now.date() - date.fromisoformat(d)).days      # noqa: E731
        if day > st.get("cycle", ""):
            if 0 <= age(day) <= ENTER_DAYS:
                if acc["unsure"]:
                    note("unsure", f"체결을 확인하지 못한 종목이 있어 새 종목표를 시작하지 않았다: {', '.join(sorted(acc['unsure']))} — fills-sync --days 30")
                    return []
                st.update(cycle=day, names=names, slot=equity(acc, capital, snap_prices(sdir)) / slots, skip={})
            else:
                st["why"] = too_late(day)
                if own:
                    note("late", f"{day} 종목표가 {ENTER_DAYS}일 넘게 늦어 교체하지 않았다")
        names = st.get("names")
        sent = {r.get("symbol") for r in rows if r.get("day") == today and r.get("kind") not in ("void", "hold")}
        st["own"] = sorted(set(own) | sent | acc["unsure"])
        if not names:
            return []

        out: List[Intent] = []
        free = lambda s: s not in sent and s not in acc["unsure"] and len(out) < PER_RUN      # noqa: E731
        for s in sorted(set(own) - set(names)):
            if not free(s):
                continue
            have = ctx.positions("KR")
            q = min(own[s]["qty"], have[s].qty if s in have else 0)
            if q < own[s]["qty"]:
                note("gone:" + s, f"{s} 계좌 수량이 기록보다 적다(기록 {own[s]['qty']} · 계좌 {q}) — 있는 만큼만 판다")
            if q > 0:
                out.append(Intent(s, "SELL", q, market="KR", order_type="market", reason=f"rule:{rule} 종목표에서 빠짐"))
        if age(st["cycle"]) <= ENTER_DAYS:
            cash, busy, skip = capital + acc["flow"] - acc["hold"], plan_symbols(sdir.parent), st.setdefault("skip", {})
            fills = book.get("fills") or {}
            for s in names:
                mine = [r for r in rows if r.get("kind") == "order" and r["symbol"] == s and r["side"] == "BUY" and str(r["day"]) >= st["cycle"]]
                left = max(int(r["qty"]) for r in mine) - sum(int(float((fills.get(r["orderNo"]) or {}).get("qty") or 0)) for r in mine) if mine else None
                if s in skip or not free(s) or (left is None and s in own) or (left is not None and left <= 0) or s in busy:
                    continue
                try:
                    px = ctx.quote(s, "KR")
                except Exception:                           # noqa: BLE001 — 시세를 모르면 이번에는 건너뛴다
                    continue
                if px <= 0:
                    continue
                q = left if left is not None else int(st["slot"] // px)
                if q < 1:
                    skip[s] = "한 주가 비싸 안 삼"
                    continue
                q = min(q, int(cash // px))                 # 판 돈은 체결이 확인된 뒤에 쓴다
                if q < 1:
                    continue
                cash -= q * px
                out.append(Intent(s, "BUY", q, market="KR", order_type="market", reason=f"rule:{rule} {'덜 산 만큼' if left else '새로 편입'}"))
        st["own"] = sorted(set(st["own"]) | {i.symbol for i in out})
        return out


def view(cfg: dict, names: Dict[str, str], now: datetime) -> dict:
    """폰 '규칙' 카드 하나. 계좌번호·예수금은 넣지 않는다."""
    from autotrader.config import kill_file, state_dir
    sdir, rule, capital = state_dir(cfg), cfg["params"]["rule"], float(cfg["params"]["capital"])
    st, rows, book = read_json(sdir / "strategy_rule_basket.json") or {}, Ledger(sdir).rows(), read_json(sdir / "fills.json")
    today = now.strftime("%Y-%m-%d")
    acc, px, cyc = account(rows, book, set(st.get("settled") or []), today), snap_prices(sdir), latest(rule)
    started, cur, items = bool(st.get("names")), st.get("names") or (cyc[1] if cyc else []), []
    err = {r["symbol"] for r in rows if r.get("kind") == "error" and r.get("day") == today}
    can_buy = started and (now.date() - date.fromisoformat(st["cycle"])).days <= ENTER_DAYS
    for s in sorted(set(cur) | set(acc["own"]), key=lambda s: (s not in acc["own"], names.get(s, s))):
        o = acc["own"].get(s)
        why = ("체결 확인 필요" if s in acc["unsure"] else "오늘 주문 실패" if s in err else "팔 예정" if o and started and s not in cur else "" if o
               else (st.get("skip") or {}).get(s) or ("살 예정" if can_buy else "안 삼" if started else "종목표"))
        items.append({"n": names.get(s) or s, "qty": o["qty"] if o else None, "avg": round(o["cost"] / o["qty"]) if o else None, "px": px.get(s), "why": why})
    eq, old = equity(acc, capital, px), bool(cyc) and (now.date() - date.fromisoformat(cyc[0])).days > ENTER_DAYS
    return {"id": cfg["profile"], "ko": RULES[rule]["ko"], "about": RULES[rule]["about"], "auto": cfg["auto"], "killed": kill_file(cfg).exists(),
            "cap": capital, "day": st.get("cycle") or (cyc[0] if cyc else None), "started": started, "ret": round((eq / capital - 1) * 100, 2) if acc["own"] or acc["flow"] else None,
            "cash": round(capital + acc["flow"]), "why": too_late(cyc[0]) if old and not started else st.get("why", ""), "items": items}


STRATEGY = RuleBasket
