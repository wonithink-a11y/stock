#!/usr/bin/env python3
"""위험 사건 원장 회귀 — 2026-12-27 에 실제로 났던 오류를 재현한다. 네트워크·거래소 자료 없이 돈다."""
import collections
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy-lab"))
import build_risk_event_ledger as B  # noqa: E402
import reconcile_risk_event_ledger as R  # noqa: E402

n = 0


def ok(c, why):
    global n
    n += 1
    if not c:
        print("FAIL", why); sys.exit(1)


def raises(f, why):
    try:
        f()
    except ValueError:
        return ok(True, why)
    ok(False, why)


# ── 거래일 달력(평일만)과 정지 구간
from datetime import date, timedelta  # noqa: E402
CAL = [d.strftime("%Y%m%d") for i in range(1500) if (d := date(2019, 1, 1) + timedelta(i)).weekday() < 5]
ix = {R.iso(d): i for i, d in enumerate(CAL)}


def series(*halts):
    return [(d, 0 if any(a <= d <= b for a, b in halts) else 5) for d in CAL]


def krx(**halts):
    return {t: R.zero_runs(series(*h)) for t, h in halts.items()}, {t: (CAL[0], CAL[-1]) for t in halts}, CAL


def halt(t, start, end, **k):
    return {**dict(ticker=t, corp="1", name=t, group="delisted", hasPrice=False, type="halt", start=start, end=end, days=30, dateSource="title",
                   cause="risk", detail="폐지", status="confirmed-doc", rcept=["1"]), **k}


def adj(t, old, verdict, **k):
    return {**dict(ticker=t, corp="1", name=t, type="halt", oldStart=old, verdict=verdict, cause=None, eventDate=None, rcept=["9"], ruleOverlap=None), **k}


# 1. 두 가격 자료(A2a·A2b)에 같은 정지 — 부산주공. 끝 날짜가 달라도 겹치면 하나, 안 겹치면 둘
run = lambda s, e, src, t="005030": dict(ticker=t, src=src, start=s, end=e, days=ix[e] - ix[s] + 1, open=False)
u = B.unique_runs([run("2020-03-02", "2020-06-01", "a2a"), run("2020-03-02", "2020-06-01", "a2b")], ix)
ok(len(u) == 1 and u[0]["days"] == ix["2020-06-01"] - ix["2020-03-02"] + 1, "같은 구간 중복")
u = B.unique_runs([run("2020-03-02", "2020-06-01", "a2a"), run("2020-03-04", "2020-06-15", "a2b")], ix)
ok(len(u) == 1 and (u[0]["start"], u[0]["end"]) == ("2020-03-02", "2020-06-15") and u[0]["days"] == ix["2020-06-15"] - ix["2020-03-02"] + 1, "날짜가 다른 같은 정지")
ok(len(B.unique_runs([run("2020-03-02", "2020-06-01", "a2a"), run("2020-06-02", "2020-09-01", "a2a")], ix)) == 2, "이어지지 않은 두 정지는 합치지 않는다")
ok(len(B.unique_runs([run("2020-03-02", "2020-06-01", "a2a"), run("2020-03-02", "2020-06-01", "a2b", "000001")], ix)) == 2, "다른 종목은 합치지 않는다")
raises(lambda: R.reconcile([halt("A", "20200302", "20200601")] * 2, [], *krx(A=[])), "수집 결과의 중복 행은 막는다")

# 2. 제목으로 만든 정지 — 하루짜리 공시를 이어 붙인 것(피노·럭슬)은 버리고, 실제 정지는 거래소 날짜를 단다
K = krx(FAKE=[("20200302", "20200313")], REAL=[("20200303", "20200601")])
r = {x["ticker"]: x for x in R.reconcile([halt("FAKE", "20200302", "20201001"), halt("REAL", "20200302", "20200529")], [], *K)}
ok((r["FAKE"]["status"], r["FAKE"]["eventClass"]) == ("rejected", "not-event") and r["FAKE"]["prev"]["status"] == "confirmed-doc", "없던 장기 정지")
ok(r["REAL"]["eventClass"] == "risk" and r["REAL"]["krxStart"] == "2020-03-03" and r["REAL"]["start"] == "20200302", "실제 정지")
ok(len(R.zero_runs(series(("20200302", "20200327")))) == 1 and not R.zero_runs(series(("20200302", "20200326"))), "20거래일 경계")

