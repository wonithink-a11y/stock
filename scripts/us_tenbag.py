"""나스닥 텐배거형 명단 — 국내 picks.py 의 tenbagger 규칙을 SEC 재무에 그대로 적용한다. 조회 전용, 무료. 과거 성적을 시험한 규칙이 아니다.

  python scripts/us_tenbag.py <작업 폴더>      # 나스닥 명단·SEC 재무를 받아 거르고 <작업 폴더>/out.json 에 쓴다(첫 실행 몇 분, 받은 재무는 재사용)
  python scripts/us_tenbag.py --selftest

  시총 0.5억~10억 달러(네이버 현재가) · 마지막 결산 뒤 누적 매출이 전년 같은 기간보다 20% 이상 · 최근 4분기 영업이익률 > 직전 연간 · (4분기 합 흑자 또는 최근 분기 흑자)
  · 4분기 매출 1,000만 달러 이상(국내 100억원 자리) · 금융·스팩·미국 밖 회사 제외(미국 밖은 분기 보고서 양식이 다르다)
"""
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import us_company as u  # noqa: E402

LIST = "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nasdaq/nasdaq_full_tickers.json"
ONCE = ("GainLossOnDispositionOfAssets1", "GainLossOnDispositionOfAssets", "GainLossOnDispositionOfIntangibleAssets", "GainLossOnSaleOfPropertyPlantEquipment", "GainLossRelatedToLitigationSettlement", "GainLossOnSaleOfBusiness")
SPAC = re.compile(r"Acquisition Corp|Blank Check|Warrant|Unit|Right", re.I)


def universe(rows):
    """명단 시총은 며칠 늦어 넉넉히(0.4억~12.5억) 잡고, 마지막에 현재가로 다시 잰다."""
    f = lambda x: float(re.sub(r"[$,]", "", x or "") or 0)  # noqa: E731
    return [{"s": r["symbol"].strip(), "name": r["name"], "sector": r["sector"], "industry": r["industry"], "mc": f(r["marketCap"]) / 1e6} for r in rows
            if r["country"] == "United States" and re.search(r"Common S|Class A|Ordinary", r["name"]) and not SPAC.search(r["name"])
            and r["sector"] != "Finance" and 40e6 <= f(r["marketCap"]) <= 1.25e9]


def measure(facts):
    """SEC 재무 → 조건에 쓰는 값. 못 재면 why."""
    rev, op = u.quarters(facts, "rev"), u.quarters(facts, "op")
    yr, yo = u.years(facts, "rev"), u.years(facts, "op")
    if not rev or not op or not yr:
        return {"why": "매출·영업이익 항목 없음"}
    end = max(rev)
    four = lambda q: [q[e] for e in sorted(q) if 0 <= (u._d(end) - u._d(e)).days <= 285]  # noqa: E731
    a, b = four(rev), four(op)
    (now, old, last), fy = u.ytd(facts, "rev"), sorted(set(yr) & set(yo))
    fy = [y for y in fy if (u._d(end) - u._d(y)).days > 20]
    if last != end or len(a) != 4 or len(b) != 4 or not old or old <= 0 or sum(a) <= 0 or not fy or not yr[fy[-1]]:
        return {"why": "최근 4분기나 전년 값이 빠짐", "end": end}
    ni = four(u.quarters(facts, "ni"))
    sh = sorted((r["end"], r["val"]) for v in facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).values() for r in v)
    was = [v for e, v in sh if 330 <= (u._d(sh[-1][0]) - u._d(e)).days <= 400]
    return {"end": end, "growth": (now / old - 1) * 100, "rev4": sum(a) / 1e6, "opm": sum(b) / sum(a) * 100, "opm_prev": yo[fy[-1]] / yr[fy[-1]] * 100, "fy": fy[-1], "q_op": b[-1] / 1e6, "q_rev": a[-1] / 1e6,
            "op4": sum(b) / 1e6, "ni4": sum(ni) / 1e6 if len(ni) == 4 else None, "q_growth": next(((a[-1] / v - 1) * 100 for e, v in rev.items() if 355 <= (u._d(end) - u._d(e)).days <= 375 and v > 0), None),
            "shares": (sh[-1][1] / was[-1] - 1) * 100 if was and was[-1] else None}


