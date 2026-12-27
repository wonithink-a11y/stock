#!/usr/bin/env python3
"""위험 사건 원장 — 20거래일 이상 거래정지와 상장폐지를 날짜·사유·확인 상태와 함께 만든다. 점수·수익률·재무는 읽지 않는다.

원천: 가격 백필의 거래량 0 구간(A2a·A2b) + DART 거래소공시 제목(기존 모음 ∪ .cache/dart-event-titles-ext).
날짜 출처를 섞지 않는다: price(거래량으로 관측) / title(공시 접수일 — 효력일이 아니다).
상태: confirmed(가격 구간 + 정지 공시 제목의 사유) · inferred(가격 구간 + 주변 공시로 추정한 사유) · estimated(제목만, 날짜도 추정) · check(확인 필요).
★ 유가증권시장 정지는 DART 에 '주권매매거래정지' 제목으로 오지 않는다(기타시장안내·투자유의안내에 사유만) → 가격 구간이 있어야 하고 사유는 inferred 다.
설계: score-three-panel-design-draft-2026-12.md §11~13.
순서: 이 파일 → verify_risk_event_dates.py (둘 다 ledger-base.jsonl) → reconcile_risk_event_ledger.py (거래소 대조 + 원문 판정 → ledger.jsonl).

    python research/strategy-lab/build_risk_event_ledger.py --root <저장소> [--selftest]
"""
import argparse
import bisect
import collections
import gzip
import json
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

MIN_DAYS = 20
HALT, RELEASE, EXTEND = "주권매매거래정지", "주권매매거래정지해제", "주권매매거래정지기간변경"
RISK = {"실질심사": "상장적격성", "폐지": "상장폐지사유발생|상장폐지기준", "회생·파산·부도": "회생|파산|부도",
        "회계": "회계처리|거짓기재|사업보고서미제출", "관리종목": "관리종목지정사유발생", "투자자보호": "투자자보호", "영업정지": "영업정지"}
TECH = re.compile("병합|분할|전자등록|구주권|자본감소|감자|무상증자|주식배당|소각|변경상장|합병|주식교환|주식이전|우회상장|자진상장폐지|이전상장")


# 주식분산 미달은 상장 요건 문제다 — 재무·경영 위험과 섞지 않는다
LISTING = re.compile("주식분산|분산요건|분산기준")


def norm(nm):
    b = re.sub(r"^(\[[^\]]*\])+", "", re.sub(r"\s", "", nm))
    h = re.split(r"[(（]", b)[0]
    return h, b[len(h):]


def classify(why):
    """정지 사유 → (갈래, 세부). 갈래 = risk / listing / tech / other."""
    if LISTING.search(why):
        return "listing", "주식분산 미달"
    for name, pat in RISK.items():
        if re.search(pat, why) and "자진상장폐지" not in why:
            return "risk", name
    return ("tech", "기술적") if TECH.search(why) else ("other", "그 밖")


CTX = {"감사의견·상장폐지 기준": "의견거절|부적정|비적정|상장폐지기준해당|상장폐지관련|상장폐지사유|감사보고서제출지연", "실질심사": "실질심사|상장적격",
       "횡령·배임·회계": "횡령|배임|회계처리기준위반", "회생·파산·부도": "회생절차|파산|부도발생"}
TECH_DECISION = re.compile("(병합|분할|감자|자본감소|합병|주식교환|주식이전)")


def is_liquidation(h, why):
    """정리매매가 실제로 시작·재개된다는 공시. 정지 해제 공시 또는 기타시장안내(재개)."""
    w = h + why
    return "정리매매" in w and bool(re.search("개시|재개", w)) and not re.search("보류|중단|미진행", w)


def context(rows_i, rows_b, i, n, day):
    """정지 공시 제목이 없는 가격 구간의 사유 추정. 앞뒤 10거래일 공시 → 위험, 없으면 앞 250거래일의 감자·분할·합병 결정(80일 이하 정지만) → 기술적."""
    ws = ["".join(norm(r["nm"])) for r in rows_i if abs(day(r["d"]) - i) <= 10]
    near = "|".join(w for w in ws if not LISTING.search(w)); listing = any(LISTING.search(w) for w in ws)
    k = [name for name, pat in CTX.items() if re.search(pat, near)]
    tech = [r for r in rows_i + rows_b if 0 <= i - day(r["d"]) <= 250 and "결정" in r["nm"] and TECH_DECISION.search(r["nm"]) and "사채" not in r["nm"] and not re.search("종속회사|자회사", r["nm"])]
    if k:
        return "risk", "+".join(k)
    if listing:
        return "listing", "주식분산 미달"
    return ("tech", "기술적") if tech and n <= 80 else ("unknown", "")


