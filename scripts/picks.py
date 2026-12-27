"""유니콘·텐배거·가치 후보 — 같은 후보군을 Claude 와 Gemini 가 따로 골라 비교하고, 고른 종목을 추적한다. 조회·기록 전용.

  python scripts/picks.py pool      # 전 종목 → 세 갈래 후보군(코드 규칙) → picks/<날짜>/pool.md
  python scripts/picks.py gemini    # Gemini 가 pool.md 에서 갈래별 5개 → gemini.json
  (Claude 는 예약 작업에서 pool.md 만 읽고 claude.json 을 쓴다 — gemini.json 을 먼저 보지 않는다)
  python scripts/picks.py compare   # 두 선택 비교 + 추적 장부(ledger.jsonl) + 오늘 보고서 report.md
  python scripts/picks.py --selftest

후보군 규칙(코드가 정한다 — LLM 은 후보군 밖을 못 고른다, 고르면 버린다). 재무 = 네이버 최근 4개 확정 분기(추정치 제외), 2026-12-27 부터:
  매출 성장 = 마지막 결산 뒤 누적 매출 ÷ 전년 같은 기간 · 영업이익률·PER = 최근 4분기 합 · PBR·ROE·부채비율 = 최근 분기 · 2년 연평균만 연간
  (그 전에는 연간 실적만 봐서, 12월에 매출이 64% 줄어든 선익시스템이 +357% 성장·PER 5.2 로 뽑혔다)
  unicorn   시총 1,000억~5조 · 최근 매출 성장 ≥ 30% · 2년 연평균 ≥ 25%          → 매출 성장 순 25개, 네이버 업종당 5개까지(상한 둘은 2026-12-27 추가)
  tenbagger 시총 300억~5,000억 · 매출 성장 ≥ 20% · 영업이익률 개선이면서 (흑자 또는 최근 분기 영업흑자 = 흑자 전환 중, 2026-12-27 추가) → 매출 성장 순 25개
  value     3 ≤ PER ≤ 10 · PBR ≤ 1 · ROE ≥ 8 · 부채비율 ≤ 150 · 영업이익 흑자     → ROE/PER 순 25개
  young     상장 5년 이내 · 매출 성장률 + 영업이익률('40 규칙') 순 25개 — 2026-12-23 추가. 앞 세 갈래의 입력이 바뀌지 않게
            pool-young.md·prompts/picks-young.v1.txt 로 따로 묻고, 추적 평균도 따로 낸다
  2026-12-27 추가: 유니콘·텐배거는 금융업(is_fin) 제외 · 가치는 최근 4분기 순이익이 영업이익의 1.5배를 넘으면 제외(순이익-영업이익 괴리 —
            본업 밖 이익이 큰 회사를 거르는 대리 지표일 뿐, 일회성 이익을 확정하지 않는다. 1.5 는 추정값). 지주회사(is_holding)는
            자회사 몫 이익 때문에 원래 그럴 수 있어 빼지 않고 '주의'만 붙인다
            최근 1년 합병·분할·영업양수도·지분취득·증자·사채 공시를 표에 붙인다(표시만 — 탈락 조건 아님)
  공통      매출 ≥ 100억 · 최근 실적 연도가 낡지 않음 · 스팩·리츠·인프라·우선주 제외
매출 감소 경고(표시만 — 후보 선정·모델 입력에 안 쓴다): 매출 2년 연속 감소 종목 가운데 감소율이 가장 큰 20%.
  근거 research/strategy-lab/findings/decline-revgrowth-explore-results-2026-12.md (하위 회피는 사후 관찰, 확인 전)
재무 캐시는 7일(research/company-reports/.cache/, gitignore). 첫 실행은 전 종목 재무를 받아 몇 분 걸린다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "research" / "company-reports"
PICKS = BASE / "picks"
CACHE = BASE / ".cache" / "finance.json"
KST = dt.timezone(dt.timedelta(hours=9))
CATS = {"unicorn": "유니콘(고성장)", "tenbagger": "텐배거(소형 고성장)", "value": "가치투자", "young": "신생기업(40 규칙)"}
CORE = ("unicorn", "tenbagger", "value")
A1A = ROOT / "data" / "backfill" / "universe" / "a1a" / "current.jsonl"
POOL_N, PICK_N, CACHE_DAYS = 25, 5, 7
UNICORN_MAX, IND_N = 50_000, 5                       # 유니콘: 시총 상한(억) · 업종당 최대
_spec = importlib.util.spec_from_file_location("company_report", ROOT / "scripts" / "company-report.py")
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)
dg, get = cr.dg, cr.get


def today():
    return dt.datetime.now(KST).strftime("%Y-%m-%d")


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def universe():
    """코스피·코스닥 보통주 전부 {code: {name, market, price, cap(억)}}. 스팩·우선주·ETF 제외."""
    out = {}
    for mkt in ("KOSPI", "KOSDAQ"):
        page = 1
        while True:
            st = get(f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={page}&pageSize=100")["stocks"]
            if not st:
                break
            for s in st:
                n = s["stockName"]
                if (s.get("stockEndType") != "stock" or any(w in n for w in ("스팩", "기업인수목적", "리츠", "인프라"))
                        or n.endswith(("우", "우B", "우C"))):
                    continue
                out[s["itemCode"]] = {"name": n, "market": mkt, "price": num(s["closePrice"]), "cap": num(s["marketValue"])}
            page += 1
    return out


def industries():
    """{종목코드: 네이버 업종 이름} — 한 종목에 업종 하나(2026-12-27 실측: 4,453종목 중복 0, 명단 누락 0)."""
    out = {}
    for g in get("https://m.stock.naver.com/api/stocks/industry?page=1&pageSize=100")["groups"]:
        page = 1
        while True:
            st = get(f"https://m.stock.naver.com/api/stocks/industry/{g['no']}?page={page}&pageSize=100")["stocks"]
            out.update((s["itemCode"], g["name"]) for s in st)
            if len(st) < 100:
                break
            page += 1
    return out


FIN_IND = {"은행", "증권", "생명보험", "손해보험", "카드", "창업투자"}                  # 네이버 업종 이름 — 그대로 금융업
FIN_KIND = {"기타 금융업", "은행 및 저축기관"}                                       # KIND 업종 — 네이버 '기타금융'을 금융업으로 확정할 때
HOLD_KIND = {"기타 금융업", "회사 본부 및 경영 컨설팅 서비스업"}                       # KIND 업종 — 금융이 아닌 회사면 지주회사(SK·LG·효성 등)
GAP = 1.5                                              # 가치: 순이익 > 영업이익 × GAP 이면 제외

EVENTS = [("합병 결정", r"회사(분할)?합병결정"), ("분할 결정", r"회사분할결정"), ("영업양수도 결정", r"영업(양수|양도)(도)?결정"),
          ("지분취득 결정", r"타법인주식및출자증권(취득|양수)결정"), ("유상증자 결정", r"유상증자결정"), ("유상증자 신주 상장", r"추가상장\(유상증자"),
          ("CB·BW·EB 발행 결정", r"(전환|교환|신주인수권부)사채권발행결정"), ("CB·BW 전환 신주 상장", r"추가상장\(.*(CB|BW|EB|신주인수권행사)")]


def is_fin(s):
    """금융업인가. 네이버 '기타금융'에는 세금환급 대행사도 있어 KIND 업종이 금융일 때만 True, 아니면 None(확인 필요 — 빼지 않는다)."""
    if s.get("ind") == "기타금융":
        return True if s.get("sector") in FIN_KIND else None
    return s.get("ind") in FIN_IND


def is_holding(s):
    return is_fin(s) is False and s.get("sector") in HOLD_KIND


def cautions(s, x):
    """빼지 않았지만 알려야 할 것 → [글]. 두 모델이 보는 표와 카드에 같이 쓴다."""
    out = ["네이버 '기타금융' 분류 — 금융업인지 확인 필요"] if is_fin(s) is None else []
    if is_holding(s) and x.get("ni4") is not None and (x.get("op4") or 0) > 0 and x["ni4"] > GAP * x["op4"]:
        out.append(f"지주회사 — 최근 4분기 순이익이 영업이익의 {x['ni4'] / x['op4']:.1f}배(자회사 몫 이익·일회성 여부 확인 필요)")
    return out


def events(rows, since):
    """[(날짜, 공시 제목)] → ["유상증자 결정 2건(최근 2026-09)", …]. 결정과 실제 상장, 자회사 건을 가른다. 제목만 본다. 순수 함수."""
    seen = {}
    for d, t in rows:
        s = re.sub(r"\s", "", t)
        kind = next((k for k, p in EVENTS if re.search(p, s)), None)
        if d < since or not kind:
            continue
        k = ("자회사 " if re.search("(자|종속)회사의", s) else "") + kind + (" 철회" if "철회" in s else "")
        seen.setdefault(k, []).append((d, "정정" in s))
    out = []
    for k, v in seen.items():
        n = sum(not fix for _, fix in v)                       # 정정 공시는 건수로 세지 않는다
        out.append(f"{k} {f'{n}건' if n else '정정'}(최근 {max(d for d, _ in v)[:7]})")
    return out


def corp_events(code, now=None):
    """최근 1년 공시(네이버). 못 받으면 None — '없음'과 구분한다."""
    since = f"{(now or dt.datetime.now(KST)) - dt.timedelta(days=365):%Y-%m-%d}"
    rows = []
    try:
        for page in range(1, 11):
            r = get(f"https://m.stock.naver.com/api/stock/{code}/disclosure?pageSize=50&page={page}")
            rows += [(x["datetime"][:10], x["title"]) for x in r]
            if len(r) < 50 or rows[-1][0] < since:
                return events(rows, since)
    except Exception as e:                      # 공시는 참고 표시라 한 종목 실패가 후보군을 막지 않는다
        print("공시 실패", code, type(e).__name__)
    return None


def cap_by(codes, key, n):
    """순서를 지키며 같은 key 는 n 개까지만. key 를 모르면(None) 세지 않는다."""
    seen, out = {}, []
    for c in codes:
        k = key(c)
        seen[k] = seen.get(k, 0) + 1
        if k is None or seen[k] <= n:
            out.append(c)
    return out


def fin(code):
    """네이버 재무 → {항목: [실적 연도 순 값], "q": 분기도 같은 꼴} (추정치 제외, 오래된 것부터)."""
    def one(kind):
        fi = get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}")["financeInfo"]
        keys = [h["key"] for h in fi["trTitleList"] if h["isConsensus"] == "N"]
        return {"years": keys, **{r["title"]: [num(r["columns"].get(k, {}).get("value")) for k in keys] for r in fi["rowList"]}}
    return {**one("annual"), "q": one("quarter")}


def finances(codes):
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    cut = (dt.datetime.now(KST) - dt.timedelta(days=CACHE_DAYS)).strftime("%Y-%m-%d")
    stale = [c for c in codes if cache.get(c, {}).get("at", "") < cut or "q" not in (cache[c]["f"] or {"q": 0})]     # 분기 없는 옛 캐시는 다시

    def one(c):
        try:
            return c, fin(c)
        except Exception:                      # 재무 없는 신규상장 등 — 후보군에서 빠질 뿐이다
            return c, None
    with ThreadPoolExecutor(4) as ex:
        for c, f in ex.map(one, stale):
            cache[c] = {"at": today(), "f": f}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {c: cache[c]["f"] for c in codes if cache.get(c, {}).get("f")}


def metrics(f):
    """연간 재무 → 선별 지표. 잴 수 없으면 None(0 으로 채우지 않는다)."""
    rev, op = f.get("매출액") or [], f.get("영업이익률") or []
    last = lambda xs, i=-1: xs[i] if len(xs) >= -i else None
    g = lambda a, b: (a / b - 1) * 100 if a is not None and b and b > 0 else None
    r0, r1, r2 = last(rev), last(rev, -2), last(rev, -3)
    cagr = ((r0 / r2) ** 0.5 - 1) * 100 if r0 and r2 and r2 > 0 and r0 > 0 else None
    return {"rev": r0, "growth": g(r0, r1), "cagr2": cagr, "opm": last(op), "opm_prev": last(op, -2),
            "roe": last(f.get("ROE") or []), "per": last(f.get("PER") or []), "pbr": last(f.get("PBR") or []),
            "debt": last(f.get("부채비율") or []), "down2": None if None in (r0, r1, r2) else r0 < r1 < r2, "year": (f.get("years") or [None])[-1]}


def prev_q(k):
    """'202603' → '202512' (석 달 전 분기 키)."""
    y, m = int(k[:4]), int(k[4:])
    return f"{y}{m - 3:02d}" if m > 3 else f"{y - 1}{m + 9:02d}"


def latest(f, price):
    """metrics() 를 최근 분기 기준으로 바꾼 것. 최근 4분기가 이어져 있지 않으면 그 값들은 None(연간으로 메우지 않는다)."""
    x, q = metrics(f), f.get("q") or {}
    ks, fys = q.get("years") or [], f.get("years") or []
    out = {**x, "fy_growth": x["growth"], "fy": x["year"], "year": None,
           **dict.fromkeys(("rev", "growth", "opm", "opm_prev", "roe", "per", "pbr", "debt", "q_rev_yoy", "q_op", "q_op_ago", "q_ni", "op4", "ni4"))}
    if len(ks) < 4 or any(prev_q(b) != a for a, b in zip(ks[-4:], ks[-3:])):
        return out
    row = lambda k: q.get(k) or [None] * len(ks)
    total = lambda xs: None if None in xs else sum(xs)
    rev, op, eps = row("매출액"), total(row("영업이익")[-4:]), total(row("EPS")[-4:])
    r4, last = total(rev[-4:]), lambda k: row(k)[-1]
    n = sum(k > fys[-1] for k in ks) if fys else 0                      # 마지막 결산 뒤에 나온 분기 수
    if n == 0:
        growth = x["growth"]
    else:                                                              # 전년 같은 기간 = 지난 결산 매출 − 그 해 나머지 분기
        rest, cur = total(rev[-4:-n]), total(rev[-n:])
        fy_rev = (f.get("매출액") or [None])[-1]
        base = fy_rev - rest if n < 4 and None not in (fy_rev, rest) else None
        qa = str(int(ks[-1]) - 100)
        if base is not None and qa in ks and (rev[ks.index(qa)] or 0) > base:      # 한 분기가 누적보다 크다 = 결산월 변경 등으로 두 표가 안 맞는다
            base = None
        growth = (cur / base - 1) * 100 if cur is not None and base and base > 0 else None
    opms = [v for k, v in zip(fys, f.get("영업이익률") or []) if k < ks[-1]]
    ago = ks.index(str(int(ks[-1]) - 100)) if str(int(ks[-1]) - 100) in ks else None
    at_ago = lambda k: row(k)[ago] if ago is not None else None
    a = at_ago("매출액")
    bps = last("BPS")
    return {**out, "year": ks[-1], "rev": r4, "growth": growth, "opm": op / r4 * 100 if op is not None and r4 else None,
            "opm_prev": opms[-1] if opms else None, "roe": last("ROE"), "debt": last("부채비율"),
            "per": price / eps if price and eps else None, "pbr": price / bps if price and bps and bps > 0 else None,
            "q_rev_yoy": (rev[-1] / a - 1) * 100 if rev[-1] is not None and a and a > 0 else None,
            "q_op": last("영업이익"), "q_op_ago": at_ago("영업이익"), "q_ni": last("당기순이익"),
            "op4": op, "ni4": total(row("당기순이익")[-4:])}


def fresh_quarter(now):
    """이보다 오래된 분기에 멈춘 재무는 뺀다. 제출 기한(5/15·8/14·11/14·3/31) 뒤 한 달은 앞 분기도 받는다."""
    y, md = now.year, now.strftime("%m%d")
    return f"{y}09" if md >= "1215" else f"{y}06" if md >= "0915" else f"{y}03" if md >= "0615" else f"{y - 1}12" if md >= "0501" else f"{y - 1}09"


def fresh_year(now):
    return f"{now.year - 1 if now.month > 3 else now.year - 2}12"      # 사업보고서는 3월 말 — 그 전엔 전전년도까지 받는다


def rule40(x):
    return None if x["growth"] is None or x["opm"] is None else x["growth"] + x["opm"]


def listed_rows():
    return [json.loads(l) for l in A1A.read_text(encoding="utf-8").splitlines()]


def listed_dates():
    return {r["ticker"]: r["listedAt"] for r in listed_rows() if r.get("listedAt")}


def screen_young(m, listed, now=None):
    """상장 5년 이내를 40 규칙 순으로. A1a(전 상장사 목록)에 없는 코드는 그 목록 뒤에 상장한 신규 종목이다. 순수 함수."""
    now = now or dt.datetime.now(KST)
    cut = (now - dt.timedelta(days=5 * 365)).strftime("%Y-%m-%d")
    ok = [c for c, x in m.items() if c.endswith("0") and listed.get(c, "9999") >= cut and (x["year"] or "") >= fresh_quarter(now)
          and (x["rev"] or 0) >= 100 and rule40(x) is not None]        # 끝자리 0 = 보통주('우(전환)' 이 이름 필터를 지나간다)
    return sorted(ok, key=lambda c: -rule40(m[c]))[:POOL_N]


def decline_warn(m, now=None):
    """매출 2년 연속 감소 종목 중 감소율 하위 20% → {code: 매출 성장%}. 순수 함수."""
    y = fresh_year(now or dt.datetime.now(KST))
    d = sorted((x["fy_growth"], c) for c, x in m.items() if x["down2"] and x["fy_growth"] is not None and (x["fy"] or "") >= y)       # 연구 근거가 연간이라 연간 그대로
    return {c: round(g, 1) for g, c in d[:len(d) // 5]}


def screen(u, m, now=None):
    """→ {갈래: [code…]} 코드 규칙(머리말). 순수 함수."""
    now = now or dt.datetime.now(KST)
    ok = lambda *xs: all(x is not None for x in xs)
    pools = {k: [] for k in CORE}
    fresh = fresh_quarter(now)
    for c, x in m.items():
        cap, fin_co = u[c]["cap"], is_fin(u[c])
        if cap is None or (x["year"] or "") < fresh or x["rev"] is None or x["rev"] < 100:   # 1차 실행: 2022년에 멈춘 재무·매출 3억 바이오
            continue
        if not fin_co and ok(x["growth"], x["cagr2"]) and 1000 <= cap <= UNICORN_MAX and x["growth"] >= 30 and x["cagr2"] >= 25:
            pools["unicorn"].append(c)
        if not fin_co and ok(x["growth"], x["opm"], x["opm_prev"]) and 300 <= cap <= 5000 and x["growth"] >= 20 and x["opm"] > x["opm_prev"] and (x["opm"] > 0 or (x.get("q_op") or 0) > 0):
            pools["tenbagger"].append(c)
        if ok(x["per"], x["pbr"], x["roe"], x["debt"], x["op4"], x["ni4"]) and x["op4"] > 0 and (x["ni4"] <= GAP * x["op4"] or is_holding(u[c])) and 3 <= x["per"] <= 10 and x["pbr"] <= 1 and x["roe"] >= 8 and x["debt"] <= 150 and (x["opm"] or 0) > 0:
            # 1차 실행: PER 1 안팎·영업적자(일회성 이익) 종목이 가치 갈래를 채웠다 — 영업이익 흑자·PER ≥ 3 을 요구한다
            pools["value"].append(c)
    pools["unicorn"].sort(key=lambda c: -m[c]["growth"])
    pools["unicorn"] = cap_by(pools["unicorn"], lambda c: u[c].get("ind"), IND_N)
    pools["tenbagger"].sort(key=lambda c: -m[c]["growth"])
    pools["value"].sort(key=lambda c: -m[c]["roe"] / m[c]["per"])
    return {k: v[:POOL_N] for k, v in pools.items()}


def price_ctx(code):
    a = (dt.datetime.now(KST) - dt.timedelta(days=380)).strftime("%Y%m%d")
    bars = get(f"https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={a}0000"
               f"&endDateTime={dt.datetime.now(KST):%Y%m%d}2359")
    c = [b["closePrice"] for b in bars]
    if len(c) < 60:
        return {}
    return {"ret60": round((c[-1] / c[-61] - 1) * 100, 1), "ret250": round((c[-1] / c[0] - 1) * 100, 1),
            "fromHigh": round((c[-1] / max(c) - 1) * 100, 1)}


FIN_ROWS = ("매출액", "영업이익", "당기순이익", "영업이익률")


def detail(code):
    """카드용 추이 한 벌 — 주가(주간 표본 ~52점 + 기간 수익률·52주 범위), 연간·분기 매출/이익(추정치 표시)."""
    a = (dt.datetime.now(KST) - dt.timedelta(days=380)).strftime("%Y%m%d")
    bars = get(f"https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={a}0000"
               f"&endDateTime={dt.datetime.now(KST):%Y%m%d}2359")
    c = [b["closePrice"] for b in bars]
    ret = lambda n: round((c[-1] / c[-1 - n] - 1) * 100, 1) if len(c) > n else None
    out = {"spark": [[bars[i]["localDate"], c[i]] for i in list(range(len(c) - 1, -1, -5))[::-1]],
           "ret": {"5일": ret(5), "20일": ret(20), "60일": ret(60), "1년": ret(len(c) - 1) if c else None},
           "lo": min(c) if c else None, "hi": max(c) if c else None, "last": c[-1] if c else None}
    for kind in ("annual", "quarter"):
        fi = get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}")["financeInfo"]
        heads = fi["trTitleList"]
        rows = {r["title"]: r for r in fi["rowList"]}
        out[kind] = {"heads": [h["title"].rstrip(".") + ("(추정)" if h["isConsensus"] == "Y" else "") for h in heads],
                     **{k: [num(rows[k]["columns"].get(h["key"], {}).get("value")) if k in rows else None for h in heads] for k in FIN_ROWS}}
    return out


def cmd_detail():
    """오늘 두 모델이 고른 종목의 추이 → picks/<날짜>/detail.json (웹페이지 카드용)."""
    d = PICKS / today()
    pools = json.loads((d / "pool.json").read_text(encoding="utf-8"))["pools"]
    codes = sorted({c for who in ("claude", "gemini") for c in sum(clean(json.loads((d / f"{who}.json").read_text(encoding="utf-8")), pools).values(), [])})
    out = {}
    for c in codes:
        try:
            out[c] = detail(c)
        except Exception as e:                  # 한 종목 실패가 비교 전체를 막지 않는다 — 카드에 추이만 빠진다
            print("detail 실패", c, e)
    (d / "detail.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(d / "detail.json", len(out))


def fmt(v, d=0):
    return "-" if v is None else f"{v:,.{d}f}"


def pool_row(c, s, x, p):
    """후보군 표 한 줄(두 모델의 입력). 기간이 둘인 칸은 값마다 기간을 적는다 — 괄호만 쓰면 모델이 작년 값을 최근 값으로 읽는다(파두, 2026-12-27)."""
    span = f"{x['fy']} 결산 연간 매출 성장" if x["year"] == x["fy"] else f"{x['fy']} 결산 뒤 {x['year']}까지 누적 매출 성장"
    return (f"- {s['name']}({c}) · {s['market']} · {fmt(s['cap'])} · {fmt(s['price'])} · {fmt(x['rev'])}({x['year']}) · "
            f"{span} {fmt(x['growth'], 1)} · {fmt(x['cagr2'], 1)} · "
            f"영업이익률 최근 4분기 {fmt(x['opm'], 1)} / 직전 연간 {fmt(x['opm_prev'], 1)} · "
            f"{fmt(x['roe'], 1)} · {fmt(x['per'], 1)} · {fmt(x['pbr'], 2)} · {fmt(x['debt'], 0)} · 최근 한 분기 매출 성장 {fmt(x['q_rev_yoy'], 1)} · "
            f"영업이익 최근 분기 {fmt(x['q_op'])} / 전년 같은 분기 {fmt(x['q_op_ago'])} · {fmt(x['q_ni'])} · "
            f"{fmt(p.get('ret60'), 1)} · {fmt(p.get('ret250'), 1)} · {fmt(p.get('fromHigh'), 1)}")


def cmd_pool():
    u, ind = universe(), industries()
    if sum(c in ind for c in u) < 0.95 * len(u):               # 업종을 모르면 쏠림 제한이 조용히 풀린다
        sys.exit(f"업종 확보 부족 {sum(c in ind for c in u)}/{len(u)} — 후보군을 쓰지 않는다")
    sector = {r["ticker"]: r.get("sector") for r in listed_rows()}
    for c in u:
        u[c].update(ind=ind.get(c), sector=sector.get(c))
    f = finances(list(u))
    if len(f) < 0.9 * len(u):                                  # 평소 99.9% — 차단·장애로 빠진 명단을 후보군으로 굳히지 않는다
        sys.exit(f"재무 확보 부족 {len(f)}/{len(u)} — 후보군을 쓰지 않는다")
    m = {c: latest(x, u[c]["price"]) for c, x in f.items()}
    noq = sum(x["year"] is None for x in m.values())
    if noq > 0.15 * len(m):                                    # 분기를 못 읽은 명단을 후보군으로 굳히지 않는다
        sys.exit(f"최근 4분기 확보 부족 {len(m) - noq}/{len(m)} — 후보군을 쓰지 않는다")
    listed = listed_dates()
    pools = {**screen(u, m), "young": screen_young(m, listed)}
    warn = decline_warn(m)
    out = PICKS / today()
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"# 후보군 {today()} — 전 종목 {len(u)} · 재무 있음 {len(m)}", "",
             "칸: 종목(코드) · 시장 · 시총(억) · 현재가 · 최근 4분기 매출(억, 기준 분기) · 누적 매출 성장%(마지막 결산 뒤, 전년 같은 기간 대비 — 최근 4분기 성장률이 아님) · 2년 연평균%(연간) · "
             "영업이익률%(최근 4분기 / 직전 연간) · ROE · PER(최근 4분기) · PBR · 부채비율 · 최근 한 분기 매출 성장%(전년 같은 분기 대비) · 영업이익 억(최근 분기 / 전년 같은 분기) · 최근 분기 순이익 억 · "
             "60일% · 1년% · 1년 고점 대비% · 최근 1년 공시(제목만 본 것 — 결정은 발행·완료가 아닐 수 있고, 자회사 건은 따로 적음)", ""]
    met, head = {}, lines[:]
    for k, codes in pools.items():
        if k == "young":                                       # 앞 세 갈래 파일(두 모델의 입력)은 그대로 두고 따로 쓴다
            (out / "pool.md").write_text("\n".join(lines), encoding="utf-8")
            lines = head[:2] + [head[2] + " · 40 규칙(매출 성장%+영업이익률%) · 상장일", ""]
        lines += [f"## {k} — {CATS[k]} ({len(codes)}개)", ""]
        for c in codes:
            x, s, p, ev = m[c], u[c], price_ctx(c), corp_events(c)
            met[c] = {**x, **p, "cap": s["cap"], "market": s["market"], "ind": s["ind"], "events": ev, "cautions": cautions(s, x)}      # 웹페이지 카드용
            lines.append(pool_row(c, s, x, p)
                         + " · 공시: " + ("확인 못함" if ev is None else ", ".join(ev) or "없음")
                         + "".join(f" · 주의: {w}" for w in cautions(s, x))
                         + (f" · {rule40(x):.1f} · {listed.get(c, '최근 상장(날짜 미확인)')}" if k == "young" else ""))
            time.sleep(0.05)
        lines.append("")
    (out / "pool-young.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "pool.json").write_text(json.dumps({"pools": pools, "prices": {c: u[c]["price"] for c in u},
                                               "names": {c: u[c]["name"] for c in u}, "metrics": met, "warn": warn}, ensure_ascii=False), encoding="utf-8")
    print(out / "pool.md", {k: len(v) for k, v in pools.items()}, "매출 감소 경고", len(warn), "최근 4분기 없음", noq)


SCHEMA = lambda cats: {"type": "OBJECT", "required": list(cats), "properties": {k: {"type": "ARRAY", "items": {
    "type": "OBJECT", "required": ["code", "name", "thesis", "bull", "bear", "kill"], "properties": {
        "code": {"type": "STRING"}, "name": {"type": "STRING"}, "thesis": {"type": "STRING"},
        "bull": {"type": "ARRAY", "items": {"type": "STRING"}}, "bear": {"type": "ARRAY", "items": {"type": "STRING"}},
        "kill": {"type": "STRING"}}}} for k in cats}}


def cmd_gemini(model):
    d = PICKS / today()
    ask = lambda prompt, pool, cats: dg.gemini((BASE / "prompts" / prompt).read_text(encoding="utf-8") + "\n\n[후보군]\n"
                                               + (d / pool).read_text(encoding="utf-8"), key, model, schema=SCHEMA(cats), temperature=0.3)
    key = dg.load_env().get("GEMINI_API_KEY") or sys.exit("GEMINI_API_KEY 없음(.env)")
    with ThreadPoolExecutor(2) as ex:                         # 두 질문을 같이 보낸다(한 번에 1~2분)
        core, new = ex.submit(ask, "picks.v1.txt", "pool.md", CORE), ex.submit(ask, "picks-young.v1.txt", "pool-young.md", ["young"])
    out, usage = core.result()
    out["_meta"] = {"model": model, "tokens": usage.get("totalTokenCount"), "prompt": "picks.v1"}
    try:
        young, usage = new.result()
        out["young"] = young["young"]
        out["_meta"].update(tokens_young=usage.get("totalTokenCount"), prompt_young="picks-young.v1")
    except Exception as e:                      # 신생 갈래 실패가 기존 비교를 막지 않는다 — 그날 그 칸만 빈다
        out["_meta"]["young_error"] = type(e).__name__
        print("신생 갈래 실패:", type(e).__name__)
    (d / "gemini.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(d / "gemini.json")


def clean(picks, pools):
    """후보군 밖·중복·갈래당 5개 초과는 버린다."""
    return {k: list(dict.fromkeys(p["code"] for p in picks.get(k, []) if p.get("code") in pools.get(k, [])))[:PICK_N] for k in CATS}


def cmd_compare():
    d = PICKS / today()
    pool = json.loads((d / "pool.json").read_text(encoding="utf-8"))
    pools, prices, names, warn = pool["pools"], pool["prices"], pool["names"], pool.get("warn", {})
    raw = {who: json.loads((d / f"{who}.json").read_text(encoding="utf-8")) for who in ("claude", "gemini")}
    sel = {who: clean(raw[who], pools) for who in raw}
    kosdaq = num(get("https://m.stock.naver.com/api/index/KOSDAQ/basic")["closePrice"])
    ledger = PICKS / "ledger.jsonl"
    rows = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines()] if ledger.exists() else []
    if not any(r["date"] == today() for r in rows):           # 하루 한 번만 쓴다(다시 돌려도 덮지 않는다)
        with ledger.open("a", encoding="utf-8") as fh:
            for who in sel:
                for k, codes in sel[who].items():
                    for c in codes:
                        r = {"date": today(), "who": who, "cat": k, "code": c, "name": names.get(c), "price": prices.get(c), "kosdaq": kosdaq}
                        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                        rows.append(r)
    why = {(who, k, p["code"]): p for who in raw for k in CATS for p in raw[who].get(k, []) if isinstance(p, dict)}
    L = [f"# Claude vs Gemini 후보 비교 {today()}", "", f"코스닥 {fmt(kosdaq, 2)} · 후보군 규칙과 칸은 pool.md · 조회·기록 전용(매매 권유 아님)", ""]
    for k in CATS:
        a, b = set(sel["claude"][k]), set(sel["gemini"][k])
        L += [f"## {CATS[k]}", "", f"- 둘 다: {', '.join(names[c] for c in sel['claude'][k] if c in b) or '없음'}",
              f"- Claude 만: {', '.join(names[c] for c in sel['claude'][k] if c not in b) or '없음'}",
              f"- Gemini 만: {', '.join(names[c] for c in sel['gemini'][k] if c not in a) or '없음'}", ""]
        for who in ("claude", "gemini"):
            L += [f"### {who} 의 선택 — {CATS[k]}", ""]
            for c in sel[who][k]:
                p = why.get((who, k, c), {})
                L += [f"#### {names[c]} ({c})", ""] + ([f"**매출 감소 경고**: 매출 2년 연속 감소, 최근 {warn[c]:+.1f}%", ""] if c in warn else [])
                L += [f"**투자 아이디어**: {p.get('thesis', '')}", "", "**상승 근거**"]
                L += [f"- {b}" for b in p.get("bull", [])] + ["", "**숏 논거**"] + [f"- {b}" for b in p.get("bear", [])]
                L += ["", f"**틀렸다고 볼 신호**: {p.get('kill', '')}", ""]
    L += track(rows, prices, kosdaq, names)
    L += ["", "## 부록: 조사 자료 (두 모델이 본 후보군 원자료)", ""] + [
        ("#" + l if l.startswith("## ") else l) for f in ("pool.md", "pool-young.md") if (d / f).exists()
        for l in (d / f).read_text(encoding="utf-8").splitlines()[1:]]
    (d / "report.md").write_text("\n".join(L), encoding="utf-8")
    print(d / "report.md")
    cmd_detail()


def track(rows, prices, kosdaq, names):
    """처음 고른 날부터의 수익률 vs 코스닥. 한쪽만 고른 종목(불일치)을 따로 본다. 늦게 시작한 신생 갈래는 줄도 평균도 따로."""
    first = {}
    for r in rows:
        first.setdefault((r["who"], (r["code"], r["cat"] == "young")), r)
    by = {}
    for (who, c), r in first.items():
        by.setdefault(c, {})[who] = r
    out = ["## 추적(처음 고른 날 대비, 코스닥 차감)", "", "| 종목 | 고른 쪽 | 첫날 | 수익% | 코스닥 대비 %p |", "|---|---|---|---|---|"]
    sums = {}
    for (c, y), d in sorted(by.items(), key=lambda kv: min(r["date"] for r in kv[1].values())):
        for who, r in d.items():
            if not (r["price"] and prices.get(c) and r["kosdaq"] and kosdaq):
                continue
            ret = (prices[c] / r["price"] - 1) * 100
            ex = ret - (kosdaq / r["kosdaq"] - 1) * 100
            sums.setdefault(y, {}).setdefault(who, []).append(ex)
            tag = ("둘 다" if len(d) == 2 else who + " 만") + (" · 신생" if y else "")
            out.append(f"| {names.get(c, c)} | {tag} | {r['date']} | {ret:+.1f} | {ex:+.1f} |")
    avg = lambda s: " · ".join(f"{w} {sum(v) / len(v):+.2f}%p ({len(v)}종목)" for w, v in s.items())
    out += ["", "모델별 평균 코스닥 대비: " + avg(sums.get(False, {}))] + ([f"신생 갈래만: {avg(sums[True])}"] if True in sums else []) + [
            "(며칠·몇 주로는 운과 구분이 안 된다 — 판단은 최소 6개월 뒤)"]
    return out


def selftest():
    u = {c: {"cap": cap} for c, cap in [("A", 2000), ("B", 1000), ("C", 9000)]}
    base = {"rev": 500, "year": "209912", "op4": 10, "ni4": 15}
    # 선익시스템 실측(2026-12-27): 연간만 보면 +357%, 올해 누적은 −64%
    sf = {"years": ["202312", "202412", "202512"], "매출액": [624, 1129, 5158], "영업이익률": [1, 7, 21.6], "ROE": [1, 2, 101],
          "q": {"years": ["202509", "202512", "202603", "202606", "202609"], "매출액": [888, 2210, 161, 202, 697], "영업이익": [198, 536, 15, -101, 93],
                "EPS": [1, 100, -50, -25, 25], "BPS": [1, 1, 1, 1, 200], "ROE": [1, 1, 1, 1, 8.9], "당기순이익": [66, 340, -196, -80, 66]}}
    x = latest(sf, 1000)
    assert x["year"] == "202609" and x["rev"] == 3270 and round(x["growth"], 1) == -64.0 and round(x["fy_growth"]) == 357, x
    assert x["per"] == 20 and x["pbr"] == 5 and x["roe"] == 8.9 and x["opm_prev"] == 21.6 and round(x["q_rev_yoy"], 1) == -21.5 and x["q_op_ago"] == 198, x
    fy = {**sf, "q": {**sf["q"], "years": ["202412", "202503", "202506", "202509", "202512"]}}
    assert latest(fy, 1000)["growth"] == metrics(sf)["growth"] and latest(fy, 1000)["opm_prev"] == 7          # 결산 직후엔 연간과 같다
    assert latest({**sf, "매출액": [624, 1129, 3000]}, 1000)["growth"] is None                                  # 3분기 888 > 역산한 9개월 790
    gap = {**sf, "q": {**sf["q"], "years": ["202506", "202509", "202512", "202603", "202609"]}}
    assert latest(gap, 1000)["growth"] is latest(gap, 1000)["per"] is latest({"years": []}, 1)["year"] is None   # 빠진 분기는 메우지 않는다
    assert [fresh_quarter(dt.datetime(2026, *d)) for d in ((12, 27), (11, 20), (7, 1), (5, 10), (1, 4))] == ["202609", "202606", "202603", "202512", "202509"]
    m = {"A": {**base, "growth": 40, "cagr2": 30, "opm": 5, "opm_prev": 2, "roe": None, "per": None, "pbr": None, "debt": None},
         "B": {**base, "growth": 25, "cagr2": 10, "opm": 3, "opm_prev": 1, "roe": 12, "per": 6, "pbr": 0.7, "debt": 80},
         "C": {**base, "growth": 50, "cagr2": 40, "opm": 1, "opm_prev": 2, "roe": 9, "per": 12, "pbr": 0.9, "debt": 50}}
    p = screen(u, m)
    assert p == {"unicorn": ["C", "A"], "tenbagger": ["A", "B"], "value": ["B"]}, p
    fu = {c: {**x, "ind": "증권"} for c, x in u.items()}
    assert screen(fu, m) == {"unicorn": [], "tenbagger": [], "value": ["B"]}                                # 금융업은 성장 갈래에서만 뺀다
    gap = lambda **k: screen(u, {"B": {**m["B"], **k}})["value"]
    assert gap() == ["B"] and gap(ni4=15.1) == gap(op4=-10, ni4=5) == gap(ni4=None) == []                   # 1.5배까지 통과
    hold = {**u, "B": {**u["B"], "ind": "석유와가스", "sector": "기타 금융업"}}
    big = {"B": {**m["B"], "ni4": 29}}
    assert screen(hold, big)["value"] == ["B"] and "2.9배" in cautions(hold["B"], big["B"])[0] and cautions(u["B"], big["B"]) == []
    assert screen(hold, {"B": {**m["B"], "op4": -1, "ni4": 5}})["value"] == []                               # 지주회사도 영업적자는 뺀다
    assert [is_fin({"ind": i, "sector": k}) for i, k in (("증권", "x"), ("기타금융", "기타 금융업"), ("기타금융", "금융 지원 서비스업"), ("화학", "기타 금융업"))] == [True, True, None, False]
    assert not is_holding({"ind": "은행", "sector": "기타 금융업"}) and is_holding(hold["B"]) and not is_holding({"ind": "화학", "sector": None})
    T = [("2026-09-02", "(주)가 (정정)유상증자결정(제3자배정)"), ("2026-08-01", "(주)가 유상증자결정"), ("2026-10-01", "(주)가 추가상장(유상증자(제3자배정))"),
         ("2026-07-01", "가 타법인 주식 및 출자증권 취득결정(종속회사의 주요경영사항)"), ("2026-07-02", "가 주식분할 결정"), ("2024-01-01", "가 회사합병 결정"),
         ("2026-05-01", "가 추가상장(국내사모 CB전환)"), ("2026-05-02", "가 추가상장(주식매수선택권행사)"), ("2026-04-01", "가 (정정)전환사채권발행결정(제3회차)")]
    assert events(T, "2026-01-01") == ["유상증자 결정 1건(최근 2026-09)", "유상증자 신주 상장 1건(최근 2026-10)", "자회사 지분취득 결정 1건(최근 2026-07)",
                                       "CB·BW 전환 신주 상장 1건(최근 2026-05)", "CB·BW·EB 발행 결정 정정(최근 2026-04)"], events(T, "2026-01-01")
    many = {f"{i}": {**m["A"], "growth": 100 - i} for i in range(9)}
    uu = {c: {"cap": 50001 if c == "0" else 2000, "ind": "반도체" if int(c) < 8 else "기계"} for c in many}
    assert screen(uu, many)["unicorn"] == ["1", "2", "3", "4", "5", "8"]                                    # 5조 초과 제외 · 업종당 5개
    line = pool_row("A", {"name": "가", "market": "KOSDAQ", "cap": 1, "price": 1}, dict.fromkeys(("rev", "cagr2", "roe", "per", "pbr", "debt", "q_ni"))
                    | {"year": "202609", "fy": "202512", "growth": 460.9, "opm": 10.2, "opm_prev": -70.8, "q_op": 361, "q_op_ago": -114, "q_rev_yoy": 55.5}, {})
    assert "202512 결산 뒤 202609까지 누적 매출 성장 460.9" in line and "최근 4분기 10.2 / 직전 연간 -70.8" in line and "최근 분기 361 / 전년 같은 분기 -114" in line and "최근 한 분기 매출 성장 55.5" in line and line.count(" · ") == 17, line
    turn = lambda **k: screen({"A": {"cap": 2000}}, {"A": {**m["A"], "opm": -1, "opm_prev": -9, "q_op": 3, **k}})["tenbagger"]
    assert turn() == ["A"] and turn(q_op=-1) == turn(q_op=None) == turn(opm_prev=2) == []                   # 적자는 폭이 줄고 최근 분기 흑자일 때만
    assert metrics({"매출액": [100, 121, 150], "영업이익률": [1, 2]})["cagr2"] - 22.474487 < 1e-4
    assert metrics({"매출액": [None, 0, 10]})["growth"] is None                    # 분모 0 은 잴 수 없음
    assert clean({"value": [{"code": "B"}, {"code": "B"}, {"code": "Z"}]}, p) == {"unicorn": [], "tenbagger": [], "value": ["B"], "young": []}
    now = dt.datetime(2026, 12, 23)
    y = lambda g, o=5, r=500: {"rev": r, "growth": g, "opm": o, "year": "202609", "down2": g < 0, "fy_growth": g, "fy": "202512"}
    ym = {"000010": y(40), "000020": y(90), "00003K": y(99), "000040": y(50, None), "000050": y(80, 5, 50), "0091L0": y(60)}
    assert screen_young(ym, {"000010": "2024-01-02", "000020": "2010-01-04", "000040": "2024-01-02", "000050": "2024-01-02"}, now) == ["0091L0", "000010"]
    assert decline_warn({f"{i:06d}": y(-i) for i in range(1, 11)} | {"X": y(5)}, now) == {"000010": -10, "000009": -9}
    assert metrics({"매출액": [100, 90, 80]})["down2"] is True and metrics({"매출액": [None, 90, 80]})["down2"] is None
    t = track([{"date": "d", "who": "claude", "cat": k, "code": "A", "price": 100, "kosdaq": 100} for k in ("unicorn", "young")], {"A": 110}, 100, {})
    assert "claude +10.00%p (1종목)" in t[-3] and t[-2].startswith("신생 갈래만") and "claude 만 · 신생" in t[-5], t
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", choices=["pool", "gemini", "compare", "detail"])
    ap.add_argument("--model", default=dg.MODEL)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or not a.cmd:
        return selftest()
    {"pool": cmd_pool, "gemini": lambda: cmd_gemini(a.model), "compare": cmd_compare, "detail": cmd_detail}[a.cmd]()


if __name__ == "__main__":
    main()
