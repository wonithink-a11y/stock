#!/usr/bin/env python
"""나스닥 소형주 표본의 SEC 사건 기록(상장폐지 Form 25/15 · 8-K 항목)과 임원 매매 자료를 받는다. 결과 변수라 조건별로 나눠 보지 않는다 — 전체 건수만 찍는다.

  python -X utf8 research/sandbox/nasdaq_smallcap_events.py subs <fin.parquet> <출력 parquet>
  python -X utf8 research/sandbox/nasdaq_smallcap_events.py insider <저장 폴더>
"""
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sec_ftd as sf  # noqa: E402

KEEP = re.compile(r"^(25|25-NSE|15-12[BG]|15-15D|8-K|10-K|DEFM14A|SC 14D9|SC 13E3)(/A)?$")
UA = {"User-Agent": sf.agent()}


def get(u):
    for i in range(3):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read()
            time.sleep(.5)   # 스레드 3개 → 초당 6회 아래
            return json.loads(r)
        except (TimeoutError, OSError):
            time.sleep(3 * (i + 1))
    return None


def one(cik):
    j = get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    if j is None:
        return cik, None, None
    parts = [j["filings"]["recent"]]
    for f in j["filings"]["files"]:
        if f["filingTo"] >= "2021-04-01":
            p = get("https://data.sec.gov/submissions/" + f["name"])
            if p is None:
                return cik, None, None
            parts.append(p)
    rows = [(cik, a, b, c) for p in parts for a, b, c in zip(p["form"], p["filingDate"], p["items"]) if b >= "2021-04-01" and KEEP.match(a)]
    return cik, rows, {"cik": cik, "nowName": j.get("name"), "tickers": ",".join(j.get("tickers") or []), "exch": ",".join(x or "" for x in j.get("exchanges") or []), "former": json.dumps(j.get("formerNames"))}


def subs(fin, dst):
    ciks = sorted(pd.read_parquet(fin).cik.dropna().unique())
    with ThreadPoolExecutor(3) as ex:
        r = list(ex.map(one, ciks))
    bad = [c for c, a, _ in r if a is None]
    d = pd.DataFrame([x for _, a, _ in r for x in a or ()], columns=["cik", "form", "filed", "items"])
    d.to_parquet(dst)
    pd.DataFrame([m for _, _, m in r if m]).to_parquet(str(dst).replace(".parquet", "_meta.parquet"))
    n = lambda m: d[m].cik.nunique()  # noqa: E731
    print("회사", len(ciks), "실패", len(bad), "· Form 25", n(d.form.str.startswith("25")), "· 파산 8-K(1.03)", n(d["items"].fillna("").str.contains("1.03", regex=False)),
          "· 상장폐지 통지(3.01)", n(d["items"].fillna("").str.contains("3.01", regex=False)), "· 인수 완료(2.01)", n(d["items"].fillna("").str.contains("2.01", regex=False)))


def insider(folder):
    h = urllib.request.urlopen(urllib.request.Request("https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets", headers=UA), timeout=60).read().decode()
    L = sorted(set(re.findall(r'href="([^"]*20\d\dq[1-4][^"]*\.zip)"', h)))
    for u in L:
        q = re.search(r"20\d\dq[1-4]", u)[0]
        if "2020q2" <= q <= "2023q2":
            p = sf.sec_get("https://www.sec.gov" + u if u.startswith("/") else u, Path(folder) / f"{q}.zip")
            print(q, p.stat().st_size >> 20, "MB", flush=True)


if __name__ == "__main__":
    subs(sys.argv[2], sys.argv[3]) if sys.argv[1] == "subs" else insider(sys.argv[2])
