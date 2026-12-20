#!/usr/bin/env python3
"""분기보고서 본문 맥락 추출 — 30종목 시험(2026-12-20, 점수 아님·맥락/경보 전용).

목적: 분기보고서(2026.09)에서 위험·맥락 항목 10개를 규칙으로 뽑을 수 있는지 시험한다. LLM 은 쓰지 않는다.
연구 전용 — 산출물은 research/strategy-lab/.cache/qreport-context/ (git 제외). 판정·점수에 쓰지 않는다(절대 규칙 1).
DART 동시 요청 1개(IP 차단 전례 2026-10-19) · 호출 사이 0.3초.

    python research/strategy-lab/qreport_context_pilot.py collect   # 표본 30종목 목록·본문 수집(이어받기)
    python research/strategy-lab/qreport_context_pilot.py titles    # 절 제목 합집합(추출 규칙 설계용)
"""
from __future__ import annotations

import io
import json
import random
import re
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / ".cache" / "qreport-context"
RAW = OUT / "raw"
PANEL = HERE / "data" / "quarterly-earnings" / "quarterly-earnings-panel.jsonl"
BGN, END = "20261001", "20261231"
N, SEED = 30, 20261220


def key():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "DART_API_KEY":
            return v.strip()
    sys.exit("DART_API_KEY 없음(.env)")


def get(url, K, **p):
    for t in range(3):
        try:
            return requests.get(url, params={"crtfc_key": K, **p}, timeout=90)
        except requests.RequestException as e:   # 원래 예외 문구엔 키가 든 주소가 있다 — 남기지 않는다(절대 규칙 2)
            if t == 2:
                raise RuntimeError(f"DART 전송 실패({type(e).__name__})") from None
            time.sleep(5)


def sample():
    seen = {}
    for l in PANEL.open(encoding="utf-8"):
        r = json.loads(l)
        if r["fiscalYear"] == 2025 and r["quarter"] == "Q3":
            seen[r["ticker"]] = r["corp"]
    tk = sorted(seen)
    return [(t, seen[t]) for t in random.Random(SEED).sample(tk, N)]


def collect():
    K = key()
    OUT.mkdir(parents=True, exist_ok=True)
    RAW.mkdir(exist_ok=True)
    idx_p = OUT / "index.json"
    idx = json.loads(idx_p.read_text(encoding="utf-8")) if idx_p.exists() else {}
    calls = 0
    for t, corp in sample():
        if t in idx:
            continue
        j = get("https://opendart.fss.or.kr/api/list.json", K, corp_code=corp, bgn_de=BGN, end_de=END,
                pblntf_ty="A", page_count=100).json()
        calls += 1
        time.sleep(0.3)
        if j.get("status") == "020":
            sys.exit("DART 일일 한도 — 중단(이어받기 가능)")
        rows = [x for x in j.get("list", []) if "분기보고서" in x["report_nm"] and "2026.09" in x["report_nm"]]
        if not rows:
            idx[t] = {"corp": corp, "rcept_no": None, "note": f"2026.09 분기보고서 없음(status {j.get('status')})"}
        else:
            rows.sort(key=lambda x: (x["report_nm"].startswith("["), x["rcept_no"]))   # 원본 우선, 없으면 정정 중 첫 건
            x = rows[0]
            idx[t] = {"corp": corp, "name": x["corp_name"], "rcept_no": x["rcept_no"], "report_nm": x["report_nm"],
                      "rcept_dt": x["rcept_dt"], "corrections": len(rows) - 1}
            p = RAW / f"{x['rcept_no']}.xml"
            if not p.exists():
                d = get("https://opendart.fss.or.kr/api/document.xml", K, rcept_no=x["rcept_no"])
                calls += 1
                time.sleep(0.3)
                if d.content[:2] != b"PK":
                    if b"020" in d.content[:300]:
                        sys.exit("DART 일일 한도 — 중단(이어받기 가능)")
                    idx[t]["note"] = "본문 없음: " + d.text[:120]
                else:
                    z = zipfile.ZipFile(io.BytesIO(d.content))
                    p.write_bytes(b"\n".join(z.read(n) for n in z.namelist()))
        idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"완료 — 이번 호출 {calls}회, 표본 {len(idx)}종목, 본문 {sum(1 for v in idx.values() if v.get('rcept_no') and (RAW / (v['rcept_no'] + '.xml')).exists())}건")


def decode(p: Path) -> str:
    b = p.read_bytes()
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp949", errors="replace")


RE_T = re.compile(r"<TITLE[^>]*>(.*?)</TITLE>", re.S)


