"""관찰표 v2: v1(observations.csv)의 1년 합·성장률만 기준 검사를 거쳐 다시 계산한다. 규칙은 CALC-RULES-v2.md. 관찰 전용(점수·순위 없음).

  python .../observe_v2.py 2026-12-28   # v1 표가 있는 날짜 → observations-v2.csv · observations-v2-changes.csv · restatement-check-v2.csv. 이미 있으면 거부
  python .../observe_v2.py --selftest
"""
import csv
import sys
from collections import Counter
from datetime import date

import observe as O
from observe import HERE, U, fact, net

COLS1 = O.COLS
OUT, CHG, CHK = (HERE / f for f in ("observations-v2.csv", "observations-v2-changes.csv", "restatement-check-v2.csv"))
DISC = ["IncomeLossFromDiscontinuedOperationsNetOfTax", "IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity", "DisposalGroupIncludingDiscontinuedOperationRevenue",
        "AssetsOfDisposalGroupIncludingDiscontinuedOperationCurrent", "DisposalGroupIncludingDiscontinuedOperationAssetsCurrent"]
CAUSE = {"2026-12-28": {   # 자동으로 가를 수 없어 원문·공시로 확인한 원인
    "RJET": ("사업 범위 변경", "2025-11 Mesa·Republic 합병으로 보고 주체가 바뀜"),
    "GPRE": ("과거 공시 정정", "오류 정정이 아니라 세액공제(45Z)를 원가에서 빼는 회계 방법 변경의 소급 적용")}}
gap = lambda a, b: (date.fromisoformat(b) - date.fromisoformat(a)).days  # noqa: E731


def moved(rows, key, day, scale):
    """그 기간 값이 day 까지의 마지막 값과 지금 값이 다른가. 견줄 옛 값이 없으면 None."""
    r = sorted((x for x in rows if (x[0], x[1]) == key), key=lambda x: x[3])
    old = [x for x in r if x[3] <= day]
    if not old:
        return None
    a, b = old[-1][2], r[-1][2]
    return abs(a - b) > .005 * abs(a) and abs(a - b) > .001 * scale


def parts(rows, end):
    """1년을 만드는 기간들: (연간,) 또는 (작년 연간, 올해 누적, 작년 누적)."""
    ks = {(x[0], x[1]) for x in rows if x[0]}
    ann = [k for k in ks if 350 <= gap(*k) <= 380]
    if (a := [k for k in ann if k[1] == end]):
        return (max(a),)
    for y in sorted((k for k in ks if k[1] == end and 75 <= gap(*k) <= 290), key=lambda k: -gap(*k)):
        for f in (k for k in ann if 0 <= gap(k[1], y[0]) <= 7):
            for p in ks:
                if abs(gap(p[0], f[0])) <= 7 and 350 <= gap(p[1], end) <= 380 and abs(gap(*p) - gap(*y)) <= 10:
                    return f, y, p
    return None


def before(rows, fy):
    """바로 전 회계연도의 연간 기간"""
    return next((k for k in {(x[0], x[1]) for x in rows if x[0]} if 350 <= gap(*k) <= 380 and 0 <= gap(k[1], fy[0]) <= 7), None)


def first_day(rows, key):
    return min(x[3] for x in rows if (x[0], x[1]) == key)


