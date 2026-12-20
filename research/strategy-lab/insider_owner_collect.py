#!/usr/bin/env python3
"""DART D002(임원·주요주주 소유상황보고서) 전수 수집기 — 사전등록 insider-owner-explore-prereg-2026-12 의 수집 단계.

    python research/strategy-lab/insider_owner_collect.py          # 재개 가능(체크포인트 = rows/fail jsonl)
    python research/strategy-lab/insider_owner_collect.py status   # 진행 현황(DART 호출 없음)

산출: research/strategy-lab/.cache/insider-owner/{list.jsonl, rows.jsonl, fail.jsonl, collect.log}  (git 제외)
원문은 저장하지 않는다(파싱 결과만). 성과(수익률)는 계산하지 않는다. 순차 호출(동시 1).
중단 게이트: 최근 500건에서 파싱 오류 > 5% · 014(문서 없음) > 10%, 또는 기타 오류 연속 50건 -> 종료 코드 3/5/4.
DART 한도(020) 는 다음 날 00:10 KST 까지 쉬었다가 같은 건부터 재개한다.
"""
from __future__ import annotations

import collections
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import insider_owner_parse as P  # noqa: E402

OUT = Path(__file__).resolve().parent / ".cache" / "insider-owner"
LIST, ROWS, FAIL, LOG = OUT / "list.jsonl", OUT / "rows.jsonl", OUT / "fail.jsonl", OUT / "collect.log"
KST = timezone(timedelta(hours=9))
WINDOW, PARSE_MAX, E014_MAX, OTHER_RUN_MAX = 500, 0.05, 0.10, 50
KEEP_META = ("IFR_NM", "IFR_ID2", "IFR_TP", "STF_RYN", "STF_PSM", "RPT_DST", "CRP_CD")


def log(msg):
    line = f"{datetime.now(KST):%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_ids(path):
    s = set()
    if path.exists():
        for line in open(path, encoding="utf-8"):
            if line.strip():
                s.add(json.loads(line)["rcept_no"])
    return s


