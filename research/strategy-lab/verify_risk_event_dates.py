#!/usr/bin/env python3
"""위험 사건 원장의 날짜를 DART 공시 원문으로 확인한다 — 제목만으로 만든 사건은 전부, 가격으로 확인된 정지는 표본 60건.

접수일이 아니라 원문의 정지일시·해제일시·정리매매 기간을 읽는다. 못 읽으면 추정 상태 그대로 둔다.
원문은 .cache/dart-risk-docs/(gitignore). 동시 2개. 점수·수익률은 읽지 않는다.

    python research/strategy-lab/verify_risk_event_dates.py --root <저장소> [--selftest]
"""
import argparse
import collections
import io
import json
import random
import re
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import collect_dart_event_titles as base

LEDGER = Path(__file__).resolve().parent / "reports/2026-12-risk-event-ledger/ledger.jsonl"
# 사건은 못 만들었지만 다른 정지 공시 원문에서 코넥스로 확인한 회사(2026-12-27): 에이치앤아이·에스와이이노베이션·에스케이씨에스·엔에스엠·스페이스솔루션·인프라웨어테크놀러지
KONEX_CHECKED = {"103650", "194860", "224020", "238170", "245030", "247300"}
DATE = r"['‘’]?(\d{4}|\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})"


def text(raw):
    z = zipfile.ZipFile(io.BytesIO(raw)); x = z.read(z.namelist()[0])
    try:
        s = x.decode("utf-8")
    except UnicodeDecodeError:
        s = x.decode("cp949", "ignore")
    s = re.sub(r"(?s)<style.*?</style>|<!--.*?-->|<[^>]+>", " ", s).replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def iso(g):
    y, m, d = (int(v) for v in g)
    try:
        return date(y + 2000 if y < 100 else y, m, d).isoformat()
    except ValueError:
        return None


def parse(s):
    out = {}
    m = re.search(r"정지일시\s*:?\s*" + DATE, s) or re.search(r"변경\s*전\s*:?\s*" + DATE, s)
    if m:
        out["halt"] = iso(m.groups())
    m = re.search(r"해제일시\s*:?\s*" + DATE, s)
    if m:
        out["release"] = iso(m.groups())
    m = re.search(r"정리매매[^~∼]{0,40}?" + DATE + r"[^~∼]{0,12}[~∼]\s*" + DATE, s)
    if m:
        out["liqFrom"], out["liqTo"] = iso(m.groups()[:3]), iso(m.groups()[3:])
    m = re.search(r"상장폐지(?:예정)?일(?:자)?\s*:?\s*" + DATE, s)
    if m:
        out["delist"] = iso(m.groups())
    m = re.search(r"(?:정지|변경)사유\s*(.{2,60}?)\s*3\s*\.", s)
    if m:
        out["why"] = m.group(1)
    return out


