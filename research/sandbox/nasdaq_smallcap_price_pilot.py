#!/usr/bin/env python
"""시험 — 2021-04-29 나스닥 소형주 명단에서 무작위 50곳의 3년 가격을 Tiingo 무료로 얼마나 구할 수 있나 (자료 점검, 전략 시험 아님).

명단: GitHub rreichel3/US-Stock-Symbols 커밋 a473118cb6(2021-04-30 00:55 UTC = 4-29 장 마감 뒤). 그날의 이름·값·시총이 있어 나중에 망한 회사도 들어 있다.
가격을 보기 전에 정한 것:
  무리 = 미국 회사, 이름에 'Common Stock', 시총 0.5억~10억 달러, 백지수표 회사(SPAC) 제외. 순서 = sha256("nasdaq-pilot|2021-04|기호") 작은 순, 앞의 50곳.
  맞음 = 2021-04-28~29 Tiingo 무조정 종가가 명단의 값과 2% 안(기호 재사용·다른 회사를 거른다). 안 맞으면 기호+Q 를 한 번 더 본다.
  확보 = 맞음. 확보율 95% 미만이면 본 수집을 하지 않는다. 확보한 것은 2024-04-30 까지 이어지는지, 중간에 끝나는지 따로 센다.
Tiingo 원자료는 개인 내부용이라 저장소에 올리지 않는다(<출력 폴더>에만).

  python -X utf8 research/sandbox/nasdaq_smallcap_price_pilot.py <명단 json> <출력 폴더> [--list] | --selftest
"""
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path("C:/Users/User/projects/stock")
USAGE = ROOT / "research/strategy-lab/data/us-pit/raw/tiingo_usage.json"
N, CAP, A, Z = 50, 480, "2021-04-28", "2024-04-30"
SPAC = re.compile(r"\bAcquisitions?\b|\bBlank Check\b|\bMerger Corp|\bSPAC\b", re.I)


def universe(j):
    num = lambda s: float(re.sub(r"[$,]", "", s or "") or 0)  # noqa: E731
    u = [{"s": x["symbol"].strip(), "name": x["name"], "px": num(x["lastsale"]), "mcap": num(x["marketCap"]), "sector": x["sector"]} for x in j
         if x["country"] == "United States" and "Common Stock" in x["name"] and not SPAC.search(x["name"])]
    u = [x for x in u if 5e7 <= x["mcap"] <= 1e9 and x["px"] > 0]
    return sorted(u, key=lambda x: hashlib.sha256(f"nasdaq-pilot|2021-04|{x['s']}".encode()).hexdigest())


def key():
    return next(l.split("=", 1)[1].strip().strip("\"'") for l in open(ROOT / ".env", encoding="utf-8") if l.startswith("TIINGO_API_KEY"))


def fetch(sym, out, k):
    f = out / f"{sym}.json"
    if f.exists():
        return json.loads(f.read_text())
    u = json.loads(USAGE.read_text())
    m = u.setdefault(date.today().strftime("%Y-%m"), [])
    if sym not in m and len(m) >= CAP:
        raise SystemExit("월 한도 근처 — 멈춤")
    q = urllib.request.Request(f"https://api.tiingo.com/tiingo/daily/{sym}/prices?startDate={A}&endDate={Z}", headers={"Authorization": "Token " + k})
    try:
        r = json.load(urllib.request.urlopen(q, timeout=60))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise SystemExit(f"429 한도 — {sym} 부터 나중에 이어 받는다")
        if e.code != 404:
            raise
        r = []
    f.write_text(json.dumps(r))
    if sym not in m:
        u[date.today().strftime("%Y-%m")] = sorted(m + [sym])
        USAGE.write_text(json.dumps(u))
    time.sleep(1)
    return r


def judge(px, r):
    head = [b["close"] for b in r if b["date"][:10] in ("2021-04-28", "2021-04-29")]
    ok = any(c and abs(c / px - 1) <= .02 for c in head)
    end = r[-1]["date"][:10] if r else None
    return {"ok": ok, "end": end, "full": bool(ok and end >= "2024-04-26"),
            "mult": round(r[-1]["adjClose"] / next(b["adjClose"] for b in r if b["date"][:10] >= "2021-04-29"), 3) if ok else None, "last": r[-1]["close"] if r else None}


def main():
    u = universe(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    print("무리", len(u))
    if "--list" in sys.argv:
        for x in u[:N]:
            print(x["s"], x["name"][:60], round(x["mcap"] / 1e6), x["px"])
        return
    out, k, rows = Path(sys.argv[2]), key(), []
    out.mkdir(parents=True, exist_ok=True)
    for x in u[:N]:
        v = judge(x["px"], fetch(x["s"], out, k)) | {"via": x["s"]}
        if not v["ok"]:
            w = judge(x["px"], fetch(x["s"] + "Q", out, k)) | {"via": x["s"] + "Q"}
            v = w if w["ok"] else v | {"qEnd": w["end"]}
        rows.append(x | v)
    (out / "_result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("확보", sum(r["ok"] for r in rows), "/", len(rows), "· 끝까지", sum(r["full"] for r in rows))
    for r in rows:
        if not r["full"]:
            print(r)


def selftest():
    b = lambda d, c: {"date": d + "T00", "close": c, "adjClose": c}  # noqa: E731
    assert judge(10, [b("2021-04-29", 10.1), b("2024-04-30", 5.05)]) == {"ok": True, "end": "2024-04-30", "full": True, "mult": .5, "last": 5.05}
    assert not judge(10, [b("2021-04-29", 12)])["ok"] and not judge(10, [])["ok"] and not judge(10, [b("2021-04-29", 10), b("2022-01-03", 1)])["full"]
    j = [{"symbol": s, "name": n, "lastsale": "$1,000.5", "marketCap": c, "country": "United States", "sector": ""} for s, n, c in (("A", "A Common Stock", "6e7"), ("B", "B Acquisition Corp. Common Stock", "6e7"), ("C", "C Warrant", "6e7"), ("D", "D Common Stock", "2e9"))]
    assert [x["s"] for x in universe(j)] == ["A"] and universe(j)[0]["px"] == 1000.5
    print("selftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
