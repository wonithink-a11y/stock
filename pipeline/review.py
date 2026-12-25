"""AI 검토 보강(RV-1.0) — 실패 가정 · 검사관 · 분기 이익 비교. 설계: docs/control/AI트레이더-설계-2026-12-25.md 2단계.

- 사건 로그(AE-1.0)에 쓰지 않는다. data/pipeline/review/{기준일}/{종목}.json 에 따로 둔다 — 진행 중인 반증 깃발 판정
  (사전등록 f7c22327)은 로그와 진단의 agents 칸만 읽으므로 이 단계가 닿지 않는다. v1 논리·반증 지시문도 그대로다.
- 인용·숫자 대조는 agents 의 것을 그대로 쓴다. 검사관의 지적도 믿지 않는다 — 그 문장의 인용에서 글자를 대지 못하면 버린다.
- 출력은 주석이다. 후보를 빼거나 순위·점수를 바꾸는 칸이 없다(절대 규칙 1).
"""
from __future__ import annotations

import time
import urllib.error
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from . import agents as A
from . import bundle as B

VERSION = "RV-1.0"
KINDS = ("business", "finance", "valuation", "price", "event")
VERDICTS = ("contradicts", "overstated", "unsupported")
MAX_SCENARIOS = 3
PREMISE = {"6", "30"}            # '6개월 뒤 −30%' 는 가정이라 인용에 없어도 된다

_S = {"type": "STRING"}


def _rows(name: str, **props) -> dict:
    return {"type": "OBJECT", "required": [name], "properties": {
        name: {"type": "ARRAY", "items": {"type": "OBJECT", "required": list(props), "properties": props}}}}


PREMORTEM_SCHEMA = _rows("scenarios", kind={"type": "STRING", "enum": list(KINDS)}, story=_S, claim=_S, quote=_S, evidenceId=_S, watch=_S)
INSPECT_SCHEMA = _rows("findings", id=_S, verdict={"type": "STRING", "enum": list(VERDICTS)}, basis=_S, reason=_S)


def _prompt(name: str) -> str:
    return (A.PROMPTS / f"{name}.v1.txt").read_text(encoding="utf-8")


def _nums(s: str) -> set:
    return {n.replace(",", "") for n in A.dg.numbers(s)}


SEQ = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}


def due_period(as_of: str) -> Tuple[int, int]:
    """기준일에 이미 나와 있어야 하는 마지막 보고서 (연도, 순번). 제출 기한(3/31·5/15·8/14·11/14)에 일주일을 더 준다."""
    y, md = int(as_of[:4]), as_of[4:]
    return (y, 3) if md >= "1121" else (y, 2) if md >= "0821" else (y, 1) if md >= "0522" else (y - 1, 4) if md >= "0407" else (y - 1, 3)


def quarter_fact(q: Optional[dict], item: Optional[dict], as_of: str) -> Optional[str]:
    """최근 분기 주당순이익을 지난해 같은 분기와 비교한 한 줄. q = data/eps-ttm/quarters.json 의 그 종목.

    기준일까지 공시된 것만. 나왔어야 할 분기가 자료에 없으면 None — 묵은 분기를 최근이라고 하지 않는다(동원산업 2022년 실측).
    사업보고서(11011) 행의 q 는 4분기가 아니라 연간 값이라 연간끼리 비교한다.
    주식 수 기준이 바뀌었을 수 있으면(분할 불확실·2년 안의 분할) None — 다른 단위를 비교하지 않는다.
    """
    recent = (datetime.strptime(as_of, "%Y%m%d") - timedelta(days=730)).strftime("%Y-%m-%d")
    if "split_uncertain" in ((item or {}).get("flags") or []) or any(n[:10] >= recent for n in (item or {}).get("splitNotes") or []):
        return None
    name = {"11013": "1분기", "11012": "2분기", "11014": "3분기", "11011": "연간"}
    ok = {k: v for k, v in (q or {}).items() if v.get("q") is not None and v.get("f") and v["f"] <= as_of and k[5:] in name}
    if not ok:
        return None
    order = lambda x: (int(x[:4]), SEQ[x[5:]])
    k = max(ok, key=order)
    if order(k) < due_period(as_of):
        return None
    prev = ok.get(f"{int(k[:4]) - 1}|{k[5:]}")
    if not prev or prev.get("div") != ok[k].get("div"):         # 연결·별도가 바뀌면 비교하지 않는다
        return None
    a, b = ok[k]["q"], prev["q"]
    head = (f"{k[:4]}년 {name[k[5:]]} 주당순이익 {a:,.0f}원(공시 {ok[k]['f']}), "
            f"1년 전 같은 기간 {b:,.0f}원.")
    if b > 0 and a > 0:
        return f"{head} {abs(a / b - 1) * 100:.0f}% {'증가' if a >= b else '감소'}."
    return f"{head} {'적자 전환' if b > 0 else '흑자 전환' if a > 0 else '적자 지속'}."


def items_of(thesis: dict, rebuttal: Optional[dict], scenarios: List[dict]) -> List[dict]:
    return [{k: x[k] for k in ("id", "claim", "quote")} for x in
            thesis["payload"]["claims"] + (rebuttal["payload"]["counters"] if rebuttal else []) + scenarios]


