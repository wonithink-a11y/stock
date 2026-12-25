"""PC 웹이 보는 저장소 자료를 GitHub main 에서 직접 받아 메모리에 둔다 — git pull 을 안 해도 후보·가격이 최신이다.

공개 저장소의 공개 파일만, 키 없이, 읽기만 한다. 디스크에는 쓰지 않는다(이 폴더의 파일과 git 상태는 그대로).
바뀐 파일만 내려받고(ETag → 304), 실패하면 마지막으로 받은 것, 그것도 없으면 이 폴더의 파일을 쓴다.
"""
from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, Optional, Tuple

from . import stockcard

BASE = "https://raw.githubusercontent.com/wonithink-a11y/stock/main/"
FILES = ("docs/data/pipeline/latest.json", "docs/data/pipeline/review.json", "docs/data/breakout-scan.json", "docs/data/prices.json",
         "docs/data/trade-levels.json", "docs/data/stock-context.json", "docs/data/latest.json", "docs/data/sector-strength.json",
         "docs/data/eps-ttm.json", "docs/data/contract-liab.json", "ui/data/positions.json")
EVERY_SEC = 600
_etag: Dict[str, str] = {}


def _get(rel: str, etag: str) -> Optional[Tuple[bytes, str]]:
    """(본문, ETag). 안 바뀌었으면 None."""
    h = {"Accept-Encoding": "gzip", "User-Agent": "autotrader-web", **({"If-None-Match": etag} if etag else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + rel, headers=h), timeout=30) as r:
            b = r.read()
            return (gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b), r.headers.get("ETag") or ""
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None
        raise


def refresh(get: Callable = _get) -> Tuple[int, Dict[str, str]]:
    """한 바퀴. (새로 받은 파일 수, {실패한 파일: 이유}). 한 파일이 실패해도 나머지는 계속한다."""
    new, bad = 0, {}
    for rel in FILES:
        try:
            got = get(rel, _etag.get(rel, ""))
            if got is None:
                continue
            d = json.loads(got[0])
            if not isinstance(d, dict) or not d:
                raise ValueError("빈 자료")
        except Exception as e:                          # noqa: BLE001 — 받기 실패가 웹을 멈추면 안 된다
            bad[rel] = type(e).__name__
            continue
        stockcard._remote[rel], _etag[rel] = d, got[1]     # 다 읽힌 것만 바꾼다 — 깨진 응답이 멀쩡한 자료를 덮지 않게
        new += 1
    return new, bad


def start() -> None:
    def loop():
        last = None
        while True:
            new, bad = refresh()
            if new or bad != last:                      # 10분마다 같은 줄을 쌓지 않는다
                print(f"repo data: new {new}, failed {bad or 0}", flush=True)
            last = bad
            time.sleep(EVERY_SEC)
    threading.Thread(target=loop, daemon=True, name="fresh").start()
