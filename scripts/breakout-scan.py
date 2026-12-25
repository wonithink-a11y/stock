#!/usr/bin/env python3
"""추세선 돌파 스캐너 — 기록 전용. 점수·후보·주문에 닿지 않는다(설계 docs/control/AI트레이더-설계-2026-12-25.md 1단계).

  python scripts/breakout-scan.py us kr [--msg 파일]   # 관심종목 일봉 → 장부 + 화면 자료. 새 신호가 있으면 알림 글을 파일로
  python scripts/breakout-scan.py --notify 파일        # 그 파일을 텔레그램으로(커밋 뒤에 부른다)

자료: 국내 = 네이버 일봉, 미국 = 야후 일봉(막히면 네이버). 마감 전인 오늘 봉은 버린다.
장부 data/breakout/ledger.json(Actions 만 쓴다) · 화면 docs/data/breakout-scan.json.
신호는 처음 본 값을 그대로 남기고, 그 뒤 진행(진입·절반 매도·종료)은 끝날 때까지 매번 일봉으로 다시 계산한다.
종목의 90% 이상에서 같은 마지막 날짜를 못 받으면 아무것도 쓰지 않고 실패한다.
성적 평균은 일부러 내지 않는다 — 판정 기준을 정하기 전에 중간 성과를 보고 규칙을 고치지 않으려고.
"""
import importlib.util
import json
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from breakout_rules import VERSION, pivots, signals, trade  # noqa: E402

LEDGER, VIEW = ROOT / "data/breakout/ledger.json", ROOT / "docs/data/breakout-scan.json"
CLOSE = {"kr": ("Asia/Seoul", 16, 0), "us": ("America/New_York", 16, 30)}      # 이 시각 전이면 오늘 봉은 미완성
NAME = {"kr": "국내", "us": "미국"}
OPEN = ("waiting", "held", "half")
MIN_COVER = 0.9
SHOW_DAYS = 90


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except Exception:                                   # noqa: BLE001 — 429·시간 초과. 세 번째는 그대로 올린다
            if i == 2:
                raise
            time.sleep(2 * (i + 1))


def naver(path, now):
    j = get(f"https://api.stock.naver.com/chart/{path}/day?startDateTime={now - timedelta(days=400):%Y%m%d}0000&endDateTime={now:%Y%m%d}2359")
    return [(f"{x['localDate'][:4]}-{x['localDate'][4:6]}-{x['localDate'][6:]}", x["openPrice"], x["highPrice"], x["lowPrice"],
             x["closePrice"], x["accumulatedTradingVolume"]) for x in j]


