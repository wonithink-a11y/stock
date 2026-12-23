#!/usr/bin/env python3
"""장 마감 리포트 숫자 검산 — market-report-check 워크플로가 리포트 push 때마다 부른다. 표시·알림 전용.

  python scripts/check-market-report.py 2026-12-23-kr [...]   # 이상하면 장애 방 텔레그램 한 통
  python scripts/check-market-report.py --all                 # 지난 리포트 전부, 출력만(발송·대기 없음)

보는 것
  1. 지수 1·5·20일 등락률 ↔ 네이버 일봉으로 직접 계산한 값 (리포트의 기본 출처는 Yahoo)
  2. 오늘 prevClose ↔ 직전 리포트의 close (네이버에 없는 섹터 ETF·러셀까지, 하루가 빠지면 여기서 걸린다)
  3. 본문·머리말에 적힌 지수 등락률 ↔ facts
  4. 파일 셋(md·facts·summary)과 지수 값이 다 있는지
이상을 알렸으면 exit 0(할 일을 했다). 발송 실패나 예외는 exit 1 → notify-failure 가 장애 방에 알린다.
리포트가 아예 안 올라온 날은 여기서 못 본다 — Workers(cloudflare/alerts reportMissingJob)가 07:40·18:40 KST 에 본다.
"""
import importlib.util
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE.parent / "reports" / "market-daily"
WAIT, TRIES = 300, 4          # 마감 직후엔 네이버 일봉이 늦을 수 있어 5분 간격으로 다시 본 뒤에만 알린다
SPANS = (("chgPct", 1, 0.03), ("chg5dPct", 5, 0.05), ("chg20dPct", 20, 0.05))
WORDS = {"^KS11": "코스피|KOSPI", "^KQ11": "코스닥|KOSDAQ", "^GSPC": "S&P ?500", "^IXIC": "나스닥|NASDAQ", "^DJI": "다우",
         "^RUT": "러셀 ?2000", "^SOX": "필라델피아 반도체|SOX"}


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def vs_naver(facts, closes):
    """closes: {심볼: {날짜: 종가}}. VIX 는 뺀다(두 곳의 마감 시각이 달라 늘 조금 어긋난다)."""
    bad = []
    for r in facts["series"]:
        n = closes.get(r["sym"])
        if n is None or r["sym"] == "^VIX" or r.get("close") is None:
            continue
        d = date.fromisoformat(r["barDate"])
        days = sorted(x for x in n if x <= d)
        if d not in n:
            bad.append(f"{r['name']} {d} 종가가 네이버에 없어 확인 못 함")
            continue
        for key, i, tol in SPANS:
            if len(days) <= i or r.get(key) is None:
                continue
            v = (n[d] / n[days[-1 - i]] - 1) * 100
            if abs(v - r[key]) > tol:
                bad.append(f"{r['name']} {i}일 등락률: 리포트 {r[key]:+.2f}% · 네이버 {v:+.2f}%")
    return bad


def vs_previous(facts, prev):
    """직전 리포트 종가와 오늘의 전일 종가. 국내 ETF(분배락 조정)·VIX(휴장일에도 봉이 생김)는 뺀다."""
    last = {r["sym"]: r for r in (prev or {}).get("series", []) if r.get("close") is not None}
    bad = []
    for r in facts["series"]:
        p = last.get(r["sym"])
        if not p or r.get("kind") != "regular" or r["sym"] == "^VIX" or r["sym"].endswith(".KS") or not r.get("prevClose"):
            continue
        if p["barDate"] < r["barDate"] and abs(p["close"] / r["prevClose"] - 1) > 0.0003:
            bad.append(f"{r['name']} 전일 종가 {r['prevClose']:,.2f} ≠ 직전 리포트({p['barDate']}) {p['close']:,.2f}")
    return bad


def text_vs_facts(facts, md, headline):
    bad = []
    for r in facts["series"]:
        if r["sym"] not in WORDS or r.get("chgPct") is None:
            continue
        num = r"([+\-−]\d+\.\d+)%"      # 부호 없는 "5.46% 급락"·"3%대" 같은 말은 비교하지 않는다
        for where, m in (("본문", re.search(re.escape(r["name"]) + r"\s+[\d,.]+\s*\(" + num, md)),
                         ("머리말", re.search(rf"(?:{WORDS[r['sym']]})(?:은|는|이|가|도)?\s*\(?{num}", headline))):
            if m and abs(float(m[1].replace("−", "-")) - r["chgPct"]) > 0.051:      # 머리말은 소수 첫째 자리로 줄여 쓰기도 한다
                bad.append(f"{where}의 {r['name']} {m[1]}% ≠ 자료 {r['chgPct']:+.2f}%")
    return bad


def complete(facts, md, summary):
    bad = [f"{n} 파일이 없거나 비었음" for n, v in (("본문", md), ("요약", (summary or {}).get("headline"))) if not v]
    for r in facts["series"]:
        if r.get("group") == "지수" and (r.get("error") or r.get("chgPct") is None or not r.get("fresh")):
            bad.append(f"{r['name']} 오늘 값이 비었거나 낡음")
    return bad


def read(stem, ext):
    p = DIR / f"{stem}.{ext}"
    try:
        t = p.read_text(encoding="utf-8")
        return json.loads(t) if ext.endswith("json") else t
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def check(stem, closes, prev_stem):
    facts, md, summary = read(stem, "facts.json"), read(stem, "md"), read(stem, "summary.json")
    if not facts:
        return ["자료(facts) 파일이 없거나 깨짐"]
    return (complete(facts, md, summary) + vs_naver(facts, closes) + vs_previous(facts, read(prev_stem, "facts.json") if prev_stem else None)
            + text_vs_facts(facts, md or "", (summary or {}).get("headline") or ""))


def previous(stem):
    olds = [p.name[:13] for p in DIR.glob(f"*{stem[10:]}.facts.json") if p.name[:13] < stem]
    return max(olds, default=None)


def main(argv):
    mcf = load("market-close-facts")
    every = argv == ["--all"]
    stems = sorted({p.name[:13] for p in DIR.glob("*.facts.json")}) if every else sorted(set(argv))
    if not stems:
        print("검사할 리포트 없음")
        return 0
    lo, hi = date.fromisoformat(stems[0][:10]) - timedelta(days=45), date.fromisoformat(stems[-1][:10])
    bad = {}
    for i in range(1 if every else TRIES):
        if i:
            print(f"다시 확인까지 {WAIT}초 대기: {bad}", flush=True)
            time.sleep(WAIT)
        closes = {s: mcf.naver_closes(s, lo, hi) for s in mcf.NAVER_INDEX}
        bad = {s: b for s in stems if (b := check(s, closes, previous(s)))}
        if not bad:
            break
    print(f"검사 {len(stems)}개 · 이상 {len(bad)}개")
    for s, b in bad.items():
        print(s, *b, sep="\n  ")
    if not bad or every:
        return 0
    text = "\n\n".join(f"[확인 필요] {'한국장' if s.endswith('kr') else '미국장'} 마감 리포트 {s[:10]}\n" + "\n".join(f"· {x}" for x in b[:12])
                       + (f"\n· 외 {len(b) - 12}건" if len(b) > 12 else "") for s, b in bad.items())
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_ALERT_CHAT_ID")
    if not token or not chat:
        print("TELEGRAM_BOT_TOKEN/TELEGRAM_ALERT_CHAT_ID 없음 — 못 보냄")
        return 1
    return 0 if load("send-telegram-report").send(token, chat, text[:3900]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
