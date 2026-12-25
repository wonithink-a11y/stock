#!/usr/bin/env python3
"""폰 페이지 요청을 태블릿이 처리하는 쪽(autotrader/phone.py) 회귀. 네트워크·주문 없음.

핀하는 것: 모의만 · 같은 번호는 한 번만 · 늦은 켜기는 버림(끄기는 처리) · 긴급 정지 중엔 안 켬 · 대기 중인 계획만 취소 ·
상태에 계좌번호·잔고가 없음 · 서버 쪽 시험(cloudflare/alerts/test/phone.mjs)도 같이 돈다.
"""
import json
import subprocess
import sys
import tempfile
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
    ck("상태에 계좌번호·잔고가 없다", "12345678" not in json.dumps(s) and set(s) == {"auto", "killed", "server", "plans", "done", "acked", "last"})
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
