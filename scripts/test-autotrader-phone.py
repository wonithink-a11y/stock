#!/usr/bin/env python3
"""폰 페이지 요청을 태블릿이 처리하는 쪽(autotrader/phone.py) 회귀. 네트워크·주문 없음.

핀하는 것: 모의만 · 같은 번호는 한 번만 · 늦은 켜기·해제·새 계획은 버림(끄기는 처리) · 긴급 정지 중엔 안 켬 ·
해제는 자동매매를 끈 채로, 뒤에 켜진 정지·실계좌가 있으면 거부 · 대기만 취소, 보유만 청산 · 상태에 계좌번호·예수금이 없음 · 서버 쪽 시험(cloudflare/alerts/test/phone.mjs)도 같이 돈다.
"""
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autotrader import phone  # noqa: E402
from autotrader.config import kill_file, load_profile, state_dir  # noqa: E402
from autotrader.engine import KST  # noqa: E402
from autotrader.plans import load_plans, save_plans  # noqa: E402

bad = 0


def ck(name, ok):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name)


with tempfile.TemporaryDirectory() as td:
    main_p, pd, sd = Path(td) / "main.json", Path(td) / "profiles", Path(td) / "st"
    pd.mkdir(); sd.mkdir()
    ex = json.loads((ROOT / "autotrader/profiles.example/plans.json").read_text(encoding="utf-8"))
    main_p.write_text(json.dumps({**ex, "strategy": "target_weights", "params": {}, "state_dir": str(sd), "account": "12345678"}), encoding="utf-8")
    (pd / "plans.json").write_text(json.dumps(ex), encoding="utf-8")
    now = datetime.now(KST)
    N = int(now.timestamp() * 1000)
    prof = lambda: load_profile(main_p, "plans")                                       # noqa: E731
    run = lambda *c, at=now: phone.apply(main_p, [dict(zip(("n", "op", "id"), x)) for x in c], at)   # noqa: E731
    ck("켜기", "켰습니다" in run((N, "on"))[0] and prof()["auto"] == "execute")
    ck("끄기", "껐습니다" in run((N + 1, "off"))[0] and prof()["auto"] == "off")
    ck("같은 요청이 또 와도(서버 지연) 다시 켜지 않는다", run((N, "on"), (N + 1, "off")) == [] and prof()["auto"] == "off")
    ck("더 이른 켜기가 늦게 도착하면 무시", run((N - 5, "on")) == [] and prof()["auto"] == "off")
    late = now + timedelta(minutes=30)
    ck("30분 늦은 켜기는 버린다", "늦게" in run((N + 2, "on"), at=late)[0] and prof()["auto"] == "off")
    run((N + 3, "on"))
    ck("30분 늦은 끄기는 처리한다", prof()["auto"] == "execute" and run((N + 4, "off"), at=late) and prof()["auto"] == "off")
    kill_file(prof()).write_text("x", encoding="utf-8")
    ck("긴급 정지 중에는 안 켠다", "긴급 정지" in run((N + 5, "on"))[0] and prof()["auto"] == "off" and kill_file(prof()).exists())
    kill_file(prof()).unlink()
    psd = state_dir(prof())
    base = {"symbol": "005930", "entryLow": 1, "entryHigh": 2, "stop": 0.5, "target": 4, "qty": 1, "validUntil": "2099-01-01"}
    save_plans(psd, [{**base, "id": x} for x in ("w", "h", "d")])
    (psd / "strategy_plan_trader.json").write_text(json.dumps({"plans": {"h": {"status": "held"}, "d": {"status": "done", "exitReason": "목표"}}}), encoding="utf-8")
    run((N + 6, "cancel", "w"))
    ck("대기 중인 계획 취소", [p["id"] for p in load_plans(psd) if p.get("cancel")] == ["w"])
    ck("보유 중·없는 계획은 취소 안 함", all("않았습니다" in m for m in run((N + 7, "cancel", "h"), (N + 8, "cancel", "zz")))
       and [p["id"] for p in load_plans(psd) if p.get("cancel")] == ["w"])
    ck("한 번에 온 여러 건을 다 알린다", phone.status(main_p, now)["last"]["text"].count("않았습니다") == 2)
    ck("모르는 요청은 넘긴다", "모르는" in run((N + 9, "live"))[0] and run(("x", "on")) == [])
    (sd / "run_due.json").write_text(json.dumps({"at": now.isoformat(), "execute": True}), encoding="utf-8")
    s = phone.status(main_p, now)
    ck("상태: 진행 중·끝난 계획·처리한 번호", [p["id"] for p in s["plans"]] == ["h", "w"] and s["plans"][1]["cancel"] and s["done"][0]["R"] is None
       and s["server"] is True and N + 9 in s["acked"] and s["last"]["n"] == N + 9)
    # ---- 네 가지 추가(2026-12-26): 해제 · 새 계획 · 청산 · 후보 판단 · 주문/보유
    kf = [sd / "KILL", kill_file(prof())]
    n = N + 100
    def press(op, arg=None, at=None):                                                        # noqa: E306
        global n
        n = max(n + 1, int(time.time() * 1000)) if op == "resume" else n + 1
        return run((n, op, arg if arg is None or isinstance(arg, str) else json.dumps(arg)), at=at or datetime.fromtimestamp(n / 1000 + 1, KST))[0]
    run((n, "on"))
    for f in kf:
        f.write_text("x", encoding="utf-8")
    time.sleep(0.05)
    late_kill = run((int(kf[0].stat().st_mtime * 1000) - 5000, "resume"))[0]
    ck("해제를 누른 뒤에 켜진 정지는 안 푼다", "뒤에" in late_kill and all(f.exists() for f in kf))
    ck("늦은 해제는 버린다", "늦게" in press("resume", at=datetime.now(KST) + timedelta(minutes=30)) and kf[0].exists())
    m1 = press("resume")
    ck("해제: 기본·프로필 모두 풀고 자동매매는 꺼 둔다", "해제했습니다" in m1 and not any(f.exists() for f in kf) and prof()["auto"] == "off")
    ck("해제보다 먼저 누른 켜기가 늦게 와도 안 켜진다", run((n - 1, "on")) == [] and prof()["auto"] == "off")
    ck("정지 상태가 아니면 해제는 아무것도 안 한다", "켜져 있지" in press("resume"))
    (pd / "live-x.json").write_text(json.dumps({**ex, "mode": "live"}), encoding="utf-8")
    kf[1].write_text("x", encoding="utf-8"); time.sleep(0.05)
    ck("실계좌 프로필이 있으면 해제 거부", ("실계좌" in press("resume") or "못했습니다" in phone.status(main_p, now)["last"]["text"]) and kf[1].exists())
    (pd / "live-x.json").unlink(); kf[1].unlink()
    ck("청산: 보유만", "켜야 팔립니다" in press("close", "h") and "않았습니다" in press("close", "w") and [p["id"] for p in load_plans(psd) if p.get("closeReq")] == ["h"])
    sig = "cand:20261224:CR-1.0:000660"
    phone._view = lambda: {"today": [{"signalId": sig, "ticker": "000660", "episodeSignalId": sig}], "episodes": []}
    phone._context = lambda sym: {"price": 1}
    form = {"symbol": "000660", "entryLow": "100000", "entryHigh": "101000", "stop": "95000", "target": "115000", "riskPct": "1", "validDays": "5"}
    before = len(load_plans(psd))
    ck("새 계획: 값이 틀리면 저장 안 함", "저장하지 않았습니다" in press("new", {**form, "stop": "102000"}) and "허용 종목" in press("new", {**form, "symbol": "ZZZZZZ"}) and len(load_plans(psd)) == before)
    ck("새 계획: 후보와 종목이 다르면 저장 안 함", "맞지 않" in press("new", {**form, "symbol": "005930", "sig": sig}) and len(load_plans(psd)) == before)
    a = press("new", {**form, "sig": sig}); b = press("new", form)
    pl = load_plans(psd)[before:]
    ck("새 계획: 수량은 태블릿이 계산(자본 1천만 × 1% ÷ 6,000 = 16주)·출처·승인 기록", [p["qty"] for p in pl] == [16, 16] and pl[0]["origin"]["signalId"] == sig and "origin" not in pl[1]
       and "저장했습니다" in a and "저장했습니다" in b and phone.status(main_p, now)["decided"] == {sig: "approve"})
    run((n + 1, "new", json.dumps(form)), (n + 2, "new", json.dumps(form))); n += 2
    ck("한꺼번에 온 두 계획도 번호가 다르다", len({p["id"] for p in load_plans(psd)}) == len(load_plans(psd)) == before + 4)
    ck("늦은 새 계획은 버린다", "늦게" in press("new", form, at=datetime.now(KST) + timedelta(hours=3)))
    ck("관망 → 목록에 뜨고 끝낼 수 있다", "관망으로" in press("watch", {"sig": sig, "note": "눌림 대기"}) and phone.status(main_p, now)["watch"][0]["note"] == "눌림 대기"
       and "끝냈" in press("unwatch", {"sig": sig}) and phone.status(main_p, now)["watch"] == [])
    ck("기각은 사유가 있어야", "사유가 없어" in press("reject", {"sig": sig, "reason": "x"}) and "비싸다" in press("reject", {"sig": sig, "reason": "valuation"}))
    ck("오늘 후보가 아니면 기록 안 함", "맞지 않아" in press("watch", {"sig": "cand:x:000001"}))
    ck("깨진 요청이 있어도 뒤의 끄기는 처리한다", (run((n + 1, "on")), run((n + 2, "new", "{"), (n + 3, "off")))[1][0].startswith("요청을 처리하지") and prof()["auto"] == "off")
    (psd / "ledger.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"ts": "2026-12-28T09:10:00+09:00", "kind": "order", "symbol": "000660", "side": "BUY", "qty": 16, "orderNo": "77", "executed": True, "reason": "plan:a 진입"},
        {"ts": "2026-12-28T09:15:00+09:00", "kind": "error", "symbol": "000660", "side": "SELL", "qty": 1, "reason": "plan:a 손절"})), encoding="utf-8")
    from autotrader.pnl import fills_path
    fills_path(prof()).write_text(json.dumps({"fills": {"77": {"qty": 16, "price": 100500}}}), encoding="utf-8")
    (psd / "snapshot.json").write_text(json.dumps({"at": now.isoformat(), "account": "12345678", "markets": {"KR": {"cash": 98765432, "positions": [
        {"symbol": "000660", "name": "", "qty": 16, "avgPrice": 100500, "price": 102000}]}}}), encoding="utf-8")
    s = phone.status(main_p, now)
    ck("주문 기록: 최근 것부터, 체결·실패", [(o["st"], o["why"], o["px"]) for o in s["orders"]] == [("실패", "손절", None), ("체결", "진입", 100500)])
    ck("보유: 수량·평균·현재가", s["pos"][0]["qty"] == 16 and s["pos"][0]["avg"] == 100500 and s["pos"][0]["name"])
    ck("상태에 계좌번호·예수금이 없다", not any(x in json.dumps(s) for x in ("12345678", "98765432")) and set(s) == {"v", "cap", "limits", "allow", "decided", "watch", "gates", "pos",
       "posAt", "orders", "auto", "killed", "server", "rules", "plans", "done", "acked", "last"})
    (pd / "plans.json").write_text(json.dumps({**ex, "mode": "live"}), encoding="utf-8")
    for f in (lambda: run((N + 20, "on")), lambda: phone.status(main_p, now)):
        try:
            f()
            ck("실계좌 프로필은 거부", False)
        except (SystemExit, ValueError):
            ck("실계좌 프로필은 거부", True)

r = subprocess.run(["node", str(ROOT / "cloudflare/alerts/test/phone.mjs")], capture_output=True, text=True, encoding="utf-8")
ck("서버 쪽 시험 " + (r.stdout.strip().splitlines() or ["출력 없음"])[-1], r.returncode == 0)
if r.returncode:
    print(r.stderr[-1500:])
sys.exit(1 if bad else 0)
