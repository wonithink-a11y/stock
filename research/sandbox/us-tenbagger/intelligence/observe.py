"""후보 19 + 비교군 90 = 109개 회사의 상태를 같은 규칙으로 적는다 → observations.csv. 관찰 전용(점수·순위·매수 판단 없음).

  python research/sandbox/us-tenbagger/intelligence/observe.py 2026-12-28     # 관찰일. 같은 날짜가 이미 있으면 거부
  python research/sandbox/us-tenbagger/intelligence/observe.py --selftest

규칙(값을 보기 전에 고정)
- 관찰일까지 접수된 공시만 쓴다. 재무 기준 분기 = 선정 규칙과 같은 방법으로 고른 최신 분기. 그 분기 값이 없으면 옛 값으로 메우지 않는다.
- published_at = 그 값이 처음 공개된 접수일(같은 값이 뒤 공시에 되풀이되면 첫 날). 여러 값으로 계산했으면 그중 가장 늦은 날.
- 시가총액 = 관찰일에 이미 끝난 마지막 정규장 종가 × 그때까지 공시된 표지 주식 수. 표지 값이 없으면 가중평균(말을 남긴다).
- 고객 선급금·계약부채·이연매출·수주잔고(RPO)는 서로 합치지 않는다. 유동만 있으면 유동이라고 적는다.
- status: VERIFIED 원문(SEC 문서 화면)과 직접 대조함 · REPORTED 회사가 제출한 XBRL 값 그대로(원문 대조 안 함) · DERIVED 계산값 ·
  ESTIMATED 대신 쓴 값(표지 주식 수가 없어 분기 가중평균을 쓴 회사와 그 시가총액) · NOT_DISCLOSED 공개하지 않음을 원문에서 확인 · NOT_AVAILABLE 표준 항목에 값이 없음(공개 여부는 모름) · CONFLICT 출처끼리 다름
- 없는 값은 비운다. 0 은 회사가 0 이라고 낸 때만 0 이다.
"""
import csv
import datetime as dt
import json
import sys
import threading
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import net  # noqa: E402
import us_tenbagger as U  # noqa: E402

COHORT = "cohort-2026-12"
LOCK = threading.Lock()  # frames 파일은 여러 회사가 같이 쓴다 — 동시에 받으면 캐시 쓰기가 부딪힌다
OUT = HERE / "observations.csv"
COLS = ["observation_date", "cohort", "group", "matched_to", "cik", "ticker", "area", "metric", "value", "unit", "period_start", "period_end",
        "published_at", "collected_at", "xbrl_tag", "accession", "source_url", "status", "note"]
RD = ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"]
STOCK = {  # 잔액 항목: 지표 → [(항목들, 덧붙일 말)] — 앞에서부터 있는 것을 쓴다. 항목이 둘이면 둘 다 있을 때만 더한다
    "customer_advances": [(["CustomerAdvancesCurrentAndNoncurrent"], ""), (["CustomerAdvancesCurrent", "CustomerAdvancesNoncurrent"], ""), (["CustomerAdvancesCurrent"], "유동만")],
    "contract_liability": [(["ContractWithCustomerLiability"], ""), (["ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent"], ""),
                           (["ContractWithCustomerLiabilityCurrent"], "유동만")],
    "deferred_revenue": [(["DeferredRevenue"], ""), (["DeferredRevenueCurrent", "DeferredRevenueNoncurrent"], ""), (["DeferredRevenueCurrent"], "유동만")],
    "rpo": [(["RevenueRemainingPerformanceObligation"], "")],
    "cash": [([t], "사용 제한 현금 포함" if "Restricted" in t else "") for t in U.CASH],
    "short_term_investments": [([t], "") for t in U.STI]}
AREA = {**dict.fromkeys(["revenue_fy", "revenue_q", "revenue_q_yoy", "revenue_ttm", "revenue_ttm_yoy"], "성장"),
        **dict.fromkeys(["gross_profit_ttm", "gross_margin_ttm"], "사업 경쟁력"), **dict.fromkeys(["rd_ttm", "rd_to_revenue"], "연구개발"),
        **dict.fromkeys(["customer_advances", "contract_liability", "deferred_revenue", "rpo"], "수주·계약"),
        **dict.fromkeys(["cfo_ttm", "cash", "short_term_investments"], "현금"), **dict.fromkeys(["shares_outstanding", "shares_yoy"], "희석"),
        **dict.fromkeys(["close_price", "market_cap", "market_cap_to_gross_profit"], "가치평가")}
