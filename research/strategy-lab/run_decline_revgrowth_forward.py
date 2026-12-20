#!/usr/bin/env python3
"""쇠퇴 종목 안 매출 성장 순위 forward 기록기. 사전등록: findings/decline-revgrowth-forward-preregistration-2026-12.md (문서가 코드보다 우선).

    python research/strategy-lab/run_decline_revgrowth_forward.py                 # 월간 점검: 새 신호·성숙 달을 추가 전용으로 기록 (IC 값은 출력하지 않는다)
    python research/strategy-lab/run_decline_revgrowth_forward.py --dry-run --date 2026-10-01   # 기계 점검: 건수만, 아무것도 쓰지 않는다
    python research/strategy-lab/run_decline_revgrowth_forward.py --judge         # 판정 달 수 전에는 건수·거부
    python research/strategy-lab/run_decline_revgrowth_forward.py --selftest

정의(사전등록 §2~4):
  모집단 = A2a ∪ A2b · 신호일 거래량 > 0 · 직전 20거래일 평균 종가×거래량 ≥ 1억 (run_quality_forward 와 같은 함수).
  g0 = 최신 회계연도 매출 / 전 해 − 1, g1 = 한 해 앞당긴 값 (A3 PIT, 최대 사업연도·같은 해 마지막 정정본). 전 해 매출 ≤ 0·결측이면 결측.
  쇠퇴 = g0 < 0 ∧ g1 < 0, 30 미만이면 표본 부족 달.
  F1 = 월별 Spearman(g0, 보유 수익률), 판정 = Newey-West(지연 6, Bartlett) 단측 t.
  판정 달 = 2027-01 신호부터(2026-09~12 는 다리 칸, 기록 전용). 단계 12(p<0.001 조기)·24(p<0.05)·36(연장 1회).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_quality_forward as qf  # noqa: E402  (가격·A3·PIT·수익·기록 도구 재사용)

REPO = qf.REPO
REPORT = HERE / "reports" / "2026-12-decline-revgrowth-forward"
RECORDS = REPORT / "records.jsonl"
PREREG = HERE / "findings" / "decline-revgrowth-forward-preregistration-2026-12.md"
FIRST_SIGNAL_MONTH = "2026-09"          # 다리 칸 포함 기록 시작
JUDGE_FROM_MONTH = "2027-01"
MIN_DECL = 30
NW_LAG = 6
COST_RT = 0.00335
DEF = ("pop: vol>0, mean20(close*vol)>=1e8 (qf.build pop); g0 rev fy/fy-1 -1, g1 fy-1/fy-2 -1, PIT max fy latest af, prev rev<=0 null; "
       "decl g0<0 & g1<0, <30 thin; F1 spearman(g0, ret) avg rank; entry close t+1, exit close monthFirst(m+1), fallback last avail; "
       "mature at monthFirst(m+2); judge from 2027-01, NW lag6 bartlett one-sided t df n-1")
DEF_HASH = hashlib.sha256(DEF.encode()).hexdigest()[:10]
STAGES = {1: (12, 0.001), 2: (24, 0.05), 3: (36, 0.05)}


# ───────────────────── 신호 (순수 함수) ─────────────────────
def growth(recs, as_of):
    """(g0, g1, fy). 그때 몰랐던 재무는 읽지 않는다."""
    cur = qf.select_as_of(recs or [], as_of)
    if cur is None:
        return None, None, None
    rev = {k: (r[5] if r else None) for k, r in ((i, qf.select_fy(recs, cur[1] - i, as_of)) for i in range(3))}

    def g(a, b):
        return None if rev[a] is None or rev[b] is None or rev[b] <= 0 else rev[a] / rev[b] - 1

    return g(0, 1), g(1, 2), cur[1]


def liquid(s, C, V):
    hist = C.loc[:s]
    if len(hist) < qf.LIQ_WINDOW:
        return []
    w = hist.iloc[-qf.LIQ_WINDOW:] * V.loc[:s].iloc[-qf.LIQ_WINDOW:]
    dv = w.mean().where(w.notna().sum() == qf.LIQ_WINDOW)
    traded = V.loc[s] > 0 if s in V.index else pd.Series(dtype=bool)
    return sorted(t for t in C.columns if bool(traded.get(t, False)) and dv.get(t, np.nan) >= qf.LIQ_MIN)


def build_signal(s, C, V, a3):
    cand = liquid(s, C, V)
    decl, fys, nog = {}, {}, 0
    for t in cand:
        g0, g1, fy = growth(a3.get(t), s)
        if g0 is None or g1 is None:
            nog += 1
            continue
        if g0 < 0 and g1 < 0:
            decl[t] = round(g0, 6)
            fys[str(fy)] = fys.get(str(fy), 0) + 1
    return {"type": "signal", "def": DEF_HASH, "signal_date": s, "n_liquid": len(cand), "n_no_growth": nog,
            "n_decl": len(decl), "thin": len(decl) < MIN_DECL, "bridge": s[:7] < JUDGE_FROM_MONTH,
            "fy": dict(sorted(fys.items())), "decl": dict(sorted(decl.items()))}


def ic_of(sig, ret):
    g = pd.Series(sig["decl"], dtype=float)
    r = pd.Series({t: ret[t] for t in g.index}, dtype=float)
    return float(g.rank().corr(r.rank()))


# ───────────────────── 기록 ─────────────────────
def run_update(C, V, a3, month_first, trading_days, existing, today):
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
            sig = build_signal(s, C, V, a3)
            sig["recorded_at"] = today
            sigs[s] = sig
            new.append(sig)
        if s in sigs and s not in matured and i + 2 < len(months):
            exit_, buffer = month_first[months[i + 1]], month_first[months[i + 2]]
            if not (qf.date_ready(C, exit_) and qf.date_ready(C, buffer)):
                continue
            entry = trading_days[trading_days.index(s) + 1]
            ret, flags = qf.stock_returns(C, list(sigs[s]["decl"]), entry, exit_)
            new.append({"type": "mature", "def": DEF_HASH, "signal_date": s, "entry_date": entry, "exit_date": exit_,
                        "recorded_at": today, "flags": flags, "ret": {t: round(v, 6) for t, v in sorted(ret.items())}})
    return new


def cmd_update():
    for p in (Path(__file__).resolve(), PREREG):
        if not qf.committed_clean(p):
            print(f"{p.name} 가 커밋되지 않았거나 수정 중 - 기록하지 않는다")
            return 2
    trading_days, month_first = qf.load_calendar()
    C, V = qf.load_prices(2026)
    existing = qf.read_jsonl(RECORDS)
    new = run_update(C, V, qf.load_a3(), month_first, trading_days, existing, date.today().isoformat())
    qf.append_jsonl(RECORDS, new)
    tot = sum(r["type"] == "mature" for r in existing + new)
    print(f"추가: 신호 {sum(r['type'] == 'signal' for r in new)}달 · 성숙 {sum(r['type'] == 'mature' for r in new)}달"
          f"  (누적 성숙 {tot}달, 가격 마지막 {C.index[-1]})")
    for r in new:
        if r["type"] == "signal":
            print(f"  신호 {r['signal_date']}: 유동 {r['n_liquid']} · 쇠퇴 {r['n_decl']}{' (부족)' if r['thin'] else ''}"
                  f"{' [다리]' if r['bridge'] else ''} · 회계연도 {r['fy']}")
    return 0


def cmd_dry_run(d):
    C, V = qf.load_prices(int(d[:4]) - (1 if d[5:7] == "01" else 0))
    sig = build_signal(d, C, V, qf.load_a3())
    print(f"dry-run {d}: 유동 {sig['n_liquid']} · 성장 결측 {sig['n_no_growth']} · 쇠퇴 {sig['n_decl']} · 회계연도 {sig['fy']}")
    return 0


# ───────────────────── 판정 ─────────────────────
def nw_t(x, lag=NW_LAG):
    """Newey-West(Bartlett) 단측 t·p(평균 > 0, 자유도 n−1)."""
    from scipy import stats
    x = np.asarray(x, float)
    n = len(x)
    if n < 3:
        return float("nan"), float("nan")
    e = x - x.mean()
    s = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    if s <= 0:
        return float("nan"), float("nan")
    t = x.mean() / math.sqrt(s / n)
    return float(t), float(stats.t.sf(t, n - 1))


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
    """판정 불사용: 단순 t · 상위/하위 5분위 − 쇠퇴 등가중 · 반도체 제외 IC · 다리 칸 IC · 연도별 IC."""
    rows = []
    for m in mats:
        s = sigs[m["signal_date"]]
        if s["thin"]:
            continue
        g = pd.Series(s["decl"], dtype=float)
        r = pd.Series({t: m["ret"][t] for t in g.index}, dtype=float)
        q = pd.qcut(g.rank(method="first"), 5, labels=False)
        keep = [t for t in g.index if t not in semi]
        rows.append({"date": m["signal_date"], "bridge": s["bridge"], "ic": ic_of(s, m["ret"]),
                     "top": float(r[q == 4].mean() - r.mean()), "bot": float(r[q == 0].mean() - r.mean()),
                     "ic_ex_semis": float(g[keep].rank().corr(r[keep].rank())) if len(keep) >= MIN_DECL else None})
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    j = df[~df.bridge]
    simple = qf.t_one_sided(j["ic"].tolist()) if len(j) else (None, None, None)
    return {"simple_t": simple[1], "top_minus_decl_ew": float(j["top"].mean()) if len(j) else None,
            "bottom_minus_decl_ew": float(j["bot"].mean()) if len(j) else None,
            "ic_ex_semis_mean": float(j["ic_ex_semis"].dropna().mean()) if j["ic_ex_semis"].notna().any() else None,
            "bridge_ic": df[df.bridge][["date", "ic"]].to_dict("records"),
            "ic_by_year": j.assign(y=j["date"].str[:4]).groupby("y")["ic"].mean().round(4).to_dict()}


def cmd_judge():
    recs = qf.read_jsonl(RECORDS)
    if any(r.get("def") != DEF_HASH for r in recs):
        raise SystemExit("정의 해시가 다른 기록이 있다 - 판정 거부")
    sigs, mats, use = judge_months(recs)
    for stage, (need, alpha) in STAGES.items():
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
        t, p = nw_t(ics)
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

    # 1) 성장률 PIT: 정정본·미래 보고서·전 해 매출 0
    recs = [("2024-03-20", 2023, None, None, None, 100), ("2025-03-20", 2024, None, None, None, 90),
            ("2025-05-01", 2024, None, None, None, 80),                       # 정정본
            ("2026-03-20", 2025, None, None, None, 60)]
    g0, g1, fy = growth(recs, "2025-04-01")
    ok(fy == 2024 and abs(g0 + 0.1) < 1e-12 and g1 is None, f"정정 전 {g0, g1, fy}")
    g0, g1, fy = growth(recs, "2026-04-01")
    ok(fy == 2025 and abs(g0 + 0.25) < 1e-12 and abs(g1 + 0.2) < 1e-12, f"최신·정정본 {g0, g1}")
    ok(growth(recs, "2024-01-01") == (None, None, None), "그때 몰랐던 재무")
    ok(growth([("2025-03-20", 2024, 0, 0, 0, 5), ("2024-03-20", 2023, 0, 0, 0, 0)], "2025-04-01")[0] is None, "전 해 매출 0")
    # 2) 신호: 유동성·쇠퇴 선별·미래 가격 불사용
    days = pd.bdate_range("2026-09-01", periods=60).strftime("%Y-%m-%d").tolist()
    tick = [f"{i:06d}" for i in range(40)]
    C = pd.DataFrame(1000.0, index=days, columns=tick)
    V = pd.DataFrame(1e6, index=days, columns=tick)
    V["000039"] = 10.0                                                         # 비유동
    a3 = {t: [("2026-03-20", 2025, 0, 0, 0, 100 - i), ("2025-03-20", 2024, 0, 0, 0, 110), ("2024-03-20", 2023, 0, 0, 0, 120)]
          for i, t in enumerate(tick)}
    a3["000000"] = [("2026-03-20", 2025, 0, 0, 0, 130), ("2025-03-20", 2024, 0, 0, 0, 110), ("2024-03-20", 2023, 0, 0, 0, 120)]  # 반등 → 쇠퇴 아님
    s = days[30]
    sig = build_signal(s, C, V, a3)
    ok(sig["n_liquid"] == 39 and sig["n_decl"] == 38 and "000000" not in sig["decl"] and not sig["thin"], f"신호 {sig['n_liquid'], sig['n_decl']}")
    ok(sig["bridge"] and sig["fy"] == {"2025": 38}, "다리 칸·회계연도")
    C2 = C.copy(); C2.loc[days[31]:] *= np.linspace(0.1, 9, 60)[:len(days) - 31, None]
    ok(build_signal(s, C2, V, a3) == sig, "신호가 미래 가격을 읽는다")
    # 3) IC 방향
    ret = {t: sig["decl"][t] for t in sig["decl"]}
    ok(abs(ic_of(sig, ret) - 1) < 1e-12, "IC 완전 양")
    # 4) Newey-West: 독립이면 단순 t 와 가깝고, 자기상관이면 더 작다
    rng = np.random.default_rng(0)
    iid = rng.normal(0.05, 0.1, 400)
    ok(abs(nw_t(iid, 0)[0] - qf.t_one_sided(iid)[1] * math.sqrt(400 / 399)) < 1e-9, "지연 0 = 단순 t(분산 n 기준)")
    ar = np.repeat(rng.normal(0.05, 0.1, 40), 10)                              # 10개씩 같은 값 → 강한 자기상관
    ok(nw_t(ar)[0] < qf.t_one_sided(ar)[1], "자기상관이면 NW t 가 작다")
    # 5) 단계 판정
    ok(stage_verdict(1, 0.1, 0.01) == "CONTINUE" and stage_verdict(1, 0.1, 0.0005) == "SUPPORTED", "조기")
    ok(stage_verdict(2, -0.01, 0.6) == "REJECT" and stage_verdict(2, 0.01, 0.2) == "INCONCLUSIVE" and stage_verdict(3, 0.01, 0.2) == "NOT_SUPPORTED", "최종·연장")
    # 6) 판정 달: 다리·부족 달 제외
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
