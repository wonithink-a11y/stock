#!/usr/bin/env python3
"""실적 급변(손익구조 30%) 공시 목록 + 실적 전망(공정공시) 원문 수집. 수익률은 계산하지 않는다.
제목은 이미 받은 캐시(dart_event_titles + order-contracts/titles, 폐지 포함)에서 고르고 본문만 새로 받는다(있으면 건너뜀).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 collect_dart_earnings_notices.py guidance | missing | sample 300 | selftest
"""
import json
import os
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect_dart_order_contracts as C  # noqa: E402

LAB = Path(os.environ.get("LAB_ROOT") or HERE)
C.cdt.ROOT, C.CORPS = str(LAB.parents[1]), LAB.parents[1] / "data/backfill/dart/corpcode.jsonl"
C.BODY = LAB / "data/earnings-notice/body"
NUM = r"(-?[\d,]+(?:\.\d+)?|-)"
UNIT = {"원": 1, "천원": 1e3, "백만원": 1e6, "억원": 1e8, "십억원": 1e9, "조원": 1e12}


def kind_of(nm):
    """제목 → 'P'(손익 30% 이상) / 'G'(실적 전망) / None. 정정·자회사·30% 미만은 None."""
    t = re.sub(r"\s+", "", nm)
    if t.startswith("[") or "자회사" in t:
        return None
    if re.match(r"매출액또는손익구조30%.*이상변[동경]", t):
        return "P"
    return "G" if "영업실적등에대한전망" in t else None


def listing():
    c2t = {}
    for l in open(C.CORPS, encoding="utf-8"):
        j = json.loads(l)
        if j.get("corp") and j.get("ticker"):
            c2t[j["corp"]] = j["ticker"]
    out = []
    for d in ("dart_event_titles", "order-contracts/titles"):
        for p in sorted((LAB / "data" / d).glob("*.json")):
            for r in json.load(open(p, encoding="utf-8")).get("I", []):
                k = kind_of(r["nm"])
                if k and p.stem in c2t:
                    out.append({"k": k, "t": c2t[p.stem], "filed": int(r["d"]), "no": r["no"], "src": d[:4]})
    return sorted(out, key=lambda x: x["no"])


def _n(s):
    return None if s in (None, "-") else float(s.replace(",", ""))


def parse_p(t):
    """30% 공시 본문 → 당기·전기 매출과 영업이익(원). 못 읽으면 None."""
    u = re.search(r"단위\s*[:：]?\s*(조원|십억원|억원|백만원|천원|원)", t)
    u = UNIT[u.group(1)] if u else 1
    rv = re.search(r"-\s*매출액\s*(?:\([^)]*\)\s*)?" + NUM + r"\s+" + NUM, t)
    op = re.search(r"-\s*영업이익\s*" + NUM + r"\s+" + NUM, t)
    g = lambda m, i: None if not m or _n(m.group(i)) is None else _n(m.group(i)) * u  # noqa: E731
    return {"rev": g(rv, 1), "rev0": g(rv, 2), "op": g(op, 1), "op0": g(op, 2)}


def parse_g(t):
    """전망 본문 → 첫 대상기간(시작·끝)과 매출 전망(원). 기간이 1년(1월 1일~12월 31일 등)이 아니면 full=False."""
    h = t.split("2. 전망 또는 예측의 근거")[0]
    u = re.search(r"단위\s*[:：]?\s*(조원|십억원|억원|백만원|천원|원)", h)
    s, e = re.search(r"시작일\s*(\d{4}-\d\d-\d\d)", h), re.search(r"종료일\s*(\d{4}-\d\d-\d\d)", h)
    m = re.search(r"매출액\s*" + NUM, h)
    v = _n(m.group(1)) if m else None
    from datetime import date
    n = (date.fromisoformat(e.group(1)) - date.fromisoformat(s.group(1))).days if s and e else None
    return {"start": s and s.group(1), "end": e and e.group(1), "full": n is not None and 360 <= n <= 367,
            "rev": v * UNIT[u.group(1)] if v and u else None}


def collect(rows):
    key, calls, out = C.cdt.load_env()["DART_API_KEY"], [0], []
    for i, (r, b) in enumerate(C.pmap(lambda r: C.fetch(key, r["no"], calls), rows, 2), 1):
        out.append((r, b))
        if i % 200 == 0:
            print(i, "/", len(rows), "호출", calls[0], flush=True)
    return out


def selftest():
    p = parse_p("변동내용(단위:천원) 당해 - 매출액(재화의 판매 및 용역의 제공에 따른 수익액에 한함) 54,365 51,636 2,728 5.3% - 영업이익 -5,161 3,875 1,286")
    assert p == {"rev": 54365e3, "rev0": 51636e3, "op": -5161e3, "op0": 3875e3}, p
    assert parse_p("(단위: 원) - 매출액 108,607 94,827 13,780 14.5 - - 영업이익 17 15 2")["rev0"] == 94827
    g = parse_g("구분(단위 : 억원) 시작일 2016-01-01 - - 종료일 2016-12-31 - - 매출액 600 - - 2. 전망 또는 예측의 근거 매출액 9")
    assert g["full"] and g["rev"] == 600e8
    assert parse_g("단위 : 억원 시작일 2019-07-01 종료일 2019-09-30 매출액 -")["rev"] is None
    assert kind_of("매출액또는손익구조30%(대규모법인은15%)이상변경") == "P" and kind_of("[기재정정]매출액또는손익구조30%이상변경") is None
    assert kind_of("매출액또는손익구조30%(대규모법인은15%)미만변동(자율공시)") is None
    print("selftest 통과")


if __name__ == "__main__":
    a = sys.argv[1]
    if a == "selftest":
        selftest()
    else:
        L = listing()
        rows = [r for r in L if r["k"] == ("G" if a == "guidance" else "P")]
        if a == "missing":      # 연간 재무 패널에 없거나 12월 결산이 아닌 것 — 본문으로 채운다
            import multibagger_3y_explore as m
            A = m.load_fin()[0]
            rows = [r for r in rows if r["filed"] // 100 % 100 > 4 or (r["t"], r["filed"] // 10000 - 1) not in A]
        if a == "sample":
            rows = random.Random(20270102).sample(rows, int(sys.argv[2]))
        got = collect(rows)
        bad = sum(not b["text"] for _, b in got)
        print(a, len(got), "본문 없음", bad)