def sections(s: str):
    """(제목, 본문) 목록 — 제목 태그 사이를 한 절로 본다. 표·태그는 공백으로 편다."""
    ms = list(RE_T.finditer(s))
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(s)
        body = re.sub(r"<[^>]+>", " ", s[m.end():end]).replace("&nbsp;", " ").replace("&amp;", "&")
        out.append((re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip(), re.sub(r"\s+", " ", body).strip()))
    return out


def titles():
    idx = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    c, n = Counter(), 0
    for t, v in idx.items():
        p = RAW / f"{v.get('rcept_no')}.xml"
        if not p.exists():
            continue
        n += 1
        for ti in {x[0] for x in sections(decode(p))}:
            c[re.sub(r"^[\dIVX]+(-\d+)?\.\s*", "", ti)] += 1
    print(f"본문 {n}건, 고유 제목 {len(c)}개 (등장 문서 수 순)")
    for ti, k in c.most_common(120):
        print(f"{k:3d}  {ti}")


def base(ti):
    return re.sub(r"^[\dIVX]+(-\d+)?\.\s*", "", ti)


def kind(txt):
    """절 본문 → 상태. 분기보고서는 서식상 생략되는 절이 있어 '없음'과 '안 씀'을 가른다(교훈75)."""
    if txt is None:
        return "섹션없음"
    if re.search(r"기재하지\s*(않|아니)", txt) and len(txt) < 200:
        return "분기미기재"
    if len(txt) < 80 and re.search(r"해당\s*사항\s*(이\s*)?없", txt):
        return "해당없음"
    return "있음" if txt.strip() else "빈절"


def num_after(label, text):
    m = re.search(label + r"\s*(?:\(주[\d,\s]*\))?\s*(-?[\d,]{3,})", text)
    return int(m.group(1).replace(",", "")) if m else None


# 항목 → 절 제목 목록(합쳐서 본다). 번호는 상태 블록의 10개 항목 표와 같다
ITEMS = {
    "2소송·우발채무": ["우발부채 등에 관한 사항"],
    "3증권발행·CB": ["증권의 발행을 통한 자금조달 실적", "미상환 전환사채 발행현황"],
    "4자금사용실적": ["증권의 발행을 통해 조달된 자금의 사용실적"],
    "5대주주거래": ["대주주 등과의 거래내용"],
    "7최대주주변동": ["최대주주 변동내역"],
    "8진행·사후사건": ["공시내용 진행 및 변경사항", "작성기준일 이후 발생한 주요사항 등 기타사항"],
    "9생산설비·투자": ["원재료 및 생산설비"],
    "10계약·연구개발": ["주요계약 및 연구개발활동"],
}


def extract_one(s):
    secs = sections(s)
    by = {}
    for ti, b in secs:
        by.setdefault(base(ti), []).append(b)
    out = {}
    for it, titles_ in ITEMS.items():
        found = [" ".join(by[t_]) for t_ in titles_ if t_ in by]
        txt = " ".join(found) if found else None
        out[it] = {"상태": kind(txt), "길이": len(txt or ""), "발췌": (txt or "")[:240]}
    full = re.sub(r"<[^>]+>", " ", s)
    bs = re.sub(r"\s+", " ", full)
    # 1 감사이력 — '외부감사에 관한 사항' 표(최근 3개 사업연도 감사의견·강조사항·KAM). 머리글의 '계속기업 관련 중요한 불확실성'은 제외하고 본다
    m = re.search(r"핵심감사사항\s*(.*?)(?:나\.\s*감사용역|$)", " ".join(by.get("외부감사에 관한 사항", [])))
    blk = m.group(1) if m else None
    if blk is None:
        out["1감사이력"] = {"상태": "표없음"}
    else:
        out["1감사이력"] = {"상태": "있음", "감사인": sorted(set(re.findall(r"[가-힣A-Za-z]+회계법인|[가-힣]+감사반", blk))),
                          "변형의견": bool(re.search(r"한정\s*의견|부적정\s*의견|의견\s*거절", blk)),
                          "계속기업": bool(re.search(r"계속기업", blk)), "적정건수": len(re.findall(r"적정\s*의견", blk))}
    # 2 소송 — 우발부채 절에서 '실제 소송 문구'가 있는지(상투 문구와 가른다)
    u = " ".join(by.get("우발부채 등에 관한 사항", []))
    out["2소송·우발채무"]["실소송문구"] = bool(re.search(r"소송\s*가액|소송\s*금액|소송액|소\s*가\s*\(|원고|계류\s*중?인?\s*소송|집단\s*소송|손해배상\s*청구", u))
    out["2소송·우발채무"]["소송없음문구"] = bool(re.search(r"(소송|사건).{0,25}(해당\s*사항\s*(이\s*)?없|없습니다)|중요한\s*내역은\s*없", u))
    out["6차입금"] = {"단기차입금": num_after("단기차입금", bs), "유동성장기": num_after("유동성장기(?:차입금|부채)", bs),
                    "자산총계": num_after(r"자산\s*총계", bs), "부채총계": num_after(r"부채\s*총계", bs)}
    out["10계약·연구개발"]["연구개발비"] = num_after(r"연구개발\s*비용?", bs)
    # 7 최대주주 변동 — 표는 설립 이후 전체 이력이라 가장 늦은 변동일만 뽑는다(최근 12개월 = 2025-10-01 이후)
    ds = [f"{a}-{int(b):02d}-{int(c):02d}" for a, b, c in re.findall(r"(\d{4})[.년\s-]+(\d{1,2})[.월\s-]+(\d{1,2})", re.sub(r"기준일\s*:?\s*[^)]*\)", " ", " ".join(by.get("최대주주 변동내역", []))))
          if 1 <= int(b) <= 12 and 1 <= int(c) <= 31]
    if ds:
        out["7최대주주변동"]["최근변동일"] = max(ds)
        out["7최대주주변동"]["최근12개월"] = max(ds) >= "2025-10-01"
    return out