def scenarios_of(out: dict, bundle: dict) -> Tuple[List[dict], List[dict]]:
    def extra(r):
        if r.get("kind") not in KINDS or not all(isinstance(r.get(k), str) and r[k].strip() for k in ("story", "watch")):
            return "empty"
        if _nums(r["story"]) - _nums(r.get("quote") or "") - PREMISE or _nums(r["watch"]) - PREMISE:
            return "number-not-in-quote"
        return None
    kept, dropped = A._verify(out.get("scenarios"), bundle, extra)
    return [{"id": f"P{i}", **{k: r[k].strip() for k in ("kind", "story", "claim", "quote", "evidenceId", "watch")}}
            for i, r in enumerate(kept[:MAX_SCENARIOS], 1)], dropped


def findings_of(out: dict, items: List[dict]) -> Tuple[List[dict], int]:
    """→ (인정한 지적, 버린 수). 한 문장에 지적 하나."""
    by, kept, n = {x["id"]: x for x in items}, {}, 0
    for r in out.get("findings") if isinstance(out.get("findings"), list) else []:
        n += 1
        x = by.get(r.get("id")) if isinstance(r, dict) else None
        if not x or r["id"] in kept or r.get("verdict") not in VERDICTS or not all(isinstance(r.get(k), str) for k in ("basis", "reason")):
            continue
        basis = A.dg.squash(r["basis"])
        if len(basis) < 4 or basis not in A.dg.squash(x["quote"]) or not r["reason"].strip() \
                or _nums(r["reason"]) - _nums(x["quote"]) - _nums(x["claim"]):
            continue
        kept[r["id"]] = {"id": r["id"], "verdict": r["verdict"], "basis": r["basis"].strip(), "reason": r["reason"].strip()[:200]}
    return list(kept.values()), n - len(kept)


def review(bundle: dict, thesis: dict, rebuttal: Optional[dict], fact: Optional[str], ask: Callable, model: str, at: str) -> dict:
    """한 사건 → 기록 한 장. ask(글, 스키마) → dict. 호출 실패는 그대로 올린다(반쪽 기록을 쓰지 않는다)."""
    t, as_of = bundle["ticker"], bundle["asOf"]
    extra = [{"evidenceId": f"ctx:eps:{as_of}:{t}", "kind": "context", "text": fact}] if fact else []
    b = {**bundle, "sections": bundle["sections"] + extra}
    fmt = dict(name=b["name"], ticker=t, asOf=as_of)
    counters = "\n".join(f"- {c['claim']}" for c in (rebuttal["payload"]["counters"] if rebuttal else [])) or "없음"
    sc, dropped = scenarios_of(ask(_prompt("premortem").format(counters=counters, bundle=B.render(b), **fmt), PREMORTEM_SCHEMA), b)
    items = items_of(thesis, rebuttal, sc)
    text = "\n\n".join(f"{x['id']}\nclaim: {x['claim']}\nquote: {x['quote']}" for x in items)
    found, ignored = findings_of(ask(_prompt("inspector").format(items=text, **fmt), INSPECT_SCHEMA), items)
    return {"version": VERSION, "signalId": thesis["signalId"], "ticker": t, "name": b["name"], "asOf": as_of, "writtenAt": at,
            "model": model, "thesisEventId": thesis["eventId"], "rebuttalEventId": rebuttal and rebuttal["eventId"],
            "contextOnly": True, "quarter": fact, "scenarios": sc, "findings": found,
            "verification": {"scenariosTotal": len(sc) + len(dropped), "dropped": [d["why"] for d in dropped],
                             "inspected": len(items), "findingsIgnored": ignored}}


def run(todo: List[dict], *, call: Callable, now: Callable[[], str], model: str, sleep: Callable = time.sleep) -> Tuple[List[dict], dict]:
    """todo: [{bundle, thesis, rebuttal, fact}]. 한도(429)면 멈추고, 그 밖의 실패는 그 종목만 — 다음 실행이 다시 한다."""
    diag: Dict[str, int] = {"todo": len(todo), "written": 0, "failed": 0, "quotaSkipped": 0, "scenarios": 0, "scenariosDropped": 0,
                            "findings": 0, "findingsIgnored": 0}
    out, calls = [], 0

    def ask(text, schema):
        nonlocal calls
        sleep(A.CALL_GAP_SEC if calls else 0)
        calls += 1
        return call(text, schema)

    for i, x in enumerate(todo):
        try:
            r = review(x["bundle"], x["thesis"], x["rebuttal"], x["fact"], ask, model, now())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                diag["quotaSkipped"] = len(todo) - i
                break
            diag["failed"] += 1
            continue
        except Exception as e:                                   # noqa: BLE001
            print("review 실패", x["bundle"]["ticker"], type(e).__name__)
            diag["failed"] += 1
            continue
        out.append(r)
        v = r["verification"]
        diag["written"] += 1
        diag["scenarios"] += len(r["scenarios"])
        diag["scenariosDropped"] += len(v["dropped"])
        diag["findings"] += len(r["findings"])
        diag["findingsIgnored"] += v["findingsIgnored"]
    return out, diag
