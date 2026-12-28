#!/usr/bin/env python3
"""정기보고서 접수일 → config/filing-dates.json. 재무 값이 가격일에 공개돼 있었는지(PIT) 판정하는 원자료다(lib/priceBasis.js).

kr  종목 → {보고 기간 "YYYY.MM": [접수번호…]}  DART list.json 의 사업·반기·분기보고서. 정정공시도 따로 남긴다.
        접수번호 앞 8자리가 접수일이다. 원문: https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<접수번호>
us  종목 → items {항목: {v, period, filed}}     우리 재무값(config/fundamentals.json)이 SEC 신고값으로 다시 계산되는 항목과 그 접수일.
        제출 날짜만 있고 값이 맞지 않는 항목은 넣지 않는다 = 미확인. 재무 파일을 새로 받으면(v 가 달라지면) 다시 돌려야 한다.
krValueAsOf  한국 재무 값을 받은 날(재무 파일에 _asOf 가 없던 때의 값용) · usCik  종목 → SEC 회사 번호(새 종목은 손으로 넣는다)

조회만 한다. DART 는 한 번에 하나씩(IP 차단 이력), SEC 는 초당 8건 아래. 키는 환경변수 DART_API_KEY.
    python scripts/build-filing-dates.py [--only kr|us]
"""
import gzip
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "config" / "filing-dates.json"
BEGIN = "20230101"          # 5년 ROE 가 2022 사업보고서까지 쓴다
UA = {"User-Agent": "Mozilla/5.0 (compatible; generic-client)", "Accept-Encoding": "gzip"}


def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b)
        except Exception:  # noqa: BLE001 — 오류 글에 키가 든 주소가 섞이지 않게 원인은 종류만 남긴다
            time.sleep(2 * (i + 1))
    raise RuntimeError("요청 실패(3회)")


def parse_kr(rows, want):
    """DART 목록 → {종목: {기간: [접수번호…]}} (접수 순). 관심종목이 아니거나 기간이 없는 보고서는 버린다."""
    out = {}
    for r in rows:
        m = re.search(r"(?:사업|반기|분기)보고서\s*\((\d{4}\.\d{2})\)", r["report_nm"])
        if m and r.get("stock_code") in want:
            v = out.setdefault(r["stock_code"], {}).setdefault(m[1], [])
            if r["rcept_no"] not in v:
                v.append(r["rcept_no"])
                v.sort()
    return out


def kr(want, begin, today):
    """begin~today 의 정기보고서 접수 목록 전부(회사 구분 없이 석 달씩). 한 번이라도 실패하면 예외 — 빠진 날을 '정정 없음'으로 읽지 않는다."""
    key, rows = os.environ["DART_API_KEY"], []
    d, end = datetime.strptime(begin, "%Y%m%d"), datetime.strptime(today, "%Y%m%d")
    while d <= end:
        e, page, total = min(d + timedelta(days=88), end), 1, 1
        while page <= total:
            j = get("https://opendart.fss.or.kr/api/list.json?" + urllib.parse.urlencode(
                {"crtfc_key": key, "bgn_de": f"{d:%Y%m%d}", "end_de": f"{e:%Y%m%d}", "pblntf_ty": "A", "last_reprt_at": "N", "page_no": page, "page_count": 100}))
            if j["status"] not in ("000", "013"):            # 013 = 해당 자료 없음
                raise RuntimeError(f"DART {j['status']}")
            rows += j.get("list", [])
            total, page = int(j.get("total_page", 1)), page + 1
            time.sleep(0.1)
        d = e + timedelta(days=1)
    return parse_kr(rows, want)


# ---------- 미국: SEC 신고값으로 우리 값이 다시 계산되는가 ----------
EPS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"]
NI = ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"]
EQ = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]
REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"]
PAY = ["PaymentsForRepurchaseOfCommonStock", "PaymentsOfDividendsCommonStock", "PaymentsOfDividends"]
YEAR = (350, 380)


