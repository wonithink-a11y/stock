"""폰 페이지(알림 서버 Workers 의 /app)와 태블릿 사이 — autotrader/termux/run-loop.sh 가 부른다. 모의 계획 프로필(plans)만 다룬다.

    python -m autotrader.phone status 설정파일     화면에 보일 상태를 JSON 한 줄로(키·계좌번호·잔고는 넣지 않는다)
    … | python -m autotrader.phone apply 설정파일  /kill 응답의 cmds(켜기·끄기·계획 취소)를 적용한다. 주문은 내지 않는다

같은 요청이 두 번 와도(서버 저장이 늦게 반영될 수 있다) 번호로 한 번만 처리한다. 긴급 정지 해제·실계좌는 하지 않는다.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import List

from .config import kill_file, load_config, load_profile, state_dir, web_set_auto
from .engine import KST, Ledger
from .names import names_for
from .plans import CLOSED, STATUS_KO, fills_by_plan, load_plans, outcome, save_plans
from .plans_ready import NAME
from .pnl import load_book
from .web import _load_json, server_state

ON_MAX_MS = 10 * 60_000          # 켜기는 10분 지난 요청이면 버린다(태블릿이 꺼져 있다가 한참 뒤에 저절로 켜지지 않게). 끄기·취소는 늦어도 한다


def _memo(sdir: Path) -> dict:
    return {"acked": [], "toggle": 0, "last": None, **(_load_json(sdir / "phone.json") or {})}


def _states(sdir: Path) -> dict:
    return (_load_json(sdir / "strategy_plan_trader.json") or {}).get("plans") or {}


def apply(config_path, cmds: List[dict], now: datetime) -> List[str]:
    c = load_profile(config_path, NAME)
    if c["mode"] != "paper" or c["strategy"] != "plan_trader":
        raise SystemExit("모의투자 계획 프로필이 아니다")
    sdir, ms, out = state_dir(c), int(now.timestamp() * 1000), []
    memo = _memo(sdir)
    for cmd in sorted((x for x in cmds if isinstance(x.get("n"), int)), key=lambda x: x["n"]):
        n, op = cmd["n"], cmd.get("op")
        if n in memo["acked"]:
            continue
        msg = ""
        if op in ("on", "off") and n <= memo["toggle"]:
            pass                                            # 더 나중에 누른 켜기·끄기를 이미 처리했다
        elif op == "on" and ms - n > ON_MAX_MS:
            msg = "켜기 요청이 10분 넘게 늦게 와서 켜지 않았습니다. 다시 눌러 주세요"
        elif op == "on" and kill_file(c).exists():
            msg = "긴급 정지 중이라 켜지 않았습니다. 해제는 태블릿에서 합니다"
        elif op in ("on", "off"):
            err = web_set_auto(c, "execute" if op == "on" else "off", now)
            msg = err or ("자동매매를 켰습니다(모의)" if op == "on" else "자동매매를 껐습니다(모의) — 손절 매도도 멈춥니다")
        elif op == "cancel":
            plans = load_plans(sdir)
            hit = next((p for p in plans if p["id"] == cmd.get("id")), None)
            if hit and (_states(sdir).get(hit["id"]) or {}).get("status", "wait") == "wait":
                hit["cancel"] = True
                save_plans(sdir, plans)
                msg = f"계획 취소를 요청했습니다: {names_for([]).get(hit['symbol']) or hit['symbol']}"
            else:
                msg = "이미 샀거나 끝난 계획이라 취소하지 않았습니다"
        else:
            msg = "모르는 요청이라 넘겼습니다"
        if op in ("on", "off"):
            memo["toggle"] = max(memo["toggle"], n)
        memo["acked"] = (memo["acked"] + [n])[-50:]
        if msg:
            out.append(msg)
            memo["last"] = {"n": n, "text": f"{now:%H:%M} " + " · ".join(out)}      # 한 번에 여러 건이면 다 알린다
        sdir.mkdir(parents=True, exist_ok=True)
        tmp = sdir / "phone.tmp"
        tmp.write_bytes(json.dumps(memo, ensure_ascii=False).encode("utf-8"))
        os.replace(tmp, sdir / "phone.json")
    return out


def status(config_path, now: datetime) -> dict:
    c = load_profile(config_path, NAME)
    if c["mode"] != "paper":
        raise SystemExit("모의투자 프로필이 아니다")
    sdir = state_dir(c)
    st, fb, names, memo = _states(sdir), fills_by_plan(Ledger(sdir).rows(), load_book(c)), names_for([]), _memo(sdir)
    act, done = [], []
    for p in reversed(load_plans(sdir)):
        s = st.get(p["id"]) or {}
        k = s.get("status", "wait")
        row = {"id": p["id"], "sym": p["symbol"], "name": names.get(p["symbol"], ""), "status": k, "ko": STATUS_KO.get(k, k)}
        if k in CLOSED:
            done.append({**row, "why": s.get("exitReason") or "", "R": outcome(p, fb.get(p["id"], {}))["R"]})
        else:
            act.append({**row, "low": p["entryLow"], "high": p["entryHigh"], "stop": p["stop"], "target": p["target"], "qty": p["qty"],
                        "until": p.get("validUntil"), "cancel": bool(p.get("cancel")), "blocked": (s.get("blocked") or {}).get("why", "")})
    return {"auto": c["auto"], "killed": kill_file(c).exists(), "server": server_state(state_dir(load_config(config_path)), now)[0],
            "plans": act, "done": done[:10], "acked": memo["acked"], "last": memo["last"]}


def main(argv: List[str]) -> int:
    now = datetime.now(KST)
    if argv[0] == "apply":
        for m in apply(argv[1], json.load(sys.stdin).get("cmds") or [], now):
            print(f"{now:%F %T} 폰 요청: {m}")
    else:
        print(json.dumps({"app": status(argv[1], now)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