def live(t):
    """네이버 현재 시총(백만 달러)·한글 이름·가격."""
    get = lambda s: json.loads(urllib.request.urlopen(urllib.request.Request(s, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())  # noqa: E731
    hit = [i for i in get("https://ac.stock.naver.com/ac?target=stock&q=" + t)["items"] if i["code"] == t and i.get("nationCode") == "USA"]
    b = get(f"https://api.stock.naver.com/stock/{hit[0]['reutersCode']}/basic")
    return {"kr": hit[0]["name"], "px": float(b["closePrice"].replace(",", "")), "day": b["localTradedAt"][:10], "cap": float(b["marketValueFullRaw"]) / 1e6}


def checks(facts, x):
    """규칙은 통과했지만 '빨리 크는 회사'로 읽으면 틀리는 까닭들."""
    g, end, ago = facts["facts"].get("us-gaap", {}), x["end"], (u._d(x["end"]) - dt.timedelta(days=365)).isoformat()
    rows = lambda t: [r for v in g.get(t, {}).get("units", {}).values() for r in v]  # noqa: E731
    at = lambda t, e: max(((r["filed"], r["val"]) for r in rows(t) if "start" not in r and abs((u._d(r["end"]) - u._d(e)).days) <= 12), default=(0, 0))[1]  # noqa: E731
    bought = max([r["val"] for t in ("PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinessesGross") for r in rows(t) if r["end"] > ago], default=0) / 1e6
    intan = sum((at(t, end) - at(t, ago)) / 1e6 for t in ("Goodwill", "FiniteLivedIntangibleAssetsNet"))
    once = max([r["val"] for t in ONCE for r in rows(t) if r.get("start", "") > ago], default=0) / 1e6
    rev = u.quarters(facts, "rev")
    q4 = [rev[e] / 1e6 for e in sorted(rev)][-4:]
    (a, b, e), fy = u.ytd(facts, "cfo"), u.years(facts, "cfo")
    last = max((k for k in fy if k < e), default=None)
    cfo = a if e in fy else None if b is None or last is None else a + fy[last] - b
    f = [n for n, bad in (("시총이 범위 밖", not 50 <= x["cap"] <= 1000), ("최근 4분기 합은 영업적자", x["op4"] <= 0), ("최근 분기 영업적자", x["q_op"] <= 0),
                          ("매출이 한 분기에 몰림·평가손익", max(q4) > .5 * sum(q4) or abs(x["opm"]) > 200), ("회사 인수로 늘어난 매출이 섞임", bought + max(intan, 0) > .15 * x["rev4"]),
                          ("주식 수 1년 새 20% 넘게 늘어남", (x["shares"] or 0) > 20), ("최근 분기 매출 증가가 20% 아래", (x["q_growth"] or 0) < 20)) if bad]
    return {"flags": f, "q4": [round(v, 1) for v in q4], "cfo4": cfo and cfo / 1e6, "once": once}


def passed(x, fresh):
    return "why" not in x and x["end"] >= fresh and x["rev4"] >= 10 and x["growth"] >= 20 and x["opm"] > x["opm_prev"] and (x["opm"] > 0 or x["q_op"] > 0)


def growing(today):
    """분기 매출이 한 번이라도 20% 이상 는 회사(누적 20% 의 필요조건) → {cik}. 회사별 재무를 다 받지 않으려고 SEC 기간별 묶음으로 먼저 좁힌다."""
    def frame(p):
        out = {}
        for tag in u.TAGS["rev"]:
            try:
                for r in u.sec(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{p}.json")["data"]:
                    out.setdefault(r["cik"], []).append(r["val"])
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
        return out
    y, hit = today.year - (today.month < 4), set()
    for p in [f"CY{{}}Q{q}" for q in (1, 2, 3, 4)] + ["CY{}"]:
        for z in (y, y - 1):
            a, b = frame(p.format(z)), frame(p.format(z - 1))
            hit |= {c for c in a if c in b and any(v >= 1.2 * w > 0 for v in a[c] for w in b[c])}
    return hit


def main(box):
    box.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    U = universe(json.loads(urllib.request.urlopen(LIST, timeout=60).read()))
    ck, hit = u.ciks(), growing(today)
    todo = [x | {"cik": ck[x["s"]]} for x in U if ck.get(x["s"]) in hit]
    print(f"나스닥 작은 회사 {len(U)}곳 · 매출이 는 분기가 있는 {len(todo)}곳", flush=True)

    def one(x):
        f = box / f"{x['cik']}.json"
        try:
            if not f.exists():
                f.write_bytes(u.sec(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{x['cik']:010d}.json", raw=True))
            return x | measure(json.loads(f.read_bytes()))
        except Exception as e:  # noqa: BLE001 — 한 회사 실패로 전체를 멈추지 않고 이유를 센다
            return x | {"why": f"{type(e).__name__}"}
    with ThreadPoolExecutor(3) as ex:             # 세 줄 × 0.2초 쉬기 = SEC 한도(초당 10건) 아래
        got = list(ex.map(one, todo))
    fresh = (today - dt.timedelta(days=170)).isoformat()
    why = {}
    for x in got:
        if "why" in x:
            why[x["why"]] = why.get(x["why"], 0) + 1
    ok = sorted((x for x in got if passed(x, fresh)), key=lambda x: -x["growth"])
    ok = [x | live(x["s"]) for x in ok]
    ok = sorted((x | checks(json.loads((box / f"{x['cik']}.json").read_bytes()), x) for x in ok), key=lambda x: (len(x["flags"]), -x["growth"]))
    (box / "out.json").write_text(json.dumps({"universe": len(U), "growing": len(todo), "why": why, "ok": ok, "all": got}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("못 잰 곳", why, "· 규칙 통과", len(ok), "· 시총도 맞음", sum("시총이 범위 밖" not in x["flags"] for x in ok), "· 걸리는 점 없음", sum(not x["flags"] for x in ok))
    r = lambda v, k=0: "-" if v is None else f"{v:,.{k}f}"  # noqa: E731
    print("기호 | 이름 | 시총 | 가격 | 누적 매출% | 최근 분기% | 영업이익률 전→후 | 4분기 영업·순이익 | 영업현금 | 일회성 이익 | 주식 수% | 걸리는 점")
    for x in ok:
        print(" | ".join([x["s"], x["kr"], r(x["cap"]), r(x["px"], 2), r(x["growth"]), r(x["q_growth"]), f"{x['opm_prev']:.1f}→{x['opm']:.1f}", f"{r(x['op4'], 1)}·{r(x['ni4'], 1)}", r(x["cfo4"], 1), r(x["once"], 1), r(x["shares"]), ", ".join(x["flags"])]))


def selftest():
    row = lambda a, b, v: {"start": a, "end": b, "val": v, "filed": "2026-11-01", "form": "10-Q"}  # noqa: E731
    Q = lambda y, v: [row(f"{y}-{a}", f"{y}-{b}", v) for a, b in (("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30"))] + [row(f"{y}-01-01", f"{y}-09-30", 3 * v), row(f"{y}-01-01", f"{y}-12-31", 4 * v)]  # noqa: E731
    f = lambda r, o: {"facts": {"us-gaap": {u.TAGS["rev"][0]: {"units": {"USD": r}}, "OperatingIncomeLoss": {"units": {"USD": o}}}}}  # noqa: E731
    x = measure(f(Q(2025, 10e6) + Q(2026, 13e6)[:4], Q(2025, -1e6) + Q(2026, 1e6)[:4]))
    assert round(x["growth"]) == 30 and round(x["rev4"]) == 49 and round(x["op4"]) == 2 and x["opm_prev"] == -10 and passed(x, "2026-08-01"), x
    assert not passed(x, "2026-10-01") and not passed(x | {"growth": 19}, "2026-08-01") and not passed(x | {"opm": -5, "q_op": -1}, "2026-08-01") and passed(x | {"opm": -5}, "2026-08-01")
    F = f(Q(2025, 10e6) + Q(2026, 13e6)[:4], Q(2025, -1e6) + Q(2026, 1e6)[:4])
    F["facts"]["us-gaap"]["NetCashProvidedByUsedInOperatingActivities"] = {"units": {"USD": [q for q in Q(2025, 2e6) + Q(2026, 3e6)[:4] if q["start"].endswith("01-01")]}}      # 현금흐름은 누적으로만 나온다
    c = checks(F, x | {"cap": 100})
    assert c["flags"] == [] and c["cfo4"] == 8 + 9 - 6 and checks(F, x | {"cap": 2000, "shares": 30})["flags"] == ["시총이 범위 밖", "주식 수 1년 새 20% 넘게 늘어남"], c
    assert "why" in measure(f(Q(2025, 10e6)[1:3], Q(2025, 1e6)[1:3]))
    b = {"symbol": "A", "name": "A Inc. Common Stock", "sector": "Technology", "industry": "", "country": "United States", "marketCap": "100000000"}
    assert [r["s"] for r in universe([b, b | {"sector": "Finance"}, b | {"name": "B Acquisition Corp. Class A"}, b | {"country": "China"}, b | {"marketCap": "9e9"}])] == ["A"]
    print("selftest ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    elif len(sys.argv) == 2:
        main(Path(sys.argv[1]))
    else:
        sys.exit(__doc__)
