#!/usr/bin/env python3
"""위험 사건 원장 마지막 단계 — 수집 결과(ledger-base.jsonl)에 거래소 거래대금 대조와 원문 판정(adjudication.jsonl)을 결합해 ledger.jsonl 을 만든다.

입력 두 파일은 읽기만 한다. 그래서 다시 만들어도 판정이 사라지지 않는다.
1. 판정 적용   (종목, 유형, oldStart)로 찾는다. 못 찾거나 여럿이면 멈춘다. oldStart 가 없으면 빠진 정지를 추가한다.
2. 거래소 대조  공시 제목으로만 만든 정지는 거래대금 0 이 20거래일 이상 이어진 구간이 있어야 한다.
               없으면 rejected, 거래소 자료가 그 기간을 안 덮으면 estimated(확정하지 않는다).
3. 같은 정지   한 연속 구간에 걸린 행은 시작일·종료일이 달라도 한 사건이다. 첫 행에 합치고 나머지는 merged.
4. eventClass  risk / listing-rule / voluntary-or-merger / technical / unresolved / not-event.
5. market      그날 코스피·코스닥 일별 자료에 있으면 main, 없으면 outside(코넥스 등), 자료 시작 전이면 unknown.
               공시 원문의 '코넥스시장' 낱말로 정하지 않는다 — 어떤 원문을 받았는지에 따라 값이 바뀌었다.
점수·수익률·재무는 읽지 않는다.

    python research/strategy-lab/reconcile_risk_event_ledger.py --root <krx-daily-ext 가 있는 저장소>
"""
import argparse
import bisect
import collections
import copy
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

MIN_DAYS, NEAR = 20, 12          # NEAR: 접수일과 실제 정지 시작의 허용 차이(달력일)
DIR = Path(__file__).resolve().parent / "reports/2026-12-risk-event-ledger"
RISK_EXIT = {"AUDIT_OPINION", "BANKRUPTCY", "CAPITAL_IMPAIRMENT", "DELISTING_REVIEW_FAILED"}
KEEP = ("start", "end", "days", "cause", "detail", "status")

ymd = lambda s: re.sub(r"\D", "", s or "")
iso = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:]}"
gap = lambda a, b: abs((date.fromisoformat(iso(ymd(a))) - date.fromisoformat(iso(ymd(b)))).days)


def zero_runs(rows):
    """[(yyyymmdd, 거래대금)] → 거래대금 0 이 MIN_DAYS 이상 이어진 [시작, 끝, 일수]."""
    out, cur = [], None
    for d, v in sorted(rows) + [("99999999", 1)]:
        if v == 0:
            cur = [d, d, 1] if cur is None else [cur[0], d, cur[2] + 1]
        else:
            if cur and cur[2] >= MIN_DAYS:
                out.append(cur)
            cur = None
    return out


def find_run(runs, start):
    """그 날짜를 품거나 NEAR 일 안에 시작한 구간 중 가장 긴 것."""
    s = ymd(start)
    return max((x for x in runs if x[0] <= s <= x[1] or gap(x[0], s) <= NEAR), key=lambda x: x[2], default=None)


def market(r, span, first):
    s = ymd(r["start"]); p = span.get(r["ticker"])
    if not s:
        return "main" if p else "unknown"
    if p and (p[0] <= s or p[0] == first) and (s <= p[1] or gap(s, p[1]) <= NEAR):
        return "main"
    return "unknown" if s < first else "outside"


def event_class(r):
    c, st = r["cause"], r["status"]
    if c == "not-event":
        return "not-event"
    if c in ("MERGED", "VOLUNTARY"):
        return "voluntary-or-merger"
    if c == "listing":
        return "listing-rule"
    if c == "tech" and st != "check":
        return "technical"
    ok = st.startswith("confirmed")
    if r["type"] == "halt":
        return "risk" if c == "risk" and ok else "unresolved"
    # 폐지: 정리매매만으로는 사유를 모른다 → 원문 판정이 있을 때만 위험
    return "risk" if ok and (r.get("adjudicated") or c in RISK_EXIT) else "unresolved"