UNIT = {**dict.fromkeys(AREA, "USD"), **dict.fromkeys(["revenue_q_yoy", "revenue_ttm_yoy", "gross_margin_ttm", "rd_to_revenue", "shares_yoy", "market_cap_to_gross_profit"], "ratio"),
        "shares_outstanding": "shares", "close_price": "USD/share"}
TAGS = set(U.KEEP) | set(RD) | {t for v in STOCK.values() for ts, _ in v for t in ts}
VERIFIED = json.loads((HERE / "verified.json").read_text(encoding="utf-8")) if (HERE / "verified.json").exists() else {}


def trim(d):
    f, out = d.get("facts", {}), {}
    for tax, tags in (("us-gaap", TAGS), ("dei", ["EntityCommonStockSharesOutstanding"])):
        for t in tags:
            u = f.get(tax, {}).get(t, {}).get("units", {})
            r = u.get("shares" if t in U.WAVG or tax == "dei" else "USD")
            if r:
                out["dei" if tax == "dei" else t] = [(x.get("start"), x["end"], x["val"], x["filed"], x["accn"]) for x in r]
    return out


def fact(rows, key):
    """(시작, 끝) 의 마지막 접수 값 + 그 값이 처음 나온 접수일·접수번호"""
    r = sorted((x for x in rows if (x[0], x[1]) == key), key=lambda x: x[3])
    if not r:
        return None
    v = r[-1][2]
    first = next(x for x in r if x[2] == v)
    return {"v": v, "pub": first[3], "acc": [first[4]], "start": key[0], "end": key[1]}


def quarter(rows, end):
    """그 분기 값과 출처. 3개월 값이 없으면 시작일이 같은 누적값의 차이."""
    keys = {(x[0], x[1]) for x in rows if x[0]}
    d = [k for k in keys if k[1] == end and 75 <= U.days(*k) <= 120]
    if d:
        return {**fact(rows, max(d)), "calc": False}
    for s, e in sorted(k for k in keys if k[1] == end):
        prev = [k for k in keys if k[0] == s and 75 <= U.days(k[1], end) <= 120]
        if prev:
            a, b = fact(rows, (s, e)), fact(rows, max(prev))
            return {"v": a["v"] - b["v"], "pub": max(a["pub"], b["pub"]), "acc": a["acc"] + b["acc"], "start": b["end"], "end": end, "calc": True}
    return None


def year(rows, end):
    """최근 네 분기 합과 출처. U.ttm 과 같은 규칙."""
    q = U.quarters([x[:4] for x in rows])
    if U.ttm(q, end) is None:
        return None
    parts, e = [], end
    for i in range(4):
        parts.append(quarter(rows, e))
        e = U.near(q, e, 75, 120) if i < 3 else e
    return {"v": sum(p["v"] for p in parts), "pub": max(p["pub"] for p in parts), "acc": sorted({a for p in parts for a in p["acc"]}),
            "start": parts[-1]["start"], "end": end}


