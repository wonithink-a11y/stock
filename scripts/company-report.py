"""회사명 하나 → 개별 종목 리포트(Gemini 무료 등급). 조회·참고 전용 — 점수·주문에 닿지 않는다.

  python scripts/company-report.py 루닛                 # 빠른 리포트. --prompt quick·aitas·tenbagger·seeker·alpha (research/company-reports/prompts/)
  python scripts/company-report.py 루닛 --prompt aitas  # 전문가 5인 토론(prompts/aitas.v1.txt)
  python scripts/company-report.py --selftest

자료는 코드가 모은다(네이버 무료 API: 종목 검색·시세·일봉·수급·재무·뉴스·공시). 이동평균·RSI·52주 고저도 코드가 계산한다.
Gemini 는 그 자료만 보고 사용자 프롬프트대로 쓴다. 리포트의 숫자 중 자료에 없는 것은 끝에 따로 적는다
(목표 주가·매수 구간처럼 모델이 만든 값이거나 오류다 — 검증되지 않은 값이다).
적정 주가 범위(초과이익 모델)와 동종 업계 비교도 코드가 계산한다 — 적자·자본잠식은 "계산 불가". 모델은 목표가를 만들지 않고 인용만 한다.
결과: research/company-reports/YYYY-MM-DD-<종목>-<프롬프트>.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "research" / "company-reports"
KST = dt.timezone(dt.timedelta(hours=9))
_spec = importlib.util.spec_from_file_location("decode_gemini", ROOT / "scripts" / "decode-gemini.py")
dg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dg)

GUARD = """[자료 사용 규칙 — 프롬프트보다 우선]
- 아래 [자료]에 있는 사실만 쓴다. 자료에 없는 사실·숫자는 지어내지 말고 "자료 없음"이라 쓴다.
- 뉴스·공시를 인용할 때는 자료의 번호([N3], [D2])를 출처로 적는다.
- 프롬프트가 요구하는 기간(예: 5~10년 재무)이 자료보다 길면 있는 기간만 쓰고 그렇다고 밝힌다.
- 목표 주가·매수 구간·손절 가격처럼 네가 계산하거나 추정한 값은 "(추정)"을 붙이고 계산 근거를 적는다.
- 기준 시점: {now} KST, 시장 상태: {status}.
- 출력 필드: report(마크다운 리포트 전문) · summary(한 줄 결론) · stance(종합 판단 한 단어: 긍정/중립/신중/부정) ·
  strengths(강점 3~5개, 각 한 문장, 자료의 숫자 근거 포함) · weaknesses(약점·위험 3~5개, 같은 형식).
