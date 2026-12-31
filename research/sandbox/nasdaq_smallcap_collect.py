#!/usr/bin/env python
"""본 수집 — 나스닥 소형주 표본의 가격을 Tiingo 무료로 받는다 (시험 nasdaq_smallcap_price_pilot.py 의 확보율 95% 이상일 때만).

명단 = 2021·2022·2023 년 4월 말 세 날의 GitHub 명단. 세 무리를 합쳐 시험과 같은 sha256 순서로 받는다 → 어디서 멈춰도 해마다 무작위 표본이다.
정각마다 시간당 한도가 풀리므로 429 면 다음 정각 1분 뒤까지 쉰다. 월 480종목에서 멈춘다. 원자료는 <출력 폴더>에만.

  python -X utf8 research/sandbox/nasdaq_smallcap_collect.py <명단 폴더(nq2021.json …)> <출력 폴더>
"""
import csv
import io
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nasdaq_smallcap_price_pilot as pl  # noqa: E402

DAYS = {2021: ("2021-04-28", "2021-04-29"), 2022: ("2022-04-28", "2022-04-29"), 2023: ("2023-04-27", "2023-04-28")}
A, Z = "2020-04-01", "2026-12-30"


def union(folder):
    """기호 → {해: 명단 값}, 해시 순서."""
    m = {}
    for y in DAYS:
        for x in pl.universe(json.loads((folder / f"nq{y}.json").read_text(encoding="utf-8"))):
            m.setdefault(x["s"], {})[y] = x
    o = pl.universe([{"symbol": s, "name": "Common Stock", "lastsale": "1", "marketCap": "6e7", "country": "United States", "sector": ""} for s in m])
    return [(x["s"], m[x["s"]]) for x in o]


def match(rows, years):
    c = {r["date"][:10]: float(r["close"]) for r in rows}
    return {y: any(d in c and abs(c[d] / v["px"] - 1) <= .02 for d in DAYS[y]) for y, v in years.items()}


def fetch(sym, out, k):
    f = out / f"{sym}.csv"
    while not f.exists():
        u = json.loads(pl.USAGE.read_text())
        mo = date.today().strftime("%Y-%m")
        m = u.get(mo, [])
        if sym not in m and len(m) >= pl.CAP:
            return None
        q = urllib.request.Request(f"https://api.tiingo.com/tiingo/daily/{sym}/prices?startDate={A}&endDate={Z}&format=csv", headers={"Authorization": "Token " + k})
        try:
            t = urllib.request.urlopen(q, timeout=90).read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                w = 3660 - time.time() % 3600
                print(datetime.now(), sym, "429 — 다음 정각까지", int(w), "초", flush=True)
                time.sleep(w)
                continue
            if e.code != 404:
                raise
            t = ""
        f.write_text(t, encoding="utf-8", newline="")
        u[mo] = sorted({*m, sym})
        pl.USAGE.write_text(json.dumps(u))
        time.sleep(1)
    return [r for r in csv.DictReader(io.StringIO(f.read_text(encoding="utf-8"))) if r.get("close")]


def main():
    todo, out, k, res = union(Path(sys.argv[1])), Path(sys.argv[2]), pl.key(), {}
    out.mkdir(parents=True, exist_ok=True)
    print("합친 무리", len(todo), {y: sum(y in v for _, v in todo) for y in DAYS}, flush=True)
    for s, years in todo:
        r = fetch(s, out, k)
        if r is None:
            print("월 한도에서 멈춤", s)
            break
        ok, via = match(r, years), {}
        if not all(ok.values()):
            q = fetch(s + "Q", out, k)
            if q is None:
                print("월 한도에서 멈춤", s)
                break
            for y, v in match(q, years).items():
                if v and not ok[y]:
                    ok[y], via[y] = True, s + "Q"
        res[s] = {"name": next(iter(years.values()))["name"], "ok": ok, "via": via}
        (out / "_match.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        if len(res) % 25 == 0:
            print(datetime.now(), len(res), "곳", {y: f"{sum(r['ok'].get(y, False) for r in res.values())}/{sum(y in r['ok'] for r in res.values())}" for y in DAYS}, flush=True)
    print("끝", len(res), {y: f"{sum(r['ok'].get(y, False) for r in res.values())}/{sum(y in r['ok'] for r in res.values())}" for y in DAYS})


if __name__ == "__main__":
    main()
