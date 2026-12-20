#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""국내 전 종목 유형 라벨 + 유형 안 순위 -> docs/data/stock-type.json (스코어링 '전 종목(A5)' 표의 실험 칸)

**표시 전용·실험.** 점수(KR-2.4)·등급·매매와 무관하다. 근거는 놀이터 관찰
(research/sandbox/type-criteria-ic-2026-12.md)과 E 탐색 하나(findings/decline-revgrowth-explore-results-2026-12.md)뿐 —
검증된 점수가 아니다.

유형(한 종목 한 라벨, 우선순위 순 — 놀이터는 겹침 허용이었고 표시는 하나만 고른다):
  금융   업종명이 금융·보험·은행·증권 등 → 순위 없음(PSR·이익수익률이 맞지 않는다)
  적자   최신 연간 순이익 < 0                 → PSR 낮을수록 위
  신생   상장 3년 이내(A1a listedAt)          → PSR 낮을수록 위
  쇠퇴   매출 전년비 2년 연속 < 0 (PBR 조건 없음, E 탐색 정의) → 최근 매출 전년비 높을수록 위
  고성장 순이익 > 0 ∧ 매출 전년비 흑자 종목 중 상위 30% → 이익수익률 높을수록 위
  성숙   나머지 흑자                          → 이익수익률 높을수록 위
시총 = A2a 최신 종가 × A3c 최신 발행주식수(istcTotqy), PSR = 시총/매출, 이익수익률 = 순이익/시총.
재무는 A3 연간(12월 결산) 중 가격 기준일까지 공시된 최대 사업연도·마지막 정정본. 결측은 결측(기본값 없음).

  python scripts/build-stock-type.py
  python scripts/build-stock-type.py --selftest
