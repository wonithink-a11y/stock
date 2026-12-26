"""태블릿에서 모의 계획 점검(plan_trader)을 켜도 되는지 — autotrader/termux/setup-plans.sh 가 부른다.

    python -m autotrader.plans_ready 설정파일            막힌 이유만 보여 준다(종료코드 1)
    python -m autotrader.plans_ready 설정파일 --enable   이유가 없을 때만 프로필의 auto 를 execute 로 바꾼다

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
from .config import ConfigError, kill_file, list_profiles, load_profile, profiles_dir, state_dir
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


def enable(config_path) -> None:
    p = profiles_dir(config_path) / f"{NAME}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["auto"] = "execute"
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(json.dumps(d, ensure_ascii=False, indent=1).encode("utf-8"))
    os.replace(tmp, p)


def main(argv: List[str]) -> int:
    path = Path(argv[0])
    bad = problems(path, datetime.now(KST))
    for x in bad:
        print(f"  막힘: {x}")
    if bad:
        return 1
    if "--enable" in argv:
        enable(path)
        if load_profile(path, NAME)["auto"] != "execute":
            print("  알림: 웹에서 자동매매를 꺼 둔 상태라 그대로 둔다 — 계획 화면에서 켠다")
    print("  통과: 모의 계좌 조회 · 위험 관문 · 긴급 정지 꺼짐 · 자료 최신")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
