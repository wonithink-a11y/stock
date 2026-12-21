"""회사명 하나 → 개별 종목 리포트(Gemini 무료 등급). 조회·참고 전용 — 점수·주문에 닿지 않는다.

  python scripts/company-report.py 루닛                 # 빠른 리포트. --prompt quick·aitas·tenbagger·seeker·alpha (research/company-reports/prompts/)
  python scripts/company-report.py 루닛 --prompt aitas  # 전문가 5인 토론(prompts/aitas.v1.txt)
  python scripts/company-report.py --selftest

자료는 코드가 모은다(네이버 무료 API: 종목 검색·시세·일봉·수급·재무·뉴스·공시). 이동평균·RSI·52주 고저도 코드가 계산한다.
Gemini 는 그 자료만 보고 사용자 프롬프트대로 쓴다. 리포트의 숫자 중 자료에 없는 것은 끝에 따로 적는다
(목표 주가·매수 구간처럼 모델이 만든 값이거나 오류다 — 검증되지 않은 값이다).
결과: research/company-reports/YYYY-MM-DD-<종목>-<프롬프트>.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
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


def indicators(bars):
    c = [b["closePrice"] for b in bars]
    out = {f"MA{n}": round(sum(c[-n:]) / n) for n in (5, 20, 60, 120, 200) if len(c) >= n}
    out["RSI14"] = rsi(c)
    y = bars[-250:]
    out["250거래일 최고 종가"] = round(max(b["closePrice"] for b in y))
    out["250거래일 최저 종가"] = round(min(b["closePrice"] for b in y))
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
    sec = {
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
           "annual": annual, "quarter": quarter,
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
    full = (GUARD.format(now=f"{now:%Y-%m-%d %H:%M}", status=status) + "\n" + user
            + f"\n\n[분석 대상] {a.company} → {name} ({code}, {market})\n\n[자료]\n{evidence}")
    report, extras, usage = ask(full, a.model)
    extra = unsourced(report, evidence)
    tail = (f"\n\n---\n자료에 없는 숫자 {len(extra)}개(모델이 계산·추정했거나 틀린 값 — 검증 안 됨): "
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
    print("selftest ok")


if __name__ == "__main__":
    main()
