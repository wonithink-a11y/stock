#!/usr/bin/env python3
"""규칙 자동매매(rule_basket) 회귀 — 키·네트워크·주문 없음. 진짜 엔진(run_once)과 체결 동기화(sync_fills)를 가짜 증권사로 며칠 돌린다.

핀하는 것: 모의만 · 한 번에 5건 · 같은 종목을 두 번 사지 않는다(미체결·체결 모름·다시 실행) · 빠진 종목만 팔고 남은 종목은 안 건드린다 ·
이 규칙이 산 수량만 판다 · 늦은 종목표로는 안 산다 · 계획이 있는 종목은 안 사고, 규칙이 가진 종목에는 계획을 못 적는다 · 폰 요청과 상태.
"""
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autotrader import phone  # noqa: E402
from autotrader.broker import FakeBroker  # noqa: E402
from autotrader.config import ConfigError, kill_file, load_profile, state_dir, validate_config  # noqa: E402
from autotrader.engine import KST, Ledger, run_once  # noqa: E402
from autotrader.models import Position  # noqa: E402
from autotrader.plans import build_plan, save_plans  # noqa: E402
from autotrader.pnl import sync_fills  # noqa: E402
from autotrader.strategies import rule_basket as R  # noqa: E402

bad = 0
ENV = {"KIS_VTS_APP_KEY": "k", "KIS_VTS_APP_SECRET": "s", "KIS_VTS_ACCOUNT_NO": "12345678-01"}
A, B = [f"00{i}000" for i in range(1, 9)], [f"00{i}000" for i in range(3, 11)][:-1] + ["0009K0"]      # 1월 8종목 → 2월: 001·002 빠지고 009·0009K0 들어옴
JAN, FEB = "2027-01-04", "2027-02-01"


def ck(name, ok):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name)