def observe(m, obs, run):
    """한 회사 → {지표: 칸들}. 후보인지 비교군인지는 여기서 모른다."""
    raw = net.cached(run, f"obs/{m['cik']}", f"{net.SEC}api/xbrl/companyfacts/CIK{m['cik']:010d}.json", trim=trim) or {}
    F = {t: [tuple(x) for x in r if x[3] <= obs] for t, r in raw.items()}
    F4 = {t: [x[:4] for x in r] for t, r in F.items()}
    o = {}

    def put(k, x=None, tag="", status="REPORTED", note="", v=None):
        o[k] = {"value": x["v"] if v is None and x else v, "period_start": x.get("start") if x else None, "period_end": x.get("end") if x else None,
                "published_at": x.get("pub") if x else None, "xbrl_tag": tag, "accession": "|".join(x["acc"]) if x else "", "status": status, "note": note}

    def none(k, note):
        o[k] = {"value": None, "status": "NOT_AVAILABLE", "note": note}

    def why(tags, end):
        had = sorted({x[1] for t in tags for x in F.get(t, []) if x[1] <= end})
        return f"이 분기 값 없음(표준 항목 마지막 값 {had[-1]})" if had else "표준 항목을 낸 적 없음 — 공개 여부는 원문 확인 필요"

    r = U.revenue(F4, obs)
    if not r:
        for k in AREA:
            none(k, "기준 분기를 정할 매출 자료 없음")
        E = None
    else:
        E, P, T = r["end"], r["prev_end"], r["tag"]
        ann = [(s, e) for s, e, *_ in F[T] if s and 350 <= U.days(s, e) <= 380]
        put("revenue_fy", fact(F[T], max(ann, key=lambda k: k[1])), T) if ann else none("revenue_fy", "1년짜리 매출 값 없음(신규 상장 등)")
        q, q0, y, y0 = quarter(F[T], E), quarter(F[T], P), year(F[T], E), year(F[T], P)
        put("revenue_q", q, T, "DERIVED" if q["calc"] else "REPORTED", "누적값의 차이" if q["calc"] else "")
        for p in U.last_quarters(obs):                                       # SEC 의 다른 자료 경로와 대조
            with LOCK:
                f = net.cached(run, f"frames/{T}-{p}", f"{net.SEC}api/xbrl/frames/us-gaap/{T}/USD/{p}.json")
            f = {z["cik"]: z for z in (f or {"data": []})["data"]}.get(m["cik"])
            if f and f["end"] == E and abs(f["val"] - q["v"]) > .005 * abs(q["v"]):
                o["revenue_q"].update(status="CONFLICT", note=f"frames 값 {f['val']}")
        both = lambda a, b: {"pub": max(a["pub"], b["pub"]), "acc": sorted(set(a["acc"] + b["acc"])), "start": a["start"], "end": a["end"], "v": None}  # noqa: E731
        put("revenue_ttm", y, T, "DERIVED", "네 분기 합")
        put("revenue_q_yoy", both(q, q0), T, "DERIVED", f"{P} 분기 대비", q["v"] / q0["v"] - 1)
        put("revenue_ttm_yoy", both(y, y0), T, "DERIVED", f"{P} 까지 1년 대비", y["v"] / y0["v"] - 1)
        g = year(F["GrossProfit"], E) if "GrossProfit" in F else None
        ct = next((t for t in U.COST if t in F and year(F[t], E)), None)
        c = year(F[ct], E) if ct else None
        if g or c:
            x = g or {**both(y, c), "v": y["v"] - c["v"]}
            clash = g and c and abs(y["v"] - c["v"] - g["v"]) > .01 * abs(y["v"])
            tag, st = "GrossProfit" if g else f"{T}|{ct}", "CONFLICT" if clash else "DERIVED"
            nt = f"매출−{ct} 로 계산하면 {y['v'] - c['v']}" if clash else "네 분기 합" if g else "매출 − 원가, 네 분기 합"
            put("gross_profit_ttm", x, tag, st, nt)
            put("gross_margin_ttm", both(x, y), f"{tag}|{T}", st, "", x["v"] / y["v"])
        else:
            for k in ("gross_profit_ttm", "gross_margin_ttm"):
                none(k, why(["GrossProfit"] + U.COST, E))
        t = next((t for t in RD if t in F and year(F[t], E)), None)
        if t:
            x = year(F[t], E)
            put("rd_ttm", x, t, "DERIVED", "네 분기 합")
            put("rd_to_revenue", both(x, y), f"{t}|{T}", "DERIVED", "", x["v"] / y["v"])
        else:
            for k in ("rd_ttm", "rd_to_revenue"):
                none(k, why(RD, E))
        x = year(F[U.CFO[0]], E) if U.CFO[0] in F else None
        put("cfo_ttm", x, U.CFO[0], "DERIVED", "네 분기 합") if x else none("cfo_ttm", why(U.CFO, E))
        for k, alts in STOCK.items():
            for tags, nt in alts:
                fs = [fact(F.get(t, []), (None, E)) for t in tags]
                if all(fs):
                    x = {"v": sum(f["v"] for f in fs), "pub": max(f["pub"] for f in fs), "acc": sorted({a for f in fs for a in f["acc"]}), "start": None, "end": E}
                    put(k, x, "|".join(tags), "DERIVED" if len(fs) > 1 else "REPORTED", nt or ("유동 + 비유동" if len(fs) > 1 else ""))
                    break
            else:
                none(k, why([t for ts, _ in alts for t in ts], E))
    # 주식 수·가격
    y = net.yahoo(run, m["ticker"])
    bars = [b for b in (y or {}).get("bars", []) if b[0] < obs]              # 관찰일 당일 장은 아직 안 끝났다
    sp = [s for s in (y or {}).get("splits", []) if s[0] < obs]
    dei = sorted({(None, x[1]) for x in F.get("dei", []) if x[2] > 0 and 0 <= U.days(x[1], obs) <= 200}, key=lambda k: k[1])
    wt = next((t for t in U.WAVG if t in F), None)
    wk = sorted((k for k in {(x[0], x[1]) for x in F.get(wt, []) if x[0] and x[2] > 0} if 75 <= U.days(*k) <= 120 and U.days(k[1], obs) <= 200), key=lambda k: k[1]) if wt else []
    d = fact([x for x in F["dei"] if x[2] > 0], dei[-1]) if dei else None
    w = fact(F[wt], wk[-1]) if wk else None
    x = d or w
    if x:
        n, st, nt = x["v"] * U.split_factor(sp, x["end"] if d else x["pub"]), "REPORTED" if d else "ESTIMATED", "" if d else "표지 값 없음 — 분기 가중평균 주식 수로 대신함"
        wn = w["v"] * U.split_factor(sp, w["pub"]) if w else None
        if d and w and not 1 / 1.5 <= n / wn <= 1.5:
            st, nt = "CONFLICT", f"분기 가중평균은 {wn:.0f}"
        put("shares_outstanding", x, "EntityCommonStockSharesOutstanding" if d else wt, st, nt, n)
        dil, dn = U.dilution(F4, obs, sp, (y or {}).get("first"))
        put("shares_yoy", {**x, "v": None}, o["shares_outstanding"]["xbrl_tag"], "DERIVED", "1년으로 환산" + ("" if d else " · 가중평균 주식 수끼리 비교"), dil) if dil is not None else none("shares_yoy", dn)
    else:
        none("shares_outstanding", "200일 이내 주식 수 없음")
        none("shares_yoy", "주식 수 없음")
    if bars:
        o["close_price"] = {"value": bars[-1][1], "period_end": bars[-1][0], "published_at": bars[-1][0], "status": "REPORTED", "note": "관찰일 전 마지막 정규장 종가", "src": "yahoo"}
    else:
        none("close_price", "가격 없음")
    if bars and x:
        put("market_cap", {**x, "end": bars[-1][0], "pub": max(x["pub"], bars[-1][0])}, o["shares_outstanding"]["xbrl_tag"], "DERIVED" if st == "REPORTED" else st,
            f"종가 {bars[-1][0]} × 주식 수 {x['end']}" + (" · 주식 수 출처가 서로 다름" if st == "CONFLICT" else "" if d else " · 가중평균 주식 수"), n * bars[-1][1])
        gp = o["gross_profit_ttm"]
        if gp["value"] and gp["value"] > 0:
            put("market_cap_to_gross_profit", {**x, "start": gp["period_start"], "end": bars[-1][0], "pub": max(x["pub"], bars[-1][0], gp["published_at"])}, gp["xbrl_tag"],
                "CONFLICT" if "CONFLICT" in (st, gp["status"]) else "DERIVED" if d else "ESTIMATED", f"매출총이익 {gp['period_end']} 까지 1년", n * bars[-1][1] / gp["value"])
        else:
            none("market_cap_to_gross_profit", "매출총이익 없음" if gp["value"] is None else "매출총이익이 0 이하라 비율이 뜻이 없음")
    else:
        none("market_cap", "가격 또는 주식 수 없음")
        none("market_cap_to_gross_profit", "시가총액 없음")
    assert set(o) == set(AREA), set(AREA) ^ set(o)
    return o