"""


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return json.load(dg.fetch(req, 20))


def find_stock(name):
    """→ (code, 이름, 시장) 또는 후보 목록을 보여주고 종료(모호하면 임의로 고르지 않는다 — 프롬프트 규칙)."""
    items = [i for i in get("https://ac.stock.naver.com/ac?target=stock&q=" + urllib.parse.quote(name))["items"]
             if i.get("nationCode") == "KOR"]
    exact = [i for i in items if i["name"].replace(" ", "") == name.replace(" ", "")]
    pick = exact[:1] or (items if len(items) == 1 else [])
    if not pick:
        cands = "\n".join(f"  {i['name']} ({i['code']}, {i['typeName']})" for i in items[:10]) or "  (없음)"
        sys.exit(f"'{name}' 종목을 하나로 정하지 못했다. 후보 중 정확한 이름으로 다시 실행:\n{cands}")
    return pick[0]["code"], pick[0]["name"], pick[0]["typeName"]


def rsi(closes, n=14):
    if len(closes) <= n:
        return None
    d = [b - a for a, b in zip(closes, closes[1:])][-n:]
    up, dn = sum(x for x in d if x > 0) / n, -sum(x for x in d if x < 0) / n
    return 100.0 if dn == 0 else round(100 - 100 / (1 + up / dn), 1)


def indicators(bars, nd=None):
    c = [b["closePrice"] for b in bars]
    out = {f"MA{n}": round(sum(c[-n:]) / n, nd) for n in (5, 20, 60, 120, 200) if len(c) >= n}
    out["RSI14"] = rsi(c)
    y = bars[-250:]
    out["250거래일 최고 종가"] = round(max(b["closePrice"] for b in y), nd)
    out["250거래일 최저 종가"] = round(min(b["closePrice"] for b in y), nd)
    for n in (5, 20, 60, 120):
        if len(c) > n:
            out[f"{n}거래일 수익률%"] = round((c[-1] / c[-1 - n] - 1) * 100, 2)
    v = [b["accumulatedTradingVolume"] for b in bars]
    if len(v) > 21:
        out["직전 거래일 거래량 / 20일 평균"] = round(v[-1] / (sum(v[-21:-1]) / 20), 2)
    return out


def table(rows):
    return "\n".join(" | ".join(str(x) for x in r) for r in rows)


def finance(code, kind):
    """→ {heads: ['2025.12.', '2026.12.(추정)'…], rows: {항목: [값 문자열…]}} — 표(자료)와 차트(JSON)가 같이 쓴다."""
    fi = get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}")["financeInfo"]
    heads = fi["trTitleList"]
    return {"heads": [h["title"] + ("(추정)" if h["isConsensus"] == "Y" else "") for h in heads],
            "rows": {r["title"]: [r["columns"].get(h["key"], {}).get("value", "") for h in heads] for r in fi["rowList"]}}


def fin_table(f):
    return table([["항목"] + f["heads"]] + [[k] + v for k, v in f["rows"].items()])


def num(v):
    m = re.search(r"-?[\d,]*\.?\d+", str(v or ""))
    return float(m.group().replace(",", "")) if m else None


COE, FADE, WIDE = 0.10, 10, 3      # 요구수익률·초과이익이 사라지는 햇수 · 낙관/비관이 이 배수를 넘으면 범위를 못 정한 것으로 본다. 결과를 보고 종목마다 바꾸지 않는다.


def residual(bps, roe, keep, coe=COE):
    """초과이익 모델: 주당순자산 + (ROE − 요구수익률)이 FADE 년에 걸쳐 0 으로 줄어드는 동안의 초과이익 현재가치."""
    v = b = bps
    for t in range(FADE):
        r = coe + (roe - coe) * (1 - t / FADE)
        v += b * (r - coe) / (1 + coe) ** (t + 1)
        b *= 1 + (r * keep if r > 0 else r)
    return v


def valuation(price, annual, quarter):
    """→ {cases·grid·implied·…} 또는 {why: 계산 불가 이유}. 증권사 추정치는 쓰지 않는다(실적만)."""
    def actual(f, key):
        return [num(v) for h, v in zip(f["heads"], f["rows"].get(key, [])) if "추정" not in h]
    ar, qr = actual(annual, "ROE"), actual(quarter, "ROE")
    bps = (actual(quarter, "BPS") or [None])[-1]
    if not price or bps is None or len(ar) < 3 or None in ar[-3:] or not qr or qr[-1] is None:
        return {"why": "자료 부족(3년 ROE·최근 분기 ROE·BPS 중 빈 값)"}
    if bps <= 0 or ar[-1] <= 0 or qr[-1] <= 0:
        return {"why": f"적자 또는 자본잠식(최근 연간 ROE {ar[-1]}% · 최근 분기 ROE {qr[-1]}%)"}
    eps, dps = (actual(annual, "EPS") or [None])[-1], (actual(annual, "주당배당금") or [None])[-1]
    keep = 1 - min(1, (dps or 0) / eps) if eps and eps > 0 else 1.0
    s = sorted(ar[-3:] + [qr[-1]])
    roes = {"비관": s[0], "기본": round((s[1] + s[2]) / 2, 2), "낙관": s[3]}
    val = {k: {c: round(residual(bps, r / 100, keep, c / 100)) for c in (8, 10, 12)} for k, r in roes.items()}
    lo, hi = -1.0, 3.0                       # 현재가를 설명하는 ROE — residual 은 ROE 에 단조증가
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if residual(bps, mid, keep) < price else (lo, mid)
    return {"bps": bps, "keep": round(keep * 100, 1), "price": price, "implied": round(hi * 100, 1),
            "wide": val["비관"][10] <= 0 or val["낙관"][10] / val["비관"][10] > WIDE,
            "cases": [{"name": k, "roe": roes[k], "value": val[k][10], "gap": round((val[k][10] / price - 1) * 100, 1),
                       "coe8": val[k][8], "coe12": val[k][12]} for k in roes]}


def valuation_table(v):
    if "why" in v:
        return f"계산 불가 — {v['why']}"
    if v["wide"]:            # 숫자를 주면 모델이 경고와 함께 옮겨 적는다(삼성전자 실측) — 아예 주지 않는다. 화면 표에는 있다
        return f"범위를 정할 수 없음 — 이익 변동이 커서 낙관이 비관의 {WIDE}배를 넘는다\n현재가를 설명하는 ROE% | {v['implied']}"
    return (table([["경우", "가정 ROE%", "주당 가치(원, 요구수익률 10%)", "현재가 대비%", "요구수익률 8%이면", "요구수익률 12%이면"]]
                  + [[c["name"], c["roe"], c["value"], c["gap"], c["coe8"], c["coe12"]] for c in v["cases"]])
            + f"\n현재가를 설명하는 ROE% | {v['implied']}\n가정: 주당순자산 {v['bps']:.0f}원에서 시작 · ROE 는 최근 3개 연도와 최근 분기 값의 최저·중간·최고 · "
              f"초과이익은 {FADE}년에 걸쳐 0 · 이익 유보율 {v['keep']}% · 증권사 추정치 미사용")


def peers(code, integ, annual):
    """네이버가 고른 동종 업계 종목과 나란히. 못 받은 종목은 건너뛴다(리포트를 막지 않는다)."""
    def row(name, info, f):
        inf = {t["key"]: t["value"] for t in info["totalInfos"]}
        ix = [i for i, h in enumerate(f["heads"]) if "추정" not in h]
        at = lambda key, n=-1: num((f["rows"].get(key) or [None] * len(f["heads"]))[ix[n]]) if len(ix) >= -n else None
        s0, s1 = at("매출액", -2), at("매출액")
        return {"name": name, "cap": inf.get("시총", "-"), "per": num(inf.get("PER")), "pbr": num(inf.get("PBR")), "roe": at("ROE"),
                "opm": at("영업이익률"), "growth": round((s1 / s0 - 1) * 100, 1) if s0 and s1 and s0 > 0 else None,
                "year": f["heads"][ix[-1]] if ix else "-"}
    out = [row(integ["stockName"], integ, annual)]
    for p in (integ.get("industryCompareInfo") or [])[:5]:
        if p["itemCode"] == code:
            continue
        try:
            out.append(row(p["stockName"], get(f"https://m.stock.naver.com/api/stock/{p['itemCode']}/integration"), finance(p["itemCode"], "annual")))
        except Exception as e:               # noqa: BLE001 — 비교표 한 줄 때문에 리포트를 버리지 않는다
            print(f"비교 종목 {p['stockName']} 건너뜀: {type(e).__name__}", file=sys.stderr)
    return out if len(out) > 1 else []


def peers_table(ps):
    d = lambda x: "자료 없음" if x is None else x
    return table([["종목", "시총", "PER", "PBR", "ROE%", "영업이익률%", "매출 성장%", "실적 연도"]]
                 + [[p["name"], p["cap"], d(p["per"]), d(p["pbr"]), d(p["roe"]), d(p["opm"]), d(p["growth"]), p["year"]] for p in ps]) if ps else "자료 없음"


def change(cur, base):
    """억원 두 값 → 글자. 적자가 끼면 %가 뜻이 없어 말로 쓴다."""
    if cur is None or base is None:
        return "자료 없음"
    if base <= 0:
        return "흑자 전환" if cur > 0 else "적자 축소" if cur > base else "적자 확대" if cur < base else "변화 없음"
    return "적자 전환" if cur < 0 else f"{(cur / base - 1) * 100:+.1f}%"


def earnings(quarter):
    """최근 확정 분기를 전년 같은 분기·직전 분기와 비교. 추정치 열은 쓰지 않는다."""
    act = [(h, i) for i, h in enumerate(quarter["heads"]) if "추정" not in h]
    if not act:
        return None
    ym = lambda h: tuple(int(x) for x in h.strip(".").split("."))
    at = {ym(h): i for h, i in act}
    y, m = ym(act[-1][0])
    prev = (y, m - 3) if m > 3 else (y - 1, m + 9)
    rows = []
    for k in ("매출액", "영업이익", "당기순이익", "영업이익률"):
        vals = quarter["rows"].get(k) or []
        g = lambda key: num(vals[at[key]]) if key in at and at[key] < len(vals) else None
        c, a, b = g((y, m)), g((y - 1, m)), g(prev)
        d = (lambda c, x: "자료 없음" if c is None or x is None else f"{c - x:+.1f}%p") if k == "영업이익률" else change
        rows.append({"item": k, "cur": c, "yoy": d(c, a), "qoq": d(c, b)})
    return {"period": f"{y}.{m:02d}", "rows": rows}


def earnings_table(e):
    return table([["항목(억원·%)", f"{e['period']} 분기", "전년 같은 분기 대비", "직전 분기 대비"]]
                 + [[r["item"], "자료 없음" if r["cur"] is None else r["cur"], r["yoy"], r["qoq"]] for r in e["rows"]]) if e else "자료 없음"


DECODE_URL = "https://wonithink-a11y.github.io/stock/data/decode/{}.json"   # decode.yml 이 매일 갱신 — 로컬 사본은 낡을 수 있다


def filing(code, period):
    """정기보고서 본문 해독(원문과 인용 대조를 통과한 항목만) → {report, date, stale, items}. 없으면 None."""
    try:
        d = get(DECODE_URL.format(code))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    m = re.search(r"\((\d{4}\.\d{2})\)", d.get("reportNm") or "")
    return {"report": (d.get("reportNm") or "").strip(), "date": d.get("rceptDt"), "rcept": d.get("rceptNo"),
            "stale": bool(m and period and m.group(1) < period),
            "items": [{k: i.get(k) for k in ("section", "claim", "stage", "quote")} for i in d.get("items") or []]}


def filing_table(f):
    if not f or not f["items"]:
        return "자료 없음"
    return (f"출처: {f['report']} (접수 {f['date']})" + (" — ★ 최근 분기 보고서가 아니다. 낡은 내용일 수 있다" if f["stale"] else "") + "\n"
            + "\n".join(f"[F{n}] ({dg.SECTIONS.get(i['section'], i['section']).split(' — ')[0]}) {i['claim']} :: 원문 \"{' / '.join((i['quote'] or '').split(chr(10)))}\""
                        for n, i in enumerate(f["items"], 1)))


def bad_cites(report, f):
    """리포트가 인용한 [F번호] 중 자료에 없는 것."""
    n = len(f["items"]) if f else 0
    return sorted({int(x) for x in re.findall(r"\bF(\d+)\b", report) if not 1 <= int(x) <= n})


COMPANY_GUARD = """- 리포트에 '실적 변화와 원인' 절을 넣는다: '최근 분기 실적 변화' 표의 값, 좋아진 점, 문제점. 각 문장 끝에 근거 번호([F3])를 적는다.
  실적이 변한 **원인**은 '정기보고서 본문' 항목에 근거가 있을 때만 쓴다. 없으면 "보고서 인용에 원인 설명 없음"이라 쓴다. 추측으로 채우지 않는다.
  어느 쪽이든 '관련 사실'로 제품 가격·물량·점유율·수주·고객·위험 항목 가운데 실적과 관계있는 것을 2~4개, 번호와 함께 적는다(원인이라고 단정하지 않는다).
  정기보고서가 낡았다는 표시(★)가 있으면 그 사실을 먼저 밝힌다.