def year2(rows, end, scale, prev=False):
    """→ (상태, 값, 공개일, 접수번호들, 이유). 상태: ok · mixed · nocheck · nodata"""
    p = parts(rows, end)
    if not p:
        return "nodata", None, "", [], f"{end} 까지 1년을 만들 연간·누적 값 없음"
    fs = [fact(rows, k) for k in p]
    v = fs[0]["v"] + (fs[1]["v"] - fs[2]["v"] if len(p) == 3 else 0)
    pub, acc = max(f["pub"] for f in fs), sorted({a for f in fs for a in f["acc"]})
    if len(p) == 1:
        return "ok", v, pub, acc, "연간 보고서 값"
    fy, _, py = p
    day = first_day(rows, fy)
    m = moved(rows, py, day, scale)
    fy_moved = bool(moved(rows, fy, day, scale))                                  # 연간 값이 나중에 고쳐졌나
    if prev:                                                                      # 작년 1년: 연간·누적이 함께 바뀌었거나 함께 그대로여야 한다
        if m is None:
            return "nocheck", v, pub, acc, "견줄 옛 누적값 없음"
        if m != fy_moved:
            return "mixed", None, pub, acc, f"{fy[1]} 연간과 {py[1]} 누적의 기준이 다름"
        return "ok", v, pub, acc, ""
    if m is None:
        return "nocheck", v, pub, acc, "연간 보고서 전에 낸 작년 누적값이 없어 기준을 견줄 수 없음"
    if m and not fy_moved:
        b = before(rows, fy)
        if not (b and moved(rows, b, (date.fromisoformat(day) - O.dt.timedelta(1)).isoformat(), scale)):
            r = sorted((x for x in rows if (x[0], x[1]) == py), key=lambda x: x[3])
            return "mixed", None, pub, acc, f"{py[1]} 누적이 {[x for x in r if x[3] <= day][-1][2]:.0f} → {r[-1][2]:.0f} 로 다시 공시됨({r[-1][3]}), {fy[1]} 연간이 같은 기준으로 고쳐졌다는 근거 없음"
    return "ok", v, pub, acc, ""


def quarter_pair(rows, end, prev, scale):
    """분기 전년 대비: 같은 보고서에 나란히 있거나, 쓰인 기간 값이 한 번도 바뀌지 않았어야 한다."""
    q, p = O.quarter(rows, end), O.quarter(rows, prev)
    a = {x[4]: x[2] for x in rows if (x[0], x[1]) == (q["start"], end)}
    b = {x[4]: x[2] for x in rows if (x[0], x[1]) == (p["start"], prev)}
    if not q["calc"] and not p["calc"] and any(a[i] == q["v"] and b[i] == p["v"] for i in a.keys() & b.keys()):
        return "ok", q, p
    used = {(x[0], x[1]) for x in rows if x[0] and x[1] in (end, q["start"], prev, p["start"])}
    return ("mixed" if any(moved(rows, k, first_day(rows, k), scale) for k in used) else "ok"), q, p


WORST = ["ok", "nocheck", "nodata", "mixed"]
worst = lambda *s: max(s, key=WORST.index)  # noqa: E731


def recompute(m, obs, run, V):
    """V = v1 의 {지표: 줄}. → {지표: (상태, v2 값, 공개일, 접수번호, 이유)}"""
    raw = net.cached(run, f"obs/{m['cik']}", f"{net.SEC}api/xbrl/companyfacts/CIK{m['cik']:010d}.json", trim=O.trim)
    F = {t: [tuple(x) for x in r if x[3] <= obs] for t, r in raw.items()}
    T, E, scale = V["revenue_ttm"]["xbrl_tag"], V["revenue_ttm"]["period_end"], abs(float(V["revenue_ttm"]["value"]))
    P = next(w for w in V["revenue_q_yoy"]["note"].split())
    y = year2(F[T], E, scale)
    y0 = year2(F[T], P, scale, True)
    out = {"revenue_ttm": y}

    def ratio(k, a, b, f):
        s = worst(a[0], b[0])
        out[k] = (s, f(a[1], b[1]) if s in ("ok", "nocheck") else None, max(a[2], b[2]), sorted(set(a[3] + b[3])), " / ".join(dict.fromkeys(x[4] for x in (a, b) if x[0] != "ok")))
    ratio("revenue_ttm_yoy", y, y0, lambda a, b: a / b - 1)
    s, q, p = quarter_pair(F[T], E, P, scale)
    out["revenue_q_yoy"] = (s, q["v"] / p["v"] - 1 if s == "ok" else None, max(q["pub"], p["pub"]), sorted(set(q["acc"] + p["acc"])), "" if s == "ok" else "두 분기의 기준이 다름")
    if V["gross_profit_ttm"]["value"]:
        tag = V["gross_profit_ttm"]["xbrl_tag"]
        if tag == "GrossProfit":
            g = year2(F[tag], E, scale)
        else:
            c = year2(F[tag.split("|")[1]], E, scale)
            ratio("gross_profit_ttm", y, c, lambda a, b: a - b)
            g = out["gross_profit_ttm"]
        out["gross_profit_ttm"] = g
        ratio("gross_margin_ttm", g, y, lambda a, b: a / b)
        if V["market_cap_to_gross_profit"]["value"]:
            cap = V["market_cap"]
            ratio("market_cap_to_gross_profit", ("ok", float(cap["value"]), cap["published_at"], cap["accession"].split("|"), ""), g, lambda a, b: a / b)
    if V["rd_ttm"]["value"]:
        out["rd_ttm"] = year2(F[V["rd_ttm"]["xbrl_tag"]], E, scale)
        ratio("rd_to_revenue", out["rd_ttm"], y, lambda a, b: a / b)
    if V["cfo_ttm"]["value"]:
        out["cfo_ttm"] = year2(F[V["cfo_ttm"]["xbrl_tag"]], E, scale)
    return out