def url(m, c):
    if c.get("src") == "yahoo":
        return f"https://finance.yahoo.com/quote/{m['ticker']}/history"
    a = (c.get("accession") or "").split("|")[-1]
    return f"https://www.sec.gov/Archives/edgar/data/{m['cik']}/{a.replace('-', '')}/" if a else ""


def main(obs):
    D = json.loads((HERE.parent / f"{COHORT}.json").read_text(encoding="utf-8"))
    ms = [{"group": "candidate", "matched_to": "", **c} for c in D["candidates"]] + [{"group": "control", "matched_to": c["for"], **c} for c in D["controls"]]
    old = list(csv.DictReader(OUT.open(encoding="utf-8"))) if OUT.exists() else []
    if any(r["observation_date"] == obs for r in old):
        sys.exit(f"{obs} 는 이미 있다 — 관찰값은 고치지 않는다")
    now = dt.datetime.now(U.KST).isoformat(timespec="seconds")
    res = net.many(lambda m: observe(m, obs, "obs-" + obs), ms)
    rows = []
    for m, o in zip(ms, res):
        for k in AREA:
            c, v = o[k], VERIFIED.get(obs, {}).get(f"{m['ticker']}:{k}")
            if v is not None and c["value"] is not None:
                same = abs(v - c["value"]) <= .001 * abs(v)
                if same:
                    c["status"] = "VERIFIED"
                else:                                                    # 대신 쓴 값은 원문과 다를 수 있으니 ESTIMATED 로 두고 원문 값을 적는다
                    c["status"] = "ESTIMATED" if c["status"] == "ESTIMATED" else "CONFLICT"
                    c["note"] = f"{c['note']} · SEC 원문 화면 값 {v}".strip(" ·")
            rows.append({"observation_date": obs, "cohort": COHORT, "group": m["group"], "matched_to": m["matched_to"], "cik": m["cik"], "ticker": m["ticker"], "area": AREA[k],
                         "metric": k, "unit": UNIT[k], "collected_at": now, "source_url": url(m, c), **{z: c.get(z) for z in ("period_start", "period_end", "published_at", "xbrl_tag", "accession", "status", "note")},
                         "value": None if c["value"] is None else round(c["value"], 6)})
    with OUT.open("a", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, COLS, lineterminator="\n")
        if not old:
            w.writeheader()
        w.writerows(rows)
    print(len(ms), "개 회사", len(rows), "칸", dict(Counter(r["status"] for r in rows)))


