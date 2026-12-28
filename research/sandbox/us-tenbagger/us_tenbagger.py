"""미국 10배 성장 후보 — RULES-v1.md 를 그대로 계산한다. 조사·관찰 전용(추천·주문 아님).

  python research/sandbox/us-tenbagger/us_tenbagger.py select     # 후보·비교군 → cohort-<기준월>.json/.md (이미 있으면 거부)
  python research/sandbox/us-tenbagger/us_tenbagger.py record     # 월 1회 관찰 → records.jsonl 에 추가(같은 기준일은 거부)
  python research/sandbox/us-tenbagger/us_tenbagger.py --selftest
처음 받을 때 20~30분(SEC 초당 7건 이하). 받은 자료는 .cache/ 에 두고 커밋하지 않는다.
"""
import csv
import datetime as dt
import json
import math
import random
import statistics as st
import sys
from collections import Counter
from pathlib import Path

import net

HERE = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
REV = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax"]
COST = ["CostOfRevenue", "CostOfGoodsAndServicesSold"]
CFO = ["NetCashProvidedByUsedInOperatingActivities"]
CAPEX = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]
SOFT = ["PaymentsToDevelopSoftware", "PaymentsForSoftware"]
CASH = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"]
STI = ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"]
BOTH = ["CashCashEquivalentsAndShortTermInvestments"]
DEBT1Y = ["DebtCurrent", "LongTermDebtCurrent", "ConvertibleNotesPayableCurrent", "ConvertibleDebtCurrent", "ShortTermBorrowings",
          "NotesPayableCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"]
WAVG = ["WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"]
INFO = ["ShareBasedCompensation", "PaymentsToAcquireBusinessesNetOfCashAcquired"]
KEEP = REV + ["GrossProfit", "OperatingIncomeLoss"] + COST + CFO + CAPEX + SOFT + CASH + STI + BOTH + DEBT1Y + WAVG + INFO
PERIODIC = {"10-Q", "10-K", "10-KT", "10-QT", "20-F", "40-F"}
CAP, MIN_REV, MIN_ADV, SIC_MAX, SEED = (3e8, 5e9), 3e7, 1e6, 7, 20261228
CHECKS = {"gm": "매출총이익률", "opm_up": "영업이익률 개선", "r40": "성장+이익률", "runway": "현금 버팀", "dilution": "주식 수 증가", "price": "가격"}


def days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


# ── 재무 ─────────────────────────────────────────────────────────────
def trim_facts(d):
    f = d.get("facts", {})
    out = {}
    for t in KEEP:
        u = f.get("us-gaap", {}).get(t, {}).get("units", {})
        rows = u.get("shares" if t in WAVG else "USD")
        if rows:
            out[t] = [(r.get("start"), r["end"], r["val"], r["filed"]) for r in rows]
    rows = f.get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares")
    if rows:
        out["dei"] = [(None, r["end"], r["val"], r["filed"]) for r in rows]
    return out


def dedupe(rows):
    """{(시작, 끝): (마지막 접수 값, 첫 접수일, 마지막 접수일)}"""
    out = {}
    for s, e, v, f in sorted(rows, key=lambda r: r[3]):
        out[(s, e)] = (v, out[(s, e)][1] if (s, e) in out else f, f)
    return out


def quarters(rows, diff=True):
    """{분기 말: 값}. 3개월 값이 우선, 없으면 시작일이 같은 누적값의 차이(4분기 = 연간 − 9개월)."""
    d = {k: v[0] for k, v in dedupe(rows).items() if k[0]}
    q = {}
    if diff:
        by = {}
        for (s, e), v in d.items():
            by.setdefault(s, []).append((e, v))
        for lst in by.values():
            lst.sort()
            for (e0, v0), (e1, v1) in zip(lst, lst[1:]):
                if 75 <= days(e0, e1) <= 120:
                    q[e1] = v1 - v0
    q.update({e: v for (s, e), v in d.items() if 75 <= days(s, e) <= 120})
    return q


def near(ends, target, lo, hi):
    c = [e for e in ends if lo <= days(e, target) <= hi]
    return min(c, key=lambda e: abs(days(e, target) - (lo + hi) / 2)) if c else None


def ttm(q, end):
    """끝나는 분기부터 이어진 4개 분기 합. 하나라도 없으면 None."""
    tot, e = 0.0, end
    for i in range(4):
        if e not in q:
            return None
        tot += q[e]
        if i < 3:
            e = near(q, e, 75, 120)
            if e is None:
                return None
    return tot


def first_ttm(F, tags, end):
    for t in tags:
        if t in F:
            v = ttm(quarters(F[t]), end)
            if v is not None:
                return v
    return None


def at(F, tags, end):
    """그 날짜의 잔액 {항목: 값}"""
    return {t: dedupe(F[t])[(None, end)][0] for t in tags if t in F and (None, end) in dedupe(F[t])}


