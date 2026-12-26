#!/usr/bin/env python3
"""KIS **모의계좌** 1주 검증 — 매수 1건, 매도 1건, 그 이상은 보내기 전에 막는다. 실계좌로는 돌지 않는다.

    python scripts/kis-mock-probe.py             # 평일 09:05~15:00 에만. 하루 한 번
    python scripts/kis-mock-probe.py --selftest  # 가짜 증권사로 점검(네트워크·주문 없음)

순서: 사전 확인 → 매수 1주(증권사가 접수한 직후 프로그램을 강제 종료) → 새 프로세스로 재시작해 주문 되찾기 → 매도 1주 → 최종 대조.
기록은 autotrader/state/profiles/mockprobe-<날짜>/ (운영 원장과 따로). 결과를 모르면 매도하지 않고 멈춘다.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, time as dtime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autotrader import kis  # noqa: E402
from autotrader.config import kill_file, load_config, load_env, load_profile, state_dir  # noqa: E402
from autotrader.engine import KST, Ledger, run_once, unresolved  # noqa: E402
from autotrader.models import Intent, OpenOrder, Position  # noqa: E402
from autotrader.pnl import load_book, sync_fills  # noqa: E402
from autotrader.strategy import Strategy  # noqa: E402

SYM = "069500"                                       # KODEX 200 — 규칙·계획이 안 쓰는 ETF
MAIN = ROOT / "autotrader" / "autotrader.local.json"
KEEP = ("odno", "ord_dt", "ord_tmd", "sll_buy_dvsn_cd", "ord_qty", "tot_ccld_qty", "avg_prvs", "rmn_qty", "rjct_qty", "cncl_yn", "hldg_qty", "ord_psbl_qty")


class Once(Strategy):
    """기록에 접수가 없으면 또 내려는 순진한 전략 — 엔진이 막는지 본다."""
    name, markets = "mock_probe", ["KR"]

    def __init__(self, side): self.side = side                                    # noqa: E704

    def decide(self, ctx):
        done = any(r["kind"] == "order" and r["side"] == self.side for r in Ledger(ctx.state_dir).rows())
        return [] if done else [Intent(SYM, self.side, 1, order_type="market", reason=f"mock-probe {self.side}")]


class Guard:
    """방향마다 1주·1건. 보내기 전에 센다 — 두 번째 시도는 보내지 않고 그 자리에서 끝낸다."""
    def __init__(self, b, d, die=False): self.b, self.d, self.die = b, d, die     # noqa: E704
    def __getattr__(self, k): return getattr(self.b, k)                          # noqa: E301, E704

    def place(self, it, dry_run=True):
        f = self.d / f"sent-{it.side}.json"
        if dry_run or it.symbol != SYM or it.qty != 1 or f.exists():
            (self.d / "DUPLICATE").write_text(f"{it.side} {it.symbol} {it.qty}", encoding="utf-8")
            print(f"★ 중단: 허용하지 않은 주문 시도 {it.side} {it.symbol} {it.qty} — 보내지 않았다", flush=True)
            os._exit(9)
        f.write_text("{}", encoding="utf-8")
        res = self.b.place(it, dry_run=False)
        f.write_text(json.dumps({"orderNo": res.get("orderNo"), "at": datetime.now(KST).isoformat()}), encoding="utf-8")
        if self.die:
            os._exit(77)                             # 접수된 뒤, 우리 기록을 남기기 전
        return res


class FileBank:
    """--selftest 용 가짜 증권사(파일에 저장 — 프로세스가 바뀌어도 이어진다)."""
    name, mode, tracks_orders = "fake", "paper", True

    def __init__(self, f):
        self.f = Path(f)

    @property
    def log(self): return json.loads(self.f.read_text()) if self.f.exists() else []                                             # noqa: E704

    def quote(self, s, m): return 80000.0                                        # noqa: E301, E704
    def cash(self, m, ref=None): return 1e7                                      # noqa: E704
    def open_orders(self, m): return [OpenOrder("9", SYM, "KR", "BUY", 1, 0, 1.0)] if os.environ.get("PROBE_OPEN") else []      # noqa: E704

    def positions(self, m):
        q = sum(1 if o["side"] == "BUY" else -1 for o in self.log)
        return [Position(SYM, "KR", q, 80000.0)] if q else []

    def orders(self, m, a, b): return [{**o, "at": "" if os.environ.get("PROBE_NOTIME") else o["at"]} for o in self.log]        # noqa: E704
    def fills(self, m, a, b): return self.orders(m, a, b)                        # noqa: E704

    def place(self, it, dry_run=True):
        n = datetime.now(KST)
        log = self.log
        log.append({"orderNo": f"{len(log) + 1:010d}", "symbol": it.symbol, "side": it.side, "ordQty": it.qty, "qty": it.qty, "price": 80000.0,
                         "day": n.strftime("%Y%m%d"), "at": n.strftime("%Y%m%d%H%M%S")})
        self.f.write_text(json.dumps(log))
        return {"orderNo": log[-1]["orderNo"]}


def setup(d, fake):
    base = load_profile(MAIN, "plans") if not fake else {"mode": "paper", "kill": None}
    cfg = {**base, "mode": "paper", "strategy": "mock_probe", "params": {}, "markets": ["KR"], "symbol_allowlist": [SYM], "state_dir": str(d), "profile": d.name,
           "risk": {"KR": {"max_order_value": 300000, "max_daily_value": 700000, "max_orders_per_run": 1, "price_band_pct": 5, "max_position_value": 300000, "allow_sell": True}}}
    if fake:
        env = {"KIS_VTS_APP_KEY": "k", "KIS_VTS_APP_SECRET": "s", "KIS_VTS_ACCOUNT_NO": "12345678-01"}
        return cfg, env, FileBank(d / "bank.json"), []
    if base["mode"] != "paper":
        raise SystemExit("중단: plans 프로필이 모의가 아니다")
    env = load_env()
    b = kis.make_broker(base, env, True)             # 토큰은 원래 프로필 것을 같이 쓴다(새로 발급하지 않게)
    if b.mode != "paper" or "openapivts" not in b.c.base:
        raise SystemExit("중단: 모의서버가 아니다")
    raw, real = [], b.c.paginate

    def spy(*a, **k):
        rows = real(*a, **k)
        for r in rows:
            if r.get("pdno") == SYM:
                raw.append({"seen": datetime.now(KST).strftime("%H:%M:%S"), **{x: r[x] for x in KEEP if x in r}})
        return rows
    b.c.paginate = spy
    return cfg, env, b, raw


def step(a):
    """한 번의 프로그램 실행(자식 프로세스)."""
    d = Path(a.dir)
    cfg, env, b, _ = setup(d, a.fake)
    rep = run_once(cfg, Guard(b, d, die=a.die), Once(a.step), execute=True, env=env)
    print(json.dumps({k: rep.get(k) for k in ("status", "placed", "rejected", "skipped", "notes", "errors")}, ensure_ascii=False))
    return 0


def main(a):
    now = datetime.now(KST)
    gap = 0.1 if a.fake else 4
    if not a.fake and (now.weekday() >= 5 or not dtime(9, 5) <= now.time() < dtime(15, 0)):
        raise SystemExit(f"중단: 장중이 아니다({now:%m-%d %a %H:%M}) — 주문하지 않았다")
    d = Path(a.dir) if a.fake else state_dir(load_config(MAIN)) / "profiles" / f"mockprobe-{now:%Y%m%d}"
    if d.exists() and not a.fake:
        raise SystemExit(f"중단: 오늘 이미 돌렸다({d.name}) — 다시 돌리지 않는다")
    cfg, env, b, raw = setup(d, a.fake)
    out, ok = {"at": now.isoformat(), "symbol": SYM, "checks": []}, True

    def ck(name, good, info=""):
        nonlocal ok
        ok &= bool(good)
        out["checks"].append({"name": name, "ok": bool(good), "info": str(info)})
        print(("통과  " if good else "실패  ") + name + (f" — {info}" if info != "" else ""), flush=True)
        return good

    def finish():
        out["raw"], out["result"] = raw, "PASS" if ok else "FAIL"
        d.mkdir(parents=True, exist_ok=True)
        (d / "report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"결과 {out['result']} · 기록 {d / 'report.json'}")
        return 0 if ok else 1

    def child(side, die=False):
        time.sleep(gap)
        r = subprocess.run([sys.executable, __file__, "--step", side, "--dir", str(d), *(["--die"] if die else []), *(["--fake"] if a.fake else [])],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=240, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out.setdefault("runs", []).append({"side": side, "exit": r.returncode, "out": r.stdout.strip()[-1500:], "err": r.stderr.strip()[-400:]})
        return r.returncode

    held = lambda: next((p.qty for p in b.positions("KR") if p.symbol == SYM), 0)      # noqa: E731
    mine = lambda: [o for o in b.orders("KR", f"{now:%Y%m%d}", f"{now:%Y%m%d}") if o["symbol"] == SYM]      # noqa: E731
    rows = lambda: Ledger(d).rows()                                              # noqa: E731
    no = lambda x: str(x or "").lstrip("0")                                      # noqa: E731
    sent = lambda s: no(json.loads((d / f"sent-{s}.json").read_text(encoding="utf-8")).get("orderNo")) if (d / f"sent-{s}.json").exists() else None      # noqa: E731

    # 1) 사전 확인 — 하나라도 걸리면 주문 없이 끝
    top = d.parent if a.fake else d.parents[1]
    unk = [f.parent.name for f in top.rglob("ledger.jsonl") if unresolved(Ledger(f.parent).rows())]
    kills = [] if a.fake else [k for k in (kill_file(load_config(MAIN)), kill_file(load_profile(MAIN, "plans"))) if k.exists()]
    pre = [ck("긴급 정지가 꺼져 있다", not kills), ck("계좌에 미체결 주문이 없다", not b.open_orders("KR")), ck("이 PC 기록에 결과 모르는 주문이 없다", not unk, ",".join(unk)),
           ck("시험 종목을 갖고 있지 않고 오늘 주문도 없다", held() == 0 and not mine())]
    if not all(pre):
        return finish()
    d.mkdir(parents=True, exist_ok=True)
    sync_fills(cfg, b, {"markets": {"KR": {"positions": []}}}, now)

    # 2) 매수 1주 → 접수 직후 강제 종료
    code = child("BUY", die=True)
    if not ck("매수가 접수된 직후 강제 종료됐다", code == 77 and sent("BUY"), f"종료 코드 {code}"):
        return finish()
    ck("보내기 전 기록만 있고 접수 기록은 없다(불명)", [r["kind"] for r in rows()] == ["intent"])

    # 3) 재시작 — 같은 매수를 또 내려 해도 엔진이 막고, 증권사 내역에서 되찾아야 한다
    t0 = time.time()
    for i in range(3 if a.fake else 12):
        if child("BUY") == 9 or not unresolved(rows()):
            break
        time.sleep(gap * 4)
    got = [r for r in rows() if r["kind"] == "order" and r["side"] == "BUY"]
    if not ck("재시작 뒤 주문을 되찾았다(번호 일치)", len(got) == 1 and no(got[0]["orderNo"]) == sent("BUY"), f"재시작 {i + 1}번, {time.time() - t0:.0f}초"):
        return finish()                              # 불명이면 팔지 않는다 — 사람이 본다
    child("BUY")
    o = [x for x in mine() if x["side"] == "BUY"]
    if not ck("증권사의 매수 주문은 1건, 1주 체결, 잔고 1주", len(o) == 1 and o[0]["qty"] == 1 and held() == 1, o):
        return finish()

    # 4) 매도 1주
    child("SELL")
    for _ in range(8):                               # 매도 가능 수량(ord_psbl_qty)이 언제 줄어드는지 raw 에 남는다
        h = held()
        if h == 0:
            break
        time.sleep(gap)
    child("SELL")
    o = [x for x in mine() if x["side"] == "SELL"]
    s = [r for r in rows() if r["kind"] == "order" and r["side"] == "SELL"]
    ck("증권사의 매도 주문은 1건, 1주 체결, 번호 일치", len(o) == 1 and o[0]["qty"] == 1 and len(s) == 1 and no(s[0]["orderNo"]) == no(o[0]["orderNo"]) == sent("SELL"), o)

    # 5) 최종 대조
    sync_fills(cfg, b, {"markets": {"KR": {"positions": []}}}, datetime.now(KST))
    book = {no(k): (float(v["qty"]), float(v["price"])) for k, v in (load_book(cfg) or {}).get("fills", {}).items()}
    ck("최종 잔고 0주, 미체결 없음", held() == 0 and not b.open_orders("KR"))
    ck("체결 기록이 증권사와 같다", book == {no(x["orderNo"]): (float(x["qty"]), float(x["price"])) for x in mine()} and len(book) == 2, book)
    ck("불명 주문 없음, 허용 밖 주문 시도 없음", not unresolved(rows()) and not (d / "DUPLICATE").exists())
    return finish()


def selftest():
    bad = 0
    for ko, env, want, n in (("정상", {}, 0, 2), ("접수 시각이 비어 옴 → 불명이라 팔지 않고 멈춤", {"PROBE_NOTIME": "1"}, 1, 1), ("미체결이 있으면 시작 안 함", {"PROBE_OPEN": "1"}, 1, 0)):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "profiles" / "probe"
            r = subprocess.run([sys.executable, __file__, "--fake", "--dir", str(d)], capture_output=True, encoding="utf-8", errors="replace", env={**os.environ, **env, "PYTHONIOENCODING": "utf-8"})
            got = len(json.loads((d / "bank.json").read_text())) if (d / "bank.json").exists() else 0
            good = r.returncode == want and got == n
            bad += not good
            print(("ok   " if good else "FAIL ") + f"{ko}(증권사 주문 {got}건)" + ("" if good else "\n" + r.stdout[-2500:] + r.stderr[-1500:]))
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    for x, k in (("--fake", {"action": "store_true"}), ("--die", {"action": "store_true"}), ("--dir", {}), ("--step", {"choices": ("BUY", "SELL")})):
        ap.add_argument(x, help=argparse.SUPPRESS, **k)
    a = ap.parse_args()
    sys.exit(selftest() if a.selftest else step(a) if a.step else main(a))