def selftest():
    a = [("2025-01-01", "2025-03-31", 10, "2025-05-01", "A1"), ("2025-01-01", "2025-06-30", 25, "2025-08-01", "A2"), ("2025-01-01", "2025-09-30", 45, "2025-11-01", "A3"),
         ("2025-01-01", "2025-12-31", 70, "2026-02-20", "A4"), ("2025-01-01", "2025-03-31", 10, "2026-05-01", "B1")]
    assert fact(a, ("2025-01-01", "2025-03-31"))["pub"] == "2025-05-01"                      # 되풀이된 값은 처음 공개된 날
    b = a + [("2025-01-01", "2025-03-31", 11, "2026-06-01", "C1")]
    assert fact(b, ("2025-01-01", "2025-03-31")) == {"v": 11, "pub": "2026-06-01", "acc": ["C1"], "start": "2025-01-01", "end": "2025-03-31"}   # 고친 값은 고친 날
    q = quarter(a, "2025-12-31")
    assert q["v"] == 25 and q["calc"] and q["pub"] == "2026-02-20" and q["acc"] == ["A4", "A3"]
    y = year(a, "2025-12-31")
    assert y["v"] == 70 == U.ttm(U.quarters([x[:4] for x in a]), "2025-12-31") and y["pub"] == "2026-02-20" and year(a, "2025-06-30") is None
    assert fact(a, (None, "2025-12-31")) is None and set(UNIT) == set(AREA) and len(AREA) == 21
    print("selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1] if len(sys.argv) > 1 else "--selftest"
    selftest() if a == "--selftest" else main(dt.date.fromisoformat(a).isoformat())