# 3. 거래소 자료가 그 기간을 안 덮으면 확정하지 않는다 / 코스피·코스닥에 없던 회사는 outside
x = R.reconcile([halt("OLD", "20181001", "20181201")], [], {}, {}, CAL)[0]
ok((x["status"], x["market"], x["eventClass"]) == ("estimated", "unknown", "unresolved"), "대조할 수 없으면 추정")
x = R.reconcile([halt("KNX", "20200302", "20200601")], [], {}, {}, CAL)[0]
ok(x["market"] == "outside" and x["status"] == "confirmed-doc", "코넥스 등")

# 4. 쪼개진 정지(럭슬·제이웨이) — 시작일·종료일이 다른 두 행이 한 연속 구간이면 첫 행 하나만 사건
K = krx(A=[("20200302", "20201230")])
r = R.reconcile([halt("A", "20200302", "20200901"), halt("A", "20200901", "20201230")], [], *K)
ok([x["status"] for x in r] == ["confirmed-doc", "merged"] and r[0]["end"] == "2020-12-30" and r[0]["prev"]["end"] == "20200901", "쪼개진 정지")
ok(sum(x["eventClass"] == "risk" for x in r) == 1, "사건은 하나")

# 5. 판정 적용 — 날짜 이동(제넨바이오)·빠진 정지 추가(리드)·폐지 사유·판정 불가, 그리고 입력을 바꾸지 않는다
K = krx(MOVE=[("20210322", "20210601")], NEW=[("20191030", "20200429")], CMP=[("20200418", "20200611")], MRG=[], VOL=[])
base = [halt("MOVE", "20210315", "20210601", status="check", cause="mixed"), halt("CMP", "2020-04-20", "2020-06-11", dateSource="price", status="check", cause="mixed"),
        {**halt("MRG", "2020-03-02", None), "type": "delist", "cause": "UNKNOWN", "status": "check", "dateSource": "price-lastTraded"},
        {**halt("VOL", "2020-03-02", None), "type": "delist", "cause": "UNKNOWN", "status": "check", "dateSource": "price-lastTraded"}]
A = [adj("MOVE", "20210315", "risk", cause="감사의견", eventDate="2021-03-22", ruleOverlap="감사의견"), adj("NEW", None, "risk", cause="횡령·배임", eventDate="2019-10-30", ruleOverlap="없음"),
     adj("CMP", "2020-04-20", "undecidable", note="주식분산 미달 + 자진 폐지", ruleOverlap="미상"), adj("MRG", "2020-03-02", "not-event", type="delist", note="주식교환으로 완전자회사가 됨"),
     adj("VOL", "2020-03-02", "not-event", type="delist", note="자진 상장폐지")]
b0, a0 = copy.deepcopy(base), copy.deepcopy(A); r1 = R.reconcile(base, A, *K); r = {x["ticker"]: x for x in r1}
ok(base == b0 and A == a0, "입력(수집·판정)을 바꾸지 않는다")
ok(R.reconcile(base, A, *K) == r1, "두 번 만들어도 같다")
ok(r["MOVE"]["start"] == "2021-03-22" and r["MOVE"]["eventClass"] == "risk" and r["MOVE"]["prev"]["start"] == "20210315", "날짜 이동")
ok(r["NEW"]["end"] == "2020-04-29" and r["NEW"]["eventClass"] == "risk" and r["NEW"]["rcept"] == ["9"], "빠진 정지 추가")
ok(r["CMP"]["eventClass"] == "unresolved" and r["CMP"]["status"] == "check", "판정 불가는 확인으로 올리지 않는다")
ok((r["MRG"]["cause"], r["VOL"]["cause"]) == ("MERGED", "VOLUNTARY") and r["MRG"]["eventClass"] == r["VOL"]["eventClass"] == "voluntary-or-merger" and r["VOL"]["note"], "자진·주식교환은 위험이 아니고 사유가 남는다")
raises(lambda: R.reconcile([], [adj("X", "20200302", "not-event")], *K), "갈 곳 없는 판정은 조용히 버리지 않는다")
raises(lambda: R.reconcile(base, [adj("MRG", "2020-03-02", "maybe", type="delist")], *K), "모르는 판정")
K2 = krx(S=[("20200302", "20200601")])
raises(lambda: R.reconcile([halt("S", "2020-03-02", "2020-06-01", dateSource="price")], [adj("S", "2020-03-02", "risk", cause="감사의견", eventDate="2020-05-25")], *K2), "위험 부분이 20거래일 미만이면 멈춘다")

