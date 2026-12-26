"""관찰 목록(WL-1.0) — AI 가 계속 고르는 종목과 가상 장부 종목. 조회·기록 전용: 점수 유니버스(config/watchlist.json)·후보 20·주문에 닿지 않는다.

  python scripts/picks_watch.py            # research/company-reports/picks/watch.json(자료) + docs/data/watch-list.json(1분 감시가 읽는 작은 목록)
  python scripts/picks_watch.py --selftest

넣기   장부 = 지금 열린 달에 AI 가 고른 종목(시작 전에는 최근 선택) · AI 반복 = 실행일 이틀 이상 나왔거나 Claude·Gemini 가 둘 다 고른 종목
빼기   장부에서 빠질 때 · AI 반복은 마지막으로 나온 뒤 실행일 20번이 지나면. 다시 들어오면 기준값을 새로 잡는다
기준   장부 = 산 값. 나머지 = 목록에 들어온 날 종가(그 뒤 안 바꾼다). 손절·목표는 장부와 같은 식(ATR14×3, 손절폭×1.5) — 잠정값이다
내 관심종목은 여기 없다(저장소가 공개라 Cloudflare KV 에만 둔다).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import picks  # noqa: E402
import picks_paper as pp  # noqa: E402

OUT = picks.PICKS / "watch.json"
FEED = picks.ROOT / "docs" / "data" / "watch-list.json"
MAX, MIN_DAYS, KEEP_RUNS = 200, 2, 20


def ai_codes(runs):
    """runs = [(날짜, {who: {코드: 이름}})] 오래된 순 → {코드: {name, days, both, last}} — 넣기·빼기 규칙을 통과한 것만."""
    seen = {}
    for i, (d, by) in enumerate(runs):
        for who, cs in by.items():
            for c, n in cs.items():
                x = seen.setdefault(c, {"name": n, "d": set(), "who": set()})
                x["d"].add(i)
                x["who"].add(who)
    return {c: {"name": x["name"], "days": len(x["d"]), "both": len(x["who"]) == 2, "last": runs[max(x["d"])][0]}
            for c, x in seen.items()
            if (len(x["d"]) >= MIN_DAYS or len(x["who"]) == 2) and len(runs) - 1 - max(x["d"]) < KEEP_RUNS}


def read_runs():
    out = []
    for d in sorted(picks.PICKS.glob("20*")):
        by = {w: {x["code"]: x["name"] for k, v in json.loads((d / f"{w}.json").read_text(encoding="utf-8")).items()
                  if not k.startswith("_") and isinstance(v, list) for x in v}
              for w in ("claude", "gemini") if (d / f"{w}.json").exists()}
        if by:
            out.append((d.name, by))
    return out


def book_legs(paper):
    """지금 장부에 든 AI 종목 → {코드: {name, at, px, stop, target}}. 시작 전이면 최근 선택(값은 None — 기준은 들어온 날 종가)."""
    ms = paper.get("months") or []
    if not ms:
        return {l["code"]: {"name": l["name"]} for b in (paper.get("next") or {}).values() for l in b["legs"]}
    m = ms[-1]
    return {l["code"]: {"name": l["name"], "at": m["entry"], "px": l["px"], "stop": l["stopR"] and l["px"] * l["stopR"],
                        "target": l["targetR"] and l["px"] * l["targetR"]} if l["filled"] else {"name": l["name"]}
            for k, b in m["books"].items() if not k.endswith("-rule") for l in b["legs"]}


def base_of(old, bars):
    """(기준일, 기준가, 손절, 목표). 기준일은 처음 들어온 날에 고정하고 값은 수정주가로 다시 읽는다(액면분할에 안 깨진다)."""
    at = old["at"] if old and any(b[0] == old["at"] for b in bars) else None
    if old and at is None and old.get("px"):                       # 기준일이 자료 창(150일) 밖으로 밀려났다 — 있던 값 그대로
        return old["at"], old["px"], old["stop"], old["target"]
    at = at or bars[-1][0]
    upto = [b for b in bars if b[0] <= at]
    px = upto[-1][4]
    return (at, px, *pp.levels(upto, px))


def num(s):
    try:
        return float(str(s).replace(",", "").replace("+", ""))
    except ValueError:
        return None                                                # '-' 는 0 이 아니라 모름


def facts(code):
    """화면용 자료 — 시총·배수·52주·5일 수급·연간 매출/영업이익. 네이버 무료 API 2건."""
    j = picks.get(f"https://m.stock.naver.com/api/stock/{code}/integration")
    ti = {x["code"]: x["value"] for x in j.get("totalInfos") or []}
    deal = (j.get("dealTrendInfos") or [])[:5]
    fsum = lambda k: sum(v) if deal and None not in (v := [num(x.get(k)) for x in deal]) else None
    fi = picks.get(f"https://m.stock.naver.com/api/stock/{code}/finance/annual").get("financeInfo") or {}
    cols = [(t["key"], t["title"].strip(".")[:4], t["isConsensus"] == "Y") for t in fi.get("trTitleList") or []]
    row = {r["title"]: r["columns"] for r in fi.get("rowList") or []}
    cell = lambda name, k: num((row.get(name, {}).get(k) or {}).get("value"))
    return {"mcap": ti.get("marketValue"), "per": ti.get("per"), "pbr": ti.get("pbr"), "hi52": num(ti.get("highPriceOf52Weeks")), "lo52": num(ti.get("lowPriceOf52Weeks")),
            "foreign5": fsum("foreignerPureBuyQuant"), "inst5": fsum("organPureBuyQuant"),
            "fin": [{"y": y, "est": e, "sales": cell("매출액", k), "op": cell("영업이익", k)} for k, y, e in cols]}


def one(code, meta, old, now):
    bars = pp.bars_of("item", code, f"{now - dt.timedelta(days=150):%Y-%m-%d}", now)
    if not bars:
        raise ValueError("일봉 없음")
    at, px, stop, target = (meta["at"], meta["px"], meta["stop"], meta["target"]) if meta.get("px") else base_of(old, bars)
    c = [b[4] for b in bars]
    return {"code": code, "name": meta["name"], "src": meta["src"], "days": meta.get("days"), "both": meta.get("both"), "last": meta.get("last"),
            "at": at, "px": px, "stop": stop, "target": target, "asOf": bars[-1][0], "close": c[-1],
            "d1": (c[-1] / c[-2] - 1) * 100 if len(c) > 1 else None, "d20": (c[-1] / c[-21] - 1) * 100 if len(c) > 20 else None, **facts(code)}


def members(ai, book):
    """장부 먼저, 그다음 AI 반복(많이 나온 순). 한도를 넘으면 뒤에서 자른다."""
    out = {c: {**ai.get(c, {}), **v, "src": "book"} for c, v in book.items()}
    for c in sorted(set(ai) - set(book), key=lambda c: (-ai[c]["days"], not ai[c]["both"], c)):
        out[c] = {**ai[c], "src": "ai"}
    return dict(list(out.items())[:MAX])


def feed(items, as_of):
    r = lambda v: v and round(v, 1)
    return {"asOf": as_of, "rules": "WL-1.0", "items": [{"c": x["code"], "n": x["name"], "g": x["src"], "s": r(x["stop"]), "t": r(x["target"])} for x in items]}


def main():
    now = dt.datetime.now(picks.KST)
    old = {x["code"]: x for x in json.loads(OUT.read_text(encoding="utf-8"))["items"]} if OUT.exists() else {}
    want = members(ai_codes(read_runs()), book_legs(json.loads(pp.OUT.read_text(encoding="utf-8")) if pp.OUT.exists() else {}))

    def safe(c):
        try:
            return one(c, want[c], old.get(c), now)
        except Exception as e:                                     # 한 종목 실패가 목록 전체를 막지 않게 — 있던 값을 잇고 진단에 남긴다
            print("실패", c, want[c]["name"], repr(e)[:120])
            return {**old[c], "src": want[c]["src"], "stale": True} if c in old else None
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(safe, want))
    items = [x for x in got if x]
    bad = sum(x is None or bool(x.get("stale")) for x in got)
    if not items or bad > len(want) * 0.2:
        sys.exit(f"{len(want)}종목 중 {bad}개 실패 — 쓰지 않는다")
    as_of = max(x["asOf"] for x in items)
    OUT.write_text(json.dumps({"rules": "WL-1.0", "asOf": as_of, "failed": bad, "items": items}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    FEED.write_text(json.dumps(feed(items, as_of), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(OUT, as_of, f"{len(items)}종목 (장부 {sum(x['src'] == 'book' for x in items)}) · 실패 {bad} · 새로 {len(set(want) - set(old))} · 빠짐 {len(set(old) - set(want))}")


def selftest():
    R = lambda *x: [(f"d{i:02d}", {w: {c: c for c in cs} for w, cs in r.items()}) for i, r in enumerate(x)]
    a = ai_codes(R({"claude": "AB", "gemini": "AC"}, {"claude": "B"}))
    assert set(a) == {"A", "B"} and a["A"]["both"] and a["B"]["days"] == 2 and a["B"]["last"] == "d01", a      # C = 한 번·한쪽
    assert set(ai_codes(R({"claude": "A", "gemini": "A"}, *[{"claude": "Z"}] * 19))) == {"A", "Z"}
    assert set(ai_codes(R({"claude": "A", "gemini": "A"}, *[{"claude": "Z"}] * 20))) == {"Z"}                  # 20번 안 나오면 빠진다
    m = members(a, {"A": {"name": "A"}, "Q": {"name": "Q"}})
    assert list(m) == ["A", "Q", "B"] and m["A"]["src"] == "book" and m["A"]["days"] == 1 and m["B"]["src"] == "ai", m
    leg = lambda c, **k: {"code": c, "name": c, "filled": True, "px": 100, "stopR": .9, "targetR": 1.15, **k}
    b = book_legs({"months": [{"entry": "2027-01-04", "books": {"value-claude": {"legs": [leg("A"), leg("B", filled=False, px=None)]}, "value-rule": {"legs": [leg("R")]}}}], "next": {"value-claude": {"legs": [leg("N")]}}})
    assert set(b) == {"A", "B"} and b["A"]["stop"] == 90 and "px" not in b["B"], b                              # 규칙 25 는 안 넣는다
    assert set(book_legs({"months": [], "next": {"value-claude": {"legs": [leg("N")]}}})) == {"N"}
    bars = [(f"2026-12-{i:02d}", 100, 101, 99, 100) for i in range(1, 21)] + [("2026-12-21", 100, 130, 100, 120)]
    assert base_of(None, bars[:20]) == ("2026-12-20", 100, 94, 109)
    assert base_of({"at": "2026-12-20"}, bars) == ("2026-12-20", 100, 94, 109)                                  # 나중에 올라도 기준은 그대로
    half = [(b[0], *(x / 2 for x in b[1:])) for b in bars]
    assert base_of({"at": "2026-12-20", "px": 100, "stop": 94, "target": 109}, half) == ("2026-12-20", 50, 47, 54.5)     # 액면분할
    assert base_of({"at": "2025-01-02", "px": 7, "stop": 5, "target": 10}, bars) == ("2025-01-02", 7, 5, 10)
    assert num("-1,954") == -1954 and num("+3") == 3 and num("-") is None and num(None) is None
    assert feed([{"code": "A", "name": "가", "src": "ai", "stop": 94.04, "target": None}], "d")["items"] == [{"c": "A", "n": "가", "g": "ai", "s": 94.0, "t": None}]
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
