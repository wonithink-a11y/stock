#!/usr/bin/env python3
"""화면·리포트가 읽는 자료가 비거나 멈췄는지 본다 — 작업이 '성공'으로 끝났는데 자료만 낡는 경우를 잡는다.

  python scripts/check-data-health.py            # 검사 + 새로 생긴/풀린 문제만 장애 방에 한 통 + 상태 파일 갱신
  python scripts/check-data-health.py --dry-run  # 검사 결과만 출력

notify-failure 는 붉은 실행만 알린다. 2026-11 market-flows(빈 파일이 초록), 12-18 Nasdaq 무응답, 11-11 부터 멈춘 shares-snapshot 은
전부 초록이라 며칠~한 달 뒤에야 사람이 찾았다. 여기서는 실행 색이 아니라 파일 안의 '자료 기준일'을 본다.

상태 docs/data/data-health.json = 지금 열린 문제들. 같은 문제는 처음 한 번, 그 뒤 7일마다 한 번만 다시 알린다.
일부러 끈 것(모의투자 positions 등, OCI 종료)은 표에 넣지 않는다 — 장애 방은 '뜨면 무조건 고장'이어야 한다.
"""
import importlib.util
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "docs" / "data"
STATE = DATA / "data-health.json"
KST = timezone(timedelta(hours=9))
REMIND = 7


def last_flow(j):
    """시장·날짜별 수급에서 실제 값이 든 마지막 날. 시장마다 달라 가장 늦은 시장의 것."""
    return min(max((d["date"] for d in m["days"] if d.get("items")), default="19000101") for m in j["markets"].values())


def last_stock_flow(j):
    return max(rows[-1]["date"] for rows in j["byTicker"].values() if rows)


def score_date(j):
    """실행 시각이 아니라 가격일을 본다 — 매일 돌아도 가격이 멈춰 있을 수 있다. 전환 전 파일은 실행 시각으로."""
    return j["priceBasis"]["asOf"]["KOSPI"] if "priceBasis" in j else j["updatedAt"]


# 파일 · 화면 이름 · 자료 기준일 · 허용. 허용 'n거래일' = 기준일과 오늘 사이에 끼어 있어도 되는 국내 거래일 수, 'n일' = 달력 날 수
FILES = [
    ("market_flows", "시장 수급(투자자별)", last_flow, "2거래일"),
    ("market-breadth", "시장 폭", "asOf", "2거래일"),
    ("market-movers", "급등락 종목", "asOf", "2거래일"),
    ("rank-h5", "종목 순위", "asOf", "2거래일"),
    ("supply-prices", "공급망 주가", "asOf", "2거래일"),
    ("sector-strength", "섹터 강도", "asOf", "2거래일"),
    ("theme-strength", "테마 강도", "asOf", "2거래일"),
    ("industry-map", "산업지도", "asOf", "2거래일"),
    ("watchlist-daily", "관심종목 가격", "asOfPrice", "2거래일"),
    ("watchlist-daily", "관심종목 수급", "asOfSupplyDemand", "2거래일"),
    ("etf-returns", "ETF 수익률", "asOf", "2거래일"),
    ("etf-distributions", "ETF 분배금", "generatedAtKST", "2거래일"),
    ("shares-snapshot", "상장주식수", "asOf", "2거래일"),
    ("stock-flows", "종목별 수급", last_stock_flow, "2거래일"),
    ("stock-events", "종목 사건", "updatedAt", "2거래일"),
    ("invest-opinion", "증권사 의견", "asOf", "2거래일"),
    ("holders", "5% 보유", "updatedAt", "2거래일"),
    ("eps-ttm", "분기 이익", "updatedAt", "2거래일"),
    ("disclosures", "공시", "updatedAt", "2거래일"),
    ("news", "뉴스", "updatedAt", "2거래일"),
    ("latest", "종목 점수 가격(한국)", score_date, "2거래일"),
    ("events", "일정", "generatedAtKST", "2일"),
    ("binance-listings", "크립토 신규 상장", "updatedAt", "3일"),
    ("contract-liab", "계약부채", "updatedAt", "10일"),
    ("backtest", "주간 검증", "updatedAt", "10일"),
    ("insider-forward", "임원 매수 확인 시험 수집", "completeThrough", "10일"),
    ("pipeline/review", "후보 AI 검토", "asOf", "2거래일"),
    ("breakout-scan", "돌파 기록(국내)", "asOfKR", "2거래일"),
    ("breakout-scan", "돌파 기록(미국)", "asOfUS", "6일"),
    ("a5-latest", "전 종목 점수(A5)", "asOf", "50일"),
]
# 거시 지표별 허용(달력 날). 발표 자체가 늦는 것만 따로 둔다 — 나머지는 연휴를 넘길 만큼
MACRO_DAYS = {"liquidity": 100, "cape": 45, "wti": 14, "dollar": 14}
MACRO_DEFAULT = 8
MACRO_NAMES = {"yieldcurve": "장단기 금리차", "hyspread": "하이일드 스프레드", "liquidity": "유동성(M2)", "dollar": "달러지수", "style": "성장/가치", "breadth": "미국 시장 폭",
               "buffett": "버핏지수", "cape": "CAPE", "kospi": "코스피", "kosdaq": "코스닥", "kospi200": "코스피200", "usdkrw": "원/달러",
               "us2y": "미국 2년물", "us10y": "미국 10년물", "us30y": "미국 30년물", "kospi200fut": "코스피200 선물", "vix": "VIX", "wti": "WTI", "btc": "비트코인"}


