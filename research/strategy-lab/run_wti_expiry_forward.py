"""WTI 만기 창 코스닥 약세 forward 확인(C) — findings/wti-expiry-kosdaq-forward-preregistration-2026-12.md.
  python research/strategy-lab/run_wti_expiry_forward.py [--judge]
매번 야후에서 다시 계산한다(별도 기록 파일 없음). 60개월 전에는 건수만 낸다."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quarter_slot_wti_explore as Q

START, MONTHS = "2026-12-01", 60


def main():
    from us_daily_yahoo import load
    us = load("^GSPC")["close"].dropna().index
    r = load("^KQ11")["close"].dropna().pct_change().dropna()
    r = r[r.index >= START]
    f = Q.expiry_mask(r, us, True)
    months = r.index.to_period("M").nunique()
    if "--judge" not in sys.argv or months <= MONTHS:          # 마지막 달이 끝나야 하므로 <=
        print(f"forward {months}개월 · 대상일 {int(f.sum())}일 (판정은 {MONTHS}개월 뒤)" + (" — 판정 거부" if "--judge" in sys.argv else ""))
        return
    keep = r.index.to_period("M") < r.index.to_period("M")[0] + MONTHS
    x = Q.expiry_test(r.to_numpy()[keep], f[keep])
    net = -2 * x["a"] - Q.COST
    ok = x["p"] <= 0.05 and x["a"] < x["b"] and net > 0
    print(f"대상일 {x['a']*1e4:+.1f}bp(n={x['n']}) vs 나머지 {x['b']*1e4:+.1f}bp · 단측 p {x['p']:.4f} · 2일 숏 net {net*1e4:+.1f}bp → {'확인됨' if ok else 'REJECT'}")


if __name__ == "__main__":
    main()