- 목표 주가·적정 주가는 네가 만들지 않는다. [자료]의 '적정 주가 범위(코드 계산)'를 세 경우 그대로 인용하고 가정도 함께 적는다.
  그 절이 "계산 불가"나 "범위를 정할 수 없음"이면 목표 주가 자리에 그 말과 이유, (있으면) 현재가를 설명하는 ROE 만 쓴다. 52주 최고가나 이동평균을 목표 주가의 근거로 쓰지 않는다.
- 동종 업계 비교는 '동종 업계 비교' 표의 값만 쓴다. 비교 종목은 네이버 분류라 사업이 다를 수 있음을 밝힌다.
"""


def collect(code):
    now = dt.datetime.now(KST)
    basic = get(f"https://m.stock.naver.com/api/stock/{code}/basic")
    integ = get(f"https://m.stock.naver.com/api/stock/{code}/integration")
    a = (now - dt.timedelta(days=420)).strftime("%Y%m%d")
    bars = get(f"https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={a}0000"
               f"&endDateTime={now:%Y%m%d}2359")
    trend = get(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=10&page=1")
    news = [i for g in get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=20&page=1") for i in g["items"]]
    disc = get(f"https://m.stock.naver.com/api/stock/{code}/disclosure?pageSize=15&page=1")
    status = basic.get("marketStatus", "")
    annual, quarter = finance(code, "annual"), finance(code, "quarter")
    # 장중이면 오늘 봉은 미완성이다 — 직전 거래일·지표에서 뺀다(첫 실행: 모델이 오늘 누적을 '직전 거래일 거래량'으로 적었다)
    done = bars[:-1] if status != "CLOSE" and bars[-1]["localDate"] == f"{now:%Y%m%d}" else bars
    val, comp = valuation(num(basic["closePrice"]), annual, quarter), peers(code, integ, annual)
    earn = earnings(quarter)
    doc = filing(code, earn and earn["period"])
    sec = {
        "최근 분기 실적 변화(코드 계산)": earnings_table(earn),
        "정기보고서 본문(인용은 코드가 DART 원문과 대조해 통과한 것만)": filing_table(doc),
        "적정 주가 범위(코드 계산, 초과이익 모델 — 가정에 따라 크게 달라지는 참고값)": valuation_table(val),
        "동종 업계 비교(네이버 분류, 재무는 최근 확정 연도)": peers_table(comp),
        "가격(네이버 basic·integration)": table(
            [["현재가/최근가", basic["closePrice"]], ["전일 대비(네이버 기준가 대비)", basic["compareToPreviousClosePrice"]],
             ["등락률%", basic["fluctuationsRatio"]], ["시장 상태", status], ["체결 시각", basic.get("localTradedAt", "")]]
            + [[t["key"], t["value"] + (f" ({t['valueDesc']})" if t.get("valueDesc") else "")] for t in integ["totalInfos"]]),
        f"직전 거래일 {done[-1]['localDate']}": table(
            [["KRX 정규장 종가(네이버 '전일'·'전일 대비'의 기준가와 다를 수 있다 — 시간외·NXT 반영)", int(done[-1]["closePrice"])], ["거래량(KRX 일봉)", done[-1]["accumulatedTradingVolume"]]]
            + ([["오늘 진행 중 누적 거래량(KRX 일봉)", bars[-1]["accumulatedTradingVolume"]]] if done is not bars else [])),
        "코드 계산 지표(완성된 일봉만, 오늘 진행 중인 봉 제외)": table(indicators(done).items()),
        "최근 일봉 20개(날짜·시가·고가·저가·종가·거래량)": table(
            [[b["localDate"], int(b["openPrice"]), int(b["highPrice"]), int(b["lowPrice"]), int(b["closePrice"]),
              b["accumulatedTradingVolume"]] for b in bars[-20:]]),
        "투자자별 순매수 수량 10일(날짜·외국인·기관·개인·외인보유율·종가)": table(
            [[t["bizdate"], t["foreignerPureBuyQuant"], t["organPureBuyQuant"], t["individualPureBuyQuant"],
              t["foreignerHoldRatio"], t["closePrice"]] for t in trend]),
        "연간 재무(억원·%, 네이버 finance/annual)": fin_table(annual),
        "분기 재무(억원·%, 네이버 finance/quarter)": fin_table(quarter),
        "뉴스(네이버 금융 종목 뉴스)": "\n".join(
            f"[N{n}] {i['datetime'][:4]}-{i['datetime'][4:6]}-{i['datetime'][6:8]} {i['officeName']} — {i.get('titleFull') or i['title']} :: {i.get('body', '')} "
            f"({i.get('mobileNewsUrl', '')})" for n, i in enumerate(news, 1)),
        "공시(KOSCOM 경유, 네이버)": "\n".join(
            f"[D{n}] {d['datetime'][:10]} {d['title']}" for n, d in enumerate(disc, 1)),
    }
    raw = {"price": basic["closePrice"], "change": basic["compareToPreviousClosePrice"], "pct": basic["fluctuationsRatio"],
           "status": status, "tradedAt": basic.get("localTradedAt", ""),
           "infos": {t["key"]: t["value"] for t in integ["totalInfos"]}, "ind": indicators(done),
           "bars": [[b["localDate"], b["closePrice"], b["accumulatedTradingVolume"]] for b in bars[-260:]],
           "trend": [[t["bizdate"], t["foreignerPureBuyQuant"], t["organPureBuyQuant"], t["individualPureBuyQuant"]] for t in trend],
           "annual": annual, "quarter": quarter, "valuation": val, "peers": comp, "earnings": earn, "filing": doc,
           "news": [[i["datetime"][:8], i["officeName"], i.get("titleFull") or i["title"], i.get("mobileNewsUrl", "")] for i in news],
           "disc": [[d["datetime"][:10], d["title"]] for d in disc]}
    return now, status, sec, news, raw


_LIST = {"type": "ARRAY", "items": {"type": "STRING"}}
REPORT_SCHEMA = {"type": "OBJECT", "required": ["report", "summary", "stance", "strengths", "weaknesses"], "properties": {
    "report": {"type": "STRING"}, "summary": {"type": "STRING"}, "stance": {"type": "STRING", "enum": ["긍정", "중립", "신중", "부정"]},
    "strengths": _LIST, "weaknesses": _LIST}}
DATA = HERE / "data"


def save_data(md_path, data):
    """웹페이지 차트용 구조화 자료 — research/company-reports/data/<리포트 파일 이름>.json"""
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"{md_path.stem}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def ask(full, model):
    """Gemini → (마크다운 리포트, {summary·stance·strengths·weaknesses}, usage). 줄바꿈이 거의 없으면(제목·표가 한 줄로 뭉침 — 보안주 섹터 첫 실행) 한 번 다시 요청한다."""
    key = dg.load_env().get("GEMINI_API_KEY") or sys.exit("GEMINI_API_KEY 없음(.env)")
    for attempt in range(2):
        extra = "" if attempt == 0 else "\n\n[형식 재요청] 직전 응답이 줄바꿈 없이 한 줄이었다. 제목·표 행·목록 항목마다 실제 줄바꿈을 넣어라."
        out, usage = dg.gemini(full + extra, key, model, schema=REPORT_SCHEMA, temperature=0.3)
        report = re.sub(r"\\+(?=\n|$)", "", out["report"]).strip()   # 모델이 줄 끝에 \ 를 붙여 보낸다(첫 aitas 실행)
        if report.count("\n") >= 10:
            break
    return report, {k: out.get(k) for k in ("summary", "stance", "strengths", "weaknesses")}, usage


def appendix(evidence):
    """리포트 끝 부록 — 모델이 본 원자료 그대로. 웹페이지(build-research-pages.py)가 접어서 보여준다."""
    return "\n\n## 부록: 조사 자료 (리포트가 근거로 쓴 원자료)\n" + ("\n" + evidence).replace("\n## ", "\n### ") + "\n"


def unsourced(report, evidence):
    """리포트 숫자 중 자료에 글자로 없는 것 — 모델이 계산·추정했거나 틀린 값."""
    have = {n.replace(",", "") for n in dg.numbers(evidence)}
    seen, out = set(), []
    for n in dg.numbers(report):
        k = n.replace(",", "")
        if k not in have and k not in seen and len(k.replace(".", "")) >= 3:   # 1~2자리(순번·항목번호)는 소음
            seen.add(k)
            out.append(n)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("company", nargs="?")
    ap.add_argument("--prompt", default="quick", choices=["quick", "aitas", "tenbagger", "seeker", "alpha"])
    ap.add_argument("--model", default=dg.MODEL)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.company:
        ap.error("회사명을 넣는다")
    code, name, market = find_stock(a.company)
    now, status, sec, news, raw = collect(code)
    evidence = "\n\n".join(f"## {k}\n{v}" for k, v in sec.items())
    user = (HERE / "prompts" / f"{a.prompt}.v1.txt").read_text(encoding="utf-8").replace("{사용자가 입력한 회사명}", a.company)
    full = (GUARD.format(now=f"{now:%Y-%m-%d %H:%M}", status=status) + COMPANY_GUARD + "\n" + user
            + f"\n\n[분석 대상] {a.company} → {name} ({code}, {market})\n\n[자료]\n{evidence}")
    report, extras, usage = ask(full, a.model)
    extra = unsourced(report, evidence)
    wrong = bad_cites(report, raw["filing"])
    tail = ((f"\n\n없는 공시 근거 번호를 인용함(믿지 말 것): {', '.join(f'F{n}' for n in wrong)}" if wrong else "") + f"\n\n---\n자료에 없는 숫자 {len(extra)}개(모델이 계산·추정했거나 틀린 값 — 검증 안 됨): "
            + (", ".join(extra) if extra else "없음")
            + f"\n\n생성: {now:%Y-%m-%d %H:%M} KST · {a.model} · 프롬프트 {a.prompt}.v1 · 토큰 {usage.get('totalTokenCount')}"
            + " · 자료 네이버 금융(뉴스 " + str(len(news)) + "건)")
    HERE.mkdir(parents=True, exist_ok=True)
    path = HERE / f"{now:%Y-%m-%d}-{name}-{a.prompt}.md"
    path.write_text(f"# {name} ({code}) — {a.prompt}\n\n" + report + tail + appendix(evidence), encoding="utf-8")
    save_data(path, {"kind": "company", "name": name, "code": code, "market": market, "prompt": a.prompt,
                     "asOf": f"{now:%Y-%m-%d %H:%M}", "unsourced": extra, **extras, **raw})
    print(path)


def selftest():
    bars = [{"closePrice": 100 + i, "accumulatedTradingVolume": 10} for i in range(30)]
    bars[-1]["accumulatedTradingVolume"] = 30
    ind = indicators(bars)
    assert ind["MA5"] == 127 and ind["RSI14"] == 100.0 and ind["직전 거래일 거래량 / 20일 평균"] == 3.0, ind
    assert rsi([1, 2, 1, 2] * 5) == 50.0
    assert unsourced("현재가 20,200원, 목표 26,000원, 1. 항목", "현재가 20200") == ["26,000"]
    assert abs(residual(1000, COE, .5) - 1000) < 1e-9                       # ROE = 요구수익률이면 가치 = 순자산
    q5 = {"heads": ["2025.09.", "2025.12.", "2026.03.", "2026.06.", "2026.09.", "2026.12.(추정)"],
          "rows": {"매출액": ["100", "1", "1", "200", "150", "9"], "영업이익": ["-10", "1", "1", "5", "20", "9"], "영업이익률": ["-10", "1", "1", "2.5", "13.3", "9"]}}
    e = earnings(q5)
    assert e["period"] == "2026.09" and [(r["yoy"], r["qoq"]) for r in e["rows"]] == [
        ("+50.0%", "-25.0%"), ("흑자 전환", "+300.0%"), ("자료 없음", "자료 없음"), ("+23.3%p", "+10.8%p")], e
    assert change(-5, 10) == "적자 전환" and change(-5, -10) == "적자 축소" and change(-20, -10) == "적자 확대"
    assert earnings({"heads": ["2025.12.", "2026.03."], "rows": {"매출액": ["100", "110"]}})["rows"][0]["qoq"] == "+10.0%"      # 해를 넘는 직전 분기
    assert bad_cites("좋다[F1], 나쁘다[F2, F9]", {"items": [1, 2]}) == [9] and bad_cites("[F1]", None) == [1]
    b, pv = 1000, 0                                                         # 배당 할인으로 따로 계산해도 같은 값이어야 한다
    for t in range(FADE):
        r = COE + (.2 - COE) * (1 - t / FADE)
        pv += b * r * .4 / (1 + COE) ** (t + 1)
        b *= 1 + r * .6
    assert abs(residual(1000, .2, .6) - (pv + b / (1 + COE) ** FADE)) < 1e-6
    f = lambda roe, **k: {"heads": ["2023.12.", "2024.12.", "2025.12.", "2026.12.(추정)"], "rows": {"ROE": roe, **k}}
    q = {"heads": ["2026.09.", "2026.12.(추정)"], "rows": {"ROE": ["12", "99"], "BPS": ["1,000", "9,999"]}}
    v = valuation(1000, f(["8", "10", "14", "99"], EPS=["1", "1", "100", "1"], 주당배당금=["-", "-", "50", "1"]), q)
    assert [c["roe"] for c in v["cases"]] == [8, 11, 14] and v["bps"] == 1000 and v["keep"] == 50.0, v       # 추정치 열은 안 쓴다
    assert v["cases"][0]["value"] < 1000 < v["cases"][1]["value"] < v["cases"][2]["value"] and v["implied"] == 10.0 and not v["wide"], v
    w = valuation(1000, f(["1", "10", "60", "99"]), q)
    assert w["wide"] and valuation_table(w).startswith("범위를 정할 수 없음") and "비관 |" not in valuation_table(w), w
    assert "적자" in valuation(1000, f(["8", "10", "-3", "9"]), q)["why"] and "자료 부족" in valuation(1000, f(["-", "10", "9", "9"]), q)["why"]
    assert valuation_table({"why": "x"}).startswith("계산 불가") and num("5.78배") == 5.78 and num("-1,530원") == -1530 and num("N/A") is None
    print("selftest ok")


if __name__ == "__main__":
    main()