def to_date(s):
    """'20261223' · '2026-12-23' · ISO 시각(UTC 면 KST 날짜로) → date"""
    s = str(s)
    if re.fullmatch(r"\d{8}", s):
        return datetime.strptime(s, "%Y%m%d").date()
    if "T" in s:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (t.astimezone(KST) if t.tzinfo else t).date()
    return date.fromisoformat(s[:10])


def lag(d, today, sessions):
    """d 뒤, 오늘 전의 국내 거래일 수(오늘 것은 아직 안 나왔으므로 세지 않는다)."""
    return sum(1 for x in sessions if d < x < today)


def problems(load, today, sessions):
    """load(이름) → dict 또는 예외. 반환 {id: 설명}"""
    out = {}
    for name, label, key, allow in FILES:
        pid = f"{name}:{key}" if name in ("watchlist-daily", "breakout-scan") else name
        try:
            j = load(name)
            d = to_date(key(j) if callable(key) else j[key])
        except Exception as e:  # noqa: BLE001 — 읽지 못하는 것도 고장이다
            out[pid] = f"{label}: 파일을 읽지 못함({type(e).__name__})"
            continue
        n = int(re.match(r"\d+", allow)[0])
        if allow.endswith("거래일"):
            k = lag(d, today, sessions)
            if k > n:
                out[pid] = f"{label}: {d:%m-%d} 자료에서 멈춤({k}거래일 밀림)"
        elif (today - d).days > n:
            out[pid] = f"{label}: {d:%m-%d} 자료에서 멈춤({(today - d).days}일 지남)"
    try:
        held = [h for h in (load("latest").get("priceBasis") or {}).get("held", []) if h["market"] == "KR"]
        if held:
            out["price-held"] = "가격 확정 보류(점수·후보에서 빠짐): " + ", ".join(f"{h['name']} {h['reason']}" for h in held[:8])
    except Exception:  # noqa: BLE001 — 파일을 못 읽는 것은 위에서 이미 알린다
        pass
    try:
        ind = load("macro")["indicators"]
        for k in MACRO_NAMES.keys() - {i["key"] for i in ind}:   # 수집에 실패하면 항목째 사라진다
            out[f"macro:{k}"] = f"거시 지표 {MACRO_NAMES[k]}: 항목이 사라짐"
        for i in ind:
            old = (today - to_date(i["asOf"])).days if i.get("asOf") else None
            if i.get("value") is None or old is None:
                out[f"macro:{i['key']}"] = f"거시 지표 {MACRO_NAMES.get(i['key'], i['key'])}: 값이 비어 있음"
            elif old > MACRO_DAYS.get(i["key"], MACRO_DEFAULT):
                out[f"macro:{i['key']}"] = f"거시 지표 {MACRO_NAMES.get(i['key'], i['key'])}: {to_date(i['asOf']):%m-%d} 값에서 멈춤({old}일 지남)"
    except Exception as e:  # noqa: BLE001
        out["macro"] = f"거시 지표: 파일을 읽지 못함({type(e).__name__})"
    try:
        c = load("events")["counts"]
        for key, label in (("nasdaqDates", "미국 실적 발표일 교차 확인"), ("usDataDays", "미국 경제지표 예상치")):
            ok, n = (int(x) for x in c.get(key, "0/0").split("/"))
            if n and not ok:
                out[f"events:{key}"] = f"{label}: Nasdaq 이 응답하지 않음(0/{n})"
        if c.get("watchlist") and c.get("yahooFail", 0) > c["watchlist"] * 0.3:
            out["events:yahoo"] = f"실적·배당 일정: Yahoo 조회 실패 {c['yahooFail']}/{c['watchlist']}"
    except Exception as e:  # noqa: BLE001
        out["events:counts"] = f"일정: 집계 칸을 읽지 못함({type(e).__name__})"
    return out