def summarize(rows):
    n = len(rows)
    print(f"추출 {n}건 — 항목별 상태(건수)")
    for it in ITEMS:
        print(f"  {it:12s}", dict(Counter(r[it]["상태"] for r in rows)))
    print("  1감사이력    ", dict(Counter(r["1감사이력"]["상태"] for r in rows)),
          "| 변형의견", sum(bool(r["1감사이력"].get("변형의견")) for r in rows),
          "| 계속기업 언급", sum(bool(r["1감사이력"].get("계속기업")) for r in rows),
          "| 감사인 2곳 이상", sum(len(r["1감사이력"].get("감사인", [])) > 1 for r in rows))
    print("  2소송 실소송문구", sum(r["2소송·우발채무"]["실소송문구"] for r in rows), "· 소송없음문구", sum(r["2소송·우발채무"]["소송없음문구"] for r in rows),
          "· 둘 다 아님", sum(not r["2소송·우발채무"]["실소송문구"] and not r["2소송·우발채무"]["소송없음문구"] for r in rows))
    for f in ("단기차입금", "유동성장기", "자산총계", "부채총계"):
        print(f"  6차입금.{f:6s} 읽음 {sum(r['6차입금'][f] is not None for r in rows)}/{n}")
    print(f"  10 연구개발비 읽음 {sum(r['10계약·연구개발'].get('연구개발비') is not None for r in rows)}/{n}")
    print("  7 최근12개월 최대주주 변동", sum(bool(r["7최대주주변동"].get("최근12개월")) for r in rows))