def events(m, obs, run):
    """중단사업 공시 · 정정 보고서 · 4.02 (2025-01 ~ 관찰일)"""
    d = net.cached(run, f"disc/{m['cik']}", f"{net.SEC}api/xbrl/companyfacts/CIK{m['cik']:010d}.json",
                   trim=lambda j: sorted({(t, x["end"], x["filed"]) for t in DISC for u in j["facts"].get("us-gaap", {}).get(t, {}).get("units", {}).values() for x in u if x["val"]}))
    f = [z for z in net.submission("2026-12", m["cik"])["filings"] if "2025-01-01" <= z[1] <= obs]
    return {"disc": sorted({x[2] for x in d if x[1] >= "2025-01-01" and "2025-01-01" <= x[2] <= obs}),
            "amend": [f"{z[0]} {z[1]}" for z in f if z[0] in ("10-K/A", "10-Q/A")], "nonreliance": [z[1] for z in f if "4.02" in (z[3] or "")],
            "deal": [z[1] for z in f if z[0].startswith("8-K") and "2.01" in (z[3] or "")]}


def main(obs):
    old = [r for r in csv.DictReader(O.OUT.open(encoding="utf-8")) if r["observation_date"] == obs]
    if not old:
        sys.exit("그 날짜의 v1 표가 없다 — observe.py 를 먼저 돌린다")
    if any(p.exists() and any(r["observation_date"] == obs for r in csv.DictReader(p.open(encoding="utf-8"))) for p in (OUT, CHG, CHK)):
        sys.exit(f"{obs} 는 이미 있다 — 관찰값은 고치지 않는다")
    V = {}
    for r in old:
        V.setdefault(int(r["cik"]), {})[r["metric"]] = r
    ms = [{"cik": c, "ticker": v["revenue_q"]["ticker"], "group": v["revenue_q"]["group"]} for c, v in V.items()]
    ok = [m for m in ms if V[m["cik"]]["revenue_ttm"]["value"]]
    new = dict(zip([m["cik"] for m in ok], net.many(lambda m: recompute(m, obs, "obs-" + obs, V[m["cik"]]), ok)))
    ev = dict(zip([m["cik"] for m in ms], net.many(lambda m: events(m, obs, "obs-" + obs), ms)))
    rows, chg, chk = [], [], []
    for r in old:
        r = dict(r)
        x = new.get(int(r["cik"]), {}).get(r["metric"])
        if x and r["value"]:
            s, v, pub, acc, why = x
            v1 = float(r["value"])
            same = v is not None and abs(v - v1) <= 1e-6 * abs(v1) + 1e-6
            if s != "ok" or not same:
                e = ev[int(r["cik"])]
                size = abs(v - v1) < .005 * abs(v1) or (r["unit"] == "ratio" and abs(v - v1) < .0005) if v is not None else None
                cause = "검사 불가" if s == "nocheck" else "자료 없음" if s == "nodata" else "계산·수집 오류" if s == "ok" else \
                    "사업 범위 변경" if e["disc"] else "과거 공시 정정" if e["nonreliance"] else "판별 불가"
                if s == "mixed" and r["ticker"] in CAUSE.get(obs, {}):
                    cause, more = CAUSE[obs][r["ticker"]]
                    why += " · " + more
                chg.append({"observation_date": obs, "group": r["group"], "ticker": r["ticker"], "cik": r["cik"], "metric": r["metric"], "v1_value": r["value"], "v1_status": r["status"],
                            "v2_value": "" if v is None else round(v, 6), "v2_status": "DERIVED" if s == "ok" else "UNVERIFIED",
                            "change_pct": "" if v is None or not v1 else round(100 * (v / v1 - 1), 4), "cause": cause, "size": "" if size is None else "0.5% 미만" if size else "0.5% 이상", "reason": why})
                r.update(value=chg[-1]["v2_value"], status=chg[-1]["v2_status"], published_at=pub, accession="|".join(acc), note=why or "연간 + 올해 누적 − 작년 누적")
        rows.append(r)
    for m in ms:
        e, x = ev[m["cik"]], new.get(m["cik"], {})
        chk.append({"observation_date": obs, "ticker": m["ticker"], "cik": m["cik"], "group": m["group"], "revenue_ttm_check": x.get("revenue_ttm", ("nodata",))[0],
                    "mixed_metrics": "|".join(k for k, v in x.items() if v[0] == "mixed"), "discontinued_ops_filed": "|".join(e["disc"]), "amended_reports": "|".join(e["amend"]),
                    "nonreliance_8k": "|".join(e["nonreliance"]), "deal_closed_8k": "|".join(e["deal"])})
    for path, data in ((OUT, rows), (CHG, chg), (CHK, chk)):
        fresh = not path.exists()
        with path.open("a", encoding="utf-8", newline="") as h:
            w = csv.DictWriter(h, COLS1 if path == OUT else list(data[0]), lineterminator="\n")
            if fresh:
                w.writeheader()
            w.writerows(data)
    print(len(rows), "칸 · 바뀐 칸", len(chg), dict(Counter(c["cause"] for c in chg)), "· 회사", len({c["ticker"] for c in chg}))


