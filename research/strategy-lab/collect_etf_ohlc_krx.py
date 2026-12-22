"""ETF 일별 OHLC·NAV·기초지수 원본 수집 — ETF 횡단면 실험용(2026-09-22 사용자 수집 승인).

소스: 공공데이터포털(scripts/krx_rows.py, 2026-12-22 KRX Open API 에서 옮김 — CMPPREVDD_IDX·FLUC_RT_IDX 는 새 소스에 없다). 그 스크립트는 종가만
남기지만, 이 실험(종가→익일 시가 신호)은 **시가**가 필요하고 국내/해외 기초자산 분류에 **기초지수명(IDX_IND_NM)** 이
필요해 응답 필드를 **전부** 그대로 저장한다.

★ 생존편향 없음: 날짜별 응답은 **그날 상장돼 있던 ETF 전부**다(나중에 폐지된 것 포함). pykrx·yfinance 경로보다 낫다.
★ 조회했더니 없음 ≠ 조회 안 함(교훈 75): 날마다 `{"_day": ..., "n": 행수}` 표시 줄을 남긴다. 휴장일은 n=0.
   2014 이전은 거래일 달력이 없어 평일 전부를 묻고 빈 응답을 휴장으로 기록한다.
★ 이어받기: 표시 줄이 있는 날은 건너뛴다. 연속 3회 실패하면 멈춘다(호출 한도 모름 — 다음 실행이 이어 간다).
   행을 쓰고 표시 줄 전에 죽으면 그날 행이 두 번 들어갈 수 있다 — 읽는 쪽이 (BAS_DD, ISU_CD) 로 중복을 없앤다.
★ 저장: research/strategy-lab/data/etf-ohlc/<연도>.jsonl (gitignore). 연구 데이터라 저장소에 올리지 않는다.

    python research/strategy-lab/collect_etf_ohlc_krx.py                 # 2010-01-04 ~ 5일 전
    python research/strategy-lab/collect_etf_ohlc_krx.py --report         # 수집 현황만(네트워크 없음)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from krx_rows import krx_rows  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "research" / "strategy-lab" / "data" / "etf-ohlc"
CAL = REPO / "data" / "backfill" / "calendar.json"
KST = timezone(timedelta(hours=9))


def days_to_ask(start: date, end: date) -> list:
    cal = set(json.loads(CAL.read_text(encoding="utf-8"))["tradingDays"])
    first_cal = min(cal)
    out, d = [], start
    while d <= end:
        iso = d.isoformat()
        if iso < first_cal:
            if d.weekday() < 5:
                out.append(iso)                         # 달력 이전: 평일 전부(빈 응답 = 휴장)
        elif iso in cal:
            out.append(iso)
        d += timedelta(days=1)
    return out


def done_days() -> dict:
    got = {}
    for f in OUT.glob("*.jsonl"):
        for line in f.open(encoding="utf-8"):
            if line.startswith('{"_day"'):
                r = json.loads(line)
                got[r["_day"]] = r["n"]
    return got


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2010-01-04")
    ap.add_argument("--end", default=(datetime.now(KST).date() - timedelta(days=5)).isoformat(),
                    help="기본 5일 전 — 해외 기초지수 종가가 하루 늦게 확정돼 갓 올라온 날을 받으면 전날 값이 남는다")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--sleep", type=float, default=0.3)
    a = ap.parse_args()
    todo_all = days_to_ask(date.fromisoformat(a.start), date.fromisoformat(a.end))
    done = done_days()
    first_cal = min(json.loads(CAL.read_text(encoding="utf-8"))["tradingDays"])
    todo = [d for d in todo_all if not done.get(d) and (d not in done or d >= first_cal)]   # 달력상 거래일인데 0행 = 그때 아직 안 올라온 날(2026-12-02 실측)
    print(f"대상 {len(todo_all)}일 · 완료 {len(done)}일(행 {sum(done.values()):,}) · 남음 {len(todo)}일")
    if a.report or not todo:
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    fails = 0
    for i, d in enumerate(todo, 1):
        try:
            rows = krx_rows("etp/etf_bydd_trd", d.replace("-", ""))
        except Exception as e:                          # noqa: BLE001
            fails += 1
            print(f"{d} 실패 {type(e).__name__}: {e}"[:160], flush=True)
            if fails >= 3:
                print("연속 3회 실패 — 멈춘다(다시 실행하면 이어 받는다)")
                return 1
            time.sleep(5)
            continue
        fails = 0
        with (OUT / f"{d[:4]}.jsonl").open("a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.write(json.dumps({"_day": d, "n": len(rows)}) + "\n")   # 표시 줄은 행 뒤에 — 도중에 죽으면 그날을 다시 받는다
        if i % 100 == 0 or i == len(todo):
            print(f"{i}/{len(todo)} {d} {len(rows)}행", flush=True)
        time.sleep(a.sleep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
