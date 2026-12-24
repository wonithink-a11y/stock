"""다른 작업이 끝나기를 듣는 목록(workflow_run.workflows)의 이름이 실제로 듣히는지.

GitHub 은 이 이름을 패턴으로 읽는다. '+' 가 든 ETF 작업은 끝나도 화면 배포·실패 알림이 한 번도 깨어나지 않았다(2026-12-24 발견).
"""
import re
from pathlib import Path

import yaml

docs = {f.name: yaml.safe_load(f.read_text(encoding="utf-8")) for f in (Path(__file__).resolve().parent.parent / ".github" / "workflows").glob("*.yml")}
names = {d["name"] for d in docs.values()}
listens = {f: on["workflow_run"]["workflows"] for f, d in docs.items() if isinstance(on := d.get("on") or d.get(True), dict) and "workflow_run" in on}
assert len(listens) >= 5
for f, ws in listens.items():
    for w in ws:
        assert w in names, f"{f}: '{w}' 라는 작업이 없다"
        assert not re.search(r"[+*?!\[\]\\]", w), f"{f}: '{w}' 의 특수문자는 패턴으로 읽혀 듣히지 않는다 — 작업 이름을 바꾼다"
rerun = re.search(r"fromJSON\('(\[\"market-movers.*?\])'\)", docs["notify-failure.yml"]["jobs"]["rerun"]["if"])[1]
assert set(yaml.safe_load(rerun)) <= set(listens["notify-failure.yml"]), "다시 돌리기 목록은 듣는 목록 안에 있어야 한다"
print("OK test-workflow-names")
