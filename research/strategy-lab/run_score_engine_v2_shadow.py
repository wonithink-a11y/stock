#!/usr/bin/env python3
"""점수 v1 vs v2 상위 20 forward 비교 — 기록·판정. 사전등록 findings/score-engine-v2-forward-preregistration-2026-12.md (문서가 우선).

    python research/strategy-lab/run_score_engine_v2_shadow.py --snapshot   # 월간 점검: 성숙분 종가 기록 + (28일 지났으면) 새 스냅샷
    python research/strategy-lab/run_score_engine_v2_shadow.py --judge      # 조건 전엔 건수만 출력하고 거부(종료코드 2)
    python research/strategy-lab/run_score_engine_v2_shadow.py --selftest

출력(커밋, 추가 전용): reports/2026-12-score-engine-v2-forward/snapshots.jsonl · outcomes.jsonl
구현 세부(사전등록에 없는 것) — 자료일 S 는 시장별 다수 자료일, 다른 날 종목(묵은 점수)은 모집단에서 뺀다.
 : prices.json 은 최근 250거래일 창이라 판정 때 옛 종가가 사라진다 → 성숙한 스냅샷의 S+20 거래일 '종가 원값'을
  outcomes.jsonl 에 저장한다(수익을 계산·출력하지 않는다. 수익은 --judge 가 조건 충족 뒤에만 계산).
"""
import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "docs" / "data"
OUT = HERE / "reports" / "2026-12-score-engine-v2-forward"
SNAP, OUTC = OUT / "snapshots.jsonl", OUT / "outcomes.jsonl"
TOPN, HORIZON, GAP_DAYS = 20, 20, 28
MIN_SNAPS, MIN_DIVERGED, JUDGE_AFTER, ALPHA = 12, 60, date(2027, 12, 31), 0.025


def top(scores, n=TOPN):
    """점수 소수 6자리 반올림 후 내림차순, 동점은 티커 오름차순."""
    return sorted(scores, key=lambda t: (-round(scores[t], 6), t))[:n]


