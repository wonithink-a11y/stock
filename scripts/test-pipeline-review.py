#!/usr/bin/env python3
"""AI 검토 보강(RV-1.0) 회귀 — 네트워크·키 없음(가짜 LLM). 핀하는 것: 인용·숫자 대조 탈락 · 검사관 지적의 근거 확인 · 분기 비교의
기준일·연간 행·분할·연결 기준 · 한도와 실패 처리 · 지시문 해시 · 사건 로그와 판정에 닿지 않음."""
import hashlib
import sys
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline import __main__ as M  # noqa: E402
from pipeline import review as R    # noqa: E402

# 지시문을 고치면 v2 파일을 새로 만든다. v1 논리·반증 지시문의 핀은 test-pipeline-agents.py
SHA = {"premortem": "f655f7f2fd77fbfd1cd995a49d644d025cae52427a9ef1496228c1b5fd54747d", "inspector": "2d0d415b68e811b6c9a25a88eef1aa3aaa7c0bfb7226f28a484a2afff9628d9b"}
for n, h in SHA.items():
    raw = (ROOT / "pipeline" / "prompts" / f"{n}.v1.txt").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == h, f"{n}.v1.txt 가 바뀌었다"

SID = "cand:20261224:CR-1.0:005930"
Q = "수출 비중이 높아 환율 변동은 당사의 손익에 영향을 미칠 수 있습니다. 상위 고객 2곳이 매출의 71.3%를 차지합니다."
BUNDLE = {"ticker": "005930", "name": "시험전자", "asOf": "20261224", "sections": [
    {"evidenceId": "decode:005930:1#00", "kind": "filing", "text": "(분기보고서) " + Q},
    {"evidenceId": "px:20261224:005930", "kind": "price", "text": "기준일 20261224 종가 50,000. 최근 20거래일 수익률 1.4%."}]}
THESIS = {"eventId": "thesis:x", "signalId": SID, "payload": {"claims": [
    {"id": "T1", "kind": "business", "claim": "상위 고객 2곳이 매출의 71.3%를 차지합니다.", "quote": Q, "evidenceId": "decode:005930:1#00"}]}}
REB = {"eventId": "rebut:x", "payload": {"counters": [
    {"id": "R1", "targets": "T1", "claim": "환율이 손익에 영향을 준다.", "quote": Q, "evidenceId": "decode:005930:1#00"}]}}
good = {"kind": "business", "story": "큰 고객 한 곳이 발주를 줄였다면 6개월 뒤 주가가 30% 떨어질 수 있다.", "claim": "상위 고객 2곳 의존도가 71.3%다.",
        "quote": "상위 고객 2곳이 매출의 71.3%를 차지합니다.", "evidenceId": "decode:005930:1#00", "watch": "주요 고객의 발주 축소 공시"}

# 1) 실패 가정: 통과 1, 나머지는 이유가 남는다
bad = [dict(good, quote="상위 고객 3곳이 매출의 90%를 차지합니다."), dict(good, evidenceId="px:20261224:005930"), dict(good, evidenceId="news:1"),
       dict(good, claim="상위 고객 의존도가 80%다."), dict(good, story="매출이 45% 줄었다면 주가가 떨어진다."), dict(good, watch="매출 12% 감소"), dict(good, watch=" ")]
sc, drop = R.scenarios_of({"scenarios": [good] + bad}, BUNDLE)
assert [x["id"] for x in sc] == ["P1"], sc
assert [d["why"] for d in drop] == ["quote-not-found", "quote-not-found", "evidence-id-unknown", "number-not-in-quote", "number-not-in-quote", "number-not-in-quote", "empty"], drop
assert len(R.scenarios_of({"scenarios": [good] * 5}, BUNDLE)[0]) == R.MAX_SCENARIOS and R.scenarios_of({"scenarios": "엉뚱"}, BUNDLE) == ([], [])

# 2) 검사관: 인용에서 글자를 댄 지적만 인정한다
items = R.items_of(THESIS, REB, sc)
assert [x["id"] for x in items] == ["T1", "R1", "P1"]
f = {"id": "T1", "verdict": "contradicts", "basis": "매출의 71.3%", "reason": "주체가 다르다"}
found, ignored = R.findings_of({"findings": [f, f, dict(f, id="T9"), dict(f, id="R1", basis="원문에 없는 말"), dict(f, id="R1", verdict="좋음"),
                                             dict(f, id="R1", reason="실제로는 55%다"), dict(f, id="P1", basis="매출")]}, items)
assert [x["id"] for x in found] == ["T1"] and ignored == 6, (found, ignored)