def yahoo(sym):
    r = get(f"https://query2.finance.yahoo.com/v8/finance/chart/{sym.replace('.', '-')}?range=1y&interval=1d")["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    ny = ZoneInfo("America/New_York")
    return [(datetime.fromtimestamp(t, ny).date().isoformat(), *v) for t, *v in
            zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"])]


def bars(market, sym, now):
    """→ (날짜들, (시,고,저,종,거래량)). 마감 전 봉·거래 없는 날은 뺀다."""
    if market == "kr":
        rows = naver(f"domestic/item/{sym}", now)
    else:
        try:
            rows = yahoo(sym)
        except Exception:                                   # noqa: BLE001 — 야후가 막히면 네이버(나스닥은 .O)
            rows = next((r for p in (sym, f"{sym}.O") if (r := quiet(naver, f"foreign/item/{p}", now))), [])
    return clean(rows, market, now)


def quiet(f, *a):
    try:
        return f(*a)
    except Exception:                                       # noqa: BLE001
        return None


def clean(rows, market, now):
    tz, h, m = CLOSE[market]
    t = now.astimezone(ZoneInfo(tz))
    last = t.date() if (t.hour, t.minute) >= (h, m) else t.date() - timedelta(days=1)
    d = {r[0]: r[1:] for r in rows if r[0] <= last.isoformat() and all(x is not None and x > 0 for x in r[1:])}
    ds = sorted(d)
    return ds, np.array([d[x] for x in ds], float).T if ds else np.empty((5, 0))


def follow(rec, ds, a):
    """장부 한 줄의 진행을 일봉으로 다시 계산한다. 끝난 것은 부르지 않는다."""
    if rec["date"] not in ds:
        return
    o, h, l, c, _ = a
    t = ds.index(rec["date"])
    if t + 1 >= len(ds):
        return
    r = trade(o, h, l, c, pivots(l, -1), t, "half")
    if r is None:
        rec.update(status="skipped", closedDate=ds[t + 1])
        return
    e, legs, risk, going = r
    done = legs[:-1] if going else legs
    rec.update(status=("half" if done else "held") if going else "closed", entryDate=ds[e], entry=round(o[e], 4),
               stopPct=round(100 * risk, 2), target=round(o[e] * (1 + 2 * risk), 4),
               legs=[{"date": ds[i], "px": round(p, 4), "w": w} for i, p, w, _ in done],
               pct=round(100 * sum(w * (p / o[e] - 1) for _, p, w, _ in legs), 2))
    if not going:
        rec["closedDate"] = ds[legs[-1][0]]


def scan(market, data, names, ledger, prev, top20=()):
    """data = {종목: (날짜들, 배열)} → (기준일, 새 신호). ledger 를 제자리에서 고친다. prev = 지난 기준일(없으면 오늘 신호만)."""
    asof, n = Counter(ds[-1] for ds, _ in data.values() if ds).most_common(1)[0] if any(ds for ds, _ in data.values()) else (None, 0)
    if n < MIN_COVER * len(names):
        raise SystemExit(f"{NAME[market]}: {asof} 자료가 {n}/{len(names)}종목뿐 — 쓰지 않는다")
    if prev and asof < prev:
        raise SystemExit(f"{NAME[market]}: 자료가 뒤로 갔다({prev} → {asof}) — 쓰지 않는다")
    for rec in ledger:
        if rec["market"] == market and rec["status"] in OPEN and rec["symbol"] in data:
            follow(rec, *data[rec["symbol"]])
    busy = {r["symbol"] for r in ledger if r["market"] == market and r["status"] in OPEN}
    seen, new = {r["id"] for r in ledger}, []
    for sym, (ds, a) in sorted(data.items()):
        if len(ds) < 30:
            continue
        for t, line, volx in signals(*a)[0]:
            rid = f"{VERSION}:{market}:{sym}:{ds[t]}"
            if (ds[t] <= prev if prev else ds[t] != asof) or rid in seen or sym in busy:
                continue
            c, low = a[3][t], a[2][t]
            rec = {"id": rid, "market": market, "symbol": sym, "name": names[sym], "date": ds[t], "close": round(c, 4), "line": round(line, 4),
                   "volx": round(volx, 2), "stop": round(low, 4), "stopPct": round(100 * (1 - low / c), 2), "status": "waiting", "top20": sym in top20}
            follow(rec, ds, a)                              # 실행이 하루 빠졌으면 이미 진입했을 수 있다
            ledger.append(rec); new.append(rec)
            if rec["status"] in OPEN:
                busy.add(sym)
    return asof, new


def message(market, asof, new):
    f = (lambda x: f"{x:,.0f}원") if market == "kr" else (lambda x: f"${x:,.2f}")
    out = [f"[돌파 스캔] {NAME[market]} {asof[5:]} 종가 · 새 돌파 {len(new)}종목 (기록용, 주문 없음)"]
    for r in sorted(new, key=lambda r: (-r["top20"], -r["volx"]))[:15]:
        tag = " · 회사 점수 상위 20" if r["top20"] else ""
        wide = " · 손절폭 8% 초과" if r["stopPct"] > 8 else ""
        out.append(f"· {r['name']}({r['symbol']}) {f(r['close'])} · 거래량 {r['volx']:.1f}배 · 손절 {f(r['stop'])}(−{r['stopPct']:.1f}%){wide}{tag}")
    return "\n".join(out + ([f"· 외 {len(new) - 15}종목"] if len(new) > 15 else []))


def load(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def dump(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes((json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def main(markets, msg):
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    book = load(LEDGER, {"version": VERSION, "asOf": {}, "records": []})
    assert book["version"] == VERSION, "규칙 버전이 바뀌면 장부를 새로 시작한다"
    wl = json.loads((ROOT / "config/watchlist.json").read_text(encoding="utf-8"))["tickers"]
    top20 = {x["ticker"] for x in load(ROOT / "docs/data/pipeline/latest.json", {}).get("today", [])}
    texts = []
    for m in markets:
        names = {x["code"]: x["name"] for x in wl if x["market"] == m.upper()}
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(lambda s: quiet(bars, m, s, now), names))
        data = {s: g for s, g in zip(names, got) if g}
        asof, new = scan(m, data, names, book["records"], book["asOf"].get(m), top20 if m == "kr" else ())
        book["asOf"][m] = asof
        print(f"{NAME[m]} {asof} · 자료 {len(data)}/{len(names)} · 새 신호 {len(new)}")
        if new:
            texts.append(message(m, asof, new))
    dump(LEDGER, book)
    cut = (now - timedelta(days=SHOW_DAYS)).date().isoformat()
    rows = [r for r in book["records"] if r["status"] in OPEN or r["date"] >= cut]
    dump(VIEW, {"version": VERSION, "updatedAt": now.isoformat(timespec="seconds"), "asOfKR": book["asOf"].get("kr"), "asOfUS": book["asOf"].get("us"),
                "total": len(book["records"]), "rows": sorted(rows, key=lambda r: (r["date"], r["volx"]), reverse=True)})
    if msg and texts:
        Path(msg).write_text("\n\n".join(texts), encoding="utf-8")


def notify(path):
    import os
    sp = importlib.util.spec_from_file_location("tg", HERE / "send-telegram-report.py")
    tg = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(tg)
    ok = all([tg.send(os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"], c)
              for c in tg.split(Path(path).read_text(encoding="utf-8"))])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    av = sys.argv[1:]
    if av[:1] == ["--notify"]:
        notify(av[1])
    out = av[av.index("--msg") + 1] if "--msg" in av else None
    mk = [x for x in av if x in CLOSE]
    if not mk:
        sys.exit("시장을 적는다: us · kr")
    main(mk, out)
