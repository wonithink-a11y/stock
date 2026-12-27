"""매수 이유 기록과 재점검 — 산 이유와 '틀렸다고 볼 조건'을 적어 두고 새 실적·주가와 대조한다. 조회·기록 전용(주문 없음).

  python scripts/buy-thesis.py add 삼성전자 --date 2026-12-01 --price 180000 --why "메모리 가격 상승" --stop "영업이익률 30 미만" --stop "주요 고객 이탈 소식"
  python scripts/buy-thesis.py check [종목명]     # 점검하고 기록. 이름을 빼면 전부
  python scripts/buy-thesis.py close 삼성전자      # 판 종목 — 지우지 않고 닫는다
  python scripts/buy-thesis.py --selftest

★ 이 저장소는 공개다. 기록은 저장소 밖(~/stock-private/buy-thesis.json)에만 쓰고, 저장소 안 경로면 거부한다.
  매수 이유·보유 종목을 LLM·외부 서비스에 보내지 않는다. 시세 조회에 종목코드만 쓴다(네이버·우리 Pages).
조건은 "<항목> <숫자> 미만|이하|초과|이상" 꼴이면 코드가 잰다. 아니면 '직접 확인'으로 남긴다. 항목은 METRICS 참고.
잴 수 없는 값은 '이상 없음'이 아니라 '잴 수 없음'이다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("company_report", ROOT / "scripts" / "company-report.py")
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)

STORE = Path.home() / "stock-private" / "buy-thesis.json"
OPS = {"미만": lambda a, b: a < b, "이하": lambda a, b: a <= b, "초과": lambda a, b: a > b, "이상": lambda a, b: a >= b}
METRICS = ("주가", "매수가 대비", "60일선 대비", "120일선 대비", "PER", "PBR", "ROE", "부채비율",
           "영업이익률", "영업이익", "매출 증가율", "영업이익 증가율")


def safe(path):
    """git 저장소 안이면 거부 — 실수로 커밋·공개되는 길을 막는다."""
    p = Path(path).resolve()
    if any((d / ".git").exists() for d in p.parents):
        sys.exit(f"저장소 안에는 매수 기록을 쓰지 않는다(공개 저장소): {p}")
    return p


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"items": []}


def save(path, d):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_suffix(".bak").write_bytes(path.read_bytes())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def parse_stop(text):
    """→ {text, metric, op, value} 또는 {text}(직접 확인)."""
    m = re.fullmatch(r"\s*(.+?)\s+(-?[\d,]+(?:\.\d+)?)\s*(?:%|원|배|억원|억)?\s*(미만|이하|초과|이상)\s*", text)
    key = re.sub(r"\s", "", m.group(1)).upper() if m else None
    metric = next((k for k in METRICS if k.replace(" ", "").upper() == key), None)
    return {"text": text, "metric": metric, "op": m.group(3), "value": float(m.group(2).replace(",", ""))} if metric else {"text": text}


def facts(raw, buy):
    """company-report 가 모은 자료 → {항목: 값 | None}. None = 잴 수 없음."""
    n, q, ind = cr.num, raw["quarter"], raw["ind"]
    act = [i for i, h in enumerate(q["heads"]) if "추정" not in h]
    last = lambda k: n(q["rows"][k][act[-1]]) if act and k in q["rows"] else None
    yoy = {r["item"]: r["yoy"] for r in (raw.get("earnings") or {}).get("rows", [])}
    pct = lambda k: n(yoy.get(k)) if "%" in (yoy.get(k) or "") else None      # '적자 전환' 등은 % 가 아니다
    px = n(raw["price"])
    gap = lambda base: round((px / base - 1) * 100, 1) if px and base else None
    return {"주가": px, "매수가 대비": gap(buy), "60일선 대비": gap(ind.get("MA60")), "120일선 대비": gap(ind.get("MA120")),
            "PER": n(raw["infos"].get("PER")), "PBR": n(raw["infos"].get("PBR")), "ROE": last("ROE"), "부채비율": last("부채비율"),
            "영업이익률": last("영업이익률"), "영업이익": last("영업이익"), "매출 증가율": pct("매출액"), "영업이익 증가율": pct("영업이익")}


def judge(stops, f):
    out = []
    for s in stops:
        v = f.get(s["metric"]) if s.get("metric") else None
        st = "직접 확인" if not s.get("metric") else "잴 수 없음" if v is None else "닿음" if OPS[s["op"]](v, s["value"]) else "이상 없음"
        out.append({"text": s["text"], "status": st, "value": v})
    return out


def review(it, raw, now):
    """한 종목 점검 → (기록, 글). 직전 기록과 비교해 새로 닿은 조건·새 실적을 가려낸다."""
    f, prev = facts(raw, it.get("price")), (it["history"] or [None])[-1]
    res, period = judge(it["stops"], f), (raw.get("earnings") or {}).get("period")
    hits = [r["text"] for r in res if r["status"] == "닿음"]
    new = [h for h in hits if not prev or h not in prev["hits"]]
    fresh = bool(period and prev and prev.get("period") and period > prev["period"])
    gap = f"매수가 대비 {f['매수가 대비']:+.1f}%" if f["매수가 대비"] is not None else "매수가 기록 없음"
    L = [f"## {it['name']} ({it['code']}) — " + (f"조건 {len(hits)}개 닿음" if hits else "닿은 조건 없음"),
         f"매수 {it['date']} · 현재 {f['주가']:,.0f}원 · {gap} · 실적 {period or '자료 없음'}" if f["주가"] else "현재가 자료 없음"]
    if fresh:
        L.append(f"★ 새 실적이 나왔다({prev['period']} → {period}). 아래 이유가 아직 맞는지 다시 읽을 때다.")
    L += ["", "산 이유"] + [f"- {w}" for w in it["why"]] + ["", "틀렸다고 볼 조건"]
    L += [f"- [{r['status']}{' · 새로' if r['text'] in new else ''}] {r['text']}" + (f" (지금 {r['value']:,.1f})" if r["value"] is not None else "") for r in res]
    e = raw.get("earnings")
    if e:
        L += ["", f"최근 분기 {e['period']}: " + " · ".join(f"{r['item']} {r['yoy']}" for r in e["rows"]) + " (전년 동기 대비)"]
    doc = raw.get("filing")
    risks = [i["claim"] for i in (doc or {}).get("items", []) if i["section"] == "E_위험"][:4]
    if risks:
        L += ["", f"{doc['report']}의 위험" + (" (★ 최근 분기 보고서 아님)" if doc["stale"] else "")] + [f"- {r}" for r in risks]
    return {"at": f"{now:%Y-%m-%d %H:%M}", "price": f["주가"], "period": period, "hits": hits}, "\n".join(L)


def find(d, name):
    hit = [i for i in d["items"] if not i.get("closed") and name.replace(" ", "") in (i["name"].replace(" ", ""), i["code"])]
    return hit[0] if hit else sys.exit(f"'{name}' 기록이 없다. 있는 것: " + (", ".join(i["name"] for i in d["items"] if not i.get("closed")) or "없음"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", choices=["add", "check", "close"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--date"), ap.add_argument("--price", type=float)
    ap.add_argument("--why", action="append", default=[]), ap.add_argument("--stop", action="append", default=[])
    ap.add_argument("--replace", action="store_true", help="이유·조건을 새로 쓴다(옛 것은 revisions 에 남긴다)")
    ap.add_argument("--store", default=str(STORE)), ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.cmd or (a.cmd != "check" and not a.name):
        ap.error("add·close 는 종목명이 필요하다")
    path, now = safe(a.store), dt.datetime.now(cr.KST)
    d = load(path)
    if a.cmd == "add":
        if not a.why or not a.stop:
            ap.error("--why(산 이유)와 --stop(틀렸다고 볼 조건)을 하나 이상 적는다 — 틀릴 수 없는 이유는 이유가 아니다")
        stops = [parse_stop(s) for s in a.stop]
        code, name, _ = cr.find_stock(a.name)
        old = next((i for i in d["items"] if i["code"] == code and not i.get("closed")), None)
        if old and not a.replace:
            sys.exit(f"{name} 기록이 이미 있다. 바꾸려면 --replace")
        price = a.price if a.price is not None else (old or {}).get("price")
        if price is None and any(s.get("metric") == "매수가 대비" for s in stops):
            ap.error("'매수가 대비' 조건에는 --price 가 필요하다")
        new = {"code": code, "name": name, "date": a.date or (old or {}).get("date") or f"{now:%Y-%m-%d}", "price": price, "why": a.why, "stops": stops}
        if old:
            old.setdefault("revisions", []).append({"until": f"{now:%Y-%m-%d}", "why": old["why"], "stops": old["stops"]})
            old.update(new)
        else:
            d["items"].append({**new, "history": []})
        save(path, d)
        print(f"{name} 저장: {path}\n" + "\n".join(f"- {'코드가 점검' if s.get('metric') else '직접 확인'}: {s['text']}" for s in stops))
    elif a.cmd == "close":
        find(d, a.name)["closed"] = f"{now:%Y-%m-%d}"
        save(path, d)
        print("닫음")
    else:
        its = [find(d, a.name)] if a.name else [i for i in d["items"] if not i.get("closed")]
        if not its:
            print("기록된 종목이 없다")
        bad = 0
        for it in its:
            try:
                rec, text = review(it, cr.collect(it["code"])[4], now)
            except Exception as e:           # noqa: BLE001 — 한 종목 조회 실패가 나머지 점검을 막지 않는다
                print(f"## {it['name']} — 점검 실패({type(e).__name__}). 이상 없음이 아니다\n")
                bad += 1
                continue
            it["history"].append(rec)
            print(text + "\n")
        save(path, d)
        sys.exit(1 if bad else 0)


def selftest():
    import tempfile
    p = parse_stop("영업이익률 30% 미만")
    assert (p["metric"], p["op"], p["value"]) == ("영업이익률", "미만", 30.0)
    assert parse_stop("매수가대비 -20 이하")["metric"] == "매수가 대비" and parse_stop("per 15배 초과")["metric"] == "PER"
    assert "metric" not in parse_stop("주요 고객 이탈") and "metric" not in parse_stop("점유율 30 미만")
    q = {"heads": ["2025.09.", "2026.09.", "2026.12.(추정)"], "rows": {"매출액": ["100", "150", "9"], "영업이익": ["-5", "10", "9"], "영업이익률": ["-5", "6.7", "99"], "ROE": ["1", "-", "9"]}}
    raw = {"price": "80,000", "infos": {"PER": "N/A", "PBR": "1.5배"}, "ind": {"MA60": 100000}, "quarter": q, "earnings": cr.earnings(q), "filing": None}
    f = facts(raw, 100000)
    assert f["매수가 대비"] == -20 and f["영업이익률"] == 6.7 and f["매출 증가율"] == 50 and f["60일선 대비"] == -20, f
    assert f["PER"] is None and f["ROE"] is None and f["영업이익 증가율"] is None and f["120일선 대비"] is None, f
    stops = [parse_stop(s) for s in ("매수가 대비 -20 이하", "PER 15 초과", "영업이익률 5 미만", "고객 이탈")]
    assert [r["status"] for r in judge(stops, f)] == ["닿음", "잴 수 없음", "이상 없음", "직접 확인"]
    it = {"code": "1", "name": "가", "date": "d", "price": 100000, "why": ["이유"], "stops": stops, "history": []}
    now = dt.datetime(2026, 12, 27)
    r1, t1 = review(it, raw, now)
    assert r1["hits"] == ["매수가 대비 -20 이하"] and "· 새로]" in t1 and "새 실적" not in t1
    it["history"].append({**r1, "period": "2026.06"})
    t2 = review(it, raw, now)[1]
    assert "· 새로]" not in t2 and "새 실적이 나왔다(2026.06 → 2026.09)" in t2
    try:
        safe(ROOT / "research" / "x.json"); assert False
    except SystemExit:
        pass
    with tempfile.TemporaryDirectory() as t:
        s = safe(Path(t) / "a" / "x.json")
        save(s, {"items": [1]}); save(s, {"items": [2]})
        assert load(s)["items"] == [2] and json.loads(s.with_suffix(".bak").read_text(encoding="utf-8"))["items"] == [1]
    print("selftest ok")


if __name__ == "__main__":
    main()
