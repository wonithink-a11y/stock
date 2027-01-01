#!/usr/bin/env python
"""본 수집 — 나스닥 소형주 표본의 가격을 Tiingo 무료로 받는다 (시험 nasdaq_smallcap_price_pilot.py 의 확보율 95% 이상일 때만).

명단 = 2021·2022·2023 년 4월 말 세 날의 GitHub 명단. 세 무리를 합쳐 시험과 같은 sha256 순서로 받는다 → 어디서 멈춰도 해마다 무작위 표본이다.
정각마다 시간당 한도가 풀리므로 429 면 다음 정각 1분 뒤까지 쉰다. 월 480종목이면 달이 바뀔 때까지 쉬고, 2027-01 한도까지 쓰면 끝난다. 원자료는 <출력 폴더>에만.

  python -X utf8 research/sandbox/nasdaq_smallcap_collect.py <명단 폴더(nq2021.json …)> <출력 폴더>
"""
import csv
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nasdaq_smallcap_price_pilot as pl  # noqa: E402

DAYS = {2021: ("2021-04-28", "2021-04-29"), 2022: ("2022-04-28", "2022-04-29"), 2023: ("2023-04-27", "2023-04-28")}
A, Z = "2020-04-01", "2026-12-30"
LAST = "2027-01"   # 1월 한도까지 쓰고 끝낸다


def month():
    """Tiingo 의 달은 미국 동부 자정에 바뀐다(한국 1일 14시)."""
    return (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m")


def hour_wait(sym, why):
    w = 3660 - time.time() % 3600
    print(datetime.now(), sym, why, "— 다음 정각까지", int(w), "초", flush=True)
    time.sleep(w)


def clean(t):
    """CSV 는 그대로, '없는 기호'·빈 답은 "", 한도 안내문은 그대로(기다림), 그 밖은 None(멈춤)."""
    if t.startswith("date"):
        return t
    if t.strip() in ("", "[]") or re.match(r"Error: Ticker '.*' not found", t):
        return ""
    return t if "You have run over your" in t[:200] else None   # 시간당은 "Error: …", 월 한도는 {"detail": …}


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
        mo = month()
        m = u.get(mo, [])
        if sym not in m and len(m) >= (500 + sum((out / f"{s}.csv").exists() and not (out / f"{s}.csv").stat().st_size for s in m) if mo == "2026-12" else pl.CAP):
            # 12월은 끝나는 달이라 다 쓴다. '없는 기호' 답은 한도에 안 세는 것으로 보여(501번째도 받아짐) 자료를 준 기호만 500 까지 센다
            if mo >= LAST:
                return None
            hour_wait(sym, "이달 480종목 — 달이 바뀌길 기다림")
            continue
        q = urllib.request.Request(f"https://api.tiingo.com/tiingo/daily/{sym}/prices?startDate={A}&endDate={Z}&format=csv", headers={"Authorization": "Token " + k})
        try:
            t = urllib.request.urlopen(q, timeout=90).read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                hour_wait(sym, "429")
                continue
            if e.code != 404:
                raise
            t = ""
        t = clean(t)
        if t is None:
            raise SystemExit(f"{sym}: 모르는 답 — 멈춤")
        if t and not t.startswith("date"):   # 한도 안내문을 200 으로 준다 — 자료로 저장하지 않는다(교훈81)
            hour_wait(sym, "자료가 아닌 답: " + t[:80].replace("\n", " "))
            continue
        f.write_text(t, encoding="utf-8", newline="")
        u[mo] = sorted({*m, sym})
        pl.USAGE.write_text(json.dumps(u))
        time.sleep(1)
    return [r for r in csv.DictReader(io.StringIO(f.read_text(encoding="utf-8"))) if r.get("close")]


def main():
    todo, out, k, res = union(Path(sys.argv[1])), Path(sys.argv[2]), pl.key(), {}
    out.mkdir(parents=True, exist_ok=True)
    f = out / "_alias.json"
    alias = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    print("합친 무리", len(todo), {y: sum(y in v for _, v in todo) for y in DAYS}, flush=True)
    for s, years in todo:
        r = fetch(s, out, k)
        if r is None:
            print("월 한도에서 멈춤", s)
            break
        ok, via, q = match(r, years), {}, r
        for n in (s + "Q", *alias.get(s, ())):   # 파산 표시 기호, 그다음 바뀐 기호(nasdaq_smallcap_alias.py)
            if all(ok.values()):
                break
            q = fetch(n, out, k)
            if q is None:
                break
            for y, v in match(q, years).items():
                if v and not ok[y]:
                    ok[y], via[y] = True, n
        if q is None:
            print("월 한도에서 멈춤", s)
            break
        res[s] = {"name": next(iter(years.values()))["name"], "ok": ok, "via": via}
        (out / "_match.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        if len(res) % 25 == 0:
            print(datetime.now(), len(res), "곳", {y: f"{sum(r['ok'].get(y, False) for r in res.values())}/{sum(y in r['ok'] for r in res.values())}" for y in DAYS}, flush=True)
    print("끝", len(res), {y: f"{sum(r['ok'].get(y, False) for r in res.values())}/{sum(y in r['ok'] for r in res.values())}" for y in DAYS})


if __name__ == "__main__":
    main()
