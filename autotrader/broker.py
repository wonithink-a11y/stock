"""브로커 인터페이스와 테스트용 FakeBroker.

엔진은 이 인터페이스만 안다. 브로커마다(KIS 등) 이걸 구현한다. 조회는 부작용이 없고, 주문/취소는
`dry_run` 을 받는다 — 엔진은 `--execute` 가 아니면 항상 dry_run=True 로 부른다.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from .models import Intent, OpenOrder, Position


class Broker:
    name = "base"
    mode = "paper"
    tracks_orders = False                              # orders() 로 주문내역을 줄 수 있나 — True 면 엔진이 결과 모르는 주문을 되찾는다

    def orders(self, market: str, start: str, end: str) -> List[dict]:
        """기간의 **모든** 주문(미체결·거절 포함): fills 의 칸 + ordQty(주문 수량, 못 읽으면 0) · at(접수 시각 KST YYYYMMDDHHMMSS, 모르면 "")."""
        raise NotImplementedError

    def positions(self, market: str) -> List[Position]:
        raise NotImplementedError

    def cash(self, market: str, ref_symbol: Optional[str] = None) -> float:
        """주문가능 현금(시장 통화). 해외는 KIS 가 종목·가격을 넣어야 계산하므로 ref_symbol 이 필요하다."""
        raise NotImplementedError

    def open_orders(self, market: str) -> List[OpenOrder]:
        raise NotImplementedError

    def fills(self, market: str, start: str, end: str) -> List[dict]:
        """기간 체결내역: [{orderNo, symbol, side, qty(누적 체결), price(평균 체결가), day}]."""
        raise NotImplementedError

    def quote(self, symbol: str, market: str) -> float:
        raise NotImplementedError

    def market_info(self, market: str, symbols: List[str], days: int = 1) -> Dict[str, dict]:
        """종목별 {value24h(24시간 거래대금, 원), warning(투자유의 등)} + days>1 이면 value_avg(최근 days 일 일평균 거래대금, 오늘 제외) — 조회 전용. 지원 안 하는 브로커는 NotImplementedError."""
        raise NotImplementedError

    def place(self, intent: Intent, dry_run: bool = True) -> dict:
        raise NotImplementedError

    def cancel(self, order: OpenOrder, dry_run: bool = True) -> dict:
        raise NotImplementedError

    def order_fill(self, order_no: str, market: str) -> dict:
        """주문 하나의 누적 체결: {qty(체결 수량), price(평균 체결가, 없으면 0), fee, state}. 지원 안 하는 브로커는 NotImplementedError."""
        raise NotImplementedError


class FakeBroker(Broker):
    """메모리 브로커 — 회귀 테스트용. 호출을 전부 기록한다."""
    name = "fake"
    tracks_orders = True

    def __init__(self, positions: Optional[Dict[str, List[Position]]] = None,
                 cash: Optional[Dict[str, float]] = None,
                 quotes: Optional[Dict[str, float]] = None,
                 open_orders: Optional[List[OpenOrder]] = None,
                 cancel_removes: bool = True, place_fails: bool = False,
                 info: Optional[Dict[str, dict]] = None):
        self._pos = positions or {}
        self._cash = cash or {}
        self._quotes = quotes or {}
        self._open = list(open_orders or [])
        self.cancel_removes = cancel_removes
        self._info = info or {}                    # 테스트가 마켓 정보(거래대금·유의)를 직접 넣는다
        self.place_fails = place_fails
        self.placed: List[dict] = []
        self.cancelled: List[dict] = []
        self._seq = 1000
        self.fill_rows: List[dict] = []            # 테스트가 체결을 직접 넣는다

    def positions(self, market):
        return list(self._pos.get(market, []))

    def cash(self, market, ref_symbol=None):
        return float(self._cash.get(market, 0.0))

    def open_orders(self, market):
        return [o for o in self._open if o.market == market]

    def orders(self, market, start, end):
        return [{"orderNo": p["orderNo"], "symbol": p["symbol"], "side": p["side"], "ordQty": p["qty"], "qty": 0,
                 "price": 0.0, "day": start, "at": ""} for p in self.placed if p["market"] == market]

    def fills(self, market, start, end):
        return [dict(f) for f in self.fill_rows if f.get("market", market) == market]

    def market_info(self, market, symbols, days=1):
        return {s: dict(self._info[s]) for s in symbols if s in self._info}

    def quote(self, symbol, market):
        if symbol not in self._quotes:
            raise KeyError(f"시세 없음: {symbol}")
        return float(self._quotes[symbol])

    def place(self, intent, dry_run=True):
        if dry_run:
            return {"dryRun": True, "symbol": intent.symbol, "side": intent.side, "qty": intent.qty}
        if self.place_fails:
            raise RuntimeError("주문 실패(가짜)")
        self._seq += 1
        rec = {"dryRun": False, "orderNo": str(self._seq), "symbol": intent.symbol,
               "side": intent.side, "qty": intent.qty, "price": intent.limit_price,
               "market": intent.market}
        self.placed.append(rec)
        return rec

    def order_fill(self, order_no, market):
        for f in self.fill_rows:
            if f.get("orderNo") == order_no:
                return {"qty": f["qty"], "price": f["price"], "fee": f.get("fee", 0.0), "state": f.get("state", "done")}
        return {"qty": 0, "price": 0.0, "fee": 0.0, "state": "wait"}

    def cancel(self, order, dry_run=True):
        if dry_run:
            return {"dryRun": True, "orderNo": order.order_no}
        self.cancelled.append({"orderNo": order.order_no, "symbol": order.symbol})
        if self.cancel_removes:
            self._open = [o for o in self._open if o.order_no != order.order_no]
        return {"dryRun": False, "orderNo": order.order_no}
