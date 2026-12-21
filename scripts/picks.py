"""유니콘·텐배거·가치 후보 — 같은 후보군을 Claude 와 Gemini 가 따로 골라 비교하고, 고른 종목을 추적한다. 조회·기록 전용.

  python scripts/picks.py pool      # 전 종목 → 세 갈래 후보군(코드 규칙) → picks/<날짜>/pool.md
  python scripts/picks.py gemini    # Gemini 가 pool.md 에서 갈래별 5개 → gemini.json
  (Claude 는 예약 작업에서 pool.md 만 읽고 claude.json 을 쓴다 — gemini.json 을 먼저 보지 않는다)
  python scripts/picks.py compare   # 두 선택 비교 + 추적 장부(ledger.jsonl) + 오늘 보고서 report.md
  python scripts/picks.py --selftest

후보군 규칙(코드가 정한다 — LLM 은 후보군 밖을 못 고른다, 고르면 버린다). 재무 = 네이버 연간(실적 3년, 추정치 제외):
  unicorn   시총 ≥ 1,000억 · 최근 매출 성장 ≥ 30% · 2년 연평균 ≥ 25%            → 매출 성장 순 25개
  tenbagger 시총 300억~5,000억 · 매출 성장 ≥ 20% · 영업이익률 흑자이면서 개선        → 매출 성장 순 25개
  value     3 ≤ PER ≤ 10 · PBR ≤ 1 · ROE ≥ 8 · 부채비율 ≤ 150 · 영업이익 흑자     → ROE/PER 순 25개
  공통      매출 ≥ 100억 · 최근 실적 연도가 낡지 않음 · 스팩·리츠·인프라·우선주 제외
재무 캐시는 7일(research/company-reports/.cache/, gitignore). 첫 실행은 전 종목 재무를 받아 몇 분 걸린다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "research" / "company-reports"
PICKS = BASE / "picks"
CACHE = BASE / ".cache" / "finance.json"
KST = dt.timezone(dt.timedelta(hours=9))
CATS = {"unicorn": "유니콘(고성장)", "tenbagger": "텐배거(소형 고성장)", "value": "가치투자"}
POOL_N, PICK_N, CACHE_DAYS = 25, 5, 7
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


def fin(code):
    """네이버 연간 재무 → {항목: [실적 연도 순 값]} (추정치 제외, 오래된 해부터)."""
    fi = get(f"https://m.stock.naver.com/api/stock/{code}/finance/annual")["financeInfo"]
    keys = [h["key"] for h in fi["trTitleList"] if h["isConsensus"] == "N"]
    return {"years": keys, **{r["title"]: [num(r["columns"].get(k, {}).get("value")) for k in keys] for r in fi["rowList"]}}


def finances(codes):
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    cut = (dt.datetime.now(KST) - dt.timedelta(days=CACHE_DAYS)).strftime("%Y-%m-%d")
    stale = [c for c in codes if cache.get(c, {}).get("at", "") < cut]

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
            "debt": last(f.get("부채비율") or []), "year": (f.get("years") or [None])[-1]}


def screen(u, m, now=None):
    """→ {갈래: [code…]} 코드 규칙(머리말). 순수 함수."""
    now = now or dt.datetime.now(KST)
    ok = lambda *xs: all(x is not None for x in xs)
    pools = {"unicorn": [], "tenbagger": [], "value": []}
    fresh = f"{now.year - 1 if now.month > 3 else now.year - 2}12"      # 사업보고서는 3월 말 — 그 전엔 전전년도까지 받는다
    for c, x in m.items():
        cap = u[c]["cap"]
        if cap is None or (x["year"] or "") < fresh or x["rev"] is None or x["rev"] < 100:   # 1차 실행: 2022년에 멈춘 재무·매출 3억 바이오
            continue
        if ok(x["growth"], x["cagr2"]) and cap >= 1000 and x["growth"] >= 30 and x["cagr2"] >= 25:
            pools["unicorn"].append(c)
        if ok(x["growth"], x["opm"], x["opm_prev"]) and 300 <= cap <= 5000 and x["growth"] >= 20 and x["opm"] > max(x["opm_prev"], 0):
            pools["tenbagger"].append(c)
        if ok(x["per"], x["pbr"], x["roe"], x["debt"]) and 3 <= x["per"] <= 10 and x["pbr"] <= 1 and x["roe"] >= 8 and x["debt"] <= 150 and (x["opm"] or 0) > 0:
            # 1차 실행: PER 1 안팎·영업적자(일회성 이익) 종목이 가치 갈래를 채웠다 — 영업이익 흑자·PER ≥ 3 을 요구한다
            pools["value"].append(c)
    pools["unicorn"].sort(key=lambda c: -m[c]["growth"])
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


def cmd_pool():
    u = universe()
    f = finances(list(u))
    m = {c: metrics(x) for c, x in f.items()}
    pools = screen(u, m)
    out = PICKS / today()
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"# 후보군 {today()} — 전 종목 {len(u)} · 재무 있음 {len(m)}", "",
             "칸: 종목(코드) · 시장 · 시총(억) · 현재가 · 매출(억, 기준연도) · 매출 성장% · 2년 연평균% · 영업이익률%(전년) · "
             "ROE · PER · PBR · 부채비율 · 60일% · 1년% · 1년 고점 대비%", ""]
    met = {}
    for k, codes in pools.items():
        lines += [f"## {k} — {CATS[k]} ({len(codes)}개)", ""]
        for c in codes:
            x, s, p = m[c], u[c], price_ctx(c)
            met[c] = {**x, **p, "cap": s["cap"], "market": s["market"]}      # 웹페이지 카드용
            lines.append(f"- {s['name']}({c}) · {s['market']} · {fmt(s['cap'])} · {fmt(s['price'])} · {fmt(x['rev'])}({x['year']}) · "
                         f"{fmt(x['growth'], 1)} · {fmt(x['cagr2'], 1)} · {fmt(x['opm'], 1)}({fmt(x['opm_prev'], 1)}) · "
                         f"{fmt(x['roe'], 1)} · {fmt(x['per'], 1)} · {fmt(x['pbr'], 2)} · {fmt(x['debt'], 0)} · "
                         f"{fmt(p.get('ret60'), 1)} · {fmt(p.get('ret250'), 1)} · {fmt(p.get('fromHigh'), 1)}")
            time.sleep(0.05)
        lines.append("")
    (out / "pool.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "pool.json").write_text(json.dumps({"pools": pools, "prices": {c: u[c]["price"] for c in u},
                                               "names": {c: u[c]["name"] for c in u}, "metrics": met}, ensure_ascii=False), encoding="utf-8")
    print(out / "pool.md", {k: len(v) for k, v in pools.items()})


SCHEMA = {"type": "OBJECT", "required": list(CATS), "properties": {k: {"type": "ARRAY", "items": {
    "type": "OBJECT", "required": ["code", "name", "thesis", "bull", "bear", "kill"], "properties": {
        "code": {"type": "STRING"}, "name": {"type": "STRING"}, "thesis": {"type": "STRING"},
        "bull": {"type": "ARRAY", "items": {"type": "STRING"}}, "bear": {"type": "ARRAY", "items": {"type": "STRING"}},
        "kill": {"type": "STRING"}}}} for k in CATS}}


def cmd_gemini(model):
    d = PICKS / today()
    prompt = (BASE / "prompts" / "picks.v1.txt").read_text(encoding="utf-8") + "\n\n[후보군]\n" + (d / "pool.md").read_text(encoding="utf-8")
    key = dg.load_env().get("GEMINI_API_KEY") or sys.exit("GEMINI_API_KEY 없음(.env)")
    out, usage = dg.gemini(prompt, key, model, schema=SCHEMA, temperature=0.3)
    out["_meta"] = {"model": model, "tokens": usage.get("totalTokenCount"), "prompt": "picks.v1"}
    (d / "gemini.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(d / "gemini.json")


def clean(picks, pools):
    """후보군 밖·중복·갈래당 5개 초과는 버린다."""
    return {k: list(dict.fromkeys(p["code"] for p in picks.get(k, []) if p.get("code") in pools[k]))[:PICK_N] for k in CATS}


def cmd_compare():
    d = PICKS / today()
    pool = json.loads((d / "pool.json").read_text(encoding="utf-8"))
    pools, prices, names = pool["pools"], pool["prices"], pool["names"]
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
                L += [f"#### {names[c]} ({c})", "", f"**투자 아이디어**: {p.get('thesis', '')}", "", "**상승 근거**"]
                L += [f"- {b}" for b in p.get("bull", [])] + ["", "**숏 논거**"] + [f"- {b}" for b in p.get("bear", [])]
                L += ["", f"**틀렸다고 볼 신호**: {p.get('kill', '')}", ""]
    L += track(rows, prices, kosdaq, names)
    L += ["", "## 부록: 조사 자료 (두 모델이 본 후보군 원자료)", ""] + [
        ("#" + l if l.startswith("## ") else l) for l in (d / "pool.md").read_text(encoding="utf-8").splitlines()[1:]]
    (d / "report.md").write_text("\n".join(L), encoding="utf-8")
    print(d / "report.md")
    cmd_detail()


def track(rows, prices, kosdaq, names):
    """처음 고른 날부터의 수익률 vs 코스닥. 한쪽만 고른 종목(불일치)을 따로 본다."""
    first = {}
    for r in rows:
        first.setdefault((r["who"], r["code"]), r)
    by = {}
    for (who, c), r in first.items():
        by.setdefault(c, {})[who] = r
    out = ["## 추적(처음 고른 날 대비, 코스닥 차감)", "", "| 종목 | 고른 쪽 | 첫날 | 수익% | 코스닥 대비 %p |", "|---|---|---|---|---|"]
    sums = {}
    for c, d in sorted(by.items(), key=lambda kv: min(r["date"] for r in kv[1].values())):
        for who, r in d.items():
            if not (r["price"] and prices.get(c) and r["kosdaq"] and kosdaq):
                continue
            ret = (prices[c] / r["price"] - 1) * 100
            ex = ret - (kosdaq / r["kosdaq"] - 1) * 100
            sums.setdefault(who, []).append(ex)
            tag = "둘 다" if len(d) == 2 else who + " 만"
            out.append(f"| {names.get(c, c)} | {tag} | {r['date']} | {ret:+.1f} | {ex:+.1f} |")
    out += ["", "모델별 평균 코스닥 대비: " + " · ".join(f"{w} {sum(v) / len(v):+.2f}%p ({len(v)}종목)" for w, v in sums.items()),
            "(며칠·몇 주로는 운과 구분이 안 된다 — 판단은 최소 6개월 뒤)"]
    return out


def selftest():
    u = {c: {"cap": cap} for c, cap in [("A", 2000), ("B", 1000), ("C", 9000)]}
    base = {"rev": 500, "year": "209912"}
    m = {"A": {**base, "growth": 40, "cagr2": 30, "opm": 5, "opm_prev": 2, "roe": None, "per": None, "pbr": None, "debt": None},
         "B": {**base, "growth": 25, "cagr2": 10, "opm": 3, "opm_prev": 1, "roe": 12, "per": 6, "pbr": 0.7, "debt": 80},
         "C": {**base, "growth": 50, "cagr2": 40, "opm": 1, "opm_prev": 2, "roe": 9, "per": 12, "pbr": 0.9, "debt": 50}}
    p = screen(u, m)
    assert p == {"unicorn": ["C", "A"], "tenbagger": ["A", "B"], "value": ["B"]}, p
    assert metrics({"매출액": [100, 121, 150], "영업이익률": [1, 2]})["cagr2"] - 22.474487 < 1e-4
    assert metrics({"매출액": [None, 0, 10]})["growth"] is None                    # 분모 0 은 잴 수 없음
    assert clean({"value": [{"code": "B"}, {"code": "B"}, {"code": "Z"}]}, p) == {"unicorn": [], "tenbagger": [], "value": ["B"]}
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
