"""일별 전종목(KOSPI·KOSDAQ, 우선주 포함) 2016-02-01 ~ — 공공데이터포털(scripts/krx_rows.py, 2026-12-22 KRX Open API 에서 옮김).

  python research/strategy-lab/collect_krx_daily_ext.py   # 달력(calendar.json)에 있는데 파일에 없는 날만 받는다

저장(gitignore): data/krx-daily-ext/YYYY-MM.parquet — 2010 수집분(data/krx-pbr-history/daily/)과 폴더를 나눠 옛 연구 입력을 바꾸지 않는다.
옛 방식은 '파일이 있는 지난달'을 통째로 건너뛰어, 월중에 받은 달의 뒷부분이 영영 비었다(2026-10-19~11-30 25일).
"""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import collect_krx_daily_2010 as base  # noqa: E402
from krx_rows import FIRST_DAY, krx_rows  # noqa: E402

OUT = HERE / "data" / "krx-daily-ext"
D0 = date(2016, 2, 1)


def trading_days(mo):
    cal = json.loads((HERE.parents[1] / "data" / "backfill" / "calendar.json").read_text(encoding="utf-8"))["tradingDays"]
    return [d.replace("-", "") for d in cal if d[:7] == mo]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for mo in pd.period_range(D0, date.today(), freq="M").astype(str):
        f = OUT / f"{mo}.parquet"
        old = pd.read_parquet(f) if f.exists() else None
        have = set() if old is None else set(old["BAS_DD"].astype(str))
        want = [d for d in trading_days(mo) if d not in have and d >= FIRST_DAY]
        if mo == "2016-02" and old is None:
            print("2016~2019 는 새 소스에 없다 — 보관본(krx-daily-ext)을 옮겨 온다")
        parts = []
        for d in want:
            day = {mkt: krx_rows(path, d) for mkt, path in base.PATHS.items()}
            if not all(day.values()):        # 아직 안 올라온 날(다음 영업일 13시 이후) — 다음 실행이 받는다
                print(f"  {d} 자료 없음 — 건너뜀", flush=True)
                continue
            parts += [pd.DataFrame(rows)[base.KEEP].assign(market=mkt) for mkt, rows in day.items()]
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        for c in base.NUM:
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", ""), errors="coerce")
        if old is not None:
            df = pd.concat([old, df], ignore_index=True).sort_values("BAS_DD", kind="stable", ignore_index=True)
        df.to_parquet(f, index=False)
        print(f"  {mo}: {df['BAS_DD'].nunique()}거래일 · {len(df)}행 (새로 {len(want)}일)", flush=True)


if __name__ == "__main__":
    main()
