#!/usr/bin/env python
"""영상 주장 확인(SANDBOX, 판정 아님): 2022-12-27 에 미국 주식을 샀다면 몇 %가 10배에 닿았나.

지금도 거래되는 회사만 있어(상장폐지 빠짐) 비율이 실제보다 좋게 나온다 = 상한. 기호 목록은 us-tenbagger 가격 캐시의 파일 이름.
  python -X utf8 research/sandbox/us_2022dec_base_rate.py <기호 캐시 폴더> <받은 자료 저장 폴더>
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
dst.mkdir(parents=True, exist_ok=True)
lock, nxt = threading.Lock(), [0.0]
T0, T1 = 1640000000, 1798329600   # 2021-12-20 ~ 2026-12-27


def get(s):
    f = dst / f"{s}.json"
    if f.exists():
        return json.loads(f.read_text())
    for a in range(3):
        with lock:
            t = max(time.time(), nxt[0])
            nxt[0] = t + 1 / 7
        time.sleep(max(0, t - time.time()))
        try:
            u = f"https://query1.finance.yahoo.com/v8/finance/chart/{s}?period1={T0}&period2={T1}&interval=1d"
            r = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 generic-client"}), timeout=30))["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            b = [[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"), c, v or 0] for t, c, v in zip(r.get("timestamp", []), q.get("close", []), q.get("volume", [])) if c]
            f.write_text(json.dumps(b))
            return b
        except urllib.error.HTTPError as e:
            if e.code == 404:
                f.write_text("[]")
                return []
            time.sleep(5 * (a + 1))
        except Exception:  # noqa: BLE001 — 끊김은 다시 시도, 끝내 실패하면 None 으로 센다
            time.sleep(2 * (a + 1))
    return None


syms = sorted(p.name.split(".json")[0] for p in src.glob("*.json.gz"))
with ThreadPoolExecutor(6) as ex:
    bars = dict(zip(syms, ex.map(get, syms)))
rows, fail = [], [s for s in syms if bars[s] is None]
for s, b in bars.items():
    if not b or b[0][0] > "2022-01-31" or b[-1][0] < "2026-12-18":
        continue
    d, c, v = np.array([x[0] for x in b]), np.array([x[1] for x in b], float), np.array([x[2] for x in b], float)
    i = int(np.searchsorted(d, "2022-12-27"))
    if d[i] != "2022-12-27" or (c * v)[i - 19:i + 1].mean() < 1e6:
        continue
    rows.append((s, c[i] / c[max(0, i - 251):i + 1].max() - 1, c[i:].max() / c[i], c[-1] / c[i]))
print("기호", len(syms), "못 받음", len(fail), "비교 대상", len(rows))
A = np.array([r[1:] for r in rows])
for n, m in (("전체", A[:, 0] <= 0), ("-50% 이상 하락", A[:, 0] <= -.5), ("-70% 이상 하락", A[:, 0] <= -.7), ("하락 50% 미만", A[:, 0] > -.5)):
    x = A[m]
    print(f"{n}: {len(x)}곳 · 최고 10배 {np.mean(x[:, 1] >= 10):.1%} · 최고 5배 {np.mean(x[:, 1] >= 5):.1%} · 지금 10배 {np.mean(x[:, 2] >= 10):.1%} · 지금 손실 {np.mean(x[:, 2] < 1):.1%} · 지금 -70% {np.mean(x[:, 2] <= .3):.1%} · 중앙 {np.median(x[:, 2]):.2f}배 · 평균 {x[:, 2].mean():.2f}배")
print("최고 10배:", sorted(((r[0], round(r[2], 1), round(r[3], 1), round(r[1], 2)) for r in rows if r[2] >= 10), key=lambda z: -z[1])[:60])