def merge(cls):
    """여러 사유 → 하나. 위험과 기술이 섞이면 mixed(확인 필요)."""
    k = {c for c, _ in cls}
    if "risk" in k:
        return ("mixed" if k & {"tech", "listing"} else "risk"), "+".join(sorted({n for c, n in cls if c in ("risk", "listing")}))
    if "listing" in k:
        return "listing", "주식분산 미달"
    return ("tech", "기술적") if "tech" in k else ("other", "그 밖") if k else ("unknown", "")


def title_halts(rows, day):
    """제목만으로 정지 구간을 만든다. day(ymd) → 거래일 번호. 반환 [{start,end,days,reasons,nos,liq}] — end None 은 해제 공시 없음."""
    out, cur = [], None
    for r in sorted(rows, key=lambda r: (r["d"], r["no"])):
        h, why = norm(r["nm"])
        if h == HALT:
            c = classify(why)
            # 해제 공시 없이 끝나는 하루·몇 분짜리 정지가 많다 → 열린 구간이 위험 사유가 아니면 새로 시작한다
            if cur and (merge(cur["reasons"])[0] not in ("risk", "mixed")):
                out.append(cur); cur = None
            if cur is None:
                cur = dict(start=r["d"], end=None, reasons=[], nos=[], liq=False, ext=0)
            cur["reasons"].append(c); cur["nos"].append(r["no"])
        elif h == EXTEND and cur:
            cur["ext"] += 1; cur["reasons"].append(classify(why)); cur["nos"].append(r["no"])
        elif h == RELEASE and cur:
            cur["end"], cur["liq"] = r["d"], is_liquidation(h, why)
            cur["nos"].append(r["no"]); out.append(cur); cur = None
    if cur:
        out.append(cur)
    for x in out:
        x["days"] = None if x["end"] is None else day(x["end"]) - day(x["start"])
    return out


def _load(a):
    root, p = a
    b = gzip.decompress(subprocess.run(["git", "-C", root, "show", "origin/main:" + p], capture_output=True, check=True).stdout)
    by = collections.defaultdict(list)
    for l in b.decode().splitlines():
        r = json.loads(l)
        if r["ticker"][-1] == "0":
            by[r["ticker"]].append((r["date"], r["volume"] == 0))
    return p.split("/")[3], {t: sorted(v) for t, v in by.items()}


def unique_runs(runs, ix):
    """같은 종목의 정지 구간이 하루라도 겹치면 한 정지다(시작일·종료일이 달라도). A2a·A2b 양쪽에 있는 종목이 두 번 세이던 것을 막는다."""
    out = []
    for r in sorted(runs, key=lambda r: (r["ticker"], r["start"], r["end"])):
        p = out[-1] if out else None
        if p and p["ticker"] == r["ticker"] and r["start"] <= p["end"]:
            if r["end"] > p["end"]:
                p["end"], p["open"], p["days"] = r["end"], r["open"], ix[r["end"]] - ix[p["start"]] + 1
        else:
            out.append(dict(r))
    return out


def price_runs(root):
    ps = [(root, f"data/backfill/price/{d}/{y}.jsonl.gz") for d in ("a2a", "a2b") for y in range(2016, 2027)]
    P = {"a2a": collections.defaultdict(list), "a2b": collections.defaultdict(list)}
    with ProcessPoolExecutor(4) as ex:
        for s, by in ex.map(_load, ps):
            for t, v in by.items():
                P[s][t] += v
    days = sorted({d for v in P["a2a"].values() for d, _ in v})
    ix, runs, span = {d: i for i, d in enumerate(days)}, [], {}
    for s in P:
        for t, v in P[s].items():
            v.sort(); span[t] = (s, v[0][0], v[-1][0]); cur = None
            for d, z in v + [("9999", False)]:
                if z:
                    cur = [d, d, 1] if cur is None else [cur[0], d, cur[2] + 1]
                elif cur:
                    if cur[2] >= MIN_DAYS:
                        runs.append(dict(ticker=t, src=s, start=cur[0], end=cur[1], days=cur[2], open=cur[1] == v[-1][0]))
                    cur = None
    return days, ix, unique_runs(runs, ix), span


