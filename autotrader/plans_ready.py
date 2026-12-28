"""태블릿에서 모의 계획 점검(plan_trader)을 켜도 되는지 — autotrader/termux/setup-plans.sh 가 부른다.

    python -m autotrader.plans_ready 설정파일            막힌 이유만 보여 준다(종료코드 1)
    python -m autotrader.plans_ready 설정파일 --enable   이유가 없을 때만 프로필의 auto 를 execute 로 바꾼다(계획만 잠금이 있으면 거부)
    python -m autotrader.plans_ready 설정파일 --plan-only   잠금(PLAN_ONLY)을 확인하고 계획 점검을 '주문 없이'로 켠다. 막힌 이유는 알리기만 한다

모의 전용. 하나라도 걸리면 아무것도 안 바꾼다. 킬 해제는 하지 않는다(사람이 `resume-all`).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List

from . import gates, stockcard
from . import config
from .config import ConfigError, kill_file, list_profiles, load_profile, plan_only, profiles_dir, state_dir, web_set_auto
from .engine import KST
from .strategies import plan_trader

NAME, SNAP_MAX_MIN = "plans", 15


def problems(config_path, now: datetime) -> List[str]:
    try:
        c = load_profile(config_path, NAME)
    except (ConfigError, ValueError) as e:
        return [f"프로필 {NAME} 를 못 읽었다: {e}"]
    out = []
    if c["mode"] != "paper" or c["strategy"] != "plan_trader":
        out.append("모의투자 계획 프로필이 아니다")
    if not c["params"].get("gates"):
        out.append("위험 관문 값이 없다")
    if kill_file(c).exists():
        out.append("긴급 정지가 켜져 있다 — 직접 확인한 뒤 resume-all 로 풀어야 한다")
    for n in list_profiles(config_path):                # --execute 는 모든 프로필에 걸린다 — 다른 전략의 주문까지 같이 켜지 않는다
        if n == NAME:
            continue
        try:
            o = load_profile(config_path, n)
            if o["auto"] == "execute" and o["strategy"] != "rule_basket":      # 규칙(모의 전용)은 폰에서 지문으로 따로 켠다
                out.append(f"다른 프로필 {n} 도 주문이 켜져 있다 — 먼저 끄거나 따로 정해야 한다")
        except (ConfigError, ValueError):
            pass                                        # 못 읽는 프로필은 run-due 도 실행하지 않는다
    try:
        snap = json.loads((state_dir(c) / "snapshot.json").read_text(encoding="utf-8"))
        kr = snap["markets"]["KR"]
        if not timedelta(0) <= now - datetime.fromisoformat(snap["at"]) <= timedelta(minutes=SNAP_MAX_MIN):
            out.append("모의 계좌 조회가 묵었다 — 방금 조회가 실패했다")
        elif kr.get("error"):
            out.append("모의 계좌 조회 실패: " + " ".join(str(kr["error"]).split())[:160])
    except (OSError, ValueError, KeyError, TypeError):
        out.append("모의 계좌 조회 기록이 없다")
    if gates.kospi_vol(stockcard._load("ui/data/macro.json", plan_trader.ROOT), now.date()) is None:
        out.append("코스피 자료를 못 받았거나 묵었다 — 새 매수가 전부 막힌다")
    if stockcard._load("docs/data/prices.json", plan_trader.ROOT) is None:
        out.append("일봉 자료를 못 받았다 — 추세 이탈을 판단할 수 없다")
    return out


def _set_file(config_path, auto: str) -> None:
    p = profiles_dir(config_path) / f"{NAME}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["auto"] = auto
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(json.dumps(d, ensure_ascii=False, indent=1).encode("utf-8"))
    os.replace(tmp, p)


def start_plan_only(config_path, now: datetime) -> int:
    if not plan_only():
        print(f"  막힘: 계획만 잠금 파일이 없다({config.PLAN_ONLY})")
        return 1
    try:
        c = load_profile(config_path, NAME)
    except (ConfigError, ValueError) as e:
        print(f"  막힘: 프로필 {NAME} 를 못 읽었다: {e}")
        return 1
    _set_file(config_path, "dry")                       # 잠금이 사라져도 저절로 주문이 켜지지 않게 파일도 내려 둔다
    err = web_set_auto(c, "dry", now)                   # 폰에서 끈 상태면 점검이 아예 안 돈다
    if err or load_profile(config_path, NAME)["auto"] != "dry":
        print(f"  막힘: 계획만으로 바꾸지 못했다 {err or ''}")
        return 1
    for x in problems(config_path, now):
        print(f"  참고: {x}")
    held = [s for s in (json.loads(_read(state_dir(c) / "strategy_plan_trader.json")).get("plans") or {}).values() if s.get("status") in ("entering", "held", "exiting")]
    if held:
        print(f"  주의: 진행 중인 계획 {len(held)}건 — 손절 매도도 나가지 않는다. 직접 확인해야 한다")
    print("  계획만: 매수·매도·취소 주문이 잠겨 있다")
    return 0


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return "{}"


def main(argv: List[str]) -> int:
    path = Path(argv[0])
    if "--plan-only" in argv:
        return start_plan_only(path, datetime.now(KST))
    if "--enable" in argv and plan_only():
        print(f"  막힘: 계획만 상태다 — 주문을 켜려면 먼저 사람이 잠금 파일을 지운다: rm {config.PLAN_ONLY}")
        return 1
    bad = problems(path, datetime.now(KST))
    for x in bad:
        print(f"  막힘: {x}")
    if bad:
        return 1
    if "--enable" in argv:
        _set_file(path, "execute")
        if load_profile(path, NAME)["auto"] != "execute":
            print("  알림: 웹에서 자동매매를 꺼 둔 상태라 그대로 둔다 — 계획 화면에서 켠다")
    print("  통과: 모의 계좌 조회 · 위험 관문 · 긴급 정지 꺼짐 · 자료 최신")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
