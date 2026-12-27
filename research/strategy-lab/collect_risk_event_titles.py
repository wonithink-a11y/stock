#!/usr/bin/env python3
"""위험 사건(장기 거래정지·상장폐지) 원장용 공시 제목 수집 — 기존 모음(data/dart_event_titles, 1,724개사)에 없는 회사만.

기존 모음과 섞지 않는다(그쪽은 cache_through 가 파일별 최소 날짜를 본다). 출력은 .cache/dart-event-titles-ext/(gitignore).
대상 = A2a·A2b 에 가격이 있는 보통주 ∪ 가격 품질 제외 종목(A2b 는 2016 년 이후 위반분) − 기존 모음. 점수·수익률은 읽지 않는다.
동시 조회 2개 고정: 2026-10-19 에 4~8개로 PC IP 가 차단됐다. 회사별 파일이라 중단 뒤 이어받는다.

    python research/strategy-lab/collect_risk_event_titles.py --root C:/Users/User/projects/stock [--limit N]
"""
import argparse
import gzip
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import collect_dart_event_titles as base

END = "20261224"


def git_lines(root, path):
    b = subprocess.run(["git", "-C", str(root), "show", "origin/main:" + path], capture_output=True, check=True).stdout
    b = gzip.decompress(b) if path.endswith(".gz") else b
    return [json.loads(x) for x in b.decode().splitlines() if x.strip()]


def targets(root):
    corp = {r.get("ticker") or r.get("stock_code") or r.get("stockCode"): r.get("corp") or r.get("corp_code")
            for r in git_lines(root, "data/backfill/dart/corpcode.jsonl")}
    P = "data/backfill/price/"
    tk = {r["ticker"] for r in git_lines(root, P + "a2b/delisted-exit.jsonl.gz") if r["inAnalysisWindow"]}
    tk |= {r["ticker"] for r in git_lines(root, "data/backfill/universe/a1a/current.jsonl")}      # 가격 제외분 포함
    tk |= {r["ticker"] for r in git_lines(root, P + "a2b/price-quality-excluded.jsonl.gz")
           if r["violations"] and r["violations"][-1]["date"] >= "2016"}
    tk = {t for t in tk if t[-1] == "0"}                                                          # 보통주
    have = {f.stem for f in (Path(root) / "research/strategy-lab/data/dart_event_titles").glob("*.json")}
    return sorted({corp[t] for t in tk if corp.get(t)} - have), sorted(t for t in tk if not corp.get(t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    base.ROOT = a.root
    base.CACHE = str(Path(a.root) / "research/strategy-lab/.cache/dart-event-titles-ext")
    base.END = END
    key = base.load_env().get("DART_API_KEY")
    if not key:
        sys.exit("DART_API_KEY 없음")
    corps, nocorp = targets(a.root)
    todo = [c for c in corps if not os.path.exists(os.path.join(base.CACHE, c + ".json"))][: a.limit]
    print(f"대상 {len(corps)} · 법인코드 없음 {len(nocorp)} · 남음 {len(todo)}", flush=True)
    calls, lock, stop, fail, n, t0 = [0], threading.Lock(), threading.Event(), [], [0], time.time()

    def one(c):
        if stop.is_set():
            return
        mine = [0]
        try:
            base.fetch_corp(key, c, mine)
        except base.LimitReached:
            stop.set(); fail.append((c, "한도")); return
        except Exception as e:                      # 주소에 키가 있으므로 예외 종류만 남긴다
            fail.append((c, type(e).__name__))
            if len(fail) >= 5:
                stop.set()
            return
        with lock:
            calls[0] += mine[0]; n[0] += 1
            if n[0] % 100 == 0:
                print(f"{n[0]}/{len(todo)} · 조회 {calls[0]} · {time.time() - t0:.0f}초", flush=True)
        time.sleep(0.05)

    with ThreadPoolExecutor(2) as ex:
        list(ex.map(one, todo))
    print(f"끝: 회사 {n[0]} · 조회 {calls[0]} · {time.time() - t0:.0f}초 · 실패 {fail} · 중단 {stop.is_set()}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