def selftest():
    D = lambda s: int(s[4:6]) * 21 + int(s[6:]) * 21 // 31
    R = lambda d, nm: {"d": d, "nm": nm, "no": d + "1"}
    assert classify("(상장적격성실질심사대상(사유발생))") == ("risk", "실질심사")
    assert classify("(자진상장폐지신청)")[0] == "tech" and classify("(단일판매공급계약)")[0] == "other" and classify("(주식의병합,분할등전자등록변경,말소)")[0] == "tech"
    x = title_halts([R("20200110", "주권매매거래정지 (상장폐지사유발생)"), R("20200301", "주권매매거래정지기간변경 (상장적격성실질심사)"),
                     R("20200610", "주권매매거래정지해제 (상장폐지에따른정리매매개시)")], D)
    assert len(x) == 1 and x[0]["liq"] and x[0]["days"] > 60 and merge(x[0]["reasons"]) == ("risk", "실질심사+폐지"), x
    x = title_halts([R("20200110", "주권매매거래정지(무상증자)"), R("20200510", "[정정]주권매매거래정지(투자자보호)")], D)
    assert len(x) == 2 and x[1]["end"] is None and x[0]["days"] is None, x          # 짧은 정지가 위험 정지의 시작일을 당기지 않는다
    assert merge([("risk", "폐지"), ("tech", "기술적")])[0] == "mixed" and merge([])[0] == "unknown"
    assert is_liquidation(*norm("기타시장안내 (상장폐지결정 효력정지 가처분신청 기각결정에 따른 정리매매 절차 재개)")) and not is_liquidation(*norm("기타시장안내(정리매매보류안내)"))
    assert context([R("20200110", "투자유의안내(상장폐지기준해당)")], [], D("20200112"), 300, D)[0] == "risk"
    assert context([], [R("20200110", "주요사항보고서(회사분할결정)")], D("20200312"), 23, D)[0] == "tech"
    assert context([], [R("20200110", "주요사항보고서(회사분할결정)")], D("20200312"), 300, D)[0] == "unknown"   # 긴 정지를 분할로 설명하지 않는다
    print("selftest 통과")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2])); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(); selftest()
    if a.selftest:
        return
    from collect_risk_event_titles import git_lines
    root = Path(a.root); lab = root / "research/strategy-lab"
    corp = {r.get("ticker") or r.get("stock_code") or r.get("stockCode"): r.get("corp") or r.get("corp_code") for r in git_lines(root, "data/backfill/dart/corpcode.jsonl")}
    fs = [("ext", f) for f in (lab / ".cache/dart-event-titles-ext").glob("*.json")] + [("base", f) for f in (lab / "data/dart_event_titles").glob("*.json")]
    with ThreadPoolExecutor(8) as ex:
        J = list(ex.map(lambda f: (f[0], f[1].stem, json.loads(f[1].read_text(encoding="utf-8"))), fs))
    T = {c: j["I"] for _, c, j in J}; TB = {c: j["B"] for _, c, j in J}; through = {c: j.get("_through") or ("20261224" if s == "ext" else "20260930") for s, c, j in J}
    days, ix, runs, span = price_runs(str(root)); ymd = [d.replace("-", "") for d in days]
    day = lambda s: bisect.bisect_left(ymd, s)
    P = "data/backfill/"
    cur1 = git_lines(root, P + "universe/a1a/current.jsonl"); names = {r["ticker"]: r["name"] for r in cur1}; listed = {r["ticker"]: r["listedAt"] for r in cur1}
    deli = {r["ticker"]: r for r in git_lines(root, P + "price/a2b/delisted-exit.jsonl.gz") if r["inAnalysisWindow"]}
    why = {r["ticker"]: r["exitReason"] for r in git_lines(root, P + "exitOverlay/v1.jsonl")}
    exD = {r["ticker"]: r["name"] for r in git_lines(root, P + "price/a2b/price-quality-excluded.jsonl.gz") if r["violations"] and r["violations"][-1]["date"] >= "2016"}
    noprice = {t for t in set(names) | set(exD) if t[-1] == "0" and t not in span}
    led = []; stat = collections.Counter(); offs = []; hits = collections.Counter()
    for t in sorted(set(span) | noprice):
        c = corp.get(t); th = title_halts(T.get(c, []), day) if c in T else []
        nm = names.get(t) or exD.get(t) or (deli.get(t) or {}).get("corpName")
        base = dict(ticker=t, corp=c, name=nm, group="delisted" if t in deli or t in exD else "current", hasPrice=t in span)
        if t in span:
            mine = [r for r in runs if r["ticker"] == t]
            for r in mine:
                if t in listed and r["end"] <= listed[t]:          # 현재 시장 상장 전(코넥스 등) — 거래가 뜸한 것이지 정지가 아니다
                    stat["상장 전 구간 제외"] += 1; continue
                i, j = ix[r["start"]], ix[r["end"]]
                m = [h for h in th if day(h["start"]) <= j and (day(h["end"]) if h["end"] else day(h["start"])) >= i - 5 and day(h["start"]) >= i - 5]
                m0 = [h for h in m if abs(day(h["start"]) - i) <= 5]
                k, d = merge([x for h in m for x in h["reasons"]]); st = "confirmed" if k in ("risk", "tech") and m0 else "check"
                if st == "check" and k in ("unknown", "other"):
                    k2, d2 = context(T.get(c, []), TB.get(c, []), i, r["days"], day)
                    if k2 != "unknown":
                        k, d, st = k2, d2, "inferred"
                for h in m[:1]:
                    offs.append(i - day(h["start"]))
                led.append({**base, "type": "halt", "start": r["start"], "end": None if r["open"] else r["end"], "days": r["days"], "dateSource": "price",
                            "cause": k, "detail": d, "status": st, "rcept": [h["nos"][0] for h in m][:2]})
            for h in th:                                              # 제목 규칙의 재현율·정밀도(가격으로 검증)
                k = merge(h["reasons"])[0]
                if k == "risk" and h["days"] is not None and h["days"] >= MIN_DAYS and span[t][1] < days[min(day(h["start"]), len(days) - 1)] < span[t][2]:
                    ok = any(abs(ix[r["start"]] - day(h["start"])) <= 5 or ix[r["start"]] <= day(h["start"]) <= ix[r["end"]] for r in mine); hits["title_long_risk"] += 1; hits["title_long_risk_ok"] += ok
        else:
            for h in th:
                k, d = merge(h["reasons"])
                if h["days"] is not None and h["days"] >= MIN_DAYS and h["end"] >= "20160101":
                    led.append({**base, "type": "halt", "start": h["start"], "end": h["end"], "days": h["days"], "dateSource": "title", "cause": k, "detail": d,
                                "status": "estimated" if k in ("risk", "tech") else "check", "rcept": h["nos"][:1], "rceptEnd": h["nos"][-1] if h["end"] else None})
                elif h["days"] is None and k in ("risk", "mixed") and h is th[-1] and h["start"] >= "20160101":
                    led.append({**base, "type": "halt", "start": h["start"], "end": None, "days": None, "dateSource": "title", "cause": k, "detail": d, "status": "check", "rcept": h["nos"][:1], "rceptEnd": h["nos"][-1] if h["end"] else None})
        if t in deli:
            e = deli[t]["exitAtConfirmed"]; led.append({**base, "type": "delist", "start": e, "dateSource": "price-lastTraded", "cause": why.get(t, "UNKNOWN"),
                                                       "status": "confirmed" if t in why else "check", "liquidationTitle": any(h["liq"] for h in th)})
        elif t in exD:
            q = [r for r in T.get(c, []) if is_liquidation(*norm(r["nm"]))]; q.sort(key=lambda r: r["d"]); dec = [r for r in T.get(c, []) if norm(r["nm"])[0] == "상장폐지결정"]
            s = q[-1]["d"] if q else max((r["d"] for r in dec), default=None)
            led.append({**base, "type": "delist", "start": s, "dateSource": "title-liquidationStart" if q else "title-decision" if dec else None,
                        "cause": "LIQUIDATION" if q else "UNKNOWN", "status": "estimated" if q else "check", "liquidationTitle": bool(q), "rcept": [q[-1]["no"]] if q else [r["no"] for r in dec][:1]})
    out = Path(__file__).resolve().parent / "reports/2026-12-risk-event-ledger/ledger-base.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in led), encoding="utf-8", newline="\n")
    C = lambda f: sorted(collections.Counter(f(r) for r in led).items(), key=str)
    print("원장", len(led), C(lambda r: (r["type"], r["dateSource"], r["cause"] if r["type"] == "halt" else "", r["status"])))
    print("폐지 사유", C(lambda r: (r["cause"], r["status"]) if r["type"] == "delist" else None))
    offs.sort(); print("가격 정지 첫날 − 공시 접수일(거래일)", collections.Counter(offs).most_common(8), "n", len(offs))
    print("제목 규칙 검증", dict(hits), dict(stat)); ph = [r for r in led if r["type"] == "halt" and r["hasPrice"]]
    print("가격 정지 중 제목으로 사유 확정", collections.Counter(r["status"] for r in ph), len(ph), "· 공시 모음 없음", sum(corp.get(r["ticker"]) not in T for r in ph))
    miss = {t for t in exD if t[-1] == "0"}; got = {r["ticker"] for r in led if r["ticker"] in miss and r["type"] == "halt" and r["status"] == "estimated"}; dg = {r["ticker"] for r in led if r["ticker"] in miss and r["type"] == "delist" and r["status"] == "estimated"}
    print("가격 제외 폐지사", len(miss), "정지 복원", len(got), "폐지 복원", len(dg), "둘 중 하나", len(got | dg), "공시 모음 없음", sum(corp.get(t) not in T for t in miss)); print("남은 회사", [(t, exD[t]) for t in sorted(miss - got - dg)][:40])


if __name__ == "__main__":
    sys.exit(main())
