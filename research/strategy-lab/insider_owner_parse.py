#!/usr/bin/env python3
"""DART 임원·주요주주 소유상황보고서(D002) 원문 파서 + 층화 샘플 수집 — **진단 전용, 미커밋 초안.**

    python research/strategy-lab/insider_owner_parse.py sample   # 1,000건 층화 샘플 목록 + 원문 임시 수집(스크래치)
    python research/strategy-lab/insider_owner_parse.py parse    # 파싱 + 진단 -> 스크래치/진단.json

원문 XML 의 구조 속성(AUNIT/ACODE)으로 읽는다(표 텍스트 정규식 아님). 전체 수집·백테스트 코드 없음.
DART_API_KEY 는 .env 에서 읽어 출력하지 않는다. 호출은 순차(동시 1) + 간격.
"""
from __future__ import annotations

import io
import json
import random
import re
import sys
import time
import zipfile
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[2]
SCR = Path(r"C:\Users\User\AppData\Local\Temp\claude\s\015907667450\scratchpad") / "insider-sample"
API = "https://opendart.fss.or.kr/api/"
SEED, PER_PAGE_PICK, PAGES_PER_Q = 20261219, 8, 3
SLEEP = 0.35


def key():
    for line in (REPO / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("DART_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("DART_API_KEY 없음")


def quarters():
    out = []
    for y in range(2016, 2027):
        for a, b in (("0101", "0331"), ("0401", "0630"), ("0701", "0930"), ("1001", "1231")):
            if y == 2026 and a == "1001":
                continue
            out.append((f"{y}{a}", f"{y}{b}"))
    return out


def call(path, K, **q):
    for t in range(4):
        try:
            r = requests.get(API + path, params={"crtfc_key": K, **q}, timeout=40)
            time.sleep(SLEEP)
            return r
        except requests.RequestException:
            time.sleep(2 * (t + 1))
    return None


# ───────────────────────── 샘플 ─────────────────────────
def build_sample():
    K, rng = key(), random.Random(SEED)
    rows = []
    for a, b in quarters():
        p = dict(bgn_de=a, end_de=b, pblntf_detail_ty="D002", page_count=100)
        r = call("list.json", K, page_no=1, **p).json()
        tp = int(r.get("total_page", 1))
        pages = sorted(rng.sample(range(1, tp + 1), min(PAGES_PER_Q, tp)))
        for pg in pages:
            L = call("list.json", K, page_no=pg, **p).json().get("list", [])
            for x in rng.sample(L, min(PER_PAGE_PICK, len(L))):
                rows.append({k: x[k] for k in ("corp_code", "corp_name", "stock_code", "corp_cls", "report_nm", "rcept_no", "flr_nm", "rcept_dt")} | {"q": a})
    rng.shuffle(rows)
    rows = rows[:1000]
    SCR.mkdir(parents=True, exist_ok=True)
    (SCR / "sample.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print("샘플", len(rows))
    return rows


def fetch_docs(rows):
    K = key()
    (SCR / "raw").mkdir(exist_ok=True)
    log = []
    for i, x in enumerate(rows):
        f = SCR / "raw" / f"{x['rcept_no']}.xml"
        if f.exists():
            continue
        r = call("document.xml", K, rcept_no=x["rcept_no"])
        if r is None:
            log.append({"rcept_no": x["rcept_no"], "err": "network"}); continue
        try:
            raw = zipfile.ZipFile(io.BytesIO(r.content)).read(zipfile.ZipFile(io.BytesIO(r.content)).namelist()[0])
            f.write_bytes(raw)
        except Exception:
            log.append({"rcept_no": x["rcept_no"], "err": "notzip", "head": r.content[:120].decode("utf-8", "replace")})
            if b"020" in r.content[:200]:       # 한도 초과 -> 즉시 중단
                print("DART 한도 응답 — 중단"); break
        if i % 100 == 0:
            print("fetched", i, flush=True)
    (SCR / "fetch-log.json").write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
    print("fetch 오류", len(log))


# ───────────────────────── 파서 ─────────────────────────
def decode(raw: bytes) -> str:
    for enc in ("utf-8", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace")


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s.replace("&cr;", " ")).strip()


def num(s):
    s = clean(s).replace(",", "")
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def date8(s):
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s)
    return f"{m[1]}{int(m[2]):02d}{int(m[3]):02d}" if m else None


UNIT = re.compile(r'<(TU|TE)\b([^>]*)>(.*?)</\1>', re.S)


def attr(a, name):
    m = re.search(name + r'="([^"]*)"', a)
    return m[1] if m else None


def parse(raw: bytes):
    """-> dict(meta, rows, units) . 실패 시 예외."""
    t = decode(raw)
    units = [(m[1], attr(m[2], "AUNIT") or attr(m[2], "ACODE"), attr(m[2], "AUNITVALUE"), clean(m[3])) for m in UNIT.finditer(t)]
    meta = {}
    for tag, code, val, txt in units:
        if code and code not in meta and code not in ("RPT_RSN", "MDF_DM", "STR_KND", "BFR_STK_CNT", "MDF_STK_CNT", "AFR_STK_CNT", "ACI_AMT2", "RMK"):
            meta[code] = {"v": val, "t": txt}
    rows, cur = [], None
    for tag, code, val, txt in units:                # 세부변동내역 행: RPT_RSN 으로 시작해 RMK 로 끝난다
        if code == "RPT_RSN":
            cur = {"reason_code": val, "reason": txt}
        elif cur is not None and code in ("MDF_DM", "STR_KND", "BFR_STK_CNT", "MDF_STK_CNT", "AFR_STK_CNT", "ACI_AMT2", "RMK"):
            cur[code] = txt
            if code == "RMK":
                rows.append(cur); cur = None
    out = []
    for r in rows:
        out.append({"reason_code": r["reason_code"], "reason": r["reason"], "chg_date": date8(r.get("MDF_DM", "")),
                    "kind": r.get("STR_KND"), "before": num(r.get("BFR_STK_CNT", "")), "delta": num(r.get("MDF_STK_CNT", "")),
                    "after": num(r.get("AFR_STK_CNT", "")), "price": num(r.get("ACI_AMT2", ""))})
    title = clean(re.search(r"<DOCUMENT-NAME[^>]*>(.*?)</DOCUMENT-NAME>", t, re.S)[1]) if "<DOCUMENT-NAME" in t else None
    return {"meta": meta, "rows": out, "title": title, "n_text": len(t), "base_date": date8(t[t.find("보고서작성기준일"):t.find("보고서작성기준일") + 80]) if "보고서작성기준일" in t else None}


# 사유 분류(결과 전 고정 가설 — 진단에서 어휘 커버리지 확인용)
def classify(reason: str) -> str:
    r = reason
    if re.search(r"장내매수", r): return "OPEN_BUY"
    if re.search(r"장내매도", r): return "OPEN_SELL"
    if re.search(r"시간외|블록|대량매매", r): return "BLOCK"
    if re.search(r"장외매수|장외매도|장외|공개매수", r): return "OTC"
    if re.search(r"유상증자|무상증자|증자|신주인수|배정|주식배당", r): return "ISSUE"
    if re.search(r"스톡옵션|주식매수선택권|행사", r): return "OPTION"
    if re.search(r"증여|상속|기부", r): return "GIFT_INHERIT"
    if re.search(r"신규선임|퇴임|신규보고|선임|임원변동|주요주주변동", r): return "ROLE"
    if re.search(r"상여|성과|보상|지급", r): return "COMP"
    if re.search(r"전환|교환|상환|합병|분할|감자|병합|액면", r): return "CORP_ACTION"
    return "OTHER"


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "sample":
        rows = build_sample()
        fetch_docs(rows)
    else:
        print(__doc__)
