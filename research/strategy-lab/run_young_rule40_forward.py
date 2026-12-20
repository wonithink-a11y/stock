#!/usr/bin/env python3
"""신생 기업 안 '40 규칙' 순위 forward 기록기. 사전등록: findings/young-rule40-forward-preregistration-2026-12.md (문서가 코드보다 우선).

    python research/strategy-lab/run_young_rule40_forward.py                 # 월간 점검: 새 신호·성숙 달을 추가 전용으로 기록 (IC 값은 출력하지 않는다)
    python research/strategy-lab/run_young_rule40_forward.py --dry-run --date 2026-12-01   # 기계 점검: 건수만, 아무것도 쓰지 않는다
    python research/strategy-lab/run_young_rule40_forward.py --judge         # 판정 달 수 전에는 건수·거부
    python research/strategy-lab/run_young_rule40_forward.py --selftest

정의(사전등록 §2~4):
  모집단 = A2a ∪ A2b · 신호일 거래량 > 0 · 직전 20거래일 평균 종가×거래량 ≥ 1억 (dr.liquid).
  상장일 = A1a listedAt, 없으면 A2a ∪ A2b 첫 거래일. Y = 신호일 − 상장일 ≤ 5×365 ∧ 최신 매출 > 0.
  40규칙 = g0×100 + opm×100 (g0 = dr.growth, opm = qf.opm_of, A3 PIT). 둘 중 하나 결측이면 결측. Y 안 < 30 이면 표본 부족 달.
  F1 = 월별 Spearman(40규칙, 보유 수익률), 판정 = Newey-West(지연 6, Bartlett) 단측 t. 판정 달 2027-01~, 단계 12(p<0.001)·24(p<0.05)·36.
  기록에는 종목별 g0·opm·시장만 저장하고 순위·IC 는 판정 때 계산한다.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_quality_forward as qf  # noqa: E402
import run_decline_revgrowth_forward as dr  # noqa: E402

REPO = qf.REPO
REPORT = HERE / "reports" / "2026-12-young-rule40-forward"
RECORDS = REPORT / "records.jsonl"
PREREG = HERE / "findings" / "young-rule40-forward-preregistration-2026-12.md"
A1A = REPO / "data" / "backfill" / "universe" / "a1a" / "current.jsonl"
FIRST_SIGNAL_MONTH = "2026-09"
JUDGE_FROM_MONTH = "2027-01"
MIN_Y = 30
YOUNG_DAYS = 5 * 365
NW_LAG = 6
COST_RT = 0.00335
DEF = ("pop: vol>0, mean20(close*vol)>=1e8 (dr.liquid); listed = a1a listedAt else first a2a|a2b date; Y age<=1825d & rev>0; "
       "rule40 = g0*100 + opm*100 (dr.growth, qf.opm_of, PIT), null if any null; <30 thin; F1 spearman(rule40, ret) avg rank; "
       "entry close t+1, exit close monthFirst(m+1), fallback last avail; mature at monthFirst(m+2); "
       "judge from 2027-01, NW lag6 bartlett one-sided t df n-1")
DEF_HASH = hashlib.sha256(DEF.encode()).hexdigest()[:10]
STAGES = {1: (12, 0.001), 2: (24, 0.05), 3: (36, 0.05)}


# ───────────────────── 데이터 ─────────────────────
def load_a1a():
    lst, mkt = {}, {}
    with open(A1A, encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("listedAt"):
                lst[r["ticker"]] = r["listedAt"]
            mkt[r["ticker"]] = r.get("market")
    return lst, mkt


def first_trade_dates(tickers):
    """A1a 상장일이 없는 종목만 A2a ∪ A2b 전 연도에서 첫 거래일을 찾는다."""
    want, out = set(tickers), {}
    if not want:
        return out
    for base in qf.PRICE_DIRS:
        for f in sorted(base.glob("[0-9][0-9][0-9][0-9].jsonl.gz")):
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    d = json.loads(line)
                    t = d["ticker"]
                    if t in want and (t not in out or d["date"] < out[t]):
                        out[t] = d["date"]
    return out


# ───────────────────── 신호 (순수 함수) ─────────────────────
def features(recs, as_of):
    """(g0, opm, rev>0 여부, fy). 그때 몰랐던 재무는 읽지 않는다."""
    cur = qf.select_as_of(recs or [], as_of)
    if cur is None:
        return None, None, False, None
    g0, _, fy = dr.growth(recs, as_of)
    return g0, qf.opm_of(cur), bool(cur[5] is not None and cur[5] > 0), fy


def is_young(listed, s):
    return listed is not None and (date.fromisoformat(s) - date.fromisoformat(listed[:10])).days <= YOUNG_DAYS


def build_signal(s, C, V, a3, listed, market):
    cand = dr.liquid(s, C, V)
    rows, fys, n_young, n_null = {}, {}, 0, 0
    for t in cand:
        if not is_young(listed.get(t), s):
            continue
        g0, opm, rev_pos, fy = features(a3.get(t), s)
        if not rev_pos:
            continue
        n_young += 1
        if g0 is None or opm is None:
            n_null += 1
            continue
        rows[t] = [round(g0, 6), round(opm, 6), market.get(t)]
        fys[str(fy)] = fys.get(str(fy), 0) + 1
    return {"type": "signal", "def": DEF_HASH, "signal_date": s, "n_liquid": len(cand), "n_young": n_young,
            "n_null": n_null, "n_scored": len(rows), "thin": len(rows) < MIN_Y, "bridge": s[:7] < JUDGE_FROM_MONTH,
            "fy": dict(sorted(fys.items())), "rows": dict(sorted(rows.items()))}


def rule40(sig):
    return pd.Series({t: v[0] * 100 + v[1] * 100 for t, v in sig["rows"].items()}, dtype=float)


def ic_of(sig, ret, col=None):
    x = rule40(sig) if col is None else pd.Series({t: v[col] for t, v in sig["rows"].items()}, dtype=float)
    r = pd.Series({t: ret[t] for t in x.index}, dtype=float)
    return float(x.rank().corr(r.rank()))


# ───────────────────── 기록 ─────────────────────
def run_update(C, V, a3, listed, market, month_first, trading_days, existing, today):
    for r in existing:
        if r.get("def") != DEF_HASH:
            raise SystemExit(f"기존 기록의 정의 해시({r.get('def')})가 현재({DEF_HASH})와 다르다 - 중단")
    sigs = {r["signal_date"]: r for r in existing if r["type"] == "signal"}
    matured = {r["signal_date"] for r in existing if r["type"] == "mature"}
    months = qf.months_from(month_first, FIRST_SIGNAL_MONTH)
    new = []
    for i, m in enumerate(months):
        s = month_first[m]
        if s not in sigs and qf.date_ready(C, s):
            sig = build_signal(s, C, V, a3, listed, market)
            sig["recorded_at"] = today
            sigs[s] = sig
            new.append(sig)
        if s in sigs and s not in matured and i + 2 < len(months):
            exit_, buffer = month_first[months[i + 1]], month_first[months[i + 2]]
            if not (qf.date_ready(C, exit_) and qf.date_ready(C, buffer)):
                continue
            entry = trading_days[trading_days.index(s) + 1]
            ret, flags = qf.stock_returns(C, list(sigs[s]["rows"]), entry, exit_)
            new.append({"type": "mature", "def": DEF_HASH, "signal_date": s, "entry_date": entry, "exit_date": exit_,
                        "recorded_at": today, "flags": flags, "ret": {t: round(v, 6) for t, v in sorted(ret.items())}})
    return new


def listing_map(C):
    lst, mkt = load_a1a()
    lst.update(first_trade_dates([t for t in C.columns if t not in lst]))
    return lst, mkt


def cmd_update():
    for p in (Path(__file__).resolve(), PREREG):
        if not qf.committed_clean(p):
            print(f"{p.name} 가 커밋되지 않았거나 수정 중 - 기록하지 않는다")
            return 2
    trading_days, month_first = qf.load_calendar()
    C, V = qf.load_prices(2026)
    lst, mkt = listing_map(C)
    existing = qf.read_jsonl(RECORDS)
    new = run_update(C, V, qf.load_a3(), lst, mkt, month_first, trading_days, existing, date.today().isoformat())
    qf.append_jsonl(RECORDS, new)
    tot = sum(r["type"] == "mature" for r in existing + new)
    print(f"추가: 신호 {sum(r['type'] == 'signal' for r in new)}달 · 성숙 {sum(r['type'] == 'mature' for r in new)}달"
          f"  (누적 성숙 {tot}달, 가격 마지막 {C.index[-1]})")
    for r in new:
        if r["type"] == "signal":
            print(f"  신호 {r['signal_date']}: 유동 {r['n_liquid']} · 신생 {r['n_young']} · 점수 {r['n_scored']}"
                  f"{' (부족)' if r['thin'] else ''}{' [다리]' if r['bridge'] else ''} · 회계연도 {r['fy']}")
    return 0


def cmd_dry_run(d):
    C, V = qf.load_prices(int(d[:4]) - (1 if d[5:7] == "01" else 0))
    lst, mkt = listing_map(C)
    sig = build_signal(d, C, V, qf.load_a3(), lst, mkt)
    print(f"dry-run {d}: 유동 {sig['n_liquid']} · 신생 {sig['n_young']} · 결측 {sig['n_null']} · 점수 {sig['n_scored']} · 회계연도 {sig['fy']}")
    return 0


# ───────────────────── 판정 ─────────────────────
def stage_verdict(stage, mean, p):
    if p < STAGES[stage][1]:
        return "SUPPORTED"
    if stage == 1:
        return "CONTINUE"
    if mean <= 0:
        return "REJECT"
    return "INCONCLUSIVE" if stage == 2 else "NOT_SUPPORTED"


def judge_months(recs):
    sigs = {r["signal_date"]: r for r in recs if r["type"] == "signal"}
    mats = sorted((r for r in recs if r["type"] == "mature"), key=lambda r: r["signal_date"])
    use = [m for m in mats if not sigs[m["signal_date"]]["bridge"] and not sigs[m["signal_date"]]["thin"]]
    return sigs, mats, use


def record_only(sigs, mats, semi):
    rows, prev = [], None
    for m in mats:
        s = sigs[m["signal_date"]]
        if s["thin"]:
            continue
        x = rule40(s)
        r = pd.Series({t: m["ret"][t] for t in x.index}, dtype=float)
        pr = x.rank(pct=True)
        top = set(x.index[pr > 0.8])
        turn = 0.0 if prev is None else len(top - prev) / max(len(top), 1)
        prev = top
        row = {"date": m["signal_date"], "bridge": s["bridge"], "ic": ic_of(s, m["ret"]),
               "ic_g0": ic_of(s, m["ret"], 0), "ic_opm": ic_of(s, m["ret"], 1), "turn": turn,
               "top": float(r[pr > 0.8].mean() - r.mean()), "bot": float(r[pr <= 0.2].mean() - r.mean())}
        for name, keep in (("ic_kospi", [t for t in x.index if s["rows"][t][2] == "KOSPI"]),
                           ("ic_kosdaq", [t for t in x.index if s["rows"][t][2] == "KOSDAQ"]),
                           ("ic_ex_semis", [t for t in x.index if t not in semi])):
            row[name] = float(x[keep].rank().corr(r[keep].rank())) if len(keep) >= MIN_Y else None
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    j = df[~df.bridge]
    mean = lambda c: float(j[c].dropna().mean()) if len(j) and j[c].notna().any() else None  # noqa: E731
    return {"simple_t": qf.t_one_sided(j["ic"].tolist())[1] if len(j) else None,
            "top_minus_Y_gross": mean("top"), "top_turnover": mean("turn"),
            "top_minus_Y_net": (mean("top") - COST_RT * mean("turn")) if len(j) else None, "bottom_minus_Y": mean("bot"),
            "ic_g0": mean("ic_g0"), "ic_opm": mean("ic_opm"), "ic_kospi": mean("ic_kospi"), "ic_kosdaq": mean("ic_kosdaq"),
            "ic_ex_semis": mean("ic_ex_semis"), "bridge_ic": df[df.bridge][["date", "ic"]].to_dict("records"),
            "ic_by_year": j.assign(y=j["date"].str[:4]).groupby("y")["ic"].mean().round(4).to_dict()}


def cmd_judge():
    recs = qf.read_jsonl(RECORDS)
    if any(r.get("def") != DEF_HASH for r in recs):
        raise SystemExit("정의 해시가 다른 기록이 있다 - 판정 거부")
    sigs, mats, use = judge_months(recs)
    for stage, (need, _) in STAGES.items():
        path = REPORT / f"judge-stage{stage}.json"
        if path.exists():
            prev = json.loads(path.read_text(encoding="utf-8"))
            if prev["verdict"] in ("SUPPORTED", "REJECT", "NOT_SUPPORTED"):
                print(f"단계 {stage} 에서 이미 종결: {prev['verdict']}")
                return 0
            continue
        if len(use) < need:
            print(f"단계 {stage}: 판정 달 {len(use)}(필요 {need}) - 아직 판정하지 않는다")
            return 0
        if stage == 3 and json.loads((REPORT / "judge-stage2.json").read_text(encoding="utf-8"))["verdict"] != "INCONCLUSIVE":
            print("단계 2 가 INCONCLUSIVE 가 아니라 연장하지 않는다")
            return 0
        part = use[:need]
        ics = [ic_of(sigs[m["signal_date"]], m["ret"]) for m in part]
        t, p = dr.nw_t(ics, NW_LAG)
        res = {"stage": stage, "def": DEF_HASH, "computed_at": date.today().isoformat(), "months": [m["signal_date"] for m in part],
               "ic_mean": float(np.mean(ics)), "nw_t": t, "p": p, "verdict": stage_verdict(stage, float(np.mean(ics)), p),
               "record_only": record_only(sigs, mats, qf.semi_set())}
        path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"단계 {stage} 판정 기록: {path.relative_to(REPO)}  {res['verdict']}")
        return 0
    print("모든 단계 판정이 이미 기록돼 있다")
    return 0


# ───────────────────── selftest ─────────────────────
def selftest():
    def ok(c, msg):
        if not c:
            print("selftest 실패:", msg); sys.exit(1)

    # 1) 특성 PIT: 정정본·미래 보고서·매출 0
    recs = [("2024-03-20", 2023, 1, 10, 10, 100), ("2025-03-20", 2024, 1, 10, 12, 120),
            ("2025-05-01", 2024, 1, 10, 30, 150),                      # 정정본
            ("2026-03-20", 2025, 1, 10, 0, 300)]
    g0, opm, rp, fy = features(recs, "2025-04-01")
    ok(fy == 2024 and abs(g0 - 0.2) < 1e-12 and abs(opm - 0.1) < 1e-12 and rp, f"정정 전 {g0, opm}")
    g0, opm, rp, fy = features(recs, "2025-06-01")
    ok(abs(g0 - 0.5) < 1e-12 and abs(opm - 0.2) < 1e-12, f"정정본 {g0, opm}")
    ok(features(recs, "2024-01-01") == (None, None, False, None), "그때 몰랐던 재무")
    ok(features([("2025-03-20", 2024, 1, 1, 1, 0)], "2025-04-01")[2] is False, "매출 0 은 Y 아님")
    # 2) 신생 판정 경계
    ok(is_young("2021-12-02", "2026-12-01") and not is_young("2021-11-30", "2026-12-01") and not is_young(None, "2026-12-01"), "5년 경계")
    # 3) 신호: 유동성·신생·결측·미래 가격 불사용
    days = pd.bdate_range("2026-09-01", periods=60).strftime("%Y-%m-%d").tolist()
    tick = [f"{i:06d}" for i in range(45)]
    C = pd.DataFrame(1000.0, index=days, columns=tick)
    V = pd.DataFrame(1e6, index=days, columns=tick)
    V["000044"] = 10.0                                                   # 비유동
    a3 = {t: [("2026-03-20", 2025, 1, 10, 5 + i, 100 + i), ("2025-03-20", 2024, 1, 10, 5, 100)] for i, t in enumerate(tick)}
    a3["000001"] = [("2026-03-20", 2025, 1, 10, 5, 100)]                 # 전 해 없음 → 결측
    listed = {t: "2023-01-01" for t in tick}
    listed["000000"] = "2010-01-01"                                      # 오래된 종목
    mkt = {t: "KOSDAQ" for t in tick}
    s = days[30]
    sig = build_signal(s, C, V, a3, listed, mkt)
    ok(sig["n_liquid"] == 44 and sig["n_young"] == 43 and sig["n_null"] == 1 and sig["n_scored"] == 42 and not sig["thin"],
       f"신호 {sig['n_liquid'], sig['n_young'], sig['n_null'], sig['n_scored']}")
    ok("000000" not in sig["rows"] and "000001" not in sig["rows"] and sig["bridge"] and sig["fy"] == {"2025": 42}, "선별·다리·회계연도")
    C2 = C.copy(); C2.loc[days[31]:] *= np.linspace(0.1, 9, 60)[:len(days) - 31, None]
    ok(build_signal(s, C2, V, a3, listed, mkt) == sig, "신호가 미래 가격을 읽는다")
    # 4) IC 방향
    x = rule40(sig)
    ok(abs(ic_of(sig, x.to_dict()) - 1) < 1e-12, "IC 완전 양")
    # 5) 단계·판정 달
    ok(stage_verdict(1, 0.1, 0.01) == "CONTINUE" and stage_verdict(1, 0.1, 0.0005) == "SUPPORTED", "조기")
    ok(stage_verdict(2, -0.01, 0.6) == "REJECT" and stage_verdict(2, 0.01, 0.2) == "INCONCLUSIVE" and stage_verdict(3, 0.01, 0.2) == "NOT_SUPPORTED", "최종·연장")
    recs2 = [{"type": "signal", "signal_date": "2026-12-01", "bridge": True, "thin": False},
             {"type": "signal", "signal_date": "2027-01-04", "bridge": False, "thin": True},
             {"type": "signal", "signal_date": "2027-02-02", "bridge": False, "thin": False}] + \
            [{"type": "mature", "signal_date": d} for d in ("2026-12-01", "2027-01-04", "2027-02-02")]
    ok([m["signal_date"] for m in judge_months(recs2)[2]] == ["2027-02-02"], "다리·부족 달은 판정에서 뺀다")
    print("selftest ok")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--date")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.dry_run:
        if not a.date:
            ap.error("--dry-run 은 --date 가 필요하다")
        return cmd_dry_run(a.date)
    return cmd_judge() if a.judge else cmd_update()


if __name__ == "__main__":
    sys.exit(main())