def days(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def series(facts, tags, got, span=None, unit="USD"):
    """{끝날: (값, 그 값이 처음 접수된 날)} — got(YYYY-MM-DD) 이전 접수분만. span = 기간 일수 범위, None 이면 시점값. 앞쪽 태그가 우선."""
    out = {}
    for tag in tags:
        one = {}
        for x in sorted((facts.get(tag) or {}).get("units", {}).get(unit, []), key=lambda x: x["filed"]):
            st = x.get("start")
            if x["filed"] > got or (span is None) != (st is None) or (span and not span[0] <= days(st, x["end"]) <= span[1]):
                continue
            if one.get(x["end"], (None,))[0] != x["val"]:
                one[x["end"]] = (x["val"], x["filed"])
        for e, v in one.items():
            out.setdefault(e, v)
    return out


def verify_us(facts, f, got):
    """→ {항목: {v: 우리 값, period, filed}} — SEC 신고값으로 다시 계산해 맞은 항목만. 계산식은 fetch-fundamentals-us.py 와 같은 뜻이다."""
    out = {}

    def check(k, cands, rel=0.01, floor=0.15):
        """cands: [(값, 기간 끝, [접수일…])]. 맞은 것이 여럿이면 가장 늦은 기간 — 접수일을 이르게 잡지 않는다."""
        mine = f.get(k)
        hit = [c for c in cands if mine is not None and abs(mine - c[0]) <= max(floor, abs(c[0]) * rel)]
        if hit:
            _, e, filed = max(hit, key=lambda c: c[1])
            out[k] = {"v": mine, "period": e, "filed": max(filed).replace("-", "")}

    yr = lambda tags, unit="USD": series(facts, tags, got, YEAR, unit)          # noqa: E731
    pt = lambda tags: series(facts, tags, got)                                  # noqa: E731
    back = lambda s, e, n: next((p for p in s if abs(days(p, e) - 365.25 * n) <= 12), None)   # noqa: E731
    eps, ni, eq, eq2 = yr(EPS, "USD/shares"), yr(NI), pt(EQ), pt(EQ[::-1])
    ends = sorted(set(ni) & set(eq2), reverse=True)                             # 회계연도 말(최근부터)
    # 최근 12개월 EPS = 연간 + 올해 누적 − 작년 같은 누적
    ttm = [(v, e, [d]) for e, (v, d) in eps.items() if e in ends[:1]]
    for lo, hi in ((80, 100), (170, 190), (260, 285)):
        y = series(facts, EPS, got, (lo, hi), "USD/shares")
        for e in sorted(y)[-4:]:
            p, a = back(y, e, 1), next((x for x in eps if abs(days(x, e) - (lo + hi) / 2) <= 20), None)
            if p and a:
                ttm.append((eps[a][0] + y[e][0] - y[p][0], e, [eps[a][1], y[e][1], y[p][1]]))
    check("epsTtm", ttm, 0.02, 0.03)
    # 주당순자산: 주식 수는 그 분기 순이익 ÷ EPS 로 어림한다(허용 3%)
    qn, qe = series(facts, NI, got, (80, 100)), series(facts, EPS, got, (80, 100), "USD/shares")
    check("bvps", [(eq[e][0] * qe[e][0] / qn[e][0], e, [eq[e][1], qn[e][1]]) for e in sorted(eq)[-6:] if e in qn and e in qe and qn[e][0] * qe[e][0] > 0], 0.03, 0.05)

    last = ends[:1]                                                             # 연간 항목은 가장 최근 회계연도와만 대조
    roe = {e: [(ni[e][0] / q[e][0] * 100, e, [ni[e][1], q[e][1]]) for q in (eq, eq2) if e in q and q[e][0]] for e in ends}
    check("roe", [c for e in last for c in roe[e]])
    h = f.get("roeHistory5y")
    if h and len(ends) >= len(h):
        rows = [next((c for c in roe[e] if abs(v - c[0]) <= max(0.15, abs(c[0]) * 0.01)), None) for v, e in zip(reversed(h), ends)]
        if all(rows):
            out["roeHistory5y"] = {"v": h, "period": ends[0], "filed": max(d for c in rows for d in c[2]).replace("-", "")}
    li, ls = pt(["Liabilities"]), pt(["LiabilitiesAndStockholdersEquity", "Assets"])
    debt = [(x / q[e][0] * 100, e, [ls[e][1]]) for e in last if e in ls for q in (eq, eq2) if e in q and q[e][0]
            for x in ([li[e][0]] if e in li else []) + [ls[e][0] - eq2[e][0], ls[e][0] - q[e][0]]]
    check("debtRatioRaw", debt)
    check("debtRatio", debt)
    ca, cl = pt(["AssetsCurrent"]), pt(["LiabilitiesCurrent"])
    check("currentRatio", [(ca[e][0] / cl[e][0] * 100, e, [ca[e][1]]) for e in last if e in ca and e in cl and cl[e][0]])
    grow = lambda s: [((s[e][0] / s[p][0] - 1) * 100, e, [s[e][1]]) for e in last if e in s for p in [back(s, e, 1)] if p and s[p][0] > 0]   # noqa: E731
    revs = [yr([t]) for t in REV]
    check("revenueGrowthYoY", [c for r in revs for c in grow(r)], 0.02)
    check("epsGrowthRate", grow(eps) + grow(ni), 0.02, 0.3)
    op, m = yr(["OperatingIncomeLoss"]), []
    for r in revs:
        for e in last:
            p = back(r, e, 3)
            if p and e in r and e in op and p in op and r[e][0] and r[p][0]:
                m.append((max(-1, min(1, (op[e][0] / r[e][0] - op[p][0] / r[p][0]) * 20)), e, [op[e][1], r[e][1]]))
    check("operatingMarginTrend", m, 0, 0.012)                                   # 3년 전 대비 이익률 변화 ±5%p = ±1
    pay = [(e, d) for t in PAY for e, (v, d) in yr([t]).items() if v > 0 and e in ends[:3]]
    if f.get("buybackOrDividendHistory") is True and pay:
        e, d = max(pay)
        out["buybackOrDividendHistory"] = {"v": True, "period": e, "filed": d.replace("-", "")}
    return out


def us(fund, ciks):
    lock, nxt = threading.Lock(), [0.0]

    def one(t):
        with lock:                                                              # 초당 8건 아래
            wait = nxt[0] - time.time()
            nxt[0] = max(time.time(), nxt[0]) + 0.13
        time.sleep(max(0, wait))
        try:
            facts = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{ciks[t]:010d}.json")["facts"].get("us-gaap", {})
            return t, {"cik": ciks[t], "items": verify_us(facts, fund[t], fund[t]["_asOf"])}
        except Exception as e:  # noqa: BLE001
            return t, type(e).__name__
    with ThreadPoolExecutor(4) as ex:
        got = dict(ex.map(one, sorted(ciks)))
    bad = {t: v for t, v in got.items() if isinstance(v, str)}
    return {t: v for t, v in got.items() if t not in bad}, bad


def main(argv):
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    now = datetime.now(timezone(timedelta(hours=9)))
    today, w = now.strftime("%Y%m%d"), json.loads((ROOT / "config/watchlist.json").read_text(encoding="utf-8"))["tickers"]
    doc = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    want = {m: {x["code"] for x in w if x.get("market", "KR") == m} for m in ("KR", "US")}
    if only != "us":
        old = doc.get("kr") or {}
        # 새로 넣은 종목은 과거 보고서가 없으므로 처음부터, 아니면 마지막으로 확인한 날부터
        begin = BEGIN if want["KR"] - set(doc.get("krSeen") or []) else doc["krCheckedThrough"]
        for t, v in kr(want["KR"], begin, today).items():
            for p, x in v.items():
                old.setdefault(t, {})[p] = sorted(set(old.get(t, {}).get(p, [])) | set(x))
        # 접수가 끝나는 저녁 전에 확인했으면 어제까지만 확인한 것이다
        doc.update(kr=old, krSeen=sorted(want["KR"]), krCheckedThrough=today if now.hour >= 20 else (now - timedelta(days=1)).strftime("%Y%m%d"))
        print(f"한국 {len(old)}/{len(want['KR'])}종목 · {begin}부터 · {doc['krCheckedThrough']}까지 확인")
    if only != "kr":
        fund = json.loads((ROOT / "config/fundamentals.json").read_text(encoding="utf-8"))["byTicker"]
        ciks = {t: c for t, c in (doc.get("usCik") or {}).items() if t in want["US"] and (fund.get(t) or {}).get("_asOf")}
        got, bad = us(fund, ciks)
        if len(bad) > len(ciks) * 0.1:
            sys.exit(f"SEC 실패가 10%를 넘어 저장하지 않는다: {len(bad)}")
        doc.update(us={t: {"items": v["items"]} for t, v in got.items()})
        print(f"미국 {len(got)}종목 대조 · 회사 번호 없음 {sorted(want['US'] - set(ciks))} · 실패 {bad}")
    head = {k: v for k, v in doc.items() if k not in ("kr", "us")}
    line = lambda d: "{\n" + ",\n".join(f'{json.dumps(k)}:{json.dumps(v, separators=(",", ":"))}' for k, v in sorted(d.items())) + "\n}"   # noqa: E731
    with open(OUT, "w", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(head, ensure_ascii=False)[:-1] + f',\n"kr":{line(doc["kr"])},\n"us":{line(doc["us"])}}}\n')


if __name__ == "__main__":
    main(sys.argv[1:])