def extract():
    idx = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    rows = []
    for t, v in idx.items():
        p = RAW / f"{v.get('rcept_no')}.xml"
        if p.exists():
            rows.append({"ticker": t, "name": v["name"], "rcept_no": v["rcept_no"], **extract_one(decode(p))})
    (OUT / "extract.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    summarize(rows)


# ───── 전체 실행(2026 3Q 전 종목) ─────
GZ = OUT / "raw_gz"
FLIST, FSTATE, FLOG = OUT / "full-list.json", OUT / "full-state.json", OUT / "full.log"
REFUSED_MAX = 20     # 연결 오류가 연달아 이만큼이면 차단으로 보고 멈춘다(2026-10-19 OpenDART IP 차단 전례)


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with FLOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def full_list(K):
    """기간 내 분기보고서(2026.09) 전체 목록 — corp_code 없이 3개월 이내 검색(페이지당 100건)."""
    rows, pg = [], 1
    while True:
        j = get("https://opendart.fss.or.kr/api/list.json", K, bgn_de=BGN, end_de=END, pblntf_ty="A",
                pblntf_detail_ty="A003", page_no=pg, page_count=100).json()
        time.sleep(0.3)
        if j.get("status") == "020":
            sys.exit("DART 일일 한도 — 중단")
        if j.get("status") != "000":
            sys.exit(f"목록 오류 {j.get('status')} {j.get('message')}")
        rows += j["list"]
        log(f"목록 {pg}/{j['total_page']}쪽 — 누적 {len(rows)}건")
        if pg >= j["total_page"]:
            break
        pg += 1
    keep = [x for x in rows if "분기보고서" in x["report_nm"] and "2026.09" in x["report_nm"] and x.get("stock_code", "").strip()]
    # 같은 법인의 정정본이 있으면 원본을 쓰고 정정 수만 센다
    best = {}
    for x in sorted(keep, key=lambda x: (x["report_nm"].startswith("["), x["rcept_no"])):
        best.setdefault(x["corp_code"], {**x, "corrections": 0})
    for x in keep:
        if x["rcept_no"] != best[x["corp_code"]]["rcept_no"]:
            best[x["corp_code"]]["corrections"] += 1
    out = sorted(best.values(), key=lambda x: x["rcept_no"])
    FLIST.write_text(json.dumps({"fetchedAt": time.strftime("%Y-%m-%d %H:%M:%S"), "raw": len(rows), "items": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"목록 확정 — 전체 {len(rows)}건 중 종목 분기보고서(2026.09) {len(out)}법인")
    return out


def full_fetch():
    K = key()
    OUT.mkdir(parents=True, exist_ok=True)
    GZ.mkdir(exist_ok=True)
    items = json.loads(FLIST.read_text(encoding="utf-8"))["items"] if FLIST.exists() else full_list(K)
    state = json.loads(FSTATE.read_text(encoding="utf-8")) if FSTATE.exists() else {}
    t0, done, refused, calls = time.time(), 0, 0, 0
    todo = [x for x in items if x["rcept_no"] not in state]
    log(f"본문 수집 시작 — 전체 {len(items)} · 남음 {len(todo)}")
    for i, x in enumerate(todo, 1):
        no = x["rcept_no"]
        try:
            d = get("https://opendart.fss.or.kr/api/document.xml", K, rcept_no=no)
            refused = 0
        except RuntimeError as e:
            refused += 1
            log(f"전송 실패 {no}: {e} (연속 {refused})")
            if refused >= REFUSED_MAX:
                sys.exit("연결 오류 연속 — 차단으로 보고 중단(이어받기 가능)")
            continue
        calls += 1
        if d.content[:2] == b"PK":
            z = zipfile.ZipFile(io.BytesIO(d.content))
            import gzip
            (GZ / f"{no}.xml.gz").write_bytes(gzip.compress(b"\n".join(z.read(n) for n in z.namelist()), 6))
            state[no] = "ok"
        elif b"020" in d.content[:300]:
            FSTATE.write_text(json.dumps(state), encoding="utf-8")
            sys.exit("DART 일일 한도 — 중단(이어받기 가능)")
        else:
            state[no] = "본문없음: " + d.text[:100]
        time.sleep(0.3)
        done += 1
        if done % 100 == 0:
            FSTATE.write_text(json.dumps(state), encoding="utf-8")
            el = time.time() - t0
            log(f"진행 {done}/{len(todo)} · 경과 {el/60:.1f}분 · 남은 예상 {(len(todo)-done)*el/done/60:.0f}분")
    FSTATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    log(f"본문 수집 끝 — ok {sum(v == 'ok' for v in state.values())} · 실패/없음 {sum(v != 'ok' for v in state.values())}")


def full_extract():
    import gzip
    items = json.loads(FLIST.read_text(encoding="utf-8"))["items"]
    rows = []
    for x in items:
        p = GZ / f"{x['rcept_no']}.xml.gz"
        if not p.exists():
            continue
        b = gzip.decompress(p.read_bytes())
        try:
            s = b.decode("utf-8")
        except UnicodeDecodeError:
            s = b.decode("cp949", errors="replace")
        r = extract_one(s)
        r.pop("6차입금", None)                      # 단위가 섞여 믿을 수 없다(시험 결과) — 표 셀 파싱으로 다시 만들기 전엔 내지 않는다
        r["10계약·연구개발"].pop("연구개발비", None)
        rows.append({"ticker": x["stock_code"], "name": x["corp_name"], "corp": x["corp_code"], "rcept_no": x["rcept_no"],
                     "rcept_dt": x["rcept_dt"], "corrections": x["corrections"], **r})
    (OUT / "extract-full.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    log(f"전체 추출 {len(rows)}건 저장 → extract-full.json")
    for it in ITEMS:
        print(f"  {it:12s}", dict(Counter(r[it]["상태"] for r in rows)))
    n = len(rows)
    print("  1감사이력", dict(Counter(r["1감사이력"]["상태"] for r in rows)), "| 변형의견", sum(bool(r["1감사이력"].get("변형의견")) for r in rows),
          "| 계속기업 언급", sum(bool(r["1감사이력"].get("계속기업")) for r in rows))
    print("  2소송 실소송", sum(r["2소송·우발채무"]["실소송문구"] for r in rows), "· 없음문구", sum(r["2소송·우발채무"]["소송없음문구"] for r in rows),
          "· 불명", sum(not r["2소송·우발채무"]["실소송문구"] and not r["2소송·우발채무"]["소송없음문구"] for r in rows))
    print("  7 최근12개월 최대주주 변동", sum(bool(r["7최대주주변동"].get("최근12개월")) for r in rows), f"/ {n}")


if __name__ == "__main__":
    {"collect": collect, "titles": titles, "extract": extract, "full-fetch": full_fetch, "full-extract": full_extract}[sys.argv[1]]()
