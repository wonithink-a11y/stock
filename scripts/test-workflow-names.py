"""다른 작업이 끝나기를 듣는 목록(workflow_run.workflows)의 이름이 실제로 듣히는지, 화면 자료를 올리는 작업을 배포가 다 듣는지.

GitHub 은 이 이름을 패턴으로 읽는다. '+' 가 든 ETF 작업은 끝나도 화면 배포·실패 알림이 한 번도 깨어나지 않았다(2026-12-24 발견).
"""
import re
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows"
docs = {f.name: yaml.safe_load(f.read_text(encoding="utf-8")) for f in WF.glob("*.yml")}
names = {d["name"] for d in docs.values()}
listens = {f: on["workflow_run"]["workflows"] for f, d in docs.items() if isinstance(on := d.get("on") or d.get(True), dict) and "workflow_run" in on}
assert len(listens) >= 5
for f, ws in listens.items():
    for w in ws:
        assert w in names, f"{f}: '{w}' 라는 작업이 없다"
        assert not re.search(r"[+*?!\[\]\\]", w), f"{f}: '{w}' 의 특수문자는 패턴으로 읽혀 듣히지 않는다 — 작업 이름을 바꾼다"
rerun = re.search(r"fromJSON\('(\[\"market-movers.*?\])'\)", docs["notify-failure.yml"]["jobs"]["rerun"]["if"])[1]
assert set(yaml.safe_load(rerun)) <= set(listens["notify-failure.yml"]), "다시 돌리기 목록은 듣는 목록 안에 있어야 한다"

# 화면 자료를 커밋하는 작업은 배포가 듣고 있어야 한다 — 기본 토큰의 push 는 다른 작업을 깨우지 않아, 빠지면 다음 배포까지 몇 시간씩 옛 화면이다
NOT_SHOWN = {"data-health", "insider-forward", "earnings-notice-forward", "shares-snapshot", "intraday-alert", "RV20 futures automation on/off switch"}   # 화면이 읽지 않는 파일만 쓴다
for f, d in docs.items():
    text = "\n".join(x for x in (WF / f).read_text(encoding="utf-8").splitlines() if not x.strip().startswith("#"))
    if re.search(r"(git add|for p in)[^\n]*((docs|ui)/data|docs/research)", text) and d["name"] not in NOT_SHOWN:
        assert d["name"] in listens["deploy-pages.yml"], f"{f}: 화면 자료를 올리는데 deploy-pages.yml 이 '{d['name']}' 을 듣지 않는다"
print("OK test-workflow-names")
