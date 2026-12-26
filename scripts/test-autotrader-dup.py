#!/usr/bin/env python3
"""중복 주문 회귀 — 주문을 내는 도중 어디서 끊겨도 같은 주문이 두 번 나가지 않는다. 키·네트워크·실주문 없음(가짜 증권사).

2026-12-27 재현: 증권사는 체결했는데 응답이 끊기거나, 보낸 뒤 기록 전에 프로그램이 죽으면 같은 종목을 또 샀다(30주 → 60주).
규칙 매매(rule_basket)와 내 계획(plan_trader)을 같은 상황으로 며칠 돌려 **증권사 쪽 실제 수량**으로 판정한다.
"""
import json
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autotrader import cli, engine as E  # noqa: E402
from autotrader import kis  # noqa: E402
from autotrader.broker import FakeBroker  # noqa: E402
from autotrader.config import load_profile, state_dir  # noqa: E402
from autotrader.models import OpenOrder, Position  # noqa: E402
from autotrader.plans import save_plans  # noqa: E402
from autotrader.pnl import sync_fills  # noqa: E402
from autotrader.strategies import plan_trader as P, rule_basket as R  # noqa: E402

bad = 0
ENV = {"KIS_VTS_APP_KEY": "k", "KIS_VTS_APP_SECRET": "s", "KIS_VTS_ACCOUNT_NO": "12345678-01"}
S, T = "001000", "002000"
WANT = int(1e7 / 30 // 10_000)          # 규칙이 한 종목에 사는 수량


def ck(name, ok):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name)


class Dead(BaseException):
    """프로그램 강제 종료 — except Exception 에 안 잡힌다."""


class Rejected(RuntimeError):
    rejected = True


class Bank(FakeBroker):
    """시장가를 바로 체결하는 증권사. fault = 다음 S 주문 한 번에 일으킬 사고."""
    def __init__(self):
        super().__init__()
        self.pos, self.log, self.fault, self.no, self.down, self.gate = {}, [], None, 0, False, None

    def quote(self, s, m): return self.px                                        # noqa: E704
    px = 10_000.0
    def cash(self, m, ref=None): return 5e8                                      # noqa: E704
    def positions(self, m): return [Position(symbol=s, market="KR", qty=q, avg_price=1.0, price=self.px) for s, q in self.pos.items() if q]   # noqa: E704

    def orders(self, m, a, b):
        if self.down:
            raise RuntimeError("조회 실패")
        return [dict(o) for o in self.log if a <= o["day"] <= b]

    def fills(self, m, a, b): return [o for o in self.orders(m, a, b) if o["qty"]]                              # noqa: E704

    def open_orders(self, m):
        return [OpenOrder(o["orderNo"], o["symbol"], "KR", o["side"], o["ordQty"], o["qty"], self.px) for o in self.log
                if o["day"] == self.now.strftime("%Y%m%d") and o["qty"] < o["ordQty"]]

    def place(self, it, dry_run=True):
        f = self.fault if it.symbol == S else None
        if f:
            self.fault = None
        if self.gate:
            self.gate()
        if f == "die-before":
            raise Dead()
        if f == "reject":
            raise Rejected("주문가능금액 부족")
        if f == "lost-before":                      # 증권사에 닿지도 않았다
            raise TimeoutError("connect timed out")
        if it.side == "SELL" and it.qty > self.pos.get(it.symbol, 0):
            raise Rejected("주문가능수량 부족")
        self.no += 1
        q = {"part": 3, "part-lost": 3, "open-lost": 0}.get(f, it.qty)
        self.pos[it.symbol] = self.pos.get(it.symbol, 0) + (q if it.side == "BUY" else -q)
        self.log.append({"orderNo": f"{self.no:010d}", "symbol": it.symbol, "side": it.side, "ordQty": it.qty, "qty": q, "price": self.px, "day": self.now.strftime("%Y%m%d"), "at": self.now.strftime("%Y%m%d%H%M%S")})
        if f == "die-after":
            raise Dead()
        if f in ("lost", "part-lost", "open-lost"):
            raise TimeoutError("read timed out")
        return {"orderNo": "" if f == "no-number" else f"{self.no:010d}"}

    def by_hand(self, side, q, at, no):                                          # 사용자가 증권사 앱에서 직접 낸 주문
        self.pos[S] = self.pos.get(S, 0) + (q if side == "BUY" else -q)
        self.log.append({"orderNo": no, "symbol": S, "side": side, "ordQty": q, "qty": q, "price": self.px, "day": at[:8], "at": at})

    def bought(self, s=S): return sum(o["ordQty"] for o in self.log if o["symbol"] == s and o["side"] == "BUY")      # noqa: E704


