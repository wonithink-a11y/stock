"""비트코인 투자 분석 보고서(Gemini 무료 등급, 사용자 프롬프트 btc.v1). 조회·참고 전용.

  python scripts/btc-report.py
  python scripts/btc-report.py --selftest

자료(전부 무료·키 없음) — 숫자는 코드가 계산하고 Gemini 는 해석만 한다:
  CoinMetrics community: 가격·시총·MVRV·채굴 발행액·활성 주소·해시레이트·거래 수·거래소 입출금 → MVRV Z, Puell Multiple 계산
  바이낸스 선물 공개 API: 펀딩비 30일·미결제약정 30일
  docs/data/macro.json: 금리·달러·유동성·VIX 등
  전략 백테스트(HODL·주간 DCA·가치평균 VA·200일선 모멘텀) 1·3·5년: 수익률·MDD·Sharpe·Sortino(일간, 무위험 0, 365일 연율화)
없는 것(무료 소스 없음 — 보고서에 '자료 없음'): SOPR·신규 주소·1,000BTC 고래 주소 수·채굴 난이도·기관 목표가·CPI/PPI 상관.
결과: research/company-reports/YYYY-MM-DD-BTC.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import math
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("company_report", ROOT / "scripts" / "company-report.py")
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)
dg, get = cr.dg, cr.get
OUT = ROOT / "research" / "company-reports"
CM = ["PriceUSD", "CapMrktCurUSD", "CapMVRVCur", "IssTotUSD", "AdrActCnt", "HashRate", "TxCnt", "FlowInExUSD", "FlowOutExUSD"]


def coinmetrics():
    url = (f"https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets=btc&metrics={','.join(CM)}"
           "&frequency=1d&start_time=2015-01-01&page_size=10000")
    rows = []
    while url:
        d = get(url)
        rows += d["data"]
        url = d.get("next_page_url")
    f = lambda v: float(v) if v not in (None, "") else None
    return [{"date": r["time"][:10], **{k: f(r.get(k)) for k in CM}} for r in rows]


def mdd(curve):
    peak, worst = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst * 100


def sharpe_sortino(curve):
    r = [b / a - 1 for a, b in zip(curve, curve[1:]) if a > 0]
    if len(r) < 30:
        return None, None
    mu, sd = statistics.mean(r), statistics.pstdev(r)
    down = math.sqrt(sum(min(x, 0) ** 2 for x in r) / len(r))
    k = math.sqrt(365)
    return (round(mu / sd * k, 2) if sd else None), (round(mu / down * k, 2) if down else None)


def strategies(px):
    """px: 일간 종가 목록(오래된 순). → {전략: (총수익%, MDD%, Sharpe, Sortino)}. 적립식은 투입금 대비 수익, Sharpe 없음."""
    out = {}
    out["HODL"] = ((px[-1] / px[0] - 1) * 100, mdd(px), *sharpe_sortino(px))
    units = inv = 0.0
    dca_ratio = []
    for i, p in enumerate(px):
        if i % 7 == 0:
            units, inv = units + 100 / p, inv + 100
        dca_ratio.append(units * p / inv)
    out["DCA(주간)"] = ((dca_ratio[-1] - 1) * 100, mdd(dca_ratio), None, None)
    units = bought = sold = 0.0
    va_ratio, target = [], 0.0
    for i, p in enumerate(px):
        if i % 7 == 0:
            target += 100
            diff = target - units * p                 # 목표 가치에 모자라면 사고 넘치면 판다
            units += diff / p
            bought, sold = (bought + diff, sold) if diff > 0 else (bought, sold - diff)
        va_ratio.append((units * p + sold) / bought if bought else 1)
    out["VA(가치평균)"] = ((va_ratio[-1] - 1) * 100, mdd(va_ratio), None, None)
    nav, curve = 1.0, [1.0]
    for i in range(1, len(px)):
        hold = i > 200 and px[i - 1] > sum(px[i - 201:i - 1]) / 200   # 전날 종가가 200일선 위면 보유(미래 정보 없음)
        nav *= px[i] / px[i - 1] if hold else 1
        curve.append(nav)
    out["모멘텀(200일선)"] = ((nav - 1) * 100, mdd(curve), *sharpe_sortino(curve))
    return out


def onchain(rows):
    v = lambda k: [r[k] for r in rows if r[k] is not None]
    last = rows[-1] if rows[-1]["PriceUSD"] else rows[-2]
    mcap = [r["CapMrktCurUSD"] for r in rows if r["CapMrktCurUSD"] and r["CapMVRVCur"]]
    sd = statistics.pstdev(mcap)
    z = lambda r: (r["CapMrktCurUSD"] - r["CapMrktCurUSD"] / r["CapMVRVCur"]) / sd
    iss = v("IssTotUSD")
    avg = lambda xs: sum(xs) / len(xs)
    px = v("PriceUSD")
    adr, hr, fi, fo = v("AdrActCnt"), v("HashRate"), v("FlowInExUSD"), v("FlowOutExUSD")
    pct = lambda a, b: round((a / b - 1) * 100, 1)
    return {
        "기준일": last["date"], "가격 USD": round(px[-1]), "7일%": pct(px[-1], px[-8]), "30일%": pct(px[-1], px[-31]),
        "90일%": pct(px[-1], px[-91]), "1년%": pct(px[-1], px[-366]), "200일선": round(avg(px[-200:])),
        "가격/200일선": round(px[-1] / avg(px[-200:]), 3), "역대 고점 USD": round(max(px)), "역대 고점 대비%": pct(px[-1], max(px)),
        "MVRV": round(last["CapMVRVCur"], 3), "MVRV Z-Score(시총−실현시총)/시총 표준편차, 2015~": round(z(last), 2),
        "MVRV Z 1년 전": round(z(rows[-366]), 2),
        "Puell Multiple(일 발행액/365일 평균)": round(iss[-1] / avg(iss[-365:]), 2),
        "활성 주소 30일 평균": round(avg(adr[-30:])), "활성 주소 30일 평균 vs 직전 30일%": pct(avg(adr[-30:]), avg(adr[-60:-30])),
        "활성 주소 30일 평균 vs 1년 전 30일%": pct(avg(adr[-30:]), avg(adr[-395:-365])),
        "해시레이트 30일 평균 vs 90일 전 30일%": pct(avg(hr[-30:]), avg(hr[-120:-90])),
        "해시레이트 30일 평균 vs 1년 전%": pct(avg(hr[-30:]), avg(hr[-395:-365])),
        "거래 수 30일 평균": round(avg(v("TxCnt")[-30:])),
        "거래소 순유입 30일 USD(+ 유입 우세, CoinMetrics 추정치·최근 값은 잠정)": round(sum(fi[-30:]) - sum(fo[-30:])),
        "거래소 순유입 90일 USD": round(sum(fi[-90:]) - sum(fo[-90:])),
    }


def derivatives():
    fr = get("https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=90")
    rates = [float(x["fundingRate"]) * 100 for x in fr]
    oi = get("https://fapi.binance.com/futures/data/openInterestHist?symbol=BTCUSDT&period=1d&limit=30")
    o = [float(x["sumOpenInterestValue"]) for x in oi]
    return {"펀딩비 최근 %(8시간)": round(rates[-1], 4), "펀딩비 30일 평균 %(8시간)": round(sum(rates) / len(rates), 4),
            "펀딩비 30일 중 음수 횟수": f"{sum(r < 0 for r in rates)}/{len(rates)}",
            "미결제약정 USD(바이낸스 BTCUSDT)": round(o[-1]), "미결제약정 30일 변화%": round((o[-1] / o[0] - 1) * 100, 1)}


def series(rows):
    """차트용: 가격 2년(+200일선), MVRV Z·Puell 5년 주간, 두 지표의 역대 범위."""
    r = [x for x in rows if x["PriceUSD"]]
    px = [x["PriceUSD"] for x in r]
    ma = [sum(px[i - 199:i + 1]) / 200 if i >= 199 else None for i in range(len(px))]
    mc = [x["CapMrktCurUSD"] for x in r if x["CapMrktCurUSD"] and x["CapMVRVCur"]]
    sd = statistics.pstdev(mc)
    z = [(x["date"], (x["CapMrktCurUSD"] - x["CapMrktCurUSD"] / x["CapMVRVCur"]) / sd) for x in r if x["CapMrktCurUSD"] and x["CapMVRVCur"]]
    iss = [(x["date"], x["IssTotUSD"]) for x in r if x["IssTotUSD"]]
    pu = [(iss[i][0], iss[i][1] / (sum(v for _, v in iss[i - 364:i + 1]) / 365)) for i in range(364, len(iss))]
    return {"price": [[x["date"], round(p), round(m) if m else None] for x, p, m in zip(r[-730:], px[-730:], ma[-730:])],
            "mvrvZ": [[d, round(v, 2)] for d, v in z[-1825::7]], "puell": [[d, round(v, 2)] for d, v in pu[-1825::7]],
            "mvrvZRange": [round(min(v for _, v in z), 2), round(max(v for _, v in z), 2), round(z[-1][1], 2)],
            "puellRange": [round(min(v for _, v in pu), 2), round(max(v for _, v in pu), 2), round(pu[-1][1], 2)]}


def table(d):
    return "\n".join(f"- {k}: {v}" for k, v in d.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-3.5-flash")   # flash-lite 는 19,000자 요청에 2천 자만 냈다(첫 실행)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rows = coinmetrics()
    px = [r["PriceUSD"] for r in rows if r["PriceUSD"]]
    bt, strat = [], []
    for y in (1, 3, 5):
        for name, (ret, dd, sh, so) in strategies(px[-365 * y - 1:]).items():
            strat.append({"years": y, "name": name, "ret": round(ret, 1), "mdd": round(dd, 1), "sharpe": sh, "sortino": so})
            bt.append(f"- {y}년 · {name}: 수익 {ret:+.1f}% · MDD {dd:.1f}% · Sharpe {sh if sh is not None else '-'} · Sortino {so if so is not None else '-'}")
    macro = json.loads((ROOT / "docs/data/macro.json").read_text(encoding="utf-8"))["indicators"]
    now = dt.datetime.now(cr.KST)
    oc, dv = onchain(rows), derivatives()
    evidence = (f"## 가격·온체인(CoinMetrics community, 코드 계산)\n{table(oc)}\n\n"
                f"## 파생상품(바이낸스 선물 공개 API)\n{table(dv)}\n\n"
                "## 전략 백테스트(코드 계산 · 일간 종가 · 수수료·세금 제외 · 적립식 수익은 투입금 대비, 적립식 Sharpe 는 현금흐름 때문에 산출 안 함)\n"
                + "\n".join(bt)
                + "\n\n## 매크로(docs/data/macro.json)\n" + "\n".join(f"- {i['key']}: {i.get('display')} ({i.get('asOf')})" for i in macro)
                + "\n\n## 무료 소스가 없어 받지 못한 것\n- SOPR · 신규 주소 증가율 · 1,000 BTC 이상 고래 주소 수 · 채굴 난이도 · 주요 기관 목표가 · CPI/PPI 와의 상관 · 규제 입법 현황")
    user = (OUT / "prompts" / "btc.v1.txt").read_text(encoding="utf-8")
    full = cr.GUARD.format(now=f"{now:%Y-%m-%d %H:%M}", status="24시간 시장") + "\n" + user + f"\n\n[자료]\n{evidence}"
    report, extras, usage = cr.ask(full, a.model)
    extra = cr.unsourced(report, evidence)
    tail = (f"\n\n---\n자료에 없는 숫자 {len(extra)}개(모델이 계산·추정했거나 틀린 값 — 검증 안 됨): {', '.join(extra) or '없음'}"
            f"\n\n생성: {now:%Y-%m-%d %H:%M} KST · {a.model} · 프롬프트 btc.v1 · 토큰 {usage.get('totalTokenCount')} · 자료 CoinMetrics·바이낸스·macro.json")
    path = OUT / f"{now:%Y-%m-%d}-BTC.md"
    path.write_text("# 비트코인(BTC) 투자 분석\n\n" + report + tail + cr.appendix(evidence), encoding="utf-8")
    cr.save_data(path, {"kind": "btc", "asOf": f"{now:%Y-%m-%d %H:%M}", "onchain": oc, "deriv": dv, "strat": strat,
                        "unsourced": extra, **series(rows), **extras})
    print(path)


def selftest():
    assert round(mdd([1, 2, 1, 3]), 6) == -50.0
    up = [100 * 1.001 ** i for i in range(400)]
    s = strategies(up)
    assert s["HODL"][1] == 0 and s["HODL"][0] > 0 and s["모멘텀(200일선)"][0] > 0, s
    assert abs(s["DCA(주간)"][0]) < s["HODL"][0]                  # 오르기만 하면 적립식이 일시불보다 덜 번다
    flat = [100.0] * 400
    assert all(abs(v[0]) < 1e-9 for v in strategies(flat).values())
    print("selftest ok")


if __name__ == "__main__":
    main()
