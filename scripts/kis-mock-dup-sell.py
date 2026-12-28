#!/usr/bin/env python3
"""KIS **모의계좌** 중복 매도 시험(1주). 실계좌로는 돌지 않는다. 1주 시험(kis-mock-probe.py)의 장치를 그대로 쓴다.

    python scripts/kis-mock-dup-sell.py             # 평일 09:05~15:00 에만. 오늘 접수된 시험 주문이 있으면 안 돈다
    python scripts/kis-mock-dup-sell.py --selftest  # 가짜 증권사로 점검(네트워크·주문 없음)

우리 엔진(통과/실패): 매도가 접수된 직후 강제 종료 → 재시작. 전략이 매번 "팔아라"고 해도 다시 보내지 않는가 — ① 바로 체결된 시장가 ② 미체결 지정가(+10%)
증권사(관찰만): 1주뿐인데 매도를 한 번 더 보내면 받는가 — ③ 앞 매도가 미체결일 때 ④ 다 팔고 0주일 때. 엔진을 거치지 않고 각각 딱 한 번 보낸다
정리: 이 시험이 낸 미체결 매도만 취소하고 남은 1주를 판다. 엔진 주문은 이름표마다 1건, 모두 1주. 결과를 모르면 멈춘다.
초당 건수 초과(EGW00201·00215)는 접수 전에 거절된 것이라 이것만 쉬었다가 다시 한다. 다른 거절은 다시 하지 않는다.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, time as dtime
from pathlib import Path

spec = importlib.util.spec_from_file_location("probe", Path(__file__).with_name("kis-mock-probe.py"))
P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)      # noqa: E702
KST, SYM, Intent, Ledger = P.KST, P.SYM, P.Intent, P.Ledger
P.KEEP += ("ord_unpr", "orgn_odno", "ord_gno_brno", "ord_dvsn_name")
LABELS = {"buy1": "BUY", "sell-die": "SELL", "buy2": "BUY", "limit-die": "SELL", "sell-last": "SELL"}
BUSY = ("EGW00201", "EGW00215")
busy = lambda e: any(x in str(e) for x in BUSY)                              # noqa: E731
no = lambda x: str(x or "").strip().lstrip("0")                              # noqa: E731


class Stubborn(P.Strategy):
    """매도는 이미 냈든 말든 매번 또 내려 한다. 막는 것은 엔진의 몫이다."""
    name, markets = "mock_dup", ["KR"]

    def __init__(self, label, price): self.label, self.price = label, price       # noqa: E704

    def decide(self, ctx):
        side = LABELS[self.label]
        if side == "BUY" and any(r["kind"] == "order" and r.get("reason") == self.label for r in Ledger(ctx.state_dir).rows()):
            return []
        kw = {"order_type": "limit", "limit_price": self.price} if self.label == "limit-die" else {"order_type": "market"}
        return [Intent(SYM, side, 1, reason=self.label, **kw)]


class Guard:
    """이름표마다 1주·1건. 두 번째 시도는 보내지 않고 그 자리에서 끝낸다(종료 코드 9 = 엔진이 못 막았다)."""
    def __init__(self, b, d, label, die): self.b, self.d, self.label, self.die = b, d, label, die      # noqa: E704
    def __getattr__(self, k): return getattr(self.b, k)                      # noqa: E301, E704

    def place(self, it, dry_run=True):
        f = self.d / f"sent-{self.label}.json"
        if dry_run or it.symbol != SYM or it.qty != 1 or it.side != LABELS[self.label] or f.exists():
            (self.d / "DUPLICATE").write_text(f"{self.label} {it.side} {it.symbol} {it.qty}", encoding="utf-8")
            os._exit(9)
        f.write_text("{}", encoding="utf-8")
        try:
            res = self.b.place(it, dry_run=False)
        except Exception as e:
            if getattr(e, "rejected", False) and busy(e):
                f.unlink()                           # 접수 전에 거절됐다 — 이 이름표는 아직 안 쓴 것이다
            raise
        f.write_text(json.dumps({"orderNo": res.get("orderNo"), "at": datetime.now(KST).isoformat()}), encoding="utf-8")
        if self.die:
            os._exit(77)
        return res


class Refused(RuntimeError):
    rejected = True


class Bank(P.FileBank):
    """--selftest 용. 지정가는 안 체결된다. DUP_ACCEPT 면 가진 것보다 많은 매도도 받는다."""
    def _open(self): return [o for o in self.log if o["left"]]               # noqa: E704

    def open_orders(self, m): return [P.OpenOrder(o["orderNo"], SYM, "KR", o["side"], 1, 0, o["price"]) for o in self._open()]      # noqa: E704

    def positions(self, m):
        q = sum(o["qty"] * (1 if o["side"] == "BUY" else -1) for o in self.log)
        return [P.Position(SYM, "KR", q, 80000.0)] if q > 0 else []

    def place(self, it, dry_run=True):
        n, log = datetime.now(KST), self.log
        if os.environ.get("BUSY"):                                           # 주문마다 처음 한 번은 초당 건수 초과
            c = self.f.with_name("busy")
            if not c.exists():
                c.write_text("")
                raise Refused("EGW00201 초당 거래건수를 초과하였습니다.")
            c.unlink()
        free = sum(p.qty for p in self.positions("KR")) - sum(o["side"] == "SELL" for o in self._open())
        if it.side == "SELL" and free < 1 and not os.environ.get("DUP_ACCEPT"):
            raise Refused("SELL 주문: 40240000 모의투자 잔고내역이 없습니다")
        lim = it.order_type == "limit" or (it.side == "SELL" and free < 1)
        log.append({"orderNo": f"{len(log) + 1:010d}", "symbol": SYM, "side": it.side, "ordQty": 1, "qty": 0 if lim else 1, "left": int(lim),
                    "price": it.limit_price or 80000.0, "day": n.strftime("%Y%m%d"), "at": n.strftime("%Y%m%d%H%M%S")})
        self.f.write_text(json.dumps(log))
        return {"orderNo": log[-1]["orderNo"]}

    def drop(self, order_no):
        self.f.write_text(json.dumps([{**o, "left": 0} if o["orderNo"] == order_no else o for o in self.log]))


def setup(d, fake):
    cfg, env, b, raw = P.setup(d, fake)
    cfg["strategy"] = "mock_dup"
    cfg["risk"]["KR"]["price_band_pct"] = 12
    return cfg, env, Bank(d / "bank.json") if fake else b, raw


def cancel(b, raw, o):
    """이 시험이 낸 국내 미체결 매도 하나를 취소한다(모의 전용 — 규격은 KIS 공식 예제 order_rvsecncl)."""
    if isinstance(b, Bank):
        return b.drop(o.order_no)
    if b.mode != "paper" or "openapivts" not in b.c.base or o.symbol != SYM or o.side != "SELL":
        raise SystemExit("중단: 취소 대상이 이 시험의 모의 주문이 아니다")
    org = next(r["ord_gno_brno"] for r in reversed(raw) if no(r.get("odno")) == no(o.order_no) and r.get("ord_gno_brno"))
    P.kis.TR_IDS[("KR", "cancel")] = ("VTTC0013U", "모의 전용")
    P.kis.PATHS[("KR", "cancel")] = "/uapi/domestic-stock/v1/trading/order-rvsecncl"
    b.c.post("KR", "cancel", {"CANO": b.c.cano, "ACNT_PRDT_CD": b.c.prdt, "KRX_FWDG_ORD_ORGNO": org, "ORGN_ODNO": o.order_no, "ORD_DVSN": "00",
                              "RVSE_CNCL_DVSN_CD": "02", "ORD_QTY": "0", "ORD_UNPR": "0", "QTY_ALL_ORD_YN": "Y", "EXCG_ID_DVSN_CD": "KRX"}, f"취소({o.order_no})")


def step(a):
    d = Path(a.dir)
    cfg, env, b, _ = setup(d, a.fake)
    rep = P.run_once(cfg, Guard(b, d, a.step, a.die), Stubborn(a.step, a.price), execute=True, env=env)
    print(json.dumps({k: rep.get(k) for k in ("status", "placed", "rejected", "skipped", "notes", "errors")}, ensure_ascii=False))
    return 0


def main(a):
    now = datetime.now(KST)
    gap = 0.05 if a.fake else 3
    if not a.fake and (now.weekday() >= 5 or not dtime(9, 5) <= now.time() < dtime(15, 0)):
        raise SystemExit(f"중단: 장중이 아니다({now:%m-%d %a %H:%M}) — 주문하지 않았다")
    base = None if a.fake else P.state_dir(P.load_config(P.MAIN)) / "profiles"
    d = Path(a.dir) if a.fake else base / f"mockdup-{now:%Y%m%d-%H%M}"
    for f in [] if a.fake else base.glob(f"mockdup-{now:%Y%m%d}*/ledger.jsonl"):
        old = Ledger(f.parent).rows()
        if P.unresolved(old) or any(r["kind"] == "order" for r in old):
            raise SystemExit(f"중단: 오늘 접수됐거나 결과를 모르는 시험 주문이 있다({f.parent.name}) — 다시 돌리지 않는다")
    cfg, env, b, raw = setup(d, a.fake)
    out = {"at": now.isoformat(), "symbol": SYM, "checks": [], "broker": {}, "runs": []}

    def ck(name, good, info=""):
        out["checks"].append({"name": name, "ok": bool(good), "info": str(info)})
        print(("통과  " if good else "실패  ") + name + (f" — {info}" if info != "" else ""), flush=True)
        return good

    def finish():
        out["raw"], out["result"] = raw, "PASS" if all(c["ok"] for c in out["checks"]) else "FAIL"
        d.mkdir(parents=True, exist_ok=True)
        (d / "report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"결과 {out['result']} · 기록 {d / 'report.json'}")
        return 0 if out["result"] == "PASS" else 1

    def child(label, die=False, price=0):
        for k in range(5):
            time.sleep(gap * (1 + 3 * k))
            code = run(label, die, price)
            if code or not busy(out["runs"][-1]["out"]):
                break
        return code

    def run(label, die, price):
        r = subprocess.run([sys.executable, __file__, "--step", label, "--dir", str(d), "--price", str(price), *(["--die"] if die else []), *(["--fake"] if a.fake else [])],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=240, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out["runs"].append({"label": label, "exit": r.returncode, "out": r.stdout.strip()[-1500:], "err": r.stderr.strip()[-400:]})
        return r.returncode

    ymd = f"{now:%Y%m%d}"
    held = lambda: next((p.qty for p in b.positions("KR") if p.symbol == SYM), 0)      # noqa: E731
    orders = lambda: [o for o in b.orders("KR", ymd, ymd) if o["symbol"] == SYM and no(o["orderNo"]) not in before]      # noqa: E731
    opens = lambda: [o for o in b.open_orders("KR") if o.symbol == SYM and no(o.order_no) not in before]      # noqa: E731
    rows = lambda: Ledger(d).rows()                                          # noqa: E731
    sent = lambda k: no(json.loads(f.read_text(encoding="utf-8")).get("orderNo")) if (f := d / f"sent-{k}.json").exists() else None      # noqa: E731
    done = lambda k: [r for r in rows() if r["kind"] == "order" and r.get("reason") == k]      # noqa: E731

    def wait(want):
        for _ in range(8):
            if held() == want:
                return True
            time.sleep(gap)
        return False

    def crash(label, price=0):
        """접수 직후 강제 종료 → 재시작해 되찾기 → 한 번 더 재시작. 끝까지 1건이어야 한다."""
        code = child(label, die=True, price=price)
        if not ck(f"[{label}] 매도가 접수된 직후 강제 종료됐다", code == 77 and sent(label), f"종료 코드 {code}"):
            return False
        ck(f"[{label}] 보내기 전 기록만 있다(불명)", len(P.unresolved(rows())) == 1 and not done(label))
        t0, codes = time.time(), []
        for _ in range(3 if a.fake else 8):
            codes.append(child(label, price=price))
            if codes[-1] == 9 or not P.unresolved(rows()):
                break
            time.sleep(gap * 4)
        got = done(label)
        good = ck(f"[{label}] 재시작 뒤 같은 주문을 되찾았다", len(got) == 1 and no(got[0]["orderNo"]) == sent(label), f"재시작 {len(codes)}번, {time.time() - t0:.0f}초")
        codes.append(child(label, price=price))
        n = sum(no(o["orderNo"]) not in {sent(k) for k in LABELS if k != label} for o in orders())
        return ck(f"[{label}] 전략이 매번 다시 팔라고 해도 증권사 주문은 1건", n == 1 and 9 not in codes, f"재시작 {len(codes)}번, 주문 {n}건") and good

    def again(key, it):
        """엔진을 거치지 않고 매도를 딱 한 번 더 보낸다. 받는지 보기만 한다."""
        n0, o0 = len(orders()), len(opens())
        for k in range(5):
            time.sleep(gap * (1 + 3 * k))
            try:
                r = {"accepted": True, "orderNo": b.place(it, dry_run=False).get("orderNo")}
            except Exception as e:                   # noqa: BLE001
                r = {"accepted": False if getattr(e, "rejected", False) else None, "message": str(e)}
            if r["accepted"] is not False or not busy(r["message"]):
                break
        else:
            r["accepted"] = None                     # 끝까지 건수 초과 — 중복을 받는지는 모른다
        time.sleep(gap)
        r.update(newOrders=len(orders()) - n0, held=held(), open=len(opens()))
        out["broker"][key] = r
        print(f"관찰  {key} — {json.dumps(r, ensure_ascii=False)}", flush=True)
        return ck(f"{key}: 접수 여부를 분명히 알았다", (r["accepted"] is True and r["newOrders"] == 1) or (r["accepted"] is False and r["open"] == o0), r)

    def clear():
        for k in range(5):
            left = opens()
            if not left:
                return True
            for o in left:
                time.sleep(gap * (1 + k))
                try:
                    cancel(b, raw, o)
                except Exception as e:               # noqa: BLE001 — 다시 조회해 판정한다
                    print(f"취소 실패 {o.order_no}: {type(e).__name__} {e}", flush=True)
            time.sleep(gap)
        return not opens()

    # 0) 사전 확인
    before = set()
    top = d.parent if a.fake else d.parents[1]
    unk = [f.parent.name for f in top.rglob("ledger.jsonl") if P.unresolved(Ledger(f.parent).rows())]
    kills = [] if a.fake else [k for k in (P.kill_file(P.load_config(P.MAIN)), P.kill_file(P.load_profile(P.MAIN, "plans"))) if k.exists()]
    if not all([ck("긴급 정지가 꺼져 있다", not kills), ck("계좌에 미체결 주문이 없다", not b.open_orders("KR")), ck("이 PC 기록에 결과 모르는 주문이 없다", not unk, ",".join(unk)),
                ck("시험 종목을 갖고 있지 않다", held() == 0)]):
        return finish()
    before = {no(o["orderNo"]) for o in orders()}
    d.mkdir(parents=True, exist_ok=True)

    # 1) 바로 체결되는 시장가 매도
    child("buy1")
    if not ck("매수 1주(첫 번째)", wait(1) and len(done("buy1")) == 1) or not crash("sell-die") or not ck("시장가 매도 뒤 잔고 0주", wait(0)):
        return finish()
    # 2) 미체결 지정가 매도 → 그 상태에서 한 번 더
    child("buy2")
    if not ck("매수 1주(두 번째)", wait(1) and len(done("buy2")) == 1):
        return finish()
    price = int(b.quote(SYM, "KR") * 1.10 // 5 * 5)
    good = crash("limit-die", price)
    good = ck("지정가 매도가 미체결로 남아 있고 잔고는 1주", len(opens()) == 1 and held() == 1, f"지정가 {price:,}원") and good
    if good:
        good = again("앞 매도가 미체결일 때 한 번 더", Intent(SYM, "SELL", 1, order_type="limit", limit_price=price, reason="dup-raw"))
    # 3) 정리
    if not ck("이 시험의 미체결 매도를 모두 취소했다", clear()) or not good or P.unresolved(rows()):
        return finish()                              # 모르는 것이 있으면 팔지 않는다 — 사람이 본다
    child("sell-last")
    if not ck("마지막 1주 매도, 잔고 0주", wait(0) and len(done("sell-last")) == 1):
        return finish()
    again("다 팔고 0주일 때 한 번 더", Intent(SYM, "SELL", 1, order_type="market", reason="dup-raw"))
    ck("최종 잔고 0주, 미체결 없음", clear() and held() == 0)
    ck("불명 주문 없음, 엔진의 중복 시도 없음", not P.unresolved(rows()) and not (d / "DUPLICATE").exists())
    return finish()


def selftest():
    bad = 0
    a1, a2 = "앞 매도가 미체결일 때 한 번 더", "다 팔고 0주일 때 한 번 더"
    for ko, env, want, n, acc in (("증권사가 중복을 거절", {}, 0, 5, (False, False)), ("증권사가 중복을 받음 → 취소하고 정리", {"DUP_ACCEPT": "1"}, 0, 7, (True, True)),
                                  ("주문마다 처음은 초당 건수 초과", {"BUSY": "1"}, 0, 5, (False, False)),
                                  ("접수 시각이 비어 옴 → 불명이라 멈춤", {"PROBE_NOTIME": "1"}, 1, 2, (None, None))):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "profiles" / "dup"
            r = subprocess.run([sys.executable, __file__, "--fake", "--dir", str(d)], capture_output=True, encoding="utf-8", errors="replace", env={**os.environ, **env, "PYTHONIOENCODING": "utf-8"})
            bank = json.loads((d / "bank.json").read_text()) if (d / "bank.json").exists() else []
            br = json.loads((d / "report.json").read_text(encoding="utf-8"))["broker"] if (d / "report.json").exists() else {}
            got = tuple(br.get(k, {}).get("accepted") for k in (a1, a2))
            good = r.returncode == want and len(bank) == n and got == acc and not any(o["left"] for o in bank)
            bad += not good
            print(("ok   " if good else "FAIL ") + f"{ko}(증권사 주문 {len(bank)}건)" + ("" if good else f" {got}\n" + r.stdout[-3500:] + r.stderr[-1500:]))
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    for x, k in (("--fake", {"action": "store_true"}), ("--die", {"action": "store_true"}), ("--dir", {}), ("--step", {"choices": tuple(LABELS)}), ("--price", {"type": int, "default": 0})):
        ap.add_argument(x, help=argparse.SUPPRESS, **k)
    a = ap.parse_args()
    sys.exit(selftest() if a.selftest else step(a) if a.step else main(a))