# 6. 주식분산 미달은 재무·경영 위험이 아니다(대양제지공업)
ok(B.classify("(상장폐지사유발생:주식분산미달)")[0] == "listing" and B.classify("(상장폐지사유발생)")[0] == "risk", "주식분산 분류")
T = lambda nm: [{"d": "20200110", "nm": nm, "no": "1"}]
D = lambda s: int(s[4:6]) * 21 + int(s[6:]) * 21 // 31
ok(B.context(T("기타시장안내(주식분산 미달에 의한 상장폐지 관련)"), [], D("20200112"), 30, D)[0] == "listing", "주변 공시 추정")
ok(B.context(T("기타시장안내(주식분산 미달에 의한 상장폐지 관련)") + T("기타시장안내(상장적격성 실질심사 관련)"), [], D("20200112"), 30, D) == ("risk", "실질심사"), "다른 위험 사유가 있으면 위험")
ok(B.merge([("risk", "폐지"), ("listing", "주식분산 미달")])[0] == "mixed", "겹친 사유는 복합")
ok(R.event_class(halt("L", "20200302", None, cause="listing", status="check")) == "listing-rule", "별도 유형")

# 7. 저장소에 있는 원장 = 수집 + 판정 (거래소 자료 없이 볼 수 있는 것)
base, A, L = (R.read(R.DIR / f) for f in ("ledger-base.jsonl", "adjudication.jsonl", "ledger.jsonl"))
key = lambda x: (x["type"], x["ticker"], x["start"], x.get("end"))
ok(len({key(x) for x in base}) == len(base) and len({key(x) for x in L}) == len(L), "중복 행 없음")
ok(len(L) == len(base) + sum(o["oldStart"] is None for o in A), "행 수 = 수집 + 추가 판정")
old = lambda x: (x["type"], x["ticker"], (x.get("prev") or x)["start"]); by = collections.defaultdict(list)
for x in L:
    by[old(x)].append(x)
want = {"risk": {"risk"}, "not-event": {"not-event", "voluntary-or-merger"}, "undecidable": {"unresolved"}}
for o in A:
    m = [x for x in by[o["type"], o["ticker"], o["oldStart"] or o["eventDate"]] if x.get("adjudicated")]
    ok(len(m) == 1 and m[0]["eventClass"] in want[o["verdict"]] and m[0]["rcept"] == o["rcept"], f"판정 유지 {o['name']} {o['oldStart']}")
    ok(o["verdict"] != "risk" or m[0]["type"] == "delist" or m[0]["start"] == o["eventDate"], f"사건일 {o['name']}")
    ok(o["verdict"] == "not-event" or o["evidence"] and all(e["rcept"] in o["rcept"] for e in o["evidence"]), f"근거 위치 {o['name']}")
B0 = {key(x): x for x in base}
for x in L:
    if "prev" not in x and not x.get("adjudicated"):
        ok(all(x[k] == v for k, v in B0[key(x)].items()), f"판정하지 않은 행은 수집 그대로 {x['name']}")
ok(all(x.get("krxStart") for x in L if x["type"] == "halt" and x["dateSource"] == "title" and x["market"] == "main" and x["eventClass"] == "risk"), "제목만으로 확정한 정지가 없다")
print(f"test-risk-event-ledger: {n} 통과")