def revenue(F, base):
    """규칙 2절: 두 기간이 같은 항목으로 다 있는 것 중 분기가 가장 새롭고 1년 합이 가장 큰 항목."""
    best = None
    for t in REV:
        if t not in F:
            continue
        q = quarters(F[t])
        if not q:
            continue
        e = max(q)
        p = near(q, e, 350, 380)
        now, prev = ttm(q, e), ttm(q, p) if p else None
        if now is None or prev is None or prev <= 0 or q[p] <= 0:
            continue
        c = {"tag": t, "end": e, "prev_end": p, "ttm": now, "ttm_prev": prev, "g1": now / prev - 1, "gq": q[e] / q[p] - 1, "q": q}
        if best is None or (e, now) > (best["end"], best["ttm"]):
            best = c
    if not best or days(best["end"], base) > 200:
        return None
    q, p = best.pop("q"), best["prev_end"]
    pp = near(q, p, 350, 380)
    old = ttm(q, pp) if pp else None
    best["g2"], best["g2_src"] = (best["ttm_prev"] / old - 1, "분기 합") if old and old > 0 else (None, None)
    if best["g2"] is None:                                       # 분기가 모자란 신생 회사: 회계연도 값
        for t in [best["tag"]] + [x for x in REV if x != best["tag"]]:
            ann = {e: v[0] for (s, e), v in dedupe(F.get(t, [])).items() if s and 350 <= days(s, e) <= 380}
            fy = [e for e in ann if abs(days(e, p)) <= 190 and e <= best["end"]]
            fy = min(fy, key=lambda e: abs(days(e, p))) if fy else None
            py = near(ann, fy, 350, 380) if fy else None
            if py and ann[py] > 0:
                best["g2"], best["g2_src"] = ann[fy] / ann[py] - 1, f"회계연도 {fy[:7]}"
                break
    best["filed"] = min(v[1] for (s, e), v in dedupe(F[best["tag"]]).items() if e == best["end"])
    return best


def split_factor(splits, after):
    return math.prod(m for d, m in splits if d > after)


def shares(F, base, splits):
    """(시가총액용 주식 수, 표시할 말). 표지 값 우선, 가중평균과 1.5배 넘게 다르면 큰 쪽."""
    dei = [(e, v) for (_, e), (v, _, _) in dedupe(F.get("dei", [])).items() if v > 0 and 0 <= days(e, base) <= 200]
    a = max(dei) if dei else None
    a = a[1] * split_factor(splits, a[0]) if a else None
    w = None
    for t in WAVG:
        c = [(e, v, f) for (s, e), (v, _, f) in dedupe(F.get(t, [])).items() if s and v > 0 and 75 <= days(s, e) <= 120 and days(e, base) <= 200]
        if c:
            e, v, f = max(c)
            w = v * split_factor(splits, f)
            break
    if a and w and not 1 / 1.5 <= a / w <= 1.5:
        return max(a, w), "주식 수가 표지와 가중평균에서 1.5배 넘게 다름(큰 쪽 사용)"
    return (a, None) if a else (w, "표지 주식 수 없음(가중평균 사용)" if w else None)


def dilution(F, base, splits, listed):
    """(연 환산 증가율, 미확인 이유)"""
    dei = sorted((e, v * split_factor(splits, e)) for (_, e), (v, _, _) in dedupe(F.get("dei", [])).items() if v > 0 and e <= base)
    if dei and days(dei[-1][0], base) <= 200:
        e1, v1 = dei[-1]
        old = [(abs(days(e, e1) - 365), e, v) for e, v in dei if 270 <= days(e, e1) <= 460]
        if not old:
            return None, "1년 전 표지 주식 수 없음"
        _, e0, v0 = min(old)
        r, gap = v1 / v0, days(e0, e1)
    else:
        if not listed or days(listed, base) < 456:
            return None, "표지 주식 수 없음·상장 15개월 미만"
        q = {}
        for t in WAVG:
            q = {e: v * split_factor(splits, f) for (s, e), (v, _, f) in dedupe(F.get(t, [])).items() if s and v > 0 and 75 <= days(s, e) <= 120}
            if q:
                break
        e1 = max(q) if q else None
        e0 = near(q, e1, 350, 380) if e1 and days(e1, base) <= 200 else None
        if not e0:
            return None, "주식 수 자료 없음"
        r, gap = q[e1] / q[e0], days(e0, e1)
    if r > 2:
        return None, f"주식 수가 1년에 {r:.1f}배 — 합병·상장 구조 변경 가능"
    return r ** (365 / gap) - 1, None


def quality(F, r):
    """매출총이익률·영업이익률·현금 버팀. 못 구하면 None."""
    e, p, o = r["end"], r["prev_end"], {}
    for k, end, rev in (("", e, r["ttm"]), ("_prev", p, r["ttm_prev"])):
        gp = first_ttm(F, ["GrossProfit"], end)
        if gp is None:
            c = first_ttm(F, COST, end)
            gp = rev - c if c is not None else None
        op = first_ttm(F, ["OperatingIncomeLoss"], end)
        o["gm" + k] = gp / rev if gp is not None else None
        o["opm" + k] = op / rev if op is not None else None
    cfo, capex = first_ttm(F, CFO, e), first_ttm(F, CAPEX, e)
    o["fcf"] = cfo - capex - (first_ttm(F, SOFT, e) or 0) if cfo is not None and capex is not None else None
    c, s, b = at(F, CASH, e), at(F, STI, e), at(F, BOTH, e)
    main = next((c[t] for t in CASH if t in c), None)
    both = max(b.values()) if b else None
    o["cash"] = max(x for x in (main + (max(s.values()) if s else 0) if main is not None else None, both) if x is not None) if main is not None or both is not None else None
    d = at(F, DEBT1Y, e)
    o["debt1y"] = max(d.values()) if d else None
    if o["fcf"] is None:
        o["runway"] = None
    elif o["fcf"] >= 0:
        o["runway"] = math.inf
    else:
        o["runway"] = max(0.0, (o["cash"] - (o["debt1y"] or 0)) / (-o["fcf"] / 12)) if o["cash"] is not None else None
    for k, t in (("sbc", "ShareBasedCompensation"), ("acq", "PaymentsToAcquireBusinessesNetOfCashAcquired")):
        v = first_ttm(F, [t], e)
        o[k] = v / r["ttm"] if v is not None else None
    return o