def append(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def sleep_until_quota_reset():
    now = datetime.now(KST)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
    if now.hour == 0 and now.minute < 10:
        nxt = now.replace(minute=10, second=0, microsecond=0)
    log(f"DART 한도(020) — {nxt:%m-%d %H:%M} 까지 대기")
    while datetime.now(KST) < nxt:
        time.sleep(60)


def build_list(K):
    seen = read_ids(LIST)
    for a, b in P.quarters():
        mark = OUT / f"list-done-{a}"
        if mark.exists():
            continue
        p = dict(bgn_de=a, end_de=b, pblntf_detail_ty="D002", page_count=100)
        r = P.call("list.json", K, page_no=1, **p).json()
        tp = int(r.get("total_page", 1))
        n0 = len(seen)
        for pg in range(1, tp + 1):
            L = r["list"] if pg == 1 else P.call("list.json", K, page_no=pg, **p).json().get("list", [])
            for x in L:
                if x["rcept_no"] not in seen:
                    seen.add(x["rcept_no"])
                    append(LIST, {k: x[k] for k in ("corp_code", "corp_name", "stock_code", "corp_cls", "report_nm", "rcept_no", "flr_nm", "rcept_dt")})
        mark.write_text(str(r.get("total_count")), encoding="utf-8")
        log(f"목록 {a}~{b}: total_count {r.get('total_count')} 신규 {len(seen) - n0}")


def fetch_one(K, no):
    """-> ('ok', raw) | ('e014',) | ('quota',) | ('other', text)"""
    for t in range(5):
        r = P.call("document.xml", K, rcept_no=no)
        if r is None:
            time.sleep(5 * (t + 1)); continue
        try:
            z = zipfile.ZipFile(io.BytesIO(r.content))
            return "ok", z.read(z.namelist()[0])
        except Exception:
            m = re.search(rb"<status>(\d+)</status>", r.content[:300])
            st = m[1].decode() if m else "?"
            if st == "014":
                return "e014", None
            if st == "020":
                return "quota", None
            if st in ("800", "900", "?") and t < 4:
                time.sleep(10 * (t + 1)); continue
            return "other", st
    return "other", "network"


def status():
    lst, rows, fail = read_ids(LIST), read_ids(ROWS), read_ids(FAIL)
    kinds = collections.Counter(json.loads(l)["kind"] for l in open(FAIL, encoding="utf-8")) if FAIL.exists() else {}
    print(json.dumps({"list": len(lst), "parsed": len(rows), "fail": dict(kinds), "remaining": len(lst - rows - fail)}, ensure_ascii=False))


def single_instance():
    """이미 돌고 있으면 조용히 종료(스케줄러가 반복 호출해도 안전). 락 = 실행 중 PID."""
    import atexit, os, subprocess
    lock = OUT / "collect.lock"
    if lock.exists():
        pid = lock.read_text().strip()
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
        if pid and f'"{pid}"' in out and "python" in out.lower():
            print("이미 실행 중 PID", pid); sys.exit(0)
    lock.write_text(str(os.getpid()))
    atexit.register(lambda: lock.unlink(missing_ok=True))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    single_instance()
    K = P.key()
    log("수집 시작/재개")
    build_list(K)
    meta = {}
    for line in open(LIST, encoding="utf-8"):
        x = json.loads(line); meta[x["rcept_no"]] = x
    done = read_ids(ROWS) | read_ids(FAIL)
    todo = sorted(no for no in meta if no not in done)
    log(f"목록 {len(meta)}건 · 완료 {len(done)} · 남음 {len(todo)}")
    win, other_run, n, t0 = collections.deque(maxlen=WINDOW), 0, 0, time.time()
    for no in todo:
        x = meta[no]
        while True:
            res = fetch_one(K, no)
            if res[0] != "quota":
                break
            sleep_until_quota_reset()
        kind = res[0]
        if kind == "ok":
            try:
                o = P.parse(res[1])
                if not o["title"] or "소유상황보고서" not in o["title"] or not o["rows"]:
                    raise ValueError("not_owner_report_or_no_rows")
                append(ROWS, {"rcept_no": no, "rcept_dt": x["rcept_dt"], "corp_code": x["corp_code"], "stock_code": x["stock_code"].strip(),
                              "corp_cls": x["corp_cls"], "report_nm": x["report_nm"], "flr_nm": x["flr_nm"],
                              "meta": {k: o["meta"].get(k, {}).get("t") for k in KEEP_META}, "rows": o["rows"]})
                win.append("ok"); other_run = 0
            except Exception as e:                      # noqa: BLE001
                append(FAIL, {"rcept_no": no, "kind": "parse", "err": repr(e)[:100]})
                win.append("parse"); other_run = 0
        elif kind == "e014":
            append(FAIL, {"rcept_no": no, "kind": "e014", "report_nm": x["report_nm"], "rcept_dt": x["rcept_dt"]})
            win.append("e014"); other_run = 0
        else:
            append(FAIL, {"rcept_no": no, "kind": "other", "err": res[1]})
            win.append("other"); other_run += 1
        n += 1
        if n % 500 == 0:
            c = collections.Counter(win)
            log(f"진행 {n}/{len(todo)} · 창 {dict(c)} · {n / (time.time() - t0):.2f}건/초")
        if other_run >= OTHER_RUN_MAX:
            log("게이트: 기타 오류 연속 50건 — 중단"); sys.exit(4)
        if len(win) == WINDOW:
            c = collections.Counter(win)
            if c["parse"] / WINDOW > PARSE_MAX:
                log(f"게이트: 파싱 오류 {c['parse']}/{WINDOW} > 5% — 중단"); sys.exit(3)
            if c["e014"] / WINDOW > E014_MAX:
                log(f"게이트: 014 {c['e014']}/{WINDOW} > 10% — 중단"); sys.exit(5)
    log("전체 수집 완료"); status()


if __name__ == "__main__":
    status() if len(sys.argv) > 1 and sys.argv[1] == "status" else main()
