"""SEC·Yahoo 무료 자료 받기 — 디스크 캐시(.cache, 커밋 안 함) + 속도 제한. User-Agent 는 일반 이름만."""
import datetime as dt
import gzip
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".cache"
UA = {"User-Agent": "generic-client", "Accept-Encoding": "gzip"}
SEC = "https://data.sec.gov/"
_lock, _next = threading.Lock(), {}


def _get(url, host, per_sec):
    """404 는 None, 그 밖의 실패는 3번 뒤 예외 — '없음'과 '못 받음'을 섞지 않는다."""
    err = None
    for a in range(3):
        with _lock:
            t = max(time.time(), _next.get(host, 0))
            _next[host] = t + 1 / per_sec
        time.sleep(max(0, t - time.time()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:  # noqa: BLE001 — 끊김·시간 초과는 다시 시도
            err = e
        time.sleep(2 * (a + 1))
    raise RuntimeError(f"{url}: {err}")


def cached(run, name, url, host="sec", per_sec=7, trim=None):
    """run = 실행 달(YYYY-MM). 같은 달 안에서는 한 번만 받는다."""
    f = CACHE / run / f"{name}.json.gz"
    if f.exists():
        return json.loads(gzip.decompress(f.read_bytes()))
    d = _get(url, host, per_sec)
    if d is not None and trim:
        d = trim(d)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(d).encode(), 3))
    tmp.replace(f)
    return d


def frame(run, tax, tag, unit, period):
    d = cached(run, f"frames/{tag}-{period}", f"{SEC}api/xbrl/frames/{tax}/{tag}/{unit}/{period}.json")
    return {} if d is None else {r["cik"]: r["val"] for r in d["data"]}


def _trim_sub(s):
    r = s["filings"]["recent"]
    return {**{k: s.get(k) for k in ("cik", "name", "sic", "sicDescription", "tickers", "exchanges", "formerNames", "fiscalYearEnd")},
            "country": ((s.get("addresses") or {}).get("business") or {}).get("stateOrCountryDescription"),
            "older": s["filings"]["files"], "filings": list(zip(r["form"], r["filingDate"], r["reportDate"], r["items"]))}


def submission(run, cik):
    return cached(run, f"sub/{cik}", f"{SEC}submissions/CIK{cik:010d}.json", trim=_trim_sub)


def older_filings(run, name):
    d = cached(run, f"sub/{name}", f"{SEC}submissions/{name}", trim=lambda r: list(zip(r["form"], r["filingDate"])))
    return d or []


def facts(run, cik):
    d = cached(run, f"facts/{cik}", f"{SEC}api/xbrl/companyfacts/CIK{cik:010d}.json")
    return (d or {}).get("facts", {})


def yahoo(run, sym, start="2024-12-01"):
    """일봉. {'first': 첫 거래일, 'type':, 'name':, 'bars': [(날짜, 종가, 조정종가, 거래량)], 'splits': [(날짜, 배수)]} 또는 None."""
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    url = (f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?period1={p1}&period2={int(time.time())}"
           "&interval=1d&events=div%2Csplit&includeAdjustedClose=true")

    def trim(d):
        res = (d["chart"].get("result") or [None])[0]
        if not res or not res.get("timestamp"):
            return None
        m, q = res["meta"], res["indicators"]["quote"][0]
        off = m.get("gmtoffset", 0)
        day = lambda t: (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).strftime("%Y-%m-%d")  # noqa: E731
        adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
        return {"first": day(m["firstTradeDate"]) if m.get("firstTradeDate") is not None else None, "type": m.get("instrumentType"),
                "name": m.get("longName") or m.get("shortName"), "currency": m.get("currency"),
                "bars": [(day(t), c, a, v) for t, c, a, v in zip(res["timestamp"], q["close"], adj, q["volume"]) if c],
                "splits": sorted((day(int(k)), s["numerator"] / s["denominator"]) for k, s in ((res.get("events") or {}).get("splits") or {}).items())}
    return cached(run, f"px/{sym}", url, host="yahoo", per_sec=5, trim=trim)


def many(fn, items, n=8):
    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(fn, items))