def read_jsonl(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def append(p, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


def load_current():
    """시장별 {S, v1:{t:점수}, v2:{t:점수}, close:{t:종가}} — S = v2 자료일, 가격 창에 S 가 있는 종목만."""
    l1 = json.loads((DATA / "latest.json").read_text(encoding="utf-8"))["results"]
    l2 = json.loads((DATA / "latest-v2.json").read_text(encoding="utf-8"))["results"]
    P = json.loads((DATA / "prices.json").read_text(encoding="utf-8"))["byTicker"]
    out = {}
    for mk in ("KR", "US"):
        S = Counter(x["meta"]["dataCutoff"] for x in l2 if x["meta"]["market"] == mk).most_common(1)[0][0]  # 다수 자료일; 다른 날 종목(묵은 점수)은 뺀다
        v1 = {x["ticker"]: x["totalScore"] for x in l1 if x["market"] == mk and x.get("lastDate") == S
              and isinstance(x.get("totalScore"), (int, float))}
        v2 = {x["result"]["ticker"]: x["result"]["finalScore"] for x in l2 if x["meta"]["market"] == mk
              and x["meta"]["dataCutoff"] == S and isinstance(x["result"].get("finalScore"), (int, float)) and x["result"].get("tradeAllowed")}
        close = {}
        for t in set(v1) | set(v2):
            p = P.get(t)
            if p and S in p["d"] and p["c"][p["d"].index(S)]:
                close[t] = p["c"][p["d"].index(S)]
        if P and max(max(p["d"]) for p in P.values() if p["market"] == mk) != S:
            print(f"{mk}: 가격 마지막 일자가 v2 자료일 {S} 와 다름 — 건너뜀"); continue
        out[mk] = dict(S=S, v1={t: v for t, v in v1.items() if t in close}, v2={t: v for t, v in v2.items() if t in close}, close=close)
    return out


def mature(P, snaps, done):
    """성숙(S+20 거래일 종가 존재)했고 아직 기록 안 한 스냅샷의 종가 원값을 outcomes 에 추가."""
    new = []
    for s in snaps:
        if (s["market"], s["S"]) in done:
            continue
        cal = max((p["d"] for p in P.values() if p["market"] == s["market"]), key=len)
        if s["S"] not in cal or cal.index(s["S"]) + HORIZON >= len(cal):
            continue
        k = cal[cal.index(s["S"]) + HORIZON]
        c, lost = {}, []
        for t in s["close"]:
            p = P.get(t)
            if p and k in p["d"] and p["c"][p["d"].index(k)]:
                c[t] = p["c"][p["d"].index(k)]
            else:
                lost.append(t)
        new.append(dict(market=s["market"], S=s["S"], matureDate=k, close=c, lost=lost))
    return new


def snapshot():
    cur, snaps = load_current(), read_jsonl(SNAP)
    P = json.loads((DATA / "prices.json").read_text(encoding="utf-8"))["byTicker"]
    mrows = mature(P, snaps, {(o["market"], o["S"]) for o in read_jsonl(OUTC)})
    append(OUTC, mrows)
    print(f"성숙 기록 추가 {len(mrows)}건")
    rows = []
    for mk, c in cur.items():
        prev = [s["S"] for s in snaps if s["market"] == mk]
        if c["S"] in prev:
            print(f"{mk} {c['S']}: 이미 기록됨"); continue
        if prev and (datetime.strptime(c["S"], "%Y%m%d") - datetime.strptime(max(prev), "%Y%m%d")).days < GAP_DAYS:
            print(f"{mk} {c['S']}: 직전 스냅샷 {max(prev)} 에서 {GAP_DAYS}일 미만 — 건너뜀"); continue
        t1, t2 = top(c["v1"]), top(c["v2"])
        keep = sorted(set(t1) | set(t2))
        rows.append(dict(market=mk, S=c["S"], v1=[[t, round(c["v1"][t], 6), i + 1] for i, t in enumerate(t1)],
                         v2=[[t, round(c["v2"][t], 6), i + 1] for i, t in enumerate(t2)],
                         close={t: c["close"][t] for t in keep}, common=len(set(c["v1"]) & set(c["v2"]))))
        print(f"{mk} {c['S']}: 스냅샷 추가 (v1만 {len(set(t1)-set(t2))} · v2만 {len(set(t2)-set(t1))})")
    append(SNAP, rows)


def sign_flip_p(d):
    """부호반전 순열 양측 p (정확, n ≤ 20)."""
    n = len(d)
    if n > 20:
        raise SystemExit("성숙 스냅샷 20 초과 — 정확 순열이 아닌 방법은 사전등록에 없다. 새 사전등록 필요")
    obs, ge = abs(sum(d)), 0
    for sg in product((1, -1), repeat=n):
        ge += abs(sum(s * x for s, x in zip(sg, d))) >= obs - 1e-12
    return ge / 2 ** n


def per_market(snaps, outs):
    """시장별 [(S, D, v1만 수, v2만 수)] — 성숙·종가 있는 것만, lost 제외."""
    res = {}
    omap = {(o["market"], o["S"]): o for o in outs}
    for s in snaps:
        o = omap.get((s["market"], s["S"]))
        if not o:
            continue
        r = lambda L: [o["close"][t] / s["close"][t] - 1 for t, _, _ in L if t in o["close"]]
        r1, r2 = r(s["v1"]), r(s["v2"])
        if not r1 or not r2:
            continue
        a, b = {t for t, _, _ in s["v1"]}, {t for t, _, _ in s["v2"]}
        res.setdefault(s["market"], []).append((s["S"], sum(r2) / len(r2) - sum(r1) / len(r1), len(a - b), len(b - a)))
    return res


def judge(today=None):
    today = today or date.today()
    pm = per_market(read_jsonl(SNAP), read_jsonl(OUTC))
    ok_all = True
    for mk in ("KR", "US"):
        rows = pm.get(mk, [])
        div = sum(x[2] + x[3] for x in rows)
        cond = len(rows) >= MIN_SNAPS and today >= JUDGE_AFTER and div >= MIN_DIVERGED
        print(f"{mk}: 성숙 스냅샷 {len(rows)}/{MIN_SNAPS} · 갈린 종목 누적 {div}/{MIN_DIVERGED} · 판정일 {JUDGE_AFTER} 이후 {today >= JUDGE_AFTER}")
        if not cond:
            ok_all = False
            continue
        d = [x[1] for x in rows]
        p = sign_flip_p(d)
        mean = sum(d) / len(d)
        print(f"{mk}: 평균 D {mean*100:+.2f}%p · p {p:.4f} → " + ("동등" if p >= ALPHA else "v2 우세" if mean > 0 else "v1 우세"))
    if not ok_all:
        print("조건 미달 — 판정 거부. 조건을 못 채운 시장은 사전등록상 '구분 불능(두 버전은 같은 것으로 취급)'")
        return 2
    return 0


def selftest():
    assert top({"B": 1.0, "A": 1.0, "C": 2.0}, 2) == ["C", "A"]
    assert top({"A": 1.0000001, "B": 1.0000002}, 1) == ["A"]  # 6자리 반올림 뒤 동점 → 티커순
    assert abs(sign_flip_p([1, 1, 1]) - 0.25) < 1e-9           # 양측: 모두 같은 부호 2/8
    assert sign_flip_p([1, -1]) == 1.0
    P = {"X": {"market": "KR", "d": ["1", "2", "3"], "c": [1, 2, 3]}}
    assert mature(P, [dict(market="KR", S="1", close={"X": 1})], set()) == []  # S+20 없음
    P = {"X": {"market": "KR", "d": [str(i) for i in range(25)], "c": list(range(1, 26))}}
    m = mature(P, [dict(market="KR", S="0", close={"X": 1})], set())
    assert m and m[0]["close"] == {"X": 21} and m[0]["matureDate"] == "20"
    s = dict(market="KR", S="0", close={"A": 10, "B": 10}, v1=[["A", 1, 1]], v2=[["B", 1, 1]])
    o = dict(market="KR", S="0", close={"A": 11, "B": 12}, lost=[])
    assert abs(per_market([s], [o])["KR"][0][1] - 0.1) < 1e-9
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    elif a.snapshot:
        snapshot()
    elif a.judge:
        sys.exit(judge())
    else:
        ap.print_help()
