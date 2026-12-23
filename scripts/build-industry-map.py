#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""산업지도 -> docs/data/industry-map.json (화면 docs/research/industry-map.html)

층 구분은 config/industryMap.json(사람이 정한 분류). 여기서는 종목별 수익률과 연간 실적만 붙인다.
  수익률  sector-strength.json(관심종목) -> supply-prices.json -> 없으면 네이버·Yahoo 일봉(같은 거래일 수 규칙)
  실적    네이버 연간(매출·영업이익률, 추정치 제외) — 국내만, 7일마다 다시 받는다(직전 산출물을 캐시로 쓴다)
  수급    stock-flows.json(순매수 수량 × 종가 근사) -> 기준일까지 자료가 없으면 네이버에서 직접 받는다. 60거래일이 상한이라 6개월은 없다
  경고    매출 감소 경고 = 최신 후보 비교(research/company-reports/picks/*/pool.json 의 warn)를 그대로 읽는다
묶음 값 = 종목 수익률의 중앙값. 국내 묶음만 시장 중앙값(sector-strength benchmark)과 비교한다.
★ 관찰용 맥락 자료다. 점수·매매 규칙에 쓰지 않는다. 한 종목이 실패해도 나머지는 쓴다(실패는 failed 에).

  python scripts/build-industry-map.py
  python scripts/build-industry-map.py --selftest
"""
import datetime as dt
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
DATA = ROOT / "docs" / "data"
CONFIG = ROOT / "config" / "industryMap.json"
OUT = DATA / "industry-map.json"
PERIODS = ("1d", "1w", "1m", "3m", "6m")
KST = dt.timezone(dt.timedelta(hours=9))


def load(name):
    s = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def read(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def median(rows):
    """[{기간: 수익률}] -> 기간별 중앙값. 값이 없는 종목은 뺀다(0 으로 채우지 않는다)."""
    out = {}
    for k in PERIODS:
        xs = [r[k] for r in rows if r and r.get(k) is not None]
        out[k] = round(statistics.median(xs), 4) if xs else None
    return out


def minus(med, bench):
    return {k: round(med[k] - bench[k], 4) if med[k] is not None and bench.get(k) is not None else None for k in PERIODS}


FLOW_DAYS = {"1w": 5, "1m": 21, "3m": 60}


def flow_sums(rows, as_of):
    """일별 순매수 -> {기간: [외국인, 기관]}(원). 기준일 행이 없으면 None, 이력이 모자란 기간도 None(0 으로 채우지 않는다)."""
    rows = [r for r in rows or [] if r["date"].replace("-", "") <= as_of]
    if not rows or rows[-1]["date"].replace("-", "") != as_of:
        return None
    return {k: [sum(r[c] for r in rows[-n:]) for c in ("foreign", "institution")] if len(rows) >= n else None for k, n in FLOW_DAYS.items()}


def fin_row(m):
    """picks.metrics -> 화면에 쓰는 네 값."""
    r = lambda v: None if v is None else round(v, 1)
    return {"year": m["year"], "rev": r(m["rev"]), "growth": r(m["growth"]), "opm": r(m["opm"]), "down2": m["down2"]}


def assemble(cfg, ret, fin, warn, bench, flow={}):
    """설정 + 값 -> 산출물의 maps. 순수 함수."""
    maps = []
    for m in cfg["maps"]:
        layers = []
        for l in m["layers"]:
            groups, kst = [], []
            for g in l["groups"]:
                st = [{"id": s.get("t") or s["y"], "n": s["n"], "kr": "t" in s, "r": ret.get(s.get("t") or s["y"]),
                       "f": fin.get(s.get("t")), "warn": warn.get(s.get("t")), "w": flow.get(s.get("t"))} for s in g["stocks"]]
                kr = bool(st) and all(s["kr"] for s in st)
                med = median([s["r"] for s in st])
                ex = minus(med, bench) if kr else dict.fromkeys(PERIODS)
                kst += [s["r"] for s in st if s["kr"]]
                groups.append({"name": g["name"], "note": g.get("note"), "kr": kr, "ret": med, "ex": ex, "stocks": st})
            layers.append({**{k: l[k] for k in ("name", "icon", "earns", "next")}, "ex": minus(median(kst), bench), "groups": groups})   # ex = 층의 국내 종목 전체 중앙값 − 시장
        maps.append({"id": m["id"], "name": m["name"], "layers": layers})
    return maps


def collect():
    from fetch_macro import naver_daily, yahoo_daily
    returns, picks = load("build-supply-prices").returns, load("picks")
    fetch_flow, flows = load("build-stock-flows").fetch_supply_demand, read(DATA / "stock-flows.json", {}).get("byTicker", {})
    cfg = read(CONFIG, None)
    sec = read(DATA / "sector-strength.json", {"stocks": [], "benchmark": {}})
    ret = {s["t"]: s["r"] for s in sec["stocks"]}
    old = read(OUT, {})
    fin, failed = old.get("fin", {}), []
    today = dt.datetime.now(KST).date()
    stale = (today - dt.timedelta(days=7)).isoformat()
    ids = {s.get("t") or s["y"]: s for m in cfg["maps"] for l in m["layers"] for g in l["groups"] for s in g["stocks"]}
    us_as_of, flow, as_of = [], {}, sec.get("asOf") or ""
    for i, s in ids.items():
        kr = "t" in s
        if i not in ret:                                # supply-prices 는 하루 늦을 수 있어 날짜가 섞인다 — 직접 받는다
            try:
                rows = sorted(naver_daily(i, count=200) if kr else yahoo_daily(i))
                ret[i] = returns([c for _, c in rows])
                if not kr:
                    us_as_of.append(rows[-1][0])
            except Exception as e:
                failed.append({"id": i, "name": s["n"], "what": "price", "err": type(e).__name__})
            time.sleep(0.2)
        if kr:
            flow[i] = flow_sums(flows.get(i), as_of)
            if flow[i] is None:
                try:
                    flow[i] = flow_sums(fetch_flow(i), as_of)
                except Exception as e:
                    failed.append({"id": i, "name": s["n"], "what": "flow", "err": type(e).__name__})
                time.sleep(0.1)
        if kr and fin.get(i, {}).get("at", "") <= stale:
            try:
                fin[i] = {"at": today.isoformat(), **fin_row(picks.metrics(picks.fin(i)))}
            except Exception as e:                      # 직전 값이 있으면 그대로 둔다
                failed.append({"id": i, "name": s["n"], "what": "fin", "err": type(e).__name__})
            time.sleep(0.05)
    pools = sorted(picks.PICKS.glob("*/pool.json"))
    warn = read(pools[-1], {}).get("warn", {}) if pools else {}
    fin = {i: f for i, f in fin.items() if i in ids}
    out = {"updatedAt": dt.datetime.now(KST).isoformat(timespec="seconds"), "asOf": sec.get("asOf"), "usAsOf": max(us_as_of, default=None),
           "note": cfg["note"], "findings": cfg.get("findings", []), "benchmark": sec["benchmark"], "failed": failed, "fin": fin,
           "maps": assemble(cfg, ret, fin, warn, sec["benchmark"], flow)}
    if len([f for f in failed if f["what"] == "price"]) > len(ids) / 3:
        raise SystemExit(f"가격 실패가 너무 많다({len(failed)}) — 직전 산출물을 덮지 않는다")
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"industry-map: 지도 {len(out['maps'])} · 종목 {len(ids)} · 실패 {len(failed)} {[f['name'] for f in failed]}")