def checks(x):
    """④~⑨ → True(통과)/False(미달)/None(미확인)"""
    c = lambda v, f: None if v is None else bool(f(v))  # noqa: E731
    return {"gm": c(x["gm"], lambda v: v >= (.70 if x["sic"] == "7372" else .50)),
            "opm_up": None if x["opm"] is None or x["opm_prev"] is None else x["opm"] > x["opm_prev"],
            "r40": c(x["opm"], lambda v: (x["g1"] + v) * 100 >= 40),
            "runway": c(x["runway"], lambda v: v >= 24), "dilution": c(x["dil"], lambda v: v <= .05),
            "price": c(x.get("price_pct"), lambda v: v <= 2 / 3)}


def pct(v, pool):
    """무리 안에서 v 이하인 비율(동점은 절반)."""
    return (sum(p < v for p in pool) + .5 * sum(p == v for p in pool)) / len(pool)


def pick(rows, n=20, half=10, sic_max=SIC_MAX):
    """규칙 3절. rows 는 정렬돼 있다. 갈래별 10개 → 남은 자리는 다른 갈래로, 업종 상한 공통."""
    out, sic = [], Counter()

    def take(cands, limit):
        k = 0
        for r in cands:
            if k >= limit or len(out) >= n:
                break
            if r in out or sic[r["sic"][:2]] >= sic_max:
                continue
            out.append(r)
            sic[r["sic"][:2]] += 1
            k += 1
    for b in ("신생", "소형 성장"):
        take([r for r in rows if r["branch"] == b], half)
    take(rows, n - len(out))
    return sorted(out, key=rows.index)


# ── 자료 모으기 ───────────────────────────────────────────────────────
def get_facts(run, cik, base):
    d = net.cached(run, f"facts/{cik}", f"{net.SEC}api/xbrl/companyfacts/CIK{cik:010d}.json", trim=trim_facts) or {}
    return {t: [r for r in rows if r[3] <= base] for t, rows in d.items()}                  # 기준일 뒤에 접수된 값은 안 쓴다


def last_quarters(base, n=3):
    y, q = int(base[:4]), (int(base[5:7]) + 2) // 3
    out = []
    for _ in range(n):
        out.append(f"CY{y}Q{q}")
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return out


def quote(run, sub):
    """(기호, 가격 자료). SEC 가 이 회사 번호에 붙인 기호 중 Nasdaq/NYSE 의 첫 보통주."""
    for t, ex in zip(sub["tickers"], sub["exchanges"]):
        if ex in ("Nasdaq", "NYSE"):
            y = net.yahoo(run, t)
            if y and y["type"] == "EQUITY" and y["currency"] == "USD":
                return t, y
    return None, None


def listed_on(run, sub, y):
    ds = [y["first"]] if y["first"] else []
    ds += [f[1] for f in sub["filings"] if f[0] in PERIODIC]
    for o in sub["older"]:
        if not ds or o["filingFrom"] < min(ds):
            ds += [f[1] for f in net.older_filings(run, o["name"]) if f[0] in PERIODIC]
    return min(ds) if ds else None


def adv(y):
    b = y["bars"][-20:]
    return sum(c * (v or 0) for _, c, _, v in b) / len(b)


