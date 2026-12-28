"""엔진 — 게이트 → 정합 → 전략 → 위험 검사 → 주문 → 원장.

한 번의 `run_once` 가 하는 일(순서가 계약이다):
  1. 실행 게이트(config.gate_problems) — 안 맞으면 GateError. 조용히 강등하지 않는다.
  2. 정합: **우리가 낸 주문(원장에 주문번호가 있는 것)만** 다룬다. 사용자가 수동으로 낸 주문은 건드리지 않고,
     그 종목은 건너뛴다. 해외(US)는 우리 미체결을 취소→재조회로 확인, 국내(KR)는 당일물이라 그 종목만 건너뛴다.
  3. 전략 `decide(ctx)` — 주문 목록(Intent)만 받는다.
  4. 주문마다 위험 검사(risk.check_intent)를 통과해야 한다. 킬 스위치는 **주문 직전마다** 다시 본다.
  5. `--execute` 가 아니면 주문하지 않고 계획만 리포트한다(기본).
  6. 주문 실패는 재시도하지 않고 그 실행을 중단한다(중복 주문보다 하루 건너뛰는 게 낫다).

주문은 **보내기 전에** 원장에 `intent` 로 적는다(2026-12-27 — 응답 유실·강제 종료 때 같은 종목을 또 샀다). 주문 하나의 기록:
  intent → order(접수, 주문번호) · error+rejected(증권사 거절) · error(응답 모름) · hold(확인 못 해 알림) · void(접수된 적 없음)
order·거절·void 로 끝나지 않은 intent 는 **불명**이다. 다음 실행이 증권사와 맞춰 보고(`_recover`), 못 맞추면 불명으로 둔다. 불명인 동안 그 종목은
  새 매수 금지 · 매수가 불명이면 매도는 된다(실제 잔고 안에서) · 매도가 불명이면 다시 내지 않고 30분마다 긴급 알림(사람이 `resolve`).
체결·부분체결은 원장이 아니라 fills.json(증권사 체결 조회)이 안다.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import risk
from .broker import Broker
from .config import GateError, REPO_ROOT, effective_params, gate_problems, kill_file, state_dir
from .models import Intent
from .strategy import Context, Strategy

KST = timezone(timedelta(hours=9))
ORDER_GAP_SEC = 1.0
SENT_WINDOW = (timedelta(seconds=-60), timedelta(seconds=180))     # 우리 시계로 보낸 시각과 증권사 접수 시각의 허용 차이
URGENT_EVERY = timedelta(minutes=30)


class Ledger:
    """실행된 주문의 추가 전용 기록(jsonl). 일일 한도의 근거이자 '우리가 낸 주문' 판별의 기준이다."""

    def __init__(self, sdir: Path):
        self.path = Path(sdir) / "ledger.jsonl"

    def append(self, rec: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab+") as f:
            if f.tell() or f.seek(0, os.SEEK_END):
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":                  # 쓰다 죽은 줄에 이어 붙으면 이번 기록까지 못 읽는다
                    f.write(b"\n")
            f.write((json.dumps(rec, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())                         # 주문을 보내기 전에 디스크에 있어야 한다

    def rows(self) -> List[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue                     # 깨진 줄 하나가 전체를 막지 않게(읽기 전용 감사 기록)
        return out

    def order_nos(self) -> set:
        return {r["orderNo"] for r in self.rows()
                if r.get("kind") == "order" and r.get("executed") and r.get("orderNo")}

    def spent_today(self, market: str, day: str) -> float:
        return sum(float(r.get("value") or 0) for r in self.rows()
                   if r.get("kind") == "order" and r.get("executed")
                   and r.get("market") == market and r.get("day") == day)


def unresolved(rows: List[dict]) -> List[dict]:
    """보내려고 적었는데 결과를 모르는 주문들."""
    done = {r.get("intent") for r in rows if r.get("kind") in ("order", "void") or (r.get("kind") == "error" and r.get("rejected"))}
    return [r for r in rows if r.get("kind") == "intent" and r.get("intent") not in done]


class Busy(GateError):
    """다른 실행이 주문하는 중 — 아무것도 하지 않았으니 다음 점검에서 다시 하면 된다."""


_mine = threading.local()


@contextmanager
def order_lock(sdir: Path):
    """주문을 내는 실행은 한 번에 하나(모든 프로필 통틀어). 운영체제 잠금이라 프로그램이 죽으면 저절로 풀린다. 쥔 쪽이 다시 잡는 것은 된다."""
    if getattr(_mine, "held", False):
        yield
        return
    root = sdir.parent.parent if sdir.parent.name == "profiles" else sdir
    root.mkdir(parents=True, exist_ok=True)
    with (root / "order.lock").open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Busy(["다른 실행이 지금 주문하는 중이다 — 이번 실행은 건너뛴다"]) from None
        _mine.held = True
        try:
            yield                                        # 파일이 닫히면 풀린다
        finally:
            _mine.held = False


def _load_state(sdir: Path, name: str) -> dict:
    p = Path(sdir) / f"strategy_{name}.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def _save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")             # 쓰다 죽어도 옛 파일이 남는다 — 상태가 비면 전략이 처음부터 다시 산다
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _reconcile(broker: Broker, market: str, ledger: Ledger, execute: bool, report: dict,
               blocked: set, sleep: Callable[[float], None], tries: int = 3) -> None:
    """미체결 정리. 우리 주문만 취소한다. 취소가 확인되지 않은 종목은 blocked 에 넣어 그날 주문을 막는다."""
    mine_nos = ledger.order_nos()
    open_orders = broker.open_orders(market)
    mine = [o for o in open_orders if o.order_no in mine_nos]
    foreign = [o for o in open_orders if o.order_no not in mine_nos]
    for o in foreign:                                   # 남의(수동) 미체결 — 건드리지 않고 그 종목만 건너뜀
        blocked.add(o.symbol)
        report["skipped"].append({"symbol": o.symbol, "reason": f"사용자 수동 미체결 주문 {o.order_no} 이 있다(건드리지 않음)"})
    if not mine:
        return
    if market == "KR":                                  # 국내 주문은 당일물 — 취소하지 않고 그 종목만 건너뜀
        for o in mine:
            blocked.add(o.symbol)
            report["skipped"].append({"symbol": o.symbol, "reason": f"오늘 낸 미체결 {o.order_no} 이 남아 있다(당일물, 취소 안 함)"})
        return
    report["reconcile"].append({"market": market, "ourOpenOrders": [o.order_no for o in mine], "execute": execute})
    if not execute:
        return                                          # dry-run: 취소하지 않는다, 계획만 남긴다
    for o in mine:
        try:
            broker.cancel(o, dry_run=False)
            report["cancelled"].append({"orderNo": o.order_no, "symbol": o.symbol})
        except Exception as e:                          # noqa: BLE001 — 실패는 아래 재조회가 판정한다
            report["errors"].append(f"취소 실패 {o.order_no}: {e}")
    remaining = []
    for k in range(tries):
        remaining = [o for o in broker.open_orders(market) if o.order_no in {m.order_no for m in mine}]
        if not remaining:
            break
        if k < tries - 1:
            sleep(1.0)
    for o in remaining:
        blocked.add(o.symbol)
        report["skipped"].append({"symbol": o.symbol, "reason": f"취소를 확인하지 못했다({o.order_no}) — 오늘 주문 안 냄"})


def _no(x) -> str:
    return str(x or "").strip().lstrip("0")


def _day(x: str) -> str:
    return f"{x[:4]}-{x[4:6]}-{x[6:8]}"


def _known(ledger: Ledger) -> Dict[tuple, str]:
    """(날짜, 주문번호) → 낸 시각. 같은 계좌를 쓰는 다른 프로필의 주문도 '아는 주문'이다."""
    top = ledger.path.parent.parent
    files = sorted(top.glob("*/ledger.jsonl")) if top.name == "profiles" else [ledger.path]
    return {(r.get("day"), _no(r.get("orderNo"))): str(r.get("ts")) for f in files for r in Ledger(f.parent).rows() if r.get("kind") == "order"}


def _slip(o: dict, rows: List[dict]) -> bool:
    """확인된 취소 전표인가 — 취소 표시가 있고 체결이 없고, 가리키는 원주문이 같은 날·같은 방향으로 내역에 있다. 하나라도 어긋나면 아니다."""
    return bool(o.get("cancel") and o.get("orig") and not o["qty"]
                and any(p is not o and not p.get("cancel") and _no(p["orderNo"]) == _no(o["orig"]) and p["day"] == o["day"] and p["side"] == o["side"]
                        and 0 < o["ordQty"] <= p["ordQty"] for p in rows))


def _touched(o: dict, rows: List[dict], today: str) -> bool:
    """취소·정정이 얽혔거나 그럴 수 있는 주문 — 엔진은 국내 주문을 취소·정정하지 않으므로 사람 손이 닿은 것이다. 저절로 우리 것으로 삼지 않는다."""
    if o.get("cancel") or o.get("orig"):
        return True
    if o["qty"] >= o["ordQty"]:
        return False                                    # 전부 체결됐다
    return any(p.get("orig") and _no(p["orig"]) == _no(o["orderNo"]) and p["day"] == o["day"] for p in rows) \
        or (o.get("left") is not None and o["day"] == today and o["qty"] + o["left"] < o["ordQty"])      # 당일인데 잔량이 사라졌다


def _unclaimed(broker: Broker, r: dict, known: Dict[tuple, str], now: datetime) -> tuple:
    """(그 뒤 이 종목의 증권사 주문 전부, 그중 어느 기록에도 없는 것 — 확인된 취소 전표는 주문이 아니라 뺀다). 해외는 현지 날짜로 와서 하루씩 넓게 본다."""
    d0 = datetime.strptime(r["day"], "%Y-%m-%d") - timedelta(days=r["market"] != "KR")
    rows = [o for o in broker.orders(r["market"], d0.strftime("%Y%m%d"), now.strftime("%Y%m%d")) if o["symbol"] == r["symbol"]]
    for o in rows:
        d = datetime.strptime(o["day"], "%Y%m%d")
        o["ts"] = next((known[k] for k in (((d + timedelta(days=n)).strftime("%Y-%m-%d"), _no(o["orderNo"]))
                                           for n in ((0,) if r["market"] == "KR" else (0, 1, -1))) if k in known), None)
        o["touched"] = _touched(o, rows, now.strftime("%Y%m%d"))
    return rows, [o for o in rows if o["ts"] is None and not _slip(o, rows)]


def _found(r: dict, unclaimed: List[dict]) -> List[dict]:
    """이 주문일 수 있는 것 — 같은 방향이고 수량이 같거나(또는 못 읽었거나)."""
    return [o for o in unclaimed if o["side"] == r["side"] and o["ordQty"] in (r["qty"], 0)]


def _sure(r: dict, o: dict) -> bool:
    """우리가 보낸 바로 그 주문인가 — 수량이 같고 보낸 시각 앞뒤에 접수됐다. 손으로 낸 주문과 가르는 자라 시각을 모르면 아니다."""
    try:
        at = datetime.strptime(o.get("at") or "", "%Y%m%d%H%M%S").replace(tzinfo=KST)
        gap = at - datetime.fromisoformat(r["sentAt"])
    except (KeyError, ValueError):
        return False
    return o["ordQty"] == r["qty"] and SENT_WINDOW[0] <= gap <= SENT_WINDOW[1]


def _balance_ok(r: dict, o: dict, hist: List[dict], held: int) -> bool:
    """내역의 체결과 잔고가 맞는가 — 보내기 전 수량 ± 이 주문과 그 뒤 체결 = 지금 잔고. 보내기 전 수량을 모르는 옛 기록은 묻지 않는다."""
    if r.get("held") is None:
        return True
    after = [x for x in hist if x is o or (x["ts"] >= r["ts"] if x["ts"] else (x.get("at") or "") >= o["at"])]
    return held == r["held"] + sum(x["qty"] * (1 if x["side"] == "BUY" else -1) for x in after)


def _close(ledger: Ledger, r: dict, now: datetime, order_no: Optional[str] = None, by: str = "auto") -> None:
    """결과를 모르던 주문을 닫는다 — 주문번호를 찾았으면 원래 날짜의 order, 접수되지 않았으면 void."""
    base = {k: r[k] for k in ("mode", "strategy", "market", "symbol", "side", "qty", "price", "value", "reason", "clientId", "intent") if r.get(k) is not None}
    if order_no:
        ledger.append({"ts": r["ts"], "day": r["day"], "runId": r.get("runId"), "kind": "order", **base, "orderNo": order_no, "executed": True, "recovered": now.isoformat(), "by": by})
    else:
        ledger.append({"ts": now.isoformat(), "day": now.strftime("%Y-%m-%d"), "kind": "void", **base, "executed": False, "by": by})


def _label(r: dict) -> str:
    return f"{r['symbol']} {'매수' if r['side'] == 'BUY' else '매도'} {r['qty']}주({str(r['ts'])[5:16].replace('T', ' ')})"


def _recover(ctx: Context, broker: Broker, markets: List[str], ledger: Ledger, now: datetime, execute: bool, report: dict) -> None:
    """결과를 모르는 주문을 증권사 주문내역·체결·잔고와 맞춘다. 맞출 수 없으면 불명으로 두고 ctx.unknown 에 넣는다 — 시간이 지났다고 풀지 않는다.

    풀리는 길은 셋뿐이다: ① 수량·시각이 맞고 취소·정정이 얽히지 않은 주문이 내역에 하나 있고 잔고도 맞는다 ② 날이 바뀌었고(국내 주문은 당일물) 내역에 모르는 주문이 없고
    잔고가 '보내기 전 수량 ± 그 뒤 우리 체결'과 정확히 같다 → 접수된 적 없다 ③ 사람이 증권사 앱에서 보고 `resolve` 로 푼다.
    """
    rows = ledger.rows()
    left = [r for r in unresolved(rows) if r["market"] in markets]
    known = _known(ledger) if left else {}
    notes, today = report.setdefault("notes", []) if left else [], now.strftime("%Y-%m-%d")
    for r in left:
        held, why = None, "이번 실행은 주문하지 않아 확인하지 않았다"
        if execute:
            try:
                hist, free = _unclaimed(broker, r, known, now)
                pos = ctx.positions(r["market"]).get(r["symbol"])
                held = pos.qty if pos else 0
                same = _found(r, free)
                sure = len(same) == 1 and _sure(r, same[0]) and not same[0]["touched"]
                if sure and _balance_ok(r, same[0], hist, held):
                    _close(ledger, r, now, same[0]["orderNo"])
                    known[(r["day"], _no(same[0]["orderNo"]))] = r["ts"]
                    notes.append(f"응답을 못 받았던 주문을 증권사 내역에서 찾았다: {_label(r)}")
                    continue
                mine = sum(o["qty"] * (1 if o["side"] == "BUY" else -1) for o in hist if o["ts"] and o["ts"] >= r["ts"])
                if not free and r["day"] < today and r.get("held") is not None and held == r["held"] + mine:
                    _close(ledger, r, now)
                    notes.append(f"접수되지 않은 주문으로 확인했다(주문내역·체결·잔고 일치): {_label(r)}")
                    continue
                why = ("증권사 내역에는 있는데 잔고와 맞지 않는다" if sure else "취소·정정이 얽힌 주문이라 우리 것인지 확실하지 않다" if any(o["touched"] for o in same)
                       else "증권사에 비슷한 주문이 있으나 우리 것인지 확실하지 않다" if same else "증권사 주문내역에 아직 없다" if not free
                       else "이 종목에 우리가 모르는 다른 주문이 있다")
            except Exception as e:                      # noqa: BLE001 — 모르는 것은 '없다'가 아니다
                why = f"증권사 조회 실패({type(e).__name__})"
            # 판 것을 모르는데 주식이 남아 있으면 손절이 비어 있을 수 있다 — 30분마다. 나머지는 하루 한 번.
            urgent = r["side"] == "SELL" and held != 0
            last = max((x["ts"] for x in rows if x.get("kind") == "hold" and x.get("intent") == r["intent"]), default="")
            if not last or (now - datetime.fromisoformat(last) >= URGENT_EVERY if urgent else last[:10] != today):
                ledger.append({"ts": now.isoformat(), "day": today, "kind": "hold", "market": r["market"], "symbol": r["symbol"], "side": r["side"], "qty": r["qty"], "intent": r["intent"], "executed": False})
                prof = f"--profile {ledger.path.parent.name} " if ledger.path.parent.parent.name == "profiles" else ""
                notes.append(f"{'🚨 긴급 — 매도(손절)가 됐는지 모른다' if urgent else '확인 필요 — 주문 결과를 모른다'}: {_label(r)}. {why}. "
                             f"증권사 앱에서 확인한 뒤: python -m autotrader {prof}resolve {r['intent']} --none(접수 안 됨) 또는 --order-no 주문번호")
        ctx.unknown.setdefault((r["market"], r["symbol"]), set()).add(r["side"])
        report["skipped"].append({"symbol": r["symbol"], "reason": f"결과를 모르는 주문이 있다 — {why}"})


def settle(cfg: dict, broker: Broker, intent_id: str, order_no: Optional[str], now: datetime, repo_root: Path = REPO_ROOT) -> str:
    """사람이 증권사 앱에서 확인한 결과로 닫는다. order_no=None 은 '접수 안 됨'. 증권사 내역과 어긋나면 ValueError."""
    sdir = state_dir(cfg, repo_root)
    ledger = Ledger(sdir)
    with order_lock(sdir):
        r = next((x for x in unresolved(ledger.rows()) if x["intent"] == intent_id), None)
        if r is None:
            raise ValueError("그 번호의 결과 모르는 주문이 없다(이미 풀렸을 수 있다)")
        _, free = _unclaimed(broker, r, _known(ledger), now)
        if order_no:
            o = next((o for o in free if _no(o["orderNo"]) == _no(order_no) and not (o.get("cancel") and o.get("orig")) and o["side"] == r["side"] and o["ordQty"] in (r["qty"], 0)), None)
            if o is None:
                raise ValueError("증권사 내역에 그 번호로 종목·방향·수량이 같은 주문이 없다")
            _close(ledger, r, now, o["orderNo"], by="user")
            return f"{_label(r)} = 주문번호 {o['orderNo']} 로 기록했다"
        same = _found(r, free)
        if any(_sure(r, o) or not o["ordQty"] or not o.get("at") for o in same):
            raise ValueError(f"증권사에 같은 주문이 있다({', '.join(o['orderNo'] for o in same)}) — 접수됐다면 --order-no 로 푼다")
        _close(ledger, r, now, by="user")
        return f"{_label(r)} = 접수 안 됨으로 기록했다"


def broker_spent_today(broker: Broker, market: str, allow: set, day: str) -> float:
    """증권사가 아는 오늘 주문 금액 — 체결분(수량×평균가) + 미체결 잔량(잔량×주문가). 허용 종목만(한 종목은 한 프로그램만
    매매하므로 이 프로필의 몫이다). 비어 있으면 전 종목(보수적). 원장(state/ledger.jsonl)은 웹 프로세스가 쓸 수 있는
    폴더에 있어서, 한도의 근거를 원장 하나에만 두지 않는다(보안 재검토 N5)."""
    ymd = day.replace("-", "")
    hit = (lambda s: s in allow) if allow else (lambda s: True)
    v = sum(float(f["qty"]) * float(f["price"]) for f in broker.fills(market, ymd, ymd) if hit(f["symbol"]))
    return v + sum(o.remaining * float(o.price) for o in broker.open_orders(market) if hit(o.symbol))


def run_once(cfg: dict, broker: Broker, strategy: Strategy, *, execute: bool, env: Dict[str, str],
             repo_root: Path = REPO_ROOT, now: Optional[datetime] = None,
             sleep: Callable[[float], None] = time.sleep) -> dict:
    problems = gate_problems(cfg, env, execute, repo_root)
    if problems:
        raise GateError(problems)
    now, sdir = now or datetime.now(KST), state_dir(cfg, repo_root)
    if not execute:
        return _run_once(cfg, broker, strategy, False, repo_root, now, sdir, sleep)
    with order_lock(sdir):
        return _run_once(cfg, broker, strategy, True, repo_root, now, sdir, sleep)


def _run_once(cfg: dict, broker: Broker, strategy: Strategy, execute: bool, repo_root: Path, now: datetime,
              sdir: Path, sleep: Callable[[float], None]) -> dict:
    ledger = Ledger(sdir)
    run_id = now.strftime("%Y%m%d-%H%M%S")
    day = now.strftime("%Y-%m-%d")
    report = {"runId": run_id, "at": now.isoformat(), "mode": cfg["mode"], "execute": execute,
              "strategy": strategy.name, "broker": broker.name, "markets": [],
              "planned": [], "placed": [], "rejected": [], "skipped": [], "reconcile": [],
              "cancelled": [], "errors": [], "status": "ok"}

    state = _load_state(sdir, strategy.name)
    markets = [m for m in cfg["markets"] if m in strategy.markets]
    report["markets"] = markets
    blocked: set = set()
    ctx, t0 = Context(broker, now, effective_params(cfg), state, sdir), time.monotonic()
    _recover(ctx, broker, markets, ledger, now, execute, report)
    for m in markets:
        _reconcile(broker, m, ledger, execute, report, blocked, sleep)

    try:
        intents = [i for i in strategy.decide(ctx) if i.market in markets]
    except Exception as e:                              # noqa: BLE001 — 전략 오류는 주문 없이 종료
        report["errors"].append(f"전략 오류: {type(e).__name__}: {e}")
        report["status"] = "strategy-error"
        intents = []
    if ctx.notes:
        report["notes"] = report.get("notes", []) + list(ctx.notes)
    if execute and intents:                             # 보내기 전에 — 주문한 뒤 죽으면 전략이 '아직 안 샀다'고 다시 판단한다
        _save_json(Path(sdir) / f"strategy_{strategy.name}.json", ctx.state)

    spent_run: Dict[str, float] = {m: 0.0 for m in markets}
    orders_run: Dict[str, int] = {m: 0 for m in markets}
    sold_run: Dict[tuple, int] = {}
    cash_left: Dict[str, float] = {}
    seen: set = set()
    kill = kill_file(cfg, repo_root)
    aborted = False
    bspent: Dict[str, Optional[float]] = {}              # 시장별 증권사 기준 오늘 주문 금액(None = 조회 실패)
    lspent: Dict[str, float] = {}                        # 시장별 원장 기준 오늘 주문 금액 — 실행 시작 시점 고정(이중 집계 방지)

    for it in intents:
        rec = {"symbol": it.symbol, "side": it.side, "qty": it.qty, "market": it.market,
               "orderType": it.order_type, "limitPrice": it.limit_price, "reason": it.reason}
        if aborted:
            report["skipped"].append({**rec, "reason": "앞선 주문 실패로 이번 실행 중단"})
            continue
        if it.symbol in blocked:
            report["skipped"].append({**rec, "reason": "미체결/충돌로 이 종목은 오늘 건너뜀"})
            continue
        if ctx.held_back(it):
            report["skipped"].append({**rec, "reason": "결과를 모르는 주문이 있어 보류"})
            continue
        # 같은 종목·방향이라도 주문유형·가격이 다르면 별개 주문이다(분할매수의 여러 호가). 완전히 같은 것만 중복.
        key = (it.market, it.symbol, it.side, it.order_type, it.limit_price)
        if key in seen:
            report["rejected"].append({**rec, "reason": "같은 실행 안에 같은 종목·방향·가격이 중복"})
            continue
        seen.add(key)
        try:
            last = ctx.quote(it.symbol, it.market)
        except Exception as e:                          # noqa: BLE001
            report["rejected"].append({**rec, "reason": f"시세 조회 실패: {e}"})
            continue
        pos = ctx.positions(it.market).get(it.symbol)
        sellable = (pos.qty if pos else 0) - sold_run.get((it.market, it.symbol), 0)
        held_value = (pos.qty if pos else 0) * last
        if it.side == "BUY" and it.market not in cash_left:
            try:
                cash_left[it.market] = ctx.cash(it.market, it.symbol)
            except Exception as e:                      # noqa: BLE001
                report["rejected"].append({**rec, "reason": f"현금 조회 실패: {e}"})
                continue
        if it.market not in bspent:
            lspent[it.market] = ledger.spent_today(it.market, day)   # 실행 시작 시점 값 — 이후 접수분은 spent_run 이 센다
            try:
                bspent[it.market] = broker_spent_today(broker, it.market, set(cfg.get("symbol_allowlist") or []), day)
            except Exception as e:                      # noqa: BLE001 — 주문이면 막고(fail-closed), dry-run 은 원장만으로
                bspent[it.market] = None if execute else 0.0
                report["errors"].append(f"당일 주문 조회 실패({it.market}) — 한도 교차 확인 불가: {e}"[:200])
        if bspent[it.market] is None:
            report["rejected"].append({**rec, "reason": "당일 주문 조회 실패 — 일일 한도를 교차 확인할 수 없어 주문 안 냄"})
            continue
        why = risk.check_intent(
            it, risk=cfg["risk"][it.market], allowlist=cfg.get("symbol_allowlist", []),
            last_price=last, sellable_qty=sellable, cash=cash_left.get(it.market, 0.0),
            held_value=held_value, spent_today=max(lspent[it.market], bspent[it.market]),
            spent_run=spent_run[it.market], orders_run=orders_run[it.market])
        if why:
            report["rejected"].append({**rec, "reason": why})
            continue
        value = risk.order_value(it, last)
        if execute and kill.exists():                   # 주문 직전마다 킬 스위치를 다시 본다
            report["errors"].append("킬 스위치 감지 — 이번 실행 중단")
            report["status"] = "killed"
            aborted = True
            report["skipped"].append({**rec, "reason": "킬 스위치"})
            continue
        spent_run[it.market] += value
        orders_run[it.market] += 1
        if it.side == "SELL":
            sold_run[(it.market, it.symbol)] = sold_run.get((it.market, it.symbol), 0) + it.qty
        else:
            cash_left[it.market] = cash_left.get(it.market, 0.0) - value
        if not execute:
            report["planned"].append({**rec, "value": round(value, 2), "lastPrice": last})
            continue
        if report["placed"]:                             # 주문 사이 간격 — KIS 모의투자 초당 한도(EGW00201)
            sleep(ORDER_GAP_SEC)                         # 09-28 무한매수 7번째 주문이 걸렸다. 재시도가 아니라 속도만 늦춘다
        base = {"ts": now.isoformat(), "day": day, "runId": run_id, "mode": cfg["mode"], "strategy": strategy.name,
                "market": it.market, "symbol": it.symbol, "side": it.side, "qty": it.qty}
        extra = {"price": it.limit_price if it.limit_price else last, "value": round(value, 2), "reason": it.reason,
                 **({"clientId": it.client_id} if it.client_id else {})}
        tag = {"intent": uuid.uuid4().hex[:12]} if broker.tracks_orders else {}
        if tag:                                          # 못 적으면 예외로 끝난다 = 주문도 안 나간다
            ledger.append({**base, "kind": "intent", **extra, **tag, "executed": False, "held": pos.qty if pos else 0,
                           "sentAt": (now + timedelta(seconds=time.monotonic() - t0)).isoformat()})
        try:
            res = broker.place(it, dry_run=False)
            if tag and not res.get("orderNo"):
                raise RuntimeError("접수 응답에 주문번호가 없다")
        except Exception as e:                          # noqa: BLE001 — 재시도하지 않고 중단
            report["errors"].append(f"주문 실패 {it.symbol}: {e}")
            report["status"] = "order-error"
            aborted = True
            ledger.append({**base, "kind": "error", "executed": False, "error": str(e), **tag,
                           **({"rejected": True} if getattr(e, "rejected", False) else {})})
            continue
        ledger.append({**base, "kind": "order", **extra, "orderNo": res.get("orderNo"), "executed": True, **tag})
        report["placed"].append({**rec, "value": round(value, 2), "orderNo": res.get("orderNo")})

    _save_json(Path(sdir) / f"strategy_{strategy.name}.json", ctx.state)
    _save_json(Path(sdir) / "runs" / f"{run_id}.json", report)
    return report