def selftest():
    cfg = read(CONFIG, None)
    for m in cfg["maps"]:
        ids = [s.get("t") or s["y"] for l in m["layers"] for g in l["groups"] for s in g["stocks"]]
        assert len(ids) == len(set(ids)), f"{m['name']}: 한 종목이 두 층에 있다"
        assert m["layers"][-1]["next"] is None and all(l["next"] for l in m["layers"][:-1]), m["name"]
        for l in m["layers"]:
            for g in l["groups"]:
                assert g["stocks"] or g.get("note"), (m["name"], g["name"])
                assert len({"t" in s for s in g["stocks"]}) <= 1, f"{g['name']}: 국내·해외를 한 묶음에 섞지 않는다"
    R = lambda v: {k: v for k in PERIODS}
    assert median([R(0.1), R(0.3), None, {**R(None)}])["1m"] == 0.2 and median([])["1d"] is None
    c = {"maps": [{"id": "x", "name": "X", "layers": [{"name": "a", "icon": "i", "earns": "e", "next": None, "groups": [
        {"name": "g", "stocks": [{"t": "1", "n": "가"}, {"t": "2", "n": "나"}]}, {"name": "u", "stocks": [{"y": "U", "n": "유"}]}]}]}]}
    g = assemble(c, {"1": R(0.1), "U": R(0.5)}, {"1": {"rev": 1}}, {"2": -30}, R(0.04))[0]["layers"][0]["groups"]
    assert g[0]["ret"]["1m"] == 0.1 and g[0]["ex"]["1m"] == 0.06 and g[0]["stocks"][1]["r"] is None and g[0]["stocks"][1]["warn"] == -30
    assert g[1]["ex"]["1m"] is None and g[1]["ret"]["1m"] == 0.5          # 해외 묶음은 국내 시장과 비교하지 않는다
    assert assemble(c, {"1": R(0.1)}, {}, {}, R(0.04))[0]["layers"][0]["ex"]["1m"] == 0.06
    day = lambda n: [{"date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "foreign": 1, "institution": -2} for i in range(n)]
    f = flow_sums(day(23), "20260121")                                    # 기준일 뒤의 이틀은 뺀다
    assert f == {"1w": [5, -10], "1m": [21, -42], "3m": None}
    assert flow_sums(day(5), "20260106") is None and flow_sums(None, "20260106") is None
    print("selftest OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else collect()