def selftest():
    a = parse("1.대상종목 (주)X 보통주 2.정지사유 투자자 보호 3.정지기간 가.정지일시 2019-05-31 - 나.만료일시 결정시까지")
    assert a == {"halt": "2019-05-31", "why": "투자자 보호"}, a
    a = parse("동사 주권에 대한 정리매매(2026.01.16 ~ 2026.01.26) 등 상장폐지 절차가 재개됨")
    assert a == {"liqFrom": "2026-01-16", "liqTo": "2026-01-26"}, a
    assert parse("2.변경사유 개선기간 부여 3.정지기간 가.변경전 2018년 03월 22일~ 결정일까지")["halt"] == "2018-03-22"
    assert parse("내용 없음") == {}
    print("selftest 통과")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2])); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(); selftest()
    if a.selftest:
        return 0
    base.ROOT = a.root; key = base.load_env()["DART_API_KEY"]
    cache = Path(a.root) / "research/strategy-lab/.cache/dart-risk-docs"; cache.mkdir(parents=True, exist_ok=True)
    L = [json.loads(x) for x in LEDGER.read_text(encoding="utf-8").splitlines()]
    todo = [r for r in L if r["dateSource"] != "price" and r.get("rcept")]
    pool = [r for r in L if r["type"] == "halt" and r["dateSource"] == "price" and r["status"] == "confirmed" and r["cause"] == "risk" and r["rcept"]]
    sample = random.Random(20261227).sample(pool, min(60, len(pool)))
    nos = sorted({n for r in todo + sample for n in (r["rcept"][:1] + ([r["rceptEnd"]] if r.get("rceptEnd") else []))})
    fail = collections.Counter()

    def get(n):
        f = cache / f"{n}.txt"
        if f.exists():
            s = f.read_text(encoding="utf-8"); return n, s
        if sum(fail.values()) >= 10:
            return n, ""
        try:
            raw = urllib.request.urlopen(f"https://opendart.fss.or.kr/api/document.xml?crtfc_key={key}&rcept_no={n}", timeout=30).read()
            s = text(raw)
        except Exception as e:                       # 주소에 키가 있으므로 종류만 센다
            fail[type(e).__name__] += 1; return n, ""
        f.write_text(s, encoding="utf-8"); return n, s

    with ThreadPoolExecutor(2) as ex:
        S = dict(ex.map(get, nos))
    D = {n: parse(s) for n, s in S.items()}
    # 원문을 받은 회사만 판별된다 — False 는 "코넥스가 아니다"가 아니라 "코넥스로 확인되지 않았다"
    konex = {r["ticker"] for r in L for n in (r.get("rcept") or []) + [r.get("rceptEnd")] if "코넥스시장" in S.get(n, "")}
    konex |= KONEX_CHECKED
    for r in L:
        r["konex"] = r["ticker"] in konex
    st = collections.Counter(); lag = collections.Counter(); bad = []
    for r in todo:
        a0 = D.get(r["rcept"][0], {})
        if r["type"] == "halt":
            b0 = D.get(r.get("rceptEnd") or "", {})
            r["docStart"], r["docEnd"] = a0.get("halt"), b0.get("release"); r["docWhy"] = a0.get("why")
            full = r["docStart"] and (r["docEnd"] or not r["end"])
            if r["status"] == "estimated" and full:
                r["status"] = "confirmed-doc"
            st["정지", bool(r["docStart"]), bool(r["docEnd"]), r["status"]] += 1
            if r["docStart"]:
                s0 = r["start"]; lag[(date.fromisoformat(r["docStart"]) - date(int(s0[:4]), int(s0[4:6]), int(s0[6:]))).days] += 1
        else:
            r["liqFrom"], r["liqTo"] = a0.get("liqFrom"), a0.get("liqTo"); r["docDelist"] = a0.get("delist")
            if r["status"] == "estimated" and (r["liqTo"] or r["docDelist"]):
                r["status"] = "confirmed-doc"
            st["폐지", bool(r["liqTo"]), bool(r["docDelist"]), r["status"]] += 1
            if r["status"] == "estimated":
                bad.append(r["rcept"][0])
    ok = collections.Counter()
    for r in sample:
        d = D.get(r["rcept"][0], {}).get("halt"); ok["못 읽음" if not d else "일치" if abs((date.fromisoformat(d) - date.fromisoformat(r["start"])).days) <= 1 else "다름"] += 1
        if d and abs((date.fromisoformat(d) - date.fromisoformat(r["start"])).days) > 1:
            print("  다름", r["name"], "가격", r["start"], "원문", d, D[r["rcept"][0]].get("why"))
    LEDGER.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in L), encoding="utf-8", newline="\n")
    print("원문", len(nos), "실패", dict(fail)); print("결과", *sorted(st.items(), key=str), sep="\n  ")
    print("원문 정지일 − 접수일(달력일)", lag.most_common(8)); print("가격 확인분 표본", dict(ok)); print("못 읽은 폐지 원문", len(bad), bad[:4])
    return 0


if __name__ == "__main__":
    sys.exit(main())