def select():
    now = dt.datetime.now(KST)
    run = now.strftime("%Y-%m-%d") if "--fresh" in sys.argv else now.strftime("%Y-%m")
    base = net.yahoo(run, "SPY")["bars"][-1][0]
    out = HERE / f"cohort-{base[:7]}.json"
    if out.exists():
        sys.exit(f"{out.name} 이 이미 있다 — 묶음은 고정이라 덮어쓰지 않는다")
    fr = [net.frame(run, "us-gaap", t, "USD", p) for t in REV for p in last_quarters(base)]
    ciks = sorted(set().union(*fr))
    log = [("SEC 에 최근 세 분기 매출을 낸 회사", len(ciks))]
    led = {}                                                     # 회사별 탈락 사유 — 모든 회사가 정확히 한 줄을 갖는다

    def drop(c, stage, reason, **v):
        led[c] = {"stage": stage, "reason": reason, **v}
    subs = {c: s for c, s in zip(ciks, net.many(lambda c: net.submission(run, c), ciks)) if s}
    lst = {c: s for c, s in subs.items() if any(x in ("Nasdaq", "NYSE") for x in s["exchanges"])}
    log.append(("Nasdaq/NYSE 상장", len(lst)))
    for c in ciks:
        if c not in lst:
            drop(c, "0 상장", "Nasdaq/NYSE 아님(장외·상장 안 함·회사 정보 없음)")
    for c, x in lst.items():
        if not x["sic"] or "6000" <= x["sic"] <= "6799":
            drop(c, "0 업종", "금융·부동산·스팩" if x["sic"] else "업종 코드 없음")
    lst = {c: s for c, s in lst.items() if s["sic"] and not "6000" <= s["sic"] <= "6799"}
    log.append(("금융·부동산·스팩 제외(업종 없음 포함)", len(lst)))
    qs = dict(zip(lst, net.many(lambda c: quote(run, lst[c]), list(lst), 5)))
    for c, (t, y) in qs.items():
        if not y:
            drop(c, "0 가격", "Yahoo 보통주 가격 없음")
        elif y["bars"][-1][0] != base:
            drop(c, "0 가격", f"마지막 봉 {y['bars'][-1][0]} — 기준일 아님")
    qs = {c: q for c, q in qs.items() if q[1] and q[1]["bars"][-1][0] == base}
    log.append(("Yahoo 가격이 기준일까지 있는 보통주", len(qs)))
    # 재무를 받기 전에 크기가 확실히 벗어난 회사만 덜어 낸다(여유 30~50%) — 정확한 판정은 아래에서 다시 한다
    sh = {}
    for tax, tag, ps in (("dei", "EntityCommonStockSharesOutstanding", [p + "I" for p in last_quarters(base)]), ("us-gaap", WAVG[0], last_quarters(base))):
        for p in ps:
            for c, v in net.frame(run, tax, tag, "shares", p).items():
                sh.setdefault(c, []).append(v)
    rough = {}
    for c, (t, y) in qs.items():
        px, v = y["bars"][-1][1], [x for x in sh.get(c, []) if x > 0]
        recent_split = any(days(d, base) <= 270 for d, _ in y["splits"])
        if v and not recent_split and max(v) * px < CAP[0] * .7:
            drop(c, "1", "시가총액 3억 달러 미만", cap=max(v) * px)
        elif v and not recent_split and min(v) * px > CAP[1] * 1.5:
            drop(c, "1", "시가총액 50억 달러 초과", cap=min(v) * px)
        else:
            rough[c] = (t, y)
    F = dict(zip(rough, net.many(lambda c: get_facts(run, c, base), list(rough))))
    rows = []
    for c, (t, y) in rough.items():
        px, s = y["bars"][-1][1], lst[c]
        n, note = shares(F[c], base, y["splits"])
        r = revenue(F[c], base)
        if not n:
            drop(c, "1", "주식 수 자료 없음")
        elif n * px < CAP[0]:
            drop(c, "1", "시가총액 3억 달러 미만", cap=n * px)
        elif n * px > CAP[1]:
            drop(c, "1", "시가총액 50억 달러 초과", cap=n * px)
        elif not r:
            drop(c, "1", "매출을 두 해 비교할 수 없거나 낡음", cap=n * px)
        elif r["ttm"] < MIN_REV:
            drop(c, "1", "1년 매출 3천만 달러 미만", cap=n * px, ttm=r["ttm"], end=r["end"])
        elif adv(y) < MIN_ADV:
            drop(c, "1", "거래대금 100만 달러 미만", cap=n * px, adv=adv(y))
        else:
            rows.append({"cik": c, "ticker": t, "name": s["name"], "sic": s["sic"], "industry": s["sicDescription"], "country": s["country"],
                         "price": px, "cap": n * px, "shares": n, "share_note": note, "adv": adv(y), **r})
    log.append(("1단계 모집단·크기 통과", len(rows)))
    stage1 = rows
    for r in rows:
        r["ps"] = r["cap"] / r["ttm"]
        r["psg"] = r["ps"] / (min(r["g1"], 1) * 100) if r["g1"] > 0 else None
    peers = [r for r in rows if r["g1"] >= .25 and r["gq"] >= .20]
    s2 = []
    for r in rows:
        if r["g1"] < .25:
            drop(r["cik"], "2", "최근 1년 +25% 미만", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"])
        elif r["gq"] < .20:
            drop(r["cik"], "2", "최신 분기 +20% 미만", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"])
        elif r["g2"] is None:
            drop(r["cik"], "2", "그 전 1년 자료 없음", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"])
        elif r["g2"] < .25:
            drop(r["cik"], "2", "그 전 1년 +25% 미만", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"])
        else:
            s2.append(r)
    log.append(("2단계 성장 통과", len(s2)))
    live = []
    for r in s2:
        c, y = r["cik"], rough[r["cik"]][1]
        r["listed"] = listed_on(run, lst[c], y)
        r["branch"] = "신생" if r["listed"] and days(r["listed"], base) <= 5 * 365.25 else "소형 성장"
        r.update(quality(F[c], r))
        r["dil"], r["dil_note"] = dilution(F[c], base, y["splits"], r["listed"])
        same = [p["psg"] for p in peers if p["sic"][:2] == r["sic"][:2]]
        r["peer"] = f"같은 업종 {len(same)}개" if len(same) >= 8 else f"성장 통과사 전체 {len(peers)}개"
        r["price_pct"] = pct(r["psg"], same if len(same) >= 8 else [p["psg"] for p in peers])
        r["checks"] = checks(r)
        r["fails"] = [k for k, v in r["checks"].items() if v is False]
        r["unknown"] = [k for k, v in r["checks"].items() if v is None]
        if r["runway"] is not None and r["runway"] < 12:
            drop(c, "4", "현금 12개월 미만", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"], runway=r["runway"], dil=r["dil"])
        elif r["dil"] is not None and r["dil"] > .20:
            drop(c, "4", "주식 수 +20% 초과", cap=r["cap"], ttm=r["ttm"], end=r["end"], g1=r["g1"], gq=r["gq"], g2=r["g2"], runway=r["runway"], dil=r["dil"])
        else:
            live.append(r)
    log.append(("4단계 즉시 탈락(현금 12개월 미만·주식 수 +20% 초과) 뒤", len(live)))
    per = {k: dict(Counter({True: "통과", False: "미달", None: "미확인"}[r["checks"][k]] for r in live)) for k in CHECKS}
    ok = [r for r in live if len(r["fails"]) <= 1 and len(r["unknown"]) <= 2]
    log.append(("3~5단계 미달 1개 이하·미확인 2개 이하", len(ok)))
    log.append(("  그중 미달 0개·미확인 0개", sum(not r["fails"] and not r["unknown"] for r in ok)))
    for r in ok:
        r["rank_in"] = {"gp_cap": r["gm"] * r["ttm"] / r["cap"] if r["gm"] is not None else None,
                        "opm_up": r["opm"] - r["opm_prev"] if None not in (r["opm"], r["opm_prev"]) else None,
                        "fcf_m": r["fcf"] / r["ttm"] if r["fcf"] is not None else None}
    for r in ok:
        ps = [pct(v, [o["rank_in"][k] for o in ok if o["rank_in"][k] is not None]) for k, v in r["rank_in"].items() if v is not None]
        r["score"] = st.mean(ps) if ps else 0
    ok.sort(key=lambda r: (len(r["fails"]), len(r["unknown"]), -r["score"]))
    sel = pick(ok)
    log.append(("최종 후보(갈래·업종 상한 적용)", len(sel)))
    yr = f"{int(base[:4]) - 1}{base[4:]}"
    for r in sel:
        fl = [f for f in lst[r["cik"]]["filings"] if f[1] >= yr]
        r["filings"] = {k: n for k, n in (("정기보고서 지연(NT)", sum(f[0].startswith("NT 10") for f in fl)),
                                          ("기존 재무 신뢰 불가(8-K 4.02)", sum("4.02" in (f[3] or "") for f in fl)),
                                          ("상장 유지 경고(8-K 3.01)", sum("3.01" in (f[3] or "") for f in fl)),
                                          ("증권 발행 투자설명서(424B5)", sum(f[0] == "424B5" for f in fl)),
                                          ("미등록 증권 발행(8-K 3.02)", sum("3.02" in (f[3] or "") for f in fl))) if n}
    rnd, used, ctrl = random.Random(int(base.replace("-", "")) if base[:7] != "2026-12" else SEED), {r["cik"] for r in sel}, []
    for r in sel:                                                # 비교군: 같은 업종·0.5~2배 크기, 겹치지 않게 5개
        pool = sorted(s["cik"] for s in stage1 if s["cik"] not in used and s["sic"][:2] == r["sic"][:2] and .5 <= s["cap"] / r["cap"] <= 2)
        got = rnd.sample(pool, min(5, len(pool)))
        used.update(got)
        by = {s["cik"]: s for s in stage1}
        ctrl += [{"for": r["ticker"], "cik": c, "ticker": by[c]["ticker"], "name": by[c]["name"], "sic": by[c]["sic"], "cap": by[c]["cap"], "shares": by[c]["shares"]} for c in got]
    doc = {"rules": "RULES-v1", "base": base, "selectedAt": now.isoformat(timespec="seconds"), "etf": ["IWM", "IWO"], "log": log,
           "out": {n: dict(Counter(v["reason"] for v in led.values() if v["stage"] == k)) for k, n in (("1", "1단계"), ("2", "2단계"), ("4", "4단계 즉시 탈락"))}, "checks": per, "candidates": sel, "controls": ctrl,
           "reserve": [r["ticker"] for r in ok if r not in sel]}
    for x in live:
        tag = "최종 후보" if x in sel else "자격은 되나 갈래·업종 상한에 밀림" if x in ok else "미달·미확인이 허용 한도를 넘음"
        led[x["cik"]] = {"stage": "선정" if x in sel else "3~5", "reason": tag, **{k: x[k] for k in ("cap", "ttm", "end", "g1", "gq", "g2", "gm", "opm", "opm_prev", "runway", "dil", "price_pct")},
                         "fails": "|".join(CHECKS[k] for k in x["fails"]), "unknown": "|".join(CHECKS[k] for k in x["unknown"])}
    assert set(led) == set(ciks), "사유 없는 회사가 있다"
    cols = ["cik", "ticker", "name", "sic", "stage", "reason", "cap", "adv", "ttm", "end", "g1", "gq", "g2", "gm", "opm", "opm_prev", "runway", "dil", "price_pct", "fails", "unknown"]
    with (HERE / f"screen-{base[:7]}.csv").open("w", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, cols, lineterminator="\n")
        w.writeheader()
        for c in ciks:
            x = subs.get(c) or {}
            w.writerow({"cik": c, "ticker": (x.get("tickers") or [""])[0], "name": x.get("name"), "sic": x.get("sic"), **clean(led[c])})
    out.write_text(json.dumps(clean(doc), ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(render(clean(doc)), encoding="utf-8")
    for k, n in log:
        print(f"{n:>6,}  {k}")
    print(json.dumps(doc["out"], ensure_ascii=False), json.dumps(per, ensure_ascii=False), sep="\n")
    print("비교군", len(ctrl), "→", out.name)


def clean(o):
    """JSON 용: 무한대 → "흑자", 소수 자리 정리."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, float):
        return "흑자" if o == math.inf else round(o, 4)
    return o


# ── 보고서 ───────────────────────────────────────────────────────────
def P(v, d=0):
    return "미확인" if v is None else f"{v * 100:+.{d}f}%"


def M(v):
    return "미확인" if v is None else "흑자(소모 없음)" if v == "흑자" else f"{v:.0f}개월"


def need_growth(r, years=10):
    """10년 뒤 10배가 되려면 매출이 해마다 몇 % 커야 하나 — 매출 배수가 지금 값과 4배 중 낮은 쪽이라고 볼 때."""
    return (10 * r["cap"] / min(r["ps"], 4) / r["ttm"]) ** (1 / years) - 1


def risks(r):
    """숫자·공시 종류에서만 뽑은 위험. 무거운 것부터."""
    o = [f"최근 1년 공시: {k} {n}건" for k, n in r["filings"].items() if "424B5" not in k]
    t = {"gm": f"매출총이익률 {P(r['gm'])} — 기준 미달", "opm_up": f"영업이익률이 나빠짐({P(r['opm_prev'], 1)} → {P(r['opm'], 1)})",
         "r40": f"성장률+영업이익률 {((r['g1'] + (r['opm'] or 0)) * 100):.0f} — 40 미달", "runway": f"현금이 {M(r['runway'])}치뿐",
         "dilution": f"주식 수가 1년에 {P(r['dil'], 1)} — 내 몫이 줄어듦", "price": f"성장 대비 가격이 비교 무리의 상위 {100 - r['price_pct'] * 100:.0f}%로 비쌈"}
    o += [t[k] for k in r["fails"]]
    if r["opm"] is not None and r["opm"] < 0:
        o.append(f"아직 영업적자({P(r['opm'])})")
    if r["gq"] < r["g1"] * .75:
        o.append(f"성장이 식는 중(1년 {P(r['g1'])} → 최신 분기 {P(r['gq'])})")
    if (r["acq"] or 0) > .10:
        o.append(f"회사 인수에 매출의 {r['acq'] * 100:.0f}%를 씀 — 사서 늘린 성장일 수 있음")
    if (r["sbc"] or 0) > .15:
        o.append(f"주식 보상이 매출의 {r['sbc'] * 100:.0f}% — 앞으로 주식 수가 늘 수 있음")
    if r["country"] and len(r["country"]) > 2:
        o.append(f"본사 {r['country']} — 회계·규제 확인 필요")
    if r["filings"].get("증권 발행 투자설명서(424B5)"):
        o.append(f"최근 1년 증권 발행 투자설명서 {r['filings']['증권 발행 투자설명서(424B5)']}건")
    n = need_growth(r)
    o.append(f"10년에 10배가 되려면 매출이 해마다 {n * 100:.0f}%씩 커야 함(매출 배수 {min(r['ps'], 4):.1f}배 가정)")
    return o[:2] if len(o) > 1 else o


def unknowns(r):
    o = [CHECKS[k] + (f"({r['dil_note']})" if k == "dilution" and r["dil_note"] else "") for k in r["unknown"]]
    if r["debt1y"] is None:
        o.append("1년 내 갚을 빚(항목 없음)")
    if r["share_note"]:
        o.append(r["share_note"])
    if r["g2_src"] != "분기 합":
        o.append(f"그 전 1년 성장은 {r['g2_src']} 값")
    return o


def render(d):
    L = [f"# 미국 10배 성장 후보 — {d['base'][:7]} 묶음", "",
         f"기준일 {d['base']}(미국 종가) · 규칙 [{d['rules']}]({d['rules']}.md) · 만든 때 {d['selectedAt'][:16].replace('T', ' ')} KST", "",
         "**매수 추천이 아니라 조사·장기 관찰 대상이다.** 이 규칙이 수익을 낸다는 증거는 아직 없다.", "",
         "## 단계별로 남은 회사", "", "| 단계 | 남은 회사 |", "|---|---:|"]
    L += [f"| {k.strip()} | {n:,} |" for k, n in d["log"]]
    L += ["", "탈락 이유(앞에서 먼저 걸린 것 하나만 셈):"]
    L += [f"- {s}: " + " · ".join(f"{k} {n:,}" for k, n in sorted(w.items(), key=lambda x: -x[1])) for s, w in d["out"].items() if w]
    L += ["", "즉시 탈락 뒤 남은 회사의 기준별 결과:", "", "| 기준 | 통과 | 미달 | 미확인 |", "|---|---:|---:|---:|"]
    L += [f"| {CHECKS[k]} | {v.get('통과', 0)} | {v.get('미달', 0)} | {v.get('미확인', 0)} |" for k, v in d["checks"].items()]
    L += ["", "## 후보", "",
          "| # | 기호 | 회사 | 갈래 | 시총(억$) | 매출 1년 | 그 전 1년 | 최신 분기 | 매출총이익률 | 영업이익률(1년 전) | 현금 버팀 | 주식 수 증가 | 시총/매출 | 미달 | 미확인 | 자료 |",
          "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|"]
    for i, r in enumerate(d["candidates"], 1):
        L.append(f"| {i} | {r['ticker']} | {r['name']} | {r['branch']} | {r['cap'] / 1e8:.1f} | {P(r['g1'])} | {P(r['g2'])} | {P(r['gq'])} | {P(r['gm'])} | "
                 f"{P(r['opm'])} ({P(r['opm_prev'])}) | {M(r['runway'])} | {P(r['dil'], 1)} | {r['ps']:.1f} | "
                 f"{', '.join(CHECKS[k] for k in r['fails']) or '없음'} | {', '.join(CHECKS[k] for k in r['unknown']) or '없음'} | {'유보' if r['unknown'] else '완비'} |")
    L += ["", "자료 '유보' = 여섯 기준 중 못 구한 값이 있는 회사. 값을 지어내지 않았고, 그 기준은 통과로 치지 않았다.", "", "## 후보별 메모", ""]
    for i, r in enumerate(d["candidates"], 1):
        gm = f"매출총이익률 {(r['gm'] - .05) * 100:.0f}% 아래" if r["gm"] is not None else "매출총이익률이 공시되면 50%(소프트웨어 70%) 미달"
        L += [f"### {i}. {r['ticker']} — {r['name']}",
              f"- 업종(SEC): {r['industry']} · 상장 {r['listed']} · 재무 {r['end']} 분기까지 · 공시 접수 {r['filed']} · 종가 ${r['price']:.2f}",
              f"- 최근 1년 매출 {r['ttm'] / 1e8:.2f}억 달러 · 현금·단기투자 {'미확인' if r['cash'] is None else format(r['cash'] / 1e8, '.2f') + '억 달러'} · "
              f"성장 대비 가격은 {r['peer']} 중 싼 쪽에서 {r['price_pct'] * 100:.0f}% 자리",
              f"- 핵심 위험: {' / '.join(risks(r))}",
              f"- 미확인·주의: {' · '.join(unknowns(r)) or '없음'}",
              f"- 틀렸다고 볼 신호: 최신 분기 매출 전년비 15% 미만(지금 {P(r['gq'])}) · {gm} · 현금 12개월 미만(지금 {M(r['runway'])}) · "
              f"주식 수 1년 +10% 초과(지금 {P(r['dil'], 1)}) · 보고서 지연·재무 정정(4.02)·상장 유지 경고(3.01)", ""]
    L += ["## 비교군", "", f"소형주 ETF {'·'.join(d['etf'])} 와 무작위로 뽑은 비슷한 회사 {len(d['controls'])}개(후보마다 같은 업종·0.5~2배 크기 최대 5개, 같은 날 고정).", "",
          "| 후보 | 비교 회사 |", "|---|---|"]
    for r in d["candidates"]:
        t = [c["ticker"] for c in d["controls"] if c["for"] == r["ticker"]]
        L.append(f"| {r['ticker']} | {', '.join(t) or '없음'}{'' if len(t) == 5 else f' (5개 중 {len(t)}개만 있음)'} |")
    if d["reserve"]:
        L += ["", f"자격은 됐지만 자리·업종 상한에 밀린 회사: {', '.join(d['reserve'])}"]
    return "\n".join(L) + "\n"


# ── 월간 관찰 ─────────────────────────────────────────────────────────
def mdd(px):
    top, worst = px[0], 0.0
    for p in px:
        top = max(top, p)
        worst = min(worst, p / top - 1)
    return worst


def entry_day(bars, selected_at):
    """후보 파일을 만든 뒤 처음 끝나는 정규장(16:00 뉴욕, 넉넉히 21:00 UTC)."""
    t = dt.datetime.fromisoformat(selected_at).astimezone(dt.timezone.utc)
    return next((d for d, *_ in bars if dt.datetime.fromisoformat(d + "T21:00:00+00:00") > t), None)


def observe(run, m, entry, last, start):
    y = net.yahoo(run, m["ticker"], start)
    bars = [b for b in (y or {}).get("bars", []) if b[0] >= entry]
    o = {"ticker": m["ticker"], "cik": m["cik"], "ret": None, "mdd": None, "lastBar": bars[-1][0] if bars else None}
    if bars and bars[0][0] == entry:
        o["ret"], o["mdd"] = bars[-1][2] / bars[0][2] - 1, mdd([b[2] for b in bars])
    if not m["cik"]:
        return o
    sub = net.submission(run, m["cik"])
    after = [f for f in sub["filings"] if f[1] >= entry]
    if o["lastBar"] == last:
        o["status"] = "거래 중"
    else:
        ev = sorted({f[0] for f in after if f[0].startswith(("25", "15-", "DEFM14", "SC 14D9"))} | {f"8-K {i}" for f in after for i in ("1.03", "2.01", "3.01") if i in (f[3] or "")})
        o["status"] = "가격 끊김 — 확인 필요" + (f"({', '.join(ev)})" if ev else "")
    F, sp = get_facts(run, m["cik"], last), (y or {}).get("splits", [])
    n1 = shares(F, last, sp)[0]
    o["shares"] = n1
    r = revenue(F, last)
    if r:
        k = quality(F, r)
        o.update(end=r["end"], gq=r["gq"], gm=k["gm"], runway=k["runway"])
    o["dil"] = dilution(F, last, sp, y["first"] if y else None)[0]
    s = [w for w, hit in (("분기 매출 15% 미만", r and r["gq"] < .15), ("현금 12개월 미만", r and o["runway"] is not None and o["runway"] < 12),
                          ("주식 수 +10% 초과", (o["dil"] or 0) > .10),
                          ("매출총이익률 5%p 하락", r and o["gm"] is not None and m.get("gm") is not None and o["gm"] < m["gm"] - .05),
                          ("보고서 지연", any(f[0].startswith("NT 10") for f in after)), ("재무 신뢰 불가 4.02", any("4.02" in (f[3] or "") for f in after)),
                          ("상장 유지 경고 3.01", any("3.01" in (f[3] or "") for f in after))) if hit]
    o["signals"] = s
    return o


def record():
    run = dt.datetime.now(KST).strftime("%Y-%m-%d")
    f = HERE / "records.jsonl"
    old = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
    for p in sorted(HERE.glob("cohort-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        spy = net.yahoo(run, "SPY", d["base"])["bars"]
        entry, last = entry_day(spy, d["selectedAt"]), spy[-1][0]
        if not entry:
            print(p.stem, "아직 진입일 종가가 없다")
            continue
        if any(o["cohort"] == p.stem and o["date"] == last for o in old):
            print(p.stem, last, "이미 기록함")
            continue
        ms = ([{"g": "후보", **c} for c in d["candidates"]] + [{"g": "비교", **c} for c in d["controls"]] + [{"g": "ETF", "ticker": e, "cik": None} for e in d["etf"]])
        res = net.many(lambda m: observe(run, m, entry, last, d["base"]), ms, 5)
        with f.open("a", encoding="utf-8") as h:
            for m, o in zip(ms, res):
                n0 = m.get("shares")                               # 뽑힌 날의 주식 수
                sp = (net.yahoo(run, m["ticker"], d["base"]) or {}).get("splits", [])
                o["sharesUp"] = o["shares"] / (n0 * split_factor(sp, d["base"])) - 1 if n0 and o.get("shares") else None
                h.write(json.dumps(clean({"cohort": p.stem, "date": last, "entry": entry, "group": m["g"], "for": m.get("for"), **o}), ensure_ascii=False) + "\n")
        for g in ("후보", "비교", "ETF"):
            v = [o["ret"] for m, o in zip(ms, res) if m["g"] == g and o["ret"] is not None]
            print(f"{p.stem} {last} {g}: {len(v)}개 기록" + (f", 값 없음 {sum(m['g'] == g for m in ms) - len(v)}개" if len(v) < sum(m["g"] == g for m in ms) else ""))


# ── 자체 시험 ─────────────────────────────────────────────────────────
def selftest():
    # 누적값에서 4분기 만들기 + 1년 합 + 같은 기간 재공시는 마지막 접수분
    rows = []
    for y, k in ((2023, 1), (2024, 1.5), (2025, 3)):
        s = f"{y}-01-01"
        rows += [(s, f"{y}-03-31", 10 * k, f"{y}-05-01"), (s, f"{y}-06-30", 20 * k, f"{y}-08-01"), (s, f"{y}-09-30", 30 * k, f"{y}-11-01"),
                 (s, f"{y}-12-31", 40 * k, f"{y + 1}-02-20")]
    q = quarters(rows)
    assert q["2025-12-31"] == 30 and ttm(q, "2025-12-31") == 120 and ttm(q, "2023-06-30") is None
    assert quarters(rows + [("2025-01-01", "2025-03-31", 99, "2025-09-01")])["2025-03-31"] == 99
    r = revenue({REV[1]: rows}, "2026-03-01")
    assert r["g1"] == 1 and r["g2"] == .5 and r["gq"] == 1 and r["filed"] == "2026-02-20" and r["g2_src"] == "분기 합"
    assert revenue({REV[1]: rows}, "2026-12-01") is None                                    # 낡은 재무
    assert revenue({REV[0]: rows[:8], REV[1]: rows}, "2026-03-01")["tag"] == REV[1]
    young = [x for x in rows if x[0] >= "2024"] + [("2023-01-01", "2023-12-31", 40, "2024-02-01")]
    assert revenue({REV[1]: young}, "2026-03-01")["g2_src"].startswith("회계연도")           # 분기 없는 신생 회사
    # 현금: 없는 값은 0이 아니라 None
    e = "2025-12-31"
    F = {REV[1]: rows, "GrossProfit": [(a, b, v * .6, f) for a, b, v, f in rows], CFO[0]: [(a, b, -v / 2, f) for a, b, v, f in rows],
         CAPEX[0]: [(a, b, 0, f) for a, b, v, f in rows], CASH[0]: [(None, e, 100, "x")], "DebtCurrent": [(None, e, 40, "x")]}
    k = quality(F, r)
    assert abs(k["gm"] - .6) < 1e-9 and k["opm"] is None and k["fcf"] == -60 and k["runway"] == 12
    assert quality({**F, CAPEX[0]: []}, r)["runway"] is None and quality({**F, CFO[0]: rows}, r)["runway"] == math.inf
    # 주식 수: 분할 반영, 2배 넘으면 미확인
    D = {"dei": [(None, "2025-02-01", 100, "a"), (None, "2026-02-01", 104, "b")]}
    assert abs(dilution(D, "2026-03-01", [], "2020-01-01")[0] - .04) < 1e-9
    assert dilution(D, "2026-03-01", [("2025-06-01", 2)], "2020-01-01")[0] < 0
    assert dilution({"dei": [(None, "2025-02-01", 10, "a"), (None, "2026-02-01", 104, "b")]}, "2026-03-01", [], None)[0] is None
    assert shares(D, "2026-03-01", [("2026-02-10", 2)])[0] == 208 and shares({}, "2026-03-01", [])[0] is None
    x = {"gm": .6, "sic": "7372", "opm": None, "opm_prev": None, "g1": .5, "runway": 30, "dil": .01, "price_pct": .5}
    assert checks(x) == {"gm": False, "opm_up": None, "r40": None, "runway": True, "dilution": True, "price": True}
    c = [{"sic": "7372", "branch": "소형 성장", "i": i} for i in range(9)] + [{"sic": "3841", "branch": "신생", "i": 9 + i} for i in range(3)]
    assert len(pick(c)) == 10 and sum(r["sic"] == "7372" for r in pick(c)) == 7
    assert abs(mdd([1, 2, 1, 3]) + .5) < 1e-9
    b = [("2026-12-24",), ("2026-12-28",), ("2026-12-29",)]
    assert entry_day(b, "2026-12-28T18:00:00+09:00") == "2026-12-28" and entry_day(b, "2026-12-29T09:00:00+09:00") == "2026-12-29"
    assert last_quarters("2026-12-24") == ["CY2026Q4", "CY2026Q3", "CY2026Q2"] and last_quarters("2027-01-04")[1] == "CY2026Q4"
    print("selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"select": select, "record": record, "--selftest": selftest}[sys.argv[1] if len(sys.argv) > 1 else "--selftest"]()