def step(state, found, today):
    """(옛 상태, 지금 문제) → (새 상태, 새로 생김, 풀림, 다시 알림). 상태 = {id: {text, since, told}}"""
    t = today.isoformat()
    new = [k for k in found if k not in state]
    fixed = [state[k]["text"] for k in state if k not in found]
    old = [k for k in found if k in state and state[k]["told"] != t]
    # 하나라도 7일이 됐으면 열린 것 전부를 한 통에 — 문제마다 따로 오지 않게
    remind = old if any((today - date.fromisoformat(state[k]["told"])).days >= REMIND for k in old) else []
    nxt = {k: {"text": v, "since": state.get(k, {}).get("since", t), "told": t if k in new or k in remind else state[k]["told"]}
           for k, v in found.items()}
    return nxt, [found[k] for k in new], fixed, [f"{found[k]} · {state[k]['since'][5:]}부터" for k in remind]


def message(new, fixed, remind):
    parts = [(h, x) for h, x in (("[자료 빠짐] 새로 멈춘 것", new), ("[자료 빠짐] 아직 안 풀린 것", remind), ("[자료 복구] 다시 들어오는 것", fixed)) if x]
    return "\n\n".join(h + "\n" + "\n".join(f"· {x}" for x in xs[:15]) + (f"\n· 외 {len(xs) - 15}건" if len(xs) > 15 else "") for h, xs in parts)


def module(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def kr_sessions(today, back=60):
    """국내 거래일 = 네이버 코스피 일봉이 있는 날. 네이버가 막히면 평일로 센다(연휴에 헛알림이 날 수 있다)."""
    lo = today - timedelta(days=back)
    try:
        days = set(module("market-close-facts").naver_closes("^KS11", lo, today))
        if len(days) >= back // 3:
            return days
        print(f"네이버 거래일이 {len(days)}일뿐 — 평일로 센다")
    except Exception as e:  # noqa: BLE001
        print(f"네이버 거래일 조회 실패({e!r}) — 평일로 센다")
    return {lo + timedelta(days=i) for i in range(back + 1) if (lo + timedelta(days=i)).weekday() < 5}


def main(argv):
    today = datetime.now(KST).date()
    found = problems(lambda n: json.loads((DATA / f"{n}.json").read_text(encoding="utf-8")), today, kr_sessions(today, 90))
    print(f"검사 {today} · 문제 {len(found)}건", *found.values(), sep="\n  ")
    if "--dry-run" in argv:
        return 0
    state = json.loads(STATE.read_text(encoding="utf-8"))["problems"] if STATE.exists() else {}
    nxt, new, fixed, remind = step(state, found, today)
    text = message(new, fixed, remind)
    if text:
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_ALERT_CHAT_ID")
        if not token or not chat:
            print("TELEGRAM_BOT_TOKEN/TELEGRAM_ALERT_CHAT_ID 없음 — 못 보냄")
            return 1
        if not module("send-telegram-report").send(token, chat, text[:3900]):
            return 1   # 상태를 안 쓰므로 다음 실행이 다시 보낸다
    if nxt != state or not STATE.exists():
        STATE.write_text(json.dumps({"checkedAtKST": datetime.now(KST).isoformat(timespec="seconds"), "problems": nxt}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
