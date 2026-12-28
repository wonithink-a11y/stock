"""폰 페이지(알림 서버 Workers 의 /app)와 태블릿 사이 — autotrader/termux/run-loop.sh 가 부른다. 모의 계획 프로필(plans)만 다룬다.

    python -m autotrader.phone status 설정파일     화면에 보일 상태를 JSON 한 줄로(키·계좌번호·예수금은 넣지 않는다)
    … | python -m autotrader.phone apply 설정파일  /kill 응답의 cmds 를 적용한다. 주문은 내지 않는다(다음 점검이 위험 검사를 거쳐 낸다)

요청: on·off(자동매매) · rule(규칙 프로필: 꺼짐·계획만·모의 주문, "프로필:off|dry|execute") · cancel·close(계획 취소·지금 청산) · new(새 계획) · watch·unwatch·reject(후보) · resume(긴급 정지 해제 — 자동매매는 꺼 둔다).
긴급 정지 켜기는 여기가 아니라 원격 킬 길(run-loop.sh killcheck)로 온다. 서명·지문 확인은 서버가, 값 검사는 여기서 다시 한다.
같은 요청이 두 번 와도(서버 저장이 늦게 반영될 수 있다) 번호로 한 번만 처리한다. 실계좌 프로필이 하나라도 있으면 해제하지 않는다.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

from .config import ConfigError, kill_file, list_profiles, load_config, load_profile, plan_only, state_dir, web_set_auto
from .engine import KST, Ledger
from .names import names_for
from .plans import (CLOSED, REJECT_REASONS, WATCH_ENDED, append_approval, build_plan, fills_by_plan, load_approvals, load_plans,
                    origin_for, outcome, save_plans, status_ko, watching)
from .plans_ready import NAME
from .pnl import load_book
from .web import PLAN_FIELDS, _load_json, server_state

# 늦게 온 요청은 버린다(태블릿이 꺼져 있다가 한참 뒤에 저절로 켜지거나, 옛 가격으로 계획이 생기지 않게). 끄기·취소·청산은 늦어도 한다
MAX_MS = {"on": 10 * 60_000, "rule": 10 * 60_000, "resume": 10 * 60_000, "new": 60 * 60_000}
LATE = {"on": "켜기", "rule": "규칙 켜기", "resume": "긴급 정지 해제", "new": "새 계획"}


def _memo(sdir: Path) -> dict:
    return {"acked": [], "toggle": 0, "rules": {}, "last": None, **(_load_json(sdir / "phone.json") or {})}


def _states(sdir: Path) -> dict:
    return (_load_json(sdir / "strategy_plan_trader.json") or {}).get("plans") or {}


def _rules(config_path) -> List[dict]:
    """규칙 자동매매 프로필(모의 전용). 못 읽는 프로필은 run-due 도 실행하지 않으니 뺀다."""
    out = []
    for x in list_profiles(config_path):
        try:
            c = load_profile(config_path, x)
        except (ConfigError, ValueError):
            continue
        if c["strategy"] == "rule_basket" and c["mode"] == "paper":
            out.append(c)
    return out


def _rule(config_path, memo: dict, n: int, arg: str, now: datetime) -> str:
    name, _, auto = str(arg or "").partition(":")
    c = next((x for x in _rules(config_path) if x["profile"] == name), None)
    if not c or auto not in ("off", "dry", "execute"):
        return "모르는 규칙이라 바꾸지 않았습니다"
    if n <= memo["rules"].get(name, 0):
        return ""                                           # 더 나중에 누른 것을 이미 처리했다
    if auto == "execute" and kill_file(c).exists():
        return "긴급 정지 중이라 규칙을 켜지 않았습니다. 먼저 해제하세요"
    memo["rules"][name] = n
    from .strategies.rule_basket import RULES
    return web_set_auto(c, auto, now) or f"{RULES[c['params']['rule']]['ko']} 규칙: " + {
        "off": "껐습니다 — 교체와 매도도 멈춥니다", "dry": "계획만 봅니다(주문 없음)", "execute": "모의 주문을 켰습니다"}[auto]


def _view() -> Optional[dict]:
    """오늘 후보(공개 파일)를 GitHub main 에서. 못 받으면 None — 후보에서 온 요청을 처리하지 않는다."""
    from . import fresh
    try:
        return json.loads(fresh._get("docs/data/pipeline/latest.json", "")[0])
    except Exception:                                   # noqa: BLE001 — 받기 실패는 '모름'이다
        return None


def _context(symbol: str) -> dict:
    """저장할 때의 가격·변동폭 기록(웹과 같은 것). 자료가 없으면 빈칸."""
    from . import fresh, stockcard
    from .strategies import plan_trader
    try:
        stockcard._remote["docs/data/trade-levels.json"] = json.loads(fresh._get("docs/data/trade-levels.json", "")[0])
        px = stockcard._load("docs/data/prices.json", plan_trader.ROOT)
        if px:
            stockcard._remote["docs/data/prices.json"] = px
        return stockcard.context_for_plan(stockcard.build_card(symbol))
    except Exception:                                   # noqa: BLE001
        return {}


def _name(sym: str) -> str:
    return names_for([]).get(sym) or sym


def _new(c: dict, sdir: Path, arg: dict, now: datetime) -> str:
    plans, st, sig = load_plans(sdir), _states(sdir), str(arg.get("sig") or "")
    while any(p["id"] == now.strftime("%y%m%d-%H%M%S") for p in plans):      # 한 번에 두 계획이 와도 번호가 겹치지 않게
        now += timedelta(seconds=1)
    plan, why = build_plan({k: str(arg.get(k, "")) for k in PLAN_FIELDS}, c, now,
                           sum((st.get(p["id"]) or {}).get("status", "wait") not in CLOSED for p in plans))
    if not plan:
        return f"계획을 저장하지 않았습니다: {why}"
    if sig:
        origin = origin_for(_view(), sig, plan["symbol"])
        if not origin:                                  # 출처를 지어내지 않는다(웹과 같은 규칙)
            return "계획을 저장하지 않았습니다: 오늘 후보 자료와 맞지 않습니다. 후보 화면을 새로 열어 다시 해 주세요"
        plan["origin"] = origin
    plan["context"] = _context(plan["symbol"])
    save_plans(sdir, plans + [plan])
    if sig:
        append_approval(sdir, now, sig, "approve", plan_id=plan["id"])
    return f"계획을 저장했습니다: {_name(plan['symbol'])} {plan['qty']}주" + ("" if c["auto"] == "execute" else " (자동매매가 꺼져 있어 켜야 삽니다)")


def _judge(sdir: Path, op: str, arg: dict, now: datetime) -> str:
    """후보 관망·관망 끝내기·기각."""
    sig, reason = str(arg.get("sig") or ""), str(arg.get("reason") or "")
    sym = sig.rsplit(":", 1)[-1]
    if op == "unwatch":
        if sig not in {a.get("signalId") for a in watching(load_approvals(sdir)).values()}:
            return "관망 중인 종목이 아닙니다"
        append_approval(sdir, now, sig, "reject", reason=WATCH_ENDED)
        return f"관망을 끝냈습니다: {_name(sym)}"
    if not any(x.get("signalId") == sig for x in (_view() or {}).get("today") or []):
        return "오늘 후보 자료와 맞지 않아 기록하지 않았습니다"
    if op == "watch":
        append_approval(sdir, now, sig, "watch", note=" ".join(str(arg.get("note") or "").split()))
        return f"관망으로 기록했습니다: {_name(sym)}"
    if reason not in REJECT_REASONS:
        return "기각 사유가 없어 기록하지 않았습니다"
    append_approval(sdir, now, sig, "reject", reason=reason)
    return f"기각으로 기록했습니다: {_name(sym)} ({REJECT_REASONS[reason]})"


def _resume(config_path, c: dict, memo: dict, n: int, now: datetime) -> str:
    """긴급 정지 해제. 자동매매를 먼저 끄고 푼다 — 풀자마자 주문이 나가지 않게. 해제를 누른 뒤에 켜진 정지는 풀지 않는다."""
    from .cli import _all_kill_files
    files = [f for f in _all_kill_files(config_path) if f.exists()]
    if not files:
        return "긴급 정지가 켜져 있지 않습니다"
    if load_config(config_path)["mode"] != "paper" or any(load_profile(config_path, x)["mode"] != "paper" for x in list_profiles(config_path)):
        return "실계좌 설정이 있어 폰에서 해제하지 않았습니다. 태블릿에서 직접 하세요"
    if any(f.stat().st_mtime * 1000 > n for f in files):
        return "해제를 누른 뒤에 긴급 정지가 켜져서 해제하지 않았습니다. 다시 눌러 주세요"
    for x in [c, *_rules(config_path)]:
        web_set_auto(x, "off", now)
        memo["rules"][x["profile"]] = max(n, memo["rules"].get(x["profile"], 0))
    for f in files:
        f.unlink()
    return "긴급 정지를 해제했습니다. 자동매매는 꺼져 있습니다"


def _plan_req(sdir: Path, pid, key: str, want: Tuple[str, ...]) -> Optional[dict]:
    """살아 있는 계획에 취소·청산 요청을 적는다. 상태가 안 맞으면 None."""
    plans = load_plans(sdir)
    hit = next((p for p in plans if p["id"] == pid), None)
    if not hit or (_states(sdir).get(hit["id"]) or {}).get("status", "wait") not in want:
        return None
    hit[key] = True
    save_plans(sdir, plans)
    return hit


def _do(config_path, c: dict, sdir: Path, memo: dict, n: int, op, arg, now: datetime) -> str:
    """요청 하나. 돌려주는 문장이 화면·텔레그램에 나간다("" = 조용히 넘김)."""
    if op in ("on", "off") and n <= memo["toggle"]:
        return ""                                           # 더 나중에 누른 켜기·끄기를 이미 처리했다
    late = None if op == "rule" and not str(arg).endswith(":execute") else MAX_MS.get(op)      # 끄기·계획만은 늦어도 한다
    if late and int(now.timestamp() * 1000) - n > late:
        return f"{LATE[op]} 요청이 너무 늦게 와서 하지 않았습니다. 다시 눌러 주세요"
    if op == "on" and kill_file(c).exists():
        return "긴급 정지 중이라 켜지 않았습니다. 먼저 해제하세요"
    if op in ("on", "off"):
        return web_set_auto(c, "execute" if op == "on" else "off", now) or (
            "자동매매를 켰습니다(모의)" if op == "on" else "자동매매를 껐습니다(모의) — 손절 매도도 멈춥니다")
    if op == "cancel":
        hit = _plan_req(sdir, arg, "cancel", ("wait",))
        return f"계획 취소를 요청했습니다: {_name(hit['symbol'])}" if hit else "이미 샀거나 끝난 계획이라 취소하지 않았습니다"
    if op == "close":
        hit = _plan_req(sdir, arg, "closeReq", ("held", "exiting"))
        if not hit:
            return "보유 중인 계획이 아니라 청산하지 않았습니다"
        runs = load_profile(config_path, NAME)["auto"] == "execute" and not kill_file(c).exists()
        return f"청산을 요청했습니다: {_name(hit['symbol'])} — " + ("다음 점검(장중 5분마다)에 시장가로 팝니다" if runs else "자동매매가 멈춰 있어 켜야 팔립니다")
    if op == "resume":
        return _resume(config_path, c, memo, n, now)
    if op == "rule":
        return _rule(config_path, memo, n, arg, now)
    if op in ("new", "watch", "unwatch", "reject"):
        d = json.loads(arg)
        return _new(load_profile(config_path, NAME), sdir, d, now) if op == "new" else _judge(sdir, op, d, now)
    return "모르는 요청이라 넘겼습니다"


def apply(config_path, cmds: List[dict], now: datetime) -> List[str]:
    c = load_profile(config_path, NAME)
    if c["mode"] != "paper" or c["strategy"] != "plan_trader":
        raise SystemExit("모의투자 계획 프로필이 아니다")
    sdir, out = state_dir(c), []
    memo = _memo(sdir)
    for cmd in sorted((x for x in cmds if isinstance(x.get("n"), int)), key=lambda x: x["n"]):
        n, op = cmd["n"], cmd.get("op")
        if n in memo["acked"]:
            continue
        try:
            msg = _do(config_path, c, sdir, memo, n, op, cmd.get("id"), now)
        except Exception as e:                              # noqa: BLE001 — 깨진 요청 하나가 뒤의 끄기·정지를 매분 막지 않게
            msg = f"요청을 처리하지 못했습니다({type(e).__name__})"
        if op in ("on", "off", "resume"):                   # 해제도 자동매매를 끄므로 그보다 먼저 누른 '켜기'는 무효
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


def _rule_view(c: dict, now: datetime) -> dict:
    from .strategies.rule_basket import view
    return view(c, names_for([_load_json(state_dir(c) / "snapshot.json") or {}]), now)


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
        row = {"id": p["id"], "sym": p["symbol"], "name": names.get(p["symbol"], ""), "status": k, "ko": status_ko(s, now.strftime("%Y-%m-%d"), plan_only())}
        if k in CLOSED:
            done.append({**row, "why": s.get("exitReason") or "", "R": outcome(p, fb.get(p["id"], {}))["R"]})
        else:
            act.append({**row, "low": p["entryLow"], "high": p["entryHigh"], "stop": p["stop"], "target": p["target"], "qty": p["qty"],
                        "held": s.get("heldQty"), "half": bool(s.get("halfDay")), "close": bool(p.get("closeReq")),
                        "until": p.get("validUntil"), "cancel": bool(p.get("cancel")), "blocked": (s.get("blocked") or {}).get("why", "")})
    snap = _load_json(sdir / "snapshot.json") or {}
    kr = (snap.get("markets") or {}).get("KR") or {}
    fills, g, last = (load_book(c) or {}).get("fills") or {}, (c["params"].get("gates") or {}), (_load_json(sdir / "strategy_plan_trader.json") or {}).get("gate") or {}
    orders, rows = [], Ledger(sdir).rows()
    found = {r["intent"] for r in rows if r.get("kind") == "order" and r.get("intent")}      # 응답은 못 받았지만 나중에 찾은 주문 — 실패로 한 번 더 보이지 않게
    for r in [r for r in rows if r.get("kind") == "order" or (r.get("kind") == "error" and r.get("intent") not in found)][:-21:-1]:
        f = fills.get(r.get("orderNo") or "") or {}
        got, q = float(f.get("qty") or 0), float(r.get("qty") or 0)
        orders.append({"at": str(r.get("ts") or "")[5:16].replace("T", " "), "side": r.get("side"), "sym": r.get("symbol"), "name": names.get(r.get("symbol"), ""),
                       "qty": r.get("qty"), "px": f.get("price") if got else None,
                       "st": ("응답 없음" if r.get("intent") and not r.get("rejected") else "실패") if r["kind"] == "error" else "체결" if got >= q > 0 else f"일부 체결 {got:g}주" if got else "접수",
                       "why": str(r.get("reason") or "").split(" ", 1)[-1][:80]})      # 앞의 'plan:번호 ' 는 화면에 필요 없다
    apr = load_approvals(sdir)
    return {"v": 2, "cap": c["params"].get("capital"), "limits": {k: (c["risk"].get("KR") or {}).get(k) for k in ("max_order_value", "max_position_value")},
            "allow": c.get("symbol_allowlist") or [], "decided": {a["signalId"]: a["decision"] for a in apr[-100:] if a.get("signalId")},
            "watch": [{"sym": t, "name": names.get(t, ""), "sig": a["signalId"], "at": str(a.get("at"))[5:10], "note": a.get("note", "")} for t, a in watching(apr).items()],
            "gates": [{"ko": ko, "cur": last.get(cur), "max": g[k]} for k, ko, cur in (("max_exposure_pct", "총 노출", "exposurePct"), ("max_drawdown_pct", "낙폭", "dd"),
                                                                                         ("max_vol_pct", "코스피 변동성", "vol")) if k in g],
            "pos": [{"sym": x.get("symbol"), "name": x.get("name") or names.get(x.get("symbol"), ""), "qty": x.get("qty"), "avg": x.get("avgPrice"), "px": x.get("price")}
                    for x in kr.get("positions") or []] if kr and not kr.get("error") else None,
            "posAt": str(snap.get("at") or "")[5:16].replace("T", " "), "orders": orders,
            "auto": c["auto"], "killed": kill_file(c).exists(), "server": server_state(state_dir(load_config(config_path)), now)[0],
            "rules": [_rule_view(x, now) for x in _rules(config_path)], "plans": act, "done": done[:10], "acked": memo["acked"], "last": memo["last"]}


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
