"""전략 인터페이스와 로더 — 사용자가 갈아끼우는 자리.

전략은 파일 하나(`autotrader/strategies/<이름>.py`)다. 그 파일에 `STRATEGY` 라는 이름으로 `Strategy` 서브클래스
(또는 인스턴스)를 두면 설정의 `"strategy": "<이름>"` 으로 불려진다. 새 전략은 `_template.py` 를 복사해서 시작한다.

전략이 하는 일은 `decide(ctx)` 에서 **주문 목록(Intent)을 돌려주는 것뿐**이다. 브로커를 직접 부르지 않는다 —
주문은 엔진이 위험 검사(risk.py)를 거쳐 낸다.
"""
from __future__ import annotations

import importlib
import re
from datetime import datetime
from typing import Dict, List, Optional

from .broker import Broker
from .models import Intent, Position


class Strategy:
    name = "unnamed"
    markets = ["KR"]          # 이 전략이 다루는 시장. 설정의 markets 와 교집합만 실행된다.

    def decide(self, ctx: "Context") -> List[Intent]:
        raise NotImplementedError


class Context:
    """전략에 주는 읽기 전용 시야. 조회는 실행 안에서 캐시된다(같은 값을 두 번 묻지 않는다)."""

    def __init__(self, broker: Broker, now: datetime, params: dict, state: dict, state_dir=None):
        self._broker = broker
        self.state_dir = state_dir          # 이 설정(프로필)의 상태 폴더 — 웹이 쓴 입력 파일(plans.json 등)을 읽을 때
        self.now = now                      # KST
        self.mode = broker.mode             # "paper" | "live" — 모의는 LOC 를 못 받는 등 주문 유형이 갈린다
        self.params = params                # 설정의 params
        self.state = state                  # 실행 사이에 유지되는 dict — 전략이 자유롭게 쓴다
        self.notes: List[str] = []          # 사람이 알아야 할 일(청산 지연 등) — 엔진이 리포트에 싣고 run-due 가 텔레그램으로 보낸다
        self.unknown: Dict[tuple, set] = {}  # (시장, 종목) → 결과를 모르는 주문의 방향들 — 엔진이 채운다
        self._pos: Dict[str, Dict[str, Position]] = {}
        self._quote: Dict[tuple, float] = {}
        self._cash: Dict[tuple, float] = {}

    def positions(self, market: str) -> Dict[str, Position]:
        if market not in self._pos:
            self._pos[market] = {p.symbol: p for p in self._broker.positions(market)}
        return self._pos[market]

    def held_back(self, it: Intent) -> bool:
        """결과를 모르는 주문 때문에 지금 내면 안 되는 주문인가. 매도가 불명이면 그 종목 전부를 파는 주문만 낸다 — 두 번 나가도 가진 것보다 못 판다."""
        sides = self.unknown.get((it.market, it.symbol))
        if not sides or it.side == "BUY":
            return bool(sides)
        pos = self.positions(it.market).get(it.symbol)
        return "SELL" in sides and it.qty != (pos.qty if pos else 0)

    def cash(self, market: str, ref_symbol: Optional[str] = None) -> float:
        key = (market, ref_symbol)
        if key not in self._cash:
            self._cash[key] = self._broker.cash(market, ref_symbol)
        return self._cash[key]

    def quote(self, symbol: str, market: str) -> float:
        key = (symbol, market)
        if key not in self._quote:
            self._quote[key] = self._broker.quote(symbol, market)
        return self._quote[key]

    def order_fill(self, order_no: str, market: str) -> dict:
        """우리 주문 하나의 누적 체결(조회 전용) — 시장가 체결 수량을 확인할 때."""
        return self._broker.order_fill(order_no, market)

    def market_info(self, market: str, symbols: List[str], days: int = 1) -> Dict[str, dict]:
        """종목별 24시간 거래대금·투자유의(+ days>1 이면 최근 days 일 일평균 거래대금, 조회 전용) — 유니버스를 고를 때."""
        return self._broker.market_info(market, symbols, days)


_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def load_strategy(name: str) -> Strategy:
    """`autotrader.strategies.<name>` 의 STRATEGY 를 불러온다. 이름은 소문자·숫자·밑줄만(경로 조작 방지)."""
    if not _NAME.match(name or ""):
        raise ValueError(f"전략 이름은 소문자로 시작하는 [a-z0-9_] 만 가능: {name!r}")
    mod = importlib.import_module(f"autotrader.strategies.{name}")
    s = getattr(mod, "STRATEGY", None)
    if s is None:
        raise ValueError(f"autotrader/strategies/{name}.py 에 STRATEGY 가 없다")
    s = s() if isinstance(s, type) else s
    if not isinstance(s, Strategy):
        raise ValueError(f"STRATEGY 가 Strategy 서브클래스가 아니다: {name}")
    return s