class Mock(FakeBroker):
    """시장가를 바로 체결한다. part[종목] = 그만큼만 체결."""
    def __init__(self, px):
        super().__init__()
        self.px, self.pos, self.log, self.part, self.no = px, {}, [], {}, 0

    def quote(self, s, m): return self.px[s]                                     # noqa: E704
    def cash(self, m, ref=None): return 5e8                                      # noqa: E704
    def open_orders(self, m): return []                                          # noqa: E704
    def positions(self, m): return [Position(symbol=s, market="KR", qty=q, avg_price=1.0, price=self.px[s]) for s, q in self.pos.items() if q]   # noqa: E704
    def fills(self, m, a, b): return [f for f in self.log if a <= f["day"] <= b and f["qty"]]                  # noqa: E704

    def place(self, it, dry_run=True):
        self.no += 1
        q = min(it.qty, self.part.pop(it.symbol, it.qty))
        self.pos[it.symbol] = self.pos.get(it.symbol, 0) + (q if it.side == "BUY" else -q)
        self.log.append({"orderNo": str(self.no), "symbol": it.symbol, "side": it.side, "qty": q, "price": self.px[it.symbol], "day": self.now.strftime("%Y%m%d")})
        return {"orderNo": str(self.no)}


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    R.ROOT = td
    sel_p = td / R.RULES["pbr"]["file"]
    sel_p.parent.mkdir(parents=True)

    def table(**by):                                                             # 날짜(d20270104=[종목]) → selection.json 모양
        sel = {}
        for d, ts in by.items():
            for t in ts:
                sel.setdefault(t, []).append({"date": f"{d[1:5]}-{d[5:7]}-{d[7:]}", "holdSessions": 21})
        sel_p.write_text(json.dumps({"selection": sel}), encoding="utf-8")
        R.stockcard._cache.clear()

    main_p, pd, sd = td / "main.json", td / "profiles", td / "st"
    pd.mkdir()
    ex = lambda n: json.loads((ROOT / f"autotrader/profiles.example/{n}.json").read_text(encoding="utf-8"))   # noqa: E731
    main_p.write_text(json.dumps({**ex("plans"), "strategy": "target_weights", "params": {}, "state_dir": str(sd)}), encoding="utf-8")
    (pd / "plans.json").write_text(json.dumps(ex("plans")), encoding="utf-8")
    (pd / "rule-pbr.json").write_text(json.dumps(ex("rule-pbr")), encoding="utf-8")
    table(d20261201=["099990"], d20270104=A)
    prof = lambda: load_profile(main_p, "rule-pbr")                              # noqa: E731
    psd = state_dir(prof())
    psd.mkdir(parents=True)
    px = {**{s: 10_000.0 + 1000 * i for i, s in enumerate(sorted(set(A + B)))}, "004000": 400_000.0}
    bk = Mock(px)

    def go(at, execute=True, sync=True):
        now = datetime.fromisoformat(at).replace(tzinfo=KST)
        bk.now = now
        rep = run_once(prof(), bk, R.RuleBasket(), execute=execute, env=ENV, now=now, sleep=lambda s: None)
        if rep["errors"]:
            print("   오류", rep["errors"])
        if sync:
            snap = {"at": now.isoformat(), "markets": {"KR": {"positions": [{"symbol": s, "qty": q, "avgPrice": 1, "price": px[s]} for s, q in bk.pos.items() if q]}}}
            (psd / "snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
            sync_fills(prof(), bk, snap, now)
        return [(i["side"], i["symbol"], i["qty"]) for i in rep["placed" if execute else "planned"]]

    ck("예시 프로필은 꺼진 채 모의로, 허용 종목은 종목표에서", prof()["auto"] == "off" and prof()["mode"] == "paper" and set(prof()["symbol_allowlist"]) == {"099990", *A})
    ck("실계좌로는 설정 자체가 안 된다", any("전용" in e for e in validate_config({**ex("rule-pbr"), "mode": "live"})))
    bk.pos["001000"] = 7                                                         # 같은 계좌에 원래 있던(이 규칙 것이 아닌) 주식
    ck("체결 기록이 없으면 주문하지 않는다", go("2027-01-06T09:10") == [] and "준비" in phone.status(main_p, datetime.now(KST))["rules"][0]["why"])
    ck("장 밖이면 주문하지 않는다", go("2027-01-06T08:30") == [])
    save_plans(state_dir(load_profile(main_p, "plans")), [{"id": "x", "symbol": "002000", "entryLow": 1, "entryHigh": 2, "stop": .5, "target": 4, "qty": 1, "validUntil": "2099-01-01"}])
    ck("계획만: 살 것을 보이되 주문은 없다", len(go("2027-01-06T09:15", execute=False)) == 5 and not Ledger(psd).rows())
    slot = 1e7 / 30
    bk.part["005000"] = 3
    d1 = go("2027-01-06T09:20")
    ck("한 번에 5건, 종목당 투자금 ÷ 30", len(d1) == 5 and all(s == "BUY" and q == int(slot // px[t]) for s, t, q in d1))
    d2 = go("2027-01-06T09:25", sync=False)
    ck("나머지만 산다. 비싼 종목·계획이 있는 종목은 뺀다", sorted(t for _, t, _ in d1 + d2) == sorted(set(A) - {"004000", "002000"}))
    ck("체결 조회 전에 다시 돌아도 또 사지 않는다", go("2027-01-06T09:30", sync=False) == [] and go("2027-01-06T09:35") == [])
    v = phone.status(main_p, datetime(2027, 1, 6, 9, 40, tzinfo=KST))["rules"][0]
    why = {i["n"]: i["why"] for i in v["items"]}
    ck("폰 상태: 보유·못 산 이유·투자금", v["started"] and v["day"] == JAN and v["cap"] == 1e7 and "비싸" in "".join(why.values()) and sum(i["qty"] is not None for i in v["items"]) == 6)
    want5 = int(slot // px["005000"])
    go("2027-01-06T15:14")
    ck("장중 조회만으로는 덜 산 주문이 끝났다고 보지 않는다", go("2027-01-07T09:10", sync=False) == [])
    bk.now = datetime(2027, 1, 7, 15, 50, tzinfo=KST)
    sync_fills(prof(), bk, {"markets": {"KR": {"positions": []}}}, bk.now)
    ck("마감 뒤 확인되면 다음 날 덜 산 만큼만 더 산다", go("2027-01-08T09:10") == [("BUY", "005000", want5 - 3)])
    ck("다 샀으면 아무것도 안 한다", go("2027-01-11T09:10") == [])
    own = R.account(Ledger(psd).rows(), R.read_json(psd / "fills.json"), set(), "2027-01-11")["own"]
    ck("규칙이 가진 종목에는 새 계획을 못 적는다", "규칙 자동매매" in build_plan({"symbol": "003000"}, {**load_profile(main_p, "plans"), "symbol_allowlist": ["003000"]}, datetime.now(KST), 0)[1])

    # ---- 다음 달 교체
    table(d20261201=["099990"], d20270104=A, d20270201=B)
    f1 = go("2027-02-03T09:10")
    n1 = own["001000"]["qty"]
    ck("빠진 종목은 이 규칙이 산 수량만 판다(원래 있던 7주는 남긴다)", ("SELL", "001000", n1) in f1 and bk.pos["001000"] == 7)
    new = {t for s, t, _ in f1 if s == "BUY"}
    ck("새 종목만 사고 남은 종목은 건드리지 않는다", new == {"009000", "0009K0"} and {t for _, t, _ in f1} == {"001000", *new} and go("2027-02-03T09:15") == [])
    acc = R.account(Ledger(psd).rows(), R.read_json(psd / "fills.json"), set(), "2027-02-03")
    ck("평가금액 = 투자금(값이 안 변했고 비용 전)", abs(R.equity(acc, 1e7, px) - 1e7) < 1e-6 and acc["own"].keys() == {"003000", "005000", "006000", "007000", "008000", *new})
    ck("체결 조회가 끊겨 있으면 그 종목은 다시 주문하지 않는다", R.account([{"kind": "order", "executed": True, "orderNo": "z", "symbol": "Q", "day": "2027-01-02", "qty": 5, "side": "BUY"}],
       {"fills": {}, "sync": {"at": "2027-02-03T15:50:00", "lookbackDays": 7}}, set(), "2027-02-03")["unsure"] == {"Q"})
    table(d20270201=B, d20270302=A)
    ck("15일 늦게 온 종목표로는 사고팔지 않는다", go("2027-03-17T09:10") == [])

    # ---- 폰 요청
    now = datetime.now(KST)
    N = int(now.timestamp() * 1000)
    run = lambda *c, at=now: phone.apply(main_p, [dict(zip(("n", "op", "id"), x)) for x in c], at)   # noqa: E731
    ck("폰: 모의 주문 켜기·계획만·끄기", "켰습니다" in run((N, "rule", "rule-pbr:execute"))[0] and prof()["auto"] == "execute" and load_profile(main_p, "plans")["auto"] == "dry"
       and run((N + 1, "rule", "rule-pbr:dry")) and prof()["auto"] == "dry" and run((N + 2, "rule", "rule-pbr:off")) and prof()["auto"] == "off")
    ck("폰: 먼저 누른 켜기가 늦게 와도 무시", run((N - 9, "rule", "rule-pbr:execute")) == [] and prof()["auto"] == "off")
    late = now + timedelta(minutes=30)
    ck("폰: 30분 늦은 켜기는 버리고 끄기는 한다", "늦게" in run((N + 3, "rule", "rule-pbr:execute"), at=late)[0] and "껐습니다" in run((N + 4, "rule", "rule-pbr:off"), at=late)[0])
    ck("폰: 모르는 규칙·계획 프로필·모르는 값은 거부", all("모르는" in m for m in run((N + 5, "rule", "plans:execute"), (N + 6, "rule", "rule-pbr:live"), (N + 7, "rule", "x"))))
    run((N + 8, "rule", "rule-pbr:execute"))
    for f in (sd / "KILL", kill_file(prof()), kill_file(load_profile(main_p, "plans"))):
        f.write_text("x", encoding="utf-8")
    ck("긴급 정지 중에는 규칙도 안 켠다", "긴급 정지" in run((N + 9, "rule", "rule-pbr:execute"))[0])
    n2 = int(datetime.now().timestamp() * 1000) + 5000
    ck("긴급 정지를 풀면 규칙도 꺼진 채로 남는다", "해제" in run((n2, "resume"), at=now + timedelta(seconds=6))[0] and prof()["auto"] == "off" and not kill_file(prof()).exists())
    s = json.dumps(phone.status(main_p, now))
    ck("상태에 계좌번호가 없고 60,000자보다 훨씬 작다", "12345678" not in s and len(s) < 20000)
    (pd / "rule-pbr.json").write_text(json.dumps({**ex("rule-pbr"), "mode": "live"}), encoding="utf-8")
    try:
        prof(); ck("실계좌로 고친 규칙 프로필은 못 읽는다", False)
    except ConfigError:
        ck("실계좌로 고친 규칙 프로필은 못 읽는다", phone.status(main_p, now)["rules"] == [])
sys.exit(1 if bad else 0)