# 3) 분기 비교
q = {"2026|11014": {"f": "20261113", "div": "CFS", "q": 900.0}, "2025|11014": {"f": "20251114", "div": "CFS", "q": 1200.0},
     "2025|11011": {"f": "20260318", "div": "CFS", "q": 5000.0}, "2024|11011": {"f": "20250318", "div": "CFS", "q": 4000.0},
     "2026|11012": {"none": "20260814", "why": "no_eps_row"}}
assert "2026년 3분기 주당순이익 900원(공시 20261113), 1년 전 같은 기간 1,200원. 25% 감소." == R.quarter_fact(q, {}, "20261224")
assert R.quarter_fact(q, {}, "20261112") is None, "3분기는 아직 모르고 2분기는 자료가 없다 — 연간을 최근이라고 하지 않는다"
assert "2025년 연간" in R.quarter_fact(q, {}, "20260410") and "25% 증가" in R.quarter_fact(q, {}, "20260410")
assert [R.due_period(d) for d in ("20260406", "20260407", "20260522", "20260821", "20261121")] == [(2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)]
assert R.quarter_fact(q, {"flags": ["split_uncertain"]}, "20261224") is None and R.quarter_fact(q, {"splitNotes": ["2026-03-31 5:x"]}, "20261224") is None
assert R.quarter_fact(q, {"splitNotes": ["2017-03-31 13:x"]}, "20261224") and R.quarter_fact({}, None, "20261224") is None
assert R.quarter_fact({**q, "2025|11014": dict(q["2025|11014"], div="OFS")}, {}, "20261224") is None
assert R.quarter_fact({**q, "2026|11014": dict(q["2026|11014"], q=-10.0)}, {}, "20261224").endswith("적자 전환.")

# 4) 실행: 정상 · 한 종목 실패 · 한도
X = {"bundle": BUNDLE, "thesis": THESIS, "rebuttal": REB, "fact": "2026년 3분기 주당순이익 900원"}
seen = []


def call(text, schema):
    seen.append(text)
    return {"scenarios": [good]} if schema is R.PREMORTEM_SCHEMA else {"findings": []}


run = lambda todo, c: R.run(todo, call=c, now=lambda: "2026-12-25T21:00:00+09:00", model="m", sleep=lambda s: None)
out, d = run([X], call)
assert d["written"] == 1 and out[0]["contextOnly"] is True and out[0]["scenarios"][0]["id"] == "P1" and out[0]["verification"]["inspected"] == 3
assert "주당순이익 900원" in seen[0] and "환율이 손익에" in seen[0] and "claim: 상위 고객" in seen[1] and "{" not in seen[0] + seen[1]
assert not any("score" in k.lower() or "rank" in k.lower() for k in out[0]), "점수·순위 칸이 없다"


def boom(code):
    def g(text, schema):
        if schema is R.INSPECT_SCHEMA:
            raise urllib.error.HTTPError("u", code, "x", {}, None)
        return {"scenarios": [good]}
    return g


out, d = run([X, X], boom(429)); assert out == [] and d["quotaSkipped"] == 2, d      # 검사관까지 못 가면 반쪽을 남기지 않는다
out, d = run([X, X], boom(400)); assert out == [] and d["failed"] == 2 and d["quotaSkipped"] == 0

# 5) 알림: 검사관이 뺀 실패 가정은 싣지 않는다
view = {"asOf": "20261224", "today": [{"isNew": True, "signalId": SID, "rank": 1, "name": "시험전자", "ticker": "005930", "finalScore": 80}], "episodes": []}
rv = {SID: {"scenarios": sc + [dict(sc[0], id="P2", story="둘째 경로")], "findings": [dict(f, id="P1")]}}
m = M.message(view, {}, rv)
assert "둘째 경로" in m and "발주를 줄였다면" not in m and "뺀 문장 1개" in m and "↳" not in M.message(view, {}), m

# 6) 격리: 판정·선별·사건 로그 계약은 이 단계를 모르고, 이 단계는 로그에 쓰지 않는다
for p in ("judge", "candidates", "events", "monitor", "outcomes"):
    s = (ROOT / "pipeline" / f"{p}.py").read_text(encoding="utf-8")
    assert "review" not in s and "premortem" not in s, p
src = (ROOT / "pipeline" / "review.py").read_text(encoding="utf-8")
assert "E.append" not in src and "import events" not in src and "outcomes" not in src
for p in ("lib/scoringEngine.js", "scripts/analyze.js"):
    assert "pipeline/review" not in (ROOT / p).read_text(encoding="utf-8")
print("OK test-pipeline-review")