class World:
    """임시 폴더 하나 = 태블릿 한 대. kind 는 rule | plan."""
    def __init__(self, td, kind):
        td = Path(td)
        self.kind, self.name = kind, "rule-pbr" if kind == "rule" else "plans"
        R.ROOT = td
        f = td / R.RULES["pbr"]["file"]
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"selection": {s: [{"date": "2027-01-04", "holdSessions": 21}] for s in (S, T)}}), encoding="utf-8")
        R.stockcard._cache.clear()
        self.main, pd = td / "main.json", td / "profiles"
        pd.mkdir()
        ex = lambda n: json.loads((ROOT / f"autotrader/profiles.example/{n}.json").read_text(encoding="utf-8"))   # noqa: E731
        self.main.write_text(json.dumps({**ex("plans"), "strategy": "target_weights", "params": {}, "state_dir": str(td / "st")}), encoding="utf-8")
        plans = ex("plans")
        plans["params"].pop("gates", None)
        plans["symbol_allowlist"] = [S, T]
        (pd / "plans.json").write_text(json.dumps(plans), encoding="utf-8")
        (pd / "rule-pbr.json").write_text(json.dumps(ex("rule-pbr")), encoding="utf-8")
        self.sd = state_dir(self.cfg())
        self.sd.mkdir(parents=True)
        self.bk = Bank()
        if kind == "plan":
            save_plans(self.sd, [{"id": "x", "symbol": S, "entryLow": 9000, "entryHigh": 11000, "stop": 8000, "target": 15000, "qty": 30, "validUntil": "2099-01-01"}])
        self.go("2027-01-05T08:00")

    def cfg(self): return load_profile(self.main, self.name)                     # noqa: E704

    def go(self, at, sync=True):
        """한 번 점검하고 체결을 받아 적는다. 돌려주는 값: 리포트 또는 'dead'."""
        now = self.bk.now = datetime.fromisoformat(at).replace(tzinfo=E.KST)
        try:
            rep = E.run_once(self.cfg(), self.bk, (R.RuleBasket if self.kind == "rule" else P.PlanTrader)(), execute=True, env=ENV, now=now, sleep=lambda s: None)
        except (Dead, OSError):
            rep = "dead"
        if sync and rep != "dead":
            self.sync(now)
        return rep

    def sync(self, now):
        snap = {"at": now.isoformat(), "markets": {"KR": {"positions": [{"symbol": s, "qty": q, "avgPrice": 1, "price": self.bk.px} for s, q in self.bk.pos.items() if q]}}}
        (self.sd / "snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
        self.bk.now = now
        sync_fills(self.cfg(), self.bk, snap, now)

    def close(self, day): self.sync(datetime.fromisoformat(day + "T15:50").replace(tzinfo=E.KST))                # noqa: E704

    def days(self):
        """사고 뒤 사흘을 5분 간격 몇 번씩 돈다."""
        for d in ("2027-01-05", "2027-01-06", "2027-01-07"):
            for hm in ("09:15", "09:20", "14:00"):
                self.go(f"{d}T{hm}")
            self.close(d)

    def rows(self): return E.Ledger(self.sd).rows()                              # noqa: E704

    def knows(self):
        """프로그램이 아는 보유 수량."""
        if self.kind == "rule":
            return (R.account(self.rows(), R.read_json(self.sd / "fills.json"), set(), "2027-01-08")["own"].get(S) or {}).get("qty", 0)
        return ((R.read_json(self.sd / "strategy_plan_trader.json") or {}).get("plans", {}).get("x") or {}).get("heldQty", 0)


def world(kind, fault=None, first="2027-01-05T09:10"):
    td = tempfile.TemporaryDirectory()
    w = World(td.name, kind)
    w.td, w.bk.fault = td, fault
    if first:
        w.first = w.go(first)
    return w


KO = {"rule": "규칙", "plan": "계획"}
for kind in ("rule", "plan"):
    n = {"rule": WANT, "plan": 30}[kind]
    for fault, ko in (("lost", "체결됐는데 응답 유실"), ("die-after", "보낸 직후 강제 종료"), ("no-number", "접수됐는데 주문번호가 비어 옴")):
        w = world(kind, fault)
        w.days()
        ck(f"{KO[kind]} · {ko}: 한 번만 산다({w.bk.bought()}/{n}주)·보유를 안다({w.knows()})", w.bk.bought() == n and w.knows() == n)
        recs = [r for r in w.rows() if r.get("kind") == "order" and r["symbol"] == S]
        ck(f"{KO[kind]} · {ko}: 되찾은 주문은 기록에 한 줄", len(recs) == 1 and recs[0]["orderNo"].strip("0") and recs[0]["day"] == "2027-01-05")

    for fault, ko in (("die-before", "기록한 뒤 보내기 전 강제 종료"), ("lost-before", "증권사에 닿기 전 끊김"), ("reject", "증권사가 거절")):
        w = world(kind, fault)
        w.go("2027-01-05T09:15")
        w.go("2027-01-05T09:20"); w.go("2027-01-05T14:00")
        same = w.bk.bought()
        w.days()
        ck(f"{KO[kind]} · {ko}: 그날은 다시 내지 않고, 다음 날 한 번만 산다(당일 {same}·사흘 {w.bk.bought()}/{n}주)", same == 0 and w.bk.bought() == n == w.knows())

    # 접수는 됐는데 우리 기록 저장이 실패(저장 공간 부족 등)
    w = world(kind, first=None)
    real = E.Ledger.append
    E.Ledger.append = lambda self, rec: (_ for _ in ()).throw(OSError("no space")) if rec.get("kind") == "order" else real(self, rec)
    r = w.go("2027-01-05T09:10")
    E.Ledger.append = real
    w.days()
    ck(f"{KO[kind]} · 접수 뒤 기록 저장 실패: 한 번만 산다({w.bk.bought()}/{n}주)", r == "dead" and w.bk.bought() == n == w.knows())

    # 증권사 조회가 안 되는 동안은 사지 않고, 하루 한 번 알린다
    w = world(kind, "lost")
    w.bk.down = True
    reps = [w.go(f"2027-01-{d}", sync=False) for d in ("05T09:15", "05T09:20", "06T09:10", "06T09:15")]
    notes = [sum("확인" in x for x in r.get("notes") or []) for r in reps]
    ck(f"{KO[kind]} · 확인할 수 없으면 그 종목은 멈추고 하루 한 번 알린다{notes}", w.bk.bought() == n and notes == [1, 0, 1, 0])
    w.bk.down = False
    w.go("2027-01-06T09:20"); w.go("2027-01-06T09:25")
    ck(f"{KO[kind]} · 조회가 살아나면 저절로 풀린다", w.bk.bought() == n == w.knows())

    # 접수만 되고 체결은 안 된 채 응답 유실 + 주문내역 조회 불가 — 보유 수량으로도 알 수 없다
    w = world(kind, "open-lost")
    w.bk.down = True
    w.bk.open_orders = lambda m: []
    broke, E.broker_spent_today = E.broker_spent_today, lambda *a: 0.0            # 한도 조회가 먼저 막아 주는 우연을 뺀다
    for t in ("05T09:15", "06T09:10", "06T09:15", "06T09:20", "07T09:10", "07T09:15"):
        w.go(f"2027-01-{t}", sync=False)
    E.broker_spent_today = broke
    ck(f"{KO[kind]} · 결과를 모르는 동안은 날이 바뀌어도 다시 사지 않는다({w.bk.bought()}/{n}주)", w.bk.bought() == n)

    # 부분체결 + 응답 유실 + 다시 시작
    w = world(kind, "part-lost")
    w.go("2027-01-05T09:15"); w.go("2027-01-05T14:00")
    ck(f"{KO[kind]} · 일부만 체결된 채 응답 유실: 당일 추가 주문 없음", w.bk.bought() == n and w.bk.pos[S] == 3)
    w.close("2027-01-05")
    w.go("2027-01-06T09:10"); w.go("2027-01-06T09:15")
    ck(f"{KO[kind]} · 다음 날에도 목표 수량을 넘지 않는다({w.bk.pos[S]}주)", w.bk.pos[S] == (n if kind == "rule" else 3) and w.knows() == w.bk.pos[S])

    # 미체결로 남아 있는데 다음 점검이 돌아온다
    w = world(kind, "open-lost")
    w.go("2027-01-05T09:15"); w.go("2027-01-05T09:20"); w.go("2027-01-05T14:00")
    ck(f"{KO[kind]} · 미체결이 남아 있으면 또 내지 않는다", w.bk.bought() == n)
    w.close("2027-01-05")
    for hm in ("09:10", "09:15", "09:20", "14:00"):
        w.go(f"2027-01-06T{hm}")
    ck(f"{KO[kind]} · 당일물이 사라진 다음 날 한 번만 다시 산다", w.bk.pos[S] == n == w.knows())

    # 같은 순간 두 개가 돈다
    w = world(kind, first=None)
    inside, got = threading.Event(), []
    w.bk.gate = lambda: (inside.set(), threading.Event().wait(.3))
    cfg, now = w.cfg(), datetime(2027, 1, 5, 9, 10, tzinfo=E.KST)
    w.bk.now = now

    def one():
        try:
            got.append(E.run_once(cfg, w.bk, (R.RuleBasket if kind == "rule" else P.PlanTrader)(), execute=True, env=ENV, now=now, sleep=lambda s: None))
        except E.GateError as e:
            got.append("locked")
    a = threading.Thread(target=one); a.start(); inside.wait(5)
    b = threading.Thread(target=one); b.start(); a.join(); b.join()
    w.bk.gate = None
    w.sync(now); w.days()
    ck(f"{KO[kind]} · 동시에 두 번 실행: 하나만 주문한다({w.bk.bought()}/{n}주)", "locked" in got and w.bk.bought() == n)

# ---- 파는 쪽: 원래 있던 7주는 어떤 경우에도 남는다
for fault in ("lost", "die-after"):
    w = world("plan", first=None)
    w.bk.pos[S] = 7
    w.go("2027-01-05T09:10"); w.go("2027-01-05T09:15")
    w.bk.px, w.bk.fault = 7900.0, fault
    w.go("2027-01-05T09:20")
    w.days()
    ck(f"계획 · 손절 매도 중 {fault}: 산 만큼만 판다(남은 {w.bk.pos[S]}주)", w.bk.pos[S] == 7)

# ---- 주문내역이 늦게 뜬다: 몇 시간 안 보여도 '접수 안 됨'으로 보지 않는다
for kind in ("rule", "plan"):
    n = {"rule": WANT, "plan": 30}[kind]
    w = world(kind, "open-lost")
    real_orders = w.bk.orders
    w.bk.orders, w.bk.open_orders = (lambda m, a, b: [o for o in real_orders(m, a, b) if o["symbol"] != S]), (lambda m: [])
    for hm in ("09:15", "10:00", "14:00", "15:10"):
        w.go(f"2027-01-05T{hm}")
    ck(f"{KO[kind]} · 주문내역에 하루 종일 안 보여도 다시 사지 않고 불명으로 둔다", w.bk.bought() == n and any(r["symbol"] == S for r in E.unresolved(w.rows())))
    w.bk.pos[S] = next(o for o in w.bk.log if o["symbol"] == S)["qty"] = n       # 뒤늦게 체결 — 잔고는 늘었는데 내역은 여전히 없다
    for d in ("06", "07"):
        w.go(f"2027-01-{d}T09:10"); w.go(f"2027-01-{d}T09:15")
    ck(f"{KO[kind]} · 다음 날에도 잔고가 안 맞으면 불명으로 둔다", w.bk.bought() == n and any(r["symbol"] == S for r in E.unresolved(w.rows())))
    w.bk.orders = real_orders
    w.go("2027-01-07T09:20")
    w.go("2027-01-07T09:25")
    ck(f"{KO[kind]} · 며칠 뒤 내역이 나타나면 풀리고, 그때도 또 사지 않는다({w.bk.bought()}/{n}주)", not E.unresolved(w.rows()) and w.bk.bought() == n == w.knows())

# ---- 손절: 불명 주문이 있어도 보유분을 지킨다. 원래 있던 주식은 넘겨 팔지 않는다
for extra in (0, 7):                                                             # 매수 불명(실제로는 30주 체결) + 내역 조회 불가
    w = world("plan", first=None)
    w.bk.pos[S], w.bk.fault = extra, "lost"
    w.go("2027-01-05T09:10")
    w.bk.down, w.bk.px = True, 7900.0
    broke, E.broker_spent_today = E.broker_spent_today, lambda *a: 0.0
    w.go("2027-01-05T09:15", sync=False); w.go("2027-01-05T09:20", sync=False)
    E.broker_spent_today = broke
    ck(f"매수가 불명이어도 체결된 만큼 손절은 나간다(원래 {extra}주 → 남은 {w.bk.pos[S]}주)", w.bk.pos[S] == extra and w.bk.bought() == 30)

for extra in (0, 7):
    for fault in ("die-before", "lost-before"):
        w = world("plan", first=None)
        w.bk.pos[S] = extra
        w.go("2027-01-05T09:10"); w.go("2027-01-05T09:15")
        w.bk.px, w.bk.fault = 7900.0, fault
        w.go("2027-01-05T09:20")
        reps = [w.go(f"2027-01-05T{hm}") for hm in ("09:25", "09:30", "09:55", "10:00")]
        if not extra:
            ck(f"손절 {fault}: 계좌의 그 종목 전부를 파는 주문이면 다시 낸다(남은 {w.bk.pos[S]}주)", w.bk.pos[S] == 0)
            continue
        urgent = [sum("긴급" in x for x in r.get("notes") or []) for r in reps]
        ck(f"손절 {fault}: 다른 주식이 섞여 있으면 멈추고 30분마다 긴급 알림{urgent}", w.bk.pos[S] == 37 and urgent == [1, 0, 1, 0])
        uid = E.unresolved(w.rows())[0]["intent"]
        ck("긴급 알림에 사람이 풀 명령이 들어 있다", uid in " ".join(reps[0]["notes"]) and "resolve" in " ".join(reps[0]["notes"]))
        E.settle(w.cfg(), w.bk, uid, None, w.bk.now)
        w.go("2027-01-05T10:05")
        ck(f"사람이 '접수 안 됨'을 확인하면 바로 다시 손절한다(남은 {w.bk.pos[S]}주)", w.bk.pos[S] == 7)

w = world("plan", first=None)                                                    # 매도 불명 + 내역은 안 보이지만 실제로는 팔렸다
w.bk.pos[S] = 7
w.go("2027-01-05T09:10"); w.go("2027-01-05T09:15")
w.bk.px, w.bk.fault = 7900.0, "lost"
w.go("2027-01-05T09:20")
real_orders = w.bk.orders
w.bk.orders = lambda m, a, b: [o for o in real_orders(m, a, b) if o["side"] == "BUY"]
for t in ("05T09:25", "05T10:00", "06T09:10", "07T09:10"):
    w.go(f"2027-01-{t}")
ck(f"팔렸는데 내역에 없으면 잔고로 알고 더 팔지 않는다(남은 {w.bk.pos[S]}주)", w.bk.pos[S] == 7 and len(E.unresolved(w.rows())) == 1)

# ---- 손으로 낸 주문을 내 것으로 삼지 않는다
def hand(at, q, fault="die-before"):
    w = world("rule", fault)
    w.bk.by_hand("BUY", q, at, "0000000900")
    w.go("2027-01-05T09:15")
    return w, any(r.get("orderNo") == "0000000900" for r in w.rows())


for at, q, ko in (("20270105091000", 5, "수량이 다른"), ("20270105103000", WANT, "수량은 같지만 시각이 다른"), ("", WANT, "시각을 모르는"), ("20270105091000", 0, "수량을 못 읽은")):
    w, took = hand(at or "20270105", q)
    w.bk.log[-1]["at"] = at
    w.days()
    ck(f"{ko} 주문은 자동으로 내 것으로 보지 않고 불명으로 둔다", not took and w.bk.bought() == q and E.unresolved(w.rows()))
w, _ = hand("20270105103000", WANT)
uid = E.unresolved(w.rows())[0]["intent"]
for no, ko in (("0000000001", "다른 종목"), ("0000000999", "없는"), ("0000000900", "")):
    try:
        E.settle(w.cfg(), w.bk, uid, no, w.bk.now); done = True
    except ValueError:
        done = False
    ck(f"사람이 주문번호로 풀기: {ko or '맞는'} 번호는 {'거절' if ko else '받는다'}", done == (not ko))
ck("resolve 명령: 목록은 보여 주고, 답을 안 고르면 풀지 않는다", [cli.main(["--config", str(w.main), "--profile", "rule-pbr", "resolve", *x]) for x in ([], ["x"], ["x", "--none", "--order-no", "1"])] == [0, 2, 2])
ck("이미 푼 주문은 다시 못 푼다", not E.unresolved(w.rows()) and any(r.get("orderNo") == "0000000900" and r["kind"] == "order" for r in w.rows()))
w = world("rule", "lost")
w.bk.by_hand("BUY", WANT, "20270105091030", "0000000900")
w.days()
ck("똑같은 주문이 둘이면 고르지 않고 불명으로 둔다", w.bk.bought() == 2 * WANT and E.unresolved(w.rows()))
try:
    E.settle(w.cfg(), w.bk, E.unresolved(w.rows())[0]["intent"], None, w.bk.now); done = True
except ValueError:
    done = False
ck("같은 주문이 증권사에 보이면 '접수 안 됨'으로 풀 수 없다", not done)

# ---- 다른 실행과 겹친 예약은 다음 점검에서 돈다
w = world("rule", first=None)
c0, ran = w.cfg(), []
sfile = w.sd / "schedule.json"
today = datetime.now(E.KST)
keep = cli.load_env, cli.list_profiles, cli.due_slots, cli._run
cli.load_env, cli.list_profiles = (lambda: {}), (lambda c: ["rule-pbr"])
cli.due_slots = lambda cfg, now, done: [] if "회차" in done else ["회차"]
cli._run = lambda *a: (ran.append(1), (0, {}))[1]
args = type("A", (), {"config": w.main, "execute": True})()
hold, free = threading.Event(), threading.Event()


def holder():
    with E.order_lock(w.sd):
        hold.set(); free.wait(5)


t = threading.Thread(target=holder); t.start(); hold.wait(5)
cli.cmd_run_due(args)
ck("겹치면 돌지 않고 회차도 쓰지 않는다", ran == [] and not sfile.exists())
free.set(); t.join()
cli.cmd_run_due(args); cli.cmd_run_due(args)
ck("다음 점검에서 그 회차를 한 번만 돈다", ran == [1] and json.loads(sfile.read_text(encoding="utf-8")) == ["회차"])
cli.load_env, cli.list_profiles, cli.due_slots, cli._run = keep
with E.order_lock(w.sd):
    ck("예약 실행이 잠근 채 주문까지 이어진다", w.go("2027-01-05T09:10")["placed"])

# ---- 쓰다 만 기록 줄
w = world("rule")
p = w.sd / "ledger.jsonl"
p.write_text(p.read_text(encoding="utf-8") + '{"kind": "inte', encoding="utf-8")
w.days()
ck("쓰다 만 줄이 있어도 다음 기록이 붙어 사라지지 않고 계속 돈다", w.bk.bought() == WANT == w.knows() and w.bk.bought(T) == WANT)

# ---- 한국투자증권: 거절과 '모름'을 가른다
class Resp:
    def __init__(self, code, body): self.status_code, self.body, self.headers = code, body, {}     # noqa: E704
    def json(self):                                                              # noqa: E301
        if self.body is None:
            raise ValueError("not json")
        return self.body


def post_err(resp):
    c = kis.KisClient("paper", "k" * 8, "s", "12345678-01", Path(tempfile.gettempdir()), http=lambda *a, **k: resp, sleep=lambda s: None)
    c._token = "t"
    try:
        c.post("KR", "order", {}, "x", tr_purpose="buy")
    except Exception as e:                                                       # noqa: BLE001
        return bool(getattr(e, "rejected", False))
    return None


ck("한투: 정상 응답의 거절·초당 한도는 거절, 서버 오류·깨진 응답은 모름", [post_err(Resp(200, {"rt_cd": "1", "msg_cd": "40250000"})), post_err(Resp(500, {"rt_cd": "1", "msg_cd": "EGW00201"})),
   post_err(Resp(500, {"rt_cd": "1", "msg_cd": "EGW99999"})), post_err(Resp(502, None)), post_err(Resp(200, {}))] == [True, True, False, False, False])

raw = {"odno": "0000000007", "pdno": S, "sll_buy_dvsn_cd": "02", "ord_qty": "33", "tot_ccld_qty": "0", "avg_prvs": "0", "ord_dt": "20270105", "ord_tmd": "091001"}
b = kis.KisBroker(kis.KisClient("paper", "k" * 8, "s", "12345678-01", Path(tempfile.gettempdir()), http=lambda *a, **k: Resp(200, {"rt_cd": "0", "output1": [raw, {**raw, "odno": "8", "tot_ccld_qty": "33"}]}), sleep=lambda s: None))
b.c._token = "t"
got = b.orders("KR", "20270105", "20270105")
ck("한투: 주문내역에는 미체결도, 체결내역에는 체결만", [(o["orderNo"], o["ordQty"], o["qty"], o["side"], o["at"]) for o in got] == [("0000000007", 33, 0, "BUY", "20270105091001"), ("8", 33, 33, "BUY", "20270105091001")]
   and [f["orderNo"] for f in b.fills("KR", "20270105", "20270105")] == ["8"])
sys.exit(1 if bad else 0)