"""
import glob, gzip, json, os, re, sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BF = os.path.join(ROOT, "data", "backfill")
OUT = os.path.join(ROOT, "docs", "data", "stock-type.json")
FIN = re.compile(r"금융|보험|은행|증권|신탁|집합투자|투자업|여신")   # docs/index.html renderA5 isFin 과 같은 식
TYPES = {"F": "금융", "L": "적자", "N": "신생", "D": "쇠퇴", "G": "고성장", "M": "성숙"}
METRIC = {"L": "psr", "N": "psr", "D": "rg", "G": "ey", "M": "ey"}
GOOD_HIGH = {"psr": False, "rg": True, "ey": True}


def normd(s):
    s = str(s)
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 and s.isdigit() else s


def read_gz(pattern):
    for f in sorted(glob.glob(pattern)):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                yield json.loads(line)


def pick(recs, as_of, fy=None):
    """as_of 까지 공시된 것 중 최대 사업연도(fy 지정 시 그 해)의 마지막 정정본."""
    best = None
    for r in recs:
        if r["af"] > as_of or (fy is not None and r["fy"] != fy):
            continue
        if best is None or (r["fy"], r["af"]) > (best["fy"], best["af"]):
            best = r
    return best


def features(a3, shares, close, listed, sector, as_of):
    """한 종목의 원자료 -> dict (결측은 None)."""
    cur = pick(a3, as_of)
    f = {"fy": cur["fy"] if cur else None, "ni": None, "rev": None, "g0": None, "g1": None, "psr": None, "ey": None,
         "young": bool(listed) and listed > (date.fromisoformat(as_of) - timedelta(days=3 * 365)).isoformat(),
         "fin": bool(FIN.search(sector or ""))}
    if not cur:
        return f
    f["ni"], f["rev"] = cur["ni"], cur["rev"]
    rv = [cur["rev"]] + [(pick(a3, as_of, cur["fy"] - i) or {}).get("rev") for i in (1, 2)]

    def g(a, b):
        return None if a is None or b is None or b <= 0 else a / b - 1

    f["g0"], f["g1"] = g(rv[0], rv[1]), g(rv[1], rv[2])
    cap = close * shares if close and shares else None
    if cap and cap > 0:
        if f["rev"] and f["rev"] > 0:
            f["psr"] = cap / f["rev"]
        if f["ni"] is not None:
            f["ey"] = f["ni"] / cap
    return f


def classify(feats):
    """{ticker: features} -> {ticker: type code}. 고성장 = 흑자 종목(신생·쇠퇴 포함) 매출 전년비 상위 30%(개수)."""
    prof = sorted(((v["g0"], t) for t, v in feats.items()
                   if not v["fin"] and v["ni"] is not None and v["ni"] > 0 and v["g0"] is not None), reverse=True)
    high = {t for _, t in prof[:max(1, round(0.3 * len(prof)))]} if prof else set()   # 흑자 매출 전년비 상위 30%(개수)
    out = {}
    for t, v in feats.items():
        if v["fin"]:
            out[t] = "F"
        elif v["ni"] is not None and v["ni"] < 0:
            out[t] = "L"
        elif v["young"]:
            out[t] = "N"
        elif v["g0"] is not None and v["g1"] is not None and v["g0"] < 0 and v["g1"] < 0:
            out[t] = "D"
        elif v["ni"] is not None and v["ni"] > 0:
            out[t] = "G" if t in high else "M"
        else:
            out[t] = None                       # 순이익 결측·0 → 유형 모름
    return out


def rank_within(feats, types):
    """{ticker: [type, metric, 상위 %, 유형 안 순위 대상 수]}. 상위 % = 좋은 쪽에서 몇 % 안(작을수록 좋음)."""
    out = {}
    for code, metric in METRIC.items():
        key = "g0" if metric == "rg" else metric
        members = [(t, feats[t][key]) for t, c in types.items() if c == code and feats[t][key] is not None]
        members.sort(key=lambda x: (-x[1] if GOOD_HIGH[metric] else x[1], x[0]))
        n = len(members)
        for i, (t, _) in enumerate(members):
            out[t] = [code, metric, round((i + 1) / n * 100, 1), n]
    for t, c in types.items():
        if c and t not in out:
            out[t] = [c, METRIC.get(c), None, None]
    return out


def load_all():
    uni = {}
    with open(os.path.join(BF, "universe", "a1a", "current.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            uni[r["ticker"]] = r
    year = max(int(os.path.basename(p)[:4]) for p in glob.glob(os.path.join(BF, "price", "a2a", "[0-9]" * 4 + ".jsonl.gz")))
    close, last = {}, ""
    for r in read_gz(os.path.join(BF, "price", "a2a", f"{year}.jsonl.gz")):
        if r.get("close") and (r["ticker"] not in close or r["date"] > close[r["ticker"]][0]):
            close[r["ticker"]] = (r["date"], float(r["close"]))
            last = max(last, r["date"])
    a3, sh = {}, {}
    for r in read_gz(os.path.join(BF, "fundamentals", "a3", "*.jsonl.gz")):
        if r.get("ticker") and str(r.get("periodEnd", "")).endswith("12-31"):
            a3.setdefault(r["ticker"], []).append({"af": normd(r["availableFrom"]), "fy": int(r["fiscalYear"]),
                                                   "rev": r.get("revenue"), "ni": r.get("netIncome")})
    for r in read_gz(os.path.join(BF, "fundamentals", "a3c", "*.jsonl.gz")):
        if r.get("ticker") and r.get("istcTotqy"):
            af = normd(r["availableFrom"])
            if af <= last and (r["ticker"] not in sh or af > sh[r["ticker"]][0]):
                sh[r["ticker"]] = (af, float(r["istcTotqy"]))
    return uni, close, last, a3, sh


def build():
    uni, close, last, a3, sh = load_all()
    feats = {}
    for t, (d, c) in close.items():
        if d < last:                               # 기준일에 시세가 없는 종목(정지·폐지)은 뺀다
            continue
        u = uni.get(t, {})
        feats[t] = features(a3.get(t, []), (sh.get(t) or (None, None))[1], c, u.get("listedAt"), u.get("sector"), last)
    types = classify(feats)
    by = rank_within(feats, types)
    counts = {TYPES[c]: sum(1 for v in by.values() if v[0] == c) for c in TYPES}
    return {"schemaVersion": 1, "asOf": last, "types": TYPES,
            "metrics": {"psr": "PSR 낮은 순", "rg": "매출 전년비 높은 순", "ey": "이익수익률 높은 순"},
            "note": "실험 표시 · 점수·등급과 무관 · 근거는 놀이터 관찰과 탐색 1건뿐(검증 안 됨) · 연간 재무라 1년에 한 번 바뀐다",
            "counts": counts, "byTicker": dict(sorted(by.items()))}


def selftest():
    a3 = [{"af": "2024-03-20", "fy": 2023, "rev": 120, "ni": 5}, {"af": "2025-03-20", "fy": 2024, "rev": 110, "ni": 5},
          {"af": "2026-03-20", "fy": 2025, "rev": 100, "ni": 5}, {"af": "2026-05-01", "fy": 2025, "rev": 90, "ni": 5}]
    f = features(a3, 10, 20.0, "2000-01-01", "식품", "2026-04-01")
    assert f["fy"] == 2025 and abs(f["g0"] - (100 / 110 - 1)) < 1e-12 and abs(f["g1"] - (110 / 120 - 1)) < 1e-12, f
    assert abs(f["psr"] - 2.0) < 1e-12 and abs(f["ey"] - 0.025) < 1e-12 and not f["young"] and not f["fin"]
    assert abs(features(a3, 10, 20.0, None, "", "2026-06-01")["g0"] - (90 / 110 - 1)) < 1e-12, "정정본"
    assert features(a3, 10, 20.0, None, "", "2024-01-01")["fy"] is None, "그때 몰랐던 재무"
    assert features([], 10, 20.0, "2025-01-01", "은행업", "2026-04-01")["young"] is True
    feats = {
        "B": {"fin": True, "ni": -1, "young": False, "g0": None, "g1": None, "psr": 1, "ey": None},
        "L1": {"fin": False, "ni": -1, "young": True, "g0": 0.1, "g1": 0.1, "psr": 3.0, "ey": -0.1},
        "L2": {"fin": False, "ni": -2, "young": False, "g0": -0.1, "g1": -0.1, "psr": 1.0, "ey": -0.2},
        "N": {"fin": False, "ni": 1, "young": True, "g0": -0.5, "g1": -0.5, "psr": 2.0, "ey": 0.1},
        "D1": {"fin": False, "ni": 1, "young": False, "g0": -0.05, "g1": -0.1, "psr": 1, "ey": 0.1},
        "D2": {"fin": False, "ni": 1, "young": False, "g0": -0.3, "g1": -0.1, "psr": 1, "ey": 0.2},
        "G": {"fin": False, "ni": 1, "young": False, "g0": 0.9, "g1": 0.1, "psr": 1, "ey": 0.05},
        "G2": {"fin": False, "ni": 1, "young": False, "g0": 0.5, "g1": 0.1, "psr": 1, "ey": 0.06},
        "M1": {"fin": False, "ni": 1, "young": False, "g0": 0.0, "g1": 0.1, "psr": 1, "ey": 0.08},
        "M2": {"fin": False, "ni": 1, "young": False, "g0": 0.01, "g1": 0.1, "psr": 1, "ey": 0.02},
        "X": {"fin": False, "ni": None, "young": False, "g0": None, "g1": None, "psr": None, "ey": None},
    }
    ty = classify(feats)
    assert ty == {"B": "F", "L1": "L", "L2": "L", "N": "N", "D1": "D", "D2": "D", "G": "G", "G2": "G", "M1": "M", "M2": "M", "X": None}, ty
    by = rank_within(feats, ty)
    assert by["L2"][:3] == ["L", "psr", 50.0] and by["L1"][2] == 100.0, "적자: PSR 낮을수록 위"
    assert by["D1"][2] == 50.0 and by["D2"][2] == 100.0, "쇠퇴: 매출 전년비 높을수록 위"
    assert by["M1"][2] == 50.0 and by["M1"][3] == 2, "성숙: 이익수익률 높을수록 위"
    assert by["B"] == ["F", None, None, None] and "X" not in by
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        d = build()
        with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, separators=(",", ":"))
        print(f"stock-type.json: 기준일 {d['asOf']} · {len(d['byTicker'])}종목 · {d['counts']}")