def reconcile(base, adj, runs, span, cal):
    """runs {종목: 정지 구간} · span {종목: (첫날, 끝날)} · cal 거래일 목록(yyyymmdd). 입력은 바꾸지 않는다."""
    out = copy.deepcopy(base); ix = collections.defaultdict(list)
    seen = collections.Counter((r["type"], r["ticker"], r["start"], r.get("end")) for r in out)
    if max(seen.values(), default=0) > 1:
        raise ValueError(f"수집 결과에 중복 행: {[k for k, n in seen.items() if n > 1][:5]}")
    for r in out:
        ix[r["ticker"], r["type"], r["start"]].append(r)
    end_of = lambda t, x: None if x[1] == span[t][1] else iso(x[1])
    mark = lambda r: r.setdefault("prev", {k: r.get(k) for k in KEEP})

    for o in adj:
        t, v = o["ticker"], o["verdict"]
        if v not in ("risk", "not-event", "undecidable"):
            raise ValueError(f"모르는 판정 {v}: {t}")
        x = find_run(runs.get(t, []), o["eventDate"]) if o["type"] == "halt" and o["eventDate"] else None
        if o["oldStart"] is None:                          # 원장에 없던 정지
            if not x:
                raise ValueError(f"추가할 정지가 거래소 자료에 없다: {t} {o['eventDate']}")
            r = dict(ticker=t, corp=o["corp"], name=o["name"], group="delisted", hasPrice=False, type="halt", start=o["eventDate"], end=end_of(t, x),
                     days=x[2], dateSource="krx-daily", cause="risk", detail=o["cause"], status="confirmed-doc")
            out.append(r)
        else:
            m = ix[t, o["type"], o["oldStart"]]
            if len(m) != 1:
                raise ValueError(f"판정에 맞는 원장 행이 {len(m)}개: {t} {o['type']} {o['oldStart']}")
            r = m[0]; mark(r)
            if v == "undecidable":
                r["status"] = "check"
            elif v == "risk":
                r["status"], r["detail"] = "confirmed-doc", o["cause"]
                if o["type"] == "delist":
                    r["cause"] = "LIQUIDATION"
                else:
                    r["cause"], r["start"] = "risk", o["eventDate"]
                    if r["dateSource"] == "title":
                        if not x:
                            raise ValueError(f"위험 판정인데 거래소 정지 구간이 없다: {t} {o['eventDate']}")
                        r["end"], r["days"], r["dateSource"] = end_of(t, x), x[2], "krx-daily"
            elif o["type"] == "delist":
                r["cause"], r["status"] = "VOLUNTARY" if "자진" in o["note"] else "MERGED", "confirmed-doc"
            else:
                r["cause"], r["status"] = "not-event", "rejected"
        r.update(adjudicated=True, rcept=o["rcept"], ruleOverlap=o["ruleOverlap"])
        if o.get("note"):
            r["note"] = o["note"]
        if v == "risk" and o["type"] == "halt":
            e = ymd(r["end"]) or span[t][1]
            r["riskDays"] = bisect.bisect_right(cal, e) - bisect.bisect_left(cal, ymd(r["start"]))
            if r["riskDays"] < MIN_DAYS:
                raise ValueError(f"위험 정지가 {MIN_DAYS}거래일 미만: {t} {r['start']}")

    same = collections.defaultdict(list)
    for r in out:
        r["market"] = market(r, span, cal[0])
        if r["type"] != "halt" or r["dateSource"] not in ("title", "krx-daily") or r["market"] == "outside" or r["cause"] == "not-event":
            continue
        t, s = r["ticker"], ymd(r["start"]); x = find_run(runs.get(t, []), s)
        if x:
            r["krxStart"], r["krxEnd"], r["krxDays"] = iso(x[0]), end_of(t, x), x[2]; same[t, x[0]].append((r, x))
        elif t in span and span[t][0] <= s <= span[t][1]:
            mark(r); r["cause"], r["status"], r["note"] = "not-event", "rejected", "이 날짜에 시작한 20거래일 이상 정지가 거래소 자료에 없다"
        elif r["status"].startswith("confirmed"):
            mark(r); r["status"], r["note"] = "estimated", "거래소 자료가 이 기간을 덮지 않아 확정하지 않는다"
    for (t, _), v in same.items():
        if len(v) < 2:
            continue
        v.sort(key=lambda p: ymd(p[0]["start"])); f, x = v[0]
        mark(f); f["end"], f["days"] = end_of(t, x), x[2]
        for r, _ in v[1:]:
            mark(r); r["cause"], r["status"], r["note"] = "not-event", "merged", f"{f['start']}에 시작한 같은 정지의 뒷부분"
    for r in out:
        r["eventClass"] = event_class(r)
    return out


def load_krx(root, tickers):
    import pandas as pd

    def rd(f):
        d = pd.read_parquet(f, columns=["BAS_DD", "ISU_CD", "ACC_TRDVAL"]).astype({"BAS_DD": str, "ISU_CD": str})
        return sorted(set(d.BAS_DD)), d[d.ISU_CD.isin(tickers)]
    fs = sorted((Path(root) / "research/strategy-lab/data/krx-daily-ext").glob("*.parquet"))
    if not fs:
        raise SystemExit("krx-daily-ext 가 없다 — --root 로 자료가 있는 저장소를 준다")
    with ThreadPoolExecutor(4) as ex:
        P = list(ex.map(rd, fs))
    cal = sorted({d for c, _ in P for d in c}); runs, span = {}, {}
    for t, g in pd.concat([d for _, d in P]).groupby("ISU_CD"):
        rows = sorted(zip(g.BAS_DD, g.ACC_TRDVAL)); runs[t] = zero_runs(rows); span[t] = (rows[0][0], rows[-1][0])
    return runs, span, cal


read = lambda f: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2])); a = ap.parse_args()
    base, adj = read(DIR / "ledger-base.jsonl"), read(DIR / "adjudication.jsonl")
    need = {r["ticker"] for r in base} | {o["ticker"] for o in adj}
    led = reconcile(base, adj, *load_krx(a.root, need))
    (DIR / "ledger.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in led), encoding="utf-8", newline="\n")
    print("수집", len(base), "판정", len(adj), "→ 원장", len(led)); print("상태", sorted(collections.Counter((r["type"], r["eventClass"], r["status"]) for r in led if r["market"] == "main").items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
