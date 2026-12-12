"""코스닥 둘째 목요일 강세 forward 확인(C) — findings/kosdaq-expiry-day-forward-preregistration-2026-12.md.
  python research/strategy-lab/run_kosdaq_expiry_day_forward.py [--judge]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from option_expiry_week_explore import COST, expiry_dates, expiry_test

START, MONTHS = "2027-01-01", 60


def main():
    from us_daily_yahoo import load
    r = load("^KQ11")["close"].dropna().pct_change().dropna()
    r = r[r.index >= START]
    months = r.index.to_period("M").nunique()
    if "--judge" not in sys.argv or months <= MONTHS:          # 마지막 달이 끝나야 하므로 <=
        n = len(expiry_dates(r.index, 3, 2)) if len(r) else 0
        print(f"forward {months}개월 · 대상일 {n}일 (판정은 {MONTHS}개월 뒤)" + (" — 판정 거부" if "--judge" in sys.argv else ""))
        return
    r = r[r.index.to_period("M") < r.index.to_period("M")[0] + MONTHS]
    x = expiry_test(r.to_numpy(), r.index.isin(expiry_dates(r.index, 3, 2)))
    ok = 1 - x["p"] <= 0.05 and x["a"] > x["b"] and x["a"] - COST > 0
    print(f"대상일 {x['a']*1e4:+.1f}bp(n={x['n']}) vs {x['b']*1e4:+.1f}bp · 단측 p {1-x['p']:.4f} → {'확인됨' if ok else 'REJECT'}")


if __name__ == "__main__":
    main()