def selftest():
    fy1, fy, y, p, pp = ("2024-01-01", "2024-12-31"), ("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30"), ("2024-01-01", "2024-09-30")
    base = [(*pp, 60, "2024-11-01", "a"), (*fy1, 80, "2025-02-20", "b"), (*p, 75, "2025-11-01", "c"), (*pp, 60, "2025-11-01", "c"), (*fy, 100, "2026-02-20", "d"), (*fy1, 80, "2026-02-20", "d"), (*y, 90, "2026-11-01", "e")]
    same = base + [(*p, 75, "2026-11-01", "e")]
    assert year2(same, y[1], 100)[:2] == ("ok", 115) and year2(same, p[1], 100, True)[:2] == ("ok", 95)
    sold = base + [(*p, 30, "2026-11-01", "e")]                                                    # 사업을 떼어 내고 작년 누적만 고침
    assert year2(sold, y[1], 100)[:2] == ("mixed", None)
    assert year2(sold + [(*fy, 40, "2026-12-01", "f")], y[1], 100)[:2] == ("ok", 100)              # 연간도 다시 냈으면 계산한다
    merged = [x for x in sold if not (x[:2] == fy1 and x[4] == "d")] + [(*fy1, 200, "2026-02-20", "d")]   # 연간 보고서부터 새 기준
    assert year2(merged, y[1], 100)[0] == "ok"
    assert year2([x for x in same if x[4] != "c"], y[1], 100)[:2] == ("nocheck", 115)
    assert year2(same, "2026-06-30", 100)[0] == "nodata" and year2(same, fy[1], 100)[:2] == ("ok", 100)
    assert year2(base + [(*p, 75.1, "2026-11-01", "e")], y[1], 100)[0] == "ok"                     # 반올림 차이는 기준 변경이 아니다
    q = [("2026-07-01", "2026-09-30", 30, "2026-11-01", "e"), ("2025-07-01", "2025-09-30", 10, "2026-11-01", "e"), ("2025-07-01", "2025-09-30", 25, "2025-11-01", "c")]
    assert quarter_pair(q, "2026-09-30", "2025-09-30", 100)[0] == "ok" and worst("ok", "mixed", "nocheck") == "mixed"
    print("selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1] if len(sys.argv) > 1 else "--selftest"
    selftest() if a == "--selftest" else main(date.fromisoformat(a).isoformat())
