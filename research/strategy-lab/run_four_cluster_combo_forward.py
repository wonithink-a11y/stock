#!/usr/bin/env python3
"""네 무리 대표 순위평균(C4) forward 기록기. 사전등록: findings/four-cluster-combo-forward-preregistration-2026-12.md (문서가 코드보다 우선).

    python research/strategy-lab/run_four_cluster_combo_forward.py                 # 월간 점검: 새 신호·성숙 달을 추가 전용으로 기록 (IC 값은 출력하지 않는다)
    python research/strategy-lab/run_four_cluster_combo_forward.py --dry-run --date 2026-10-01   # 기계 점검: 건수만, 아무것도 쓰지 않는다
    python research/strategy-lab/run_four_cluster_combo_forward.py --judge         # 판정 달 수 전에는 건수·거부
    python research/strategy-lab/run_four_cluster_combo_forward.py --selftest

정의(사전등록 §2~4):
  모집단 = A2a ∪ A2b · 신호일 거래량 > 0 · 직전 20거래일 평균 종가×거래량 ≥ 1억 (쇠퇴 forward 의 liquid 그대로).
  원시 신호(좋은 쪽 = +): psr = −(종가 × A3c 발행주식수(PIT 최신) / A3 최신 매출, 매출 ≤ 0 결측) · roec = qf.factors 5년 ROE 최솟값
    · vol = −std(로그수익률 60거래일, 최소 20) · rev = −(종가/21거래일 전 − 1).
  C4 = 날짜별 백분위 순위(동점 평균)의 평균, 4개 중 3개 이상. V = psr 순위. 공통 행 = C4·V 둘 다 있음, < 100 이면 표본 부족 달.
  F1 = 월별 Spearman(C4, 보유 수익률) · F2 = 월별 [Spearman(C4) − Spearman(V)], 판정 = Newey-West(지연 6, Bartlett) 단측 t, 칸마다 α/2.
  판정 달 = 2027-01 신호부터(2026-09~12 는 다리 칸). 단계 12(p<0.0005 조기)·24(p<0.025)·36(연장 1회), 칸마다 따로.
  기록에는 원시 신호만 저장하고 순위·IC 는 판정 때 계산한다(같은 순수 함수).
"""
from __future__ import annotations

import argparse
import gzip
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
import run_quality_forward as qf  # noqa: E402  (가격·A3·PIT·수익·기록 도구)
import run_decline_revgrowth_forward as dr  # noqa: E402  (liquid·Newey-West)

REPO = qf.REPO
REPORT = HERE / "reports" / "2026-12-four-cluster-combo-forward"
RECORDS = REPORT / "records.jsonl"
PREREG = HERE / "findings" / "four-cluster-combo-forward-preregistration-2026-12.md"
A3C_DIR = REPO / "data" / "backfill" / "fundamentals" / "a3c"
A1A = REPO / "data" / "backfill" / "universe" / "a1a" / "current.jsonl"
FIRST_SIGNAL_MONTH = "2026-09"          # 다리 칸 포함 기록 시작
JUDGE_FROM_MONTH = "2027-01"
MIN_ROWS = 100
NW_LAG = 6
COST_RT = 0.00335
SIGS = ("psr", "roec", "vol", "rev")
DEF = ("pop: vol>0, mean20(close*vol)>=1e8 (dr.liquid); psr -(close*a3c istcTotqy PIT latest af / a3 rev latest fy PIT), rev<=0 null; "
       "roec qf.factors min roe 5fy eq<=0 -inf; vol -std(logret,60,min20); rev -(close/close[-21]-1); pct rank avg ties; "
       "C4 mean of >=3/4 ranks, V psr rank, common rows <100 thin; F1 spearman(C4,ret), F2 spearman(C4)-spearman(V); "
       "entry close t+1, exit close monthFirst(m+1), fallback last avail; mature at monthFirst(m+2); "
       "judge from 2027-01, NW lag6 bartlett one-sided t df n-1, per cell alpha/2")
DEF_HASH = hashlib.sha256(DEF.encode()).hexdigest()[:10]
STAGES = {1: (12, 0.0005), 2: (24, 0.025), 3: (36, 0.025)}
CELLS = ("F1", "F2")


# ───────────────────── 데이터 ─────────────────────
def load_a3c():
    """ticker -> [(availableFrom, 발행주식수)] 오름차순."""
    out = {}
    for f in sorted(A3C_DIR.glob("[0-9][0-9][0-9][0-9].jsonl.gz")):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                if not r.get("ticker") or not r.get("istcTotqy") or not r.get("availableFrom"):
                    continue
                af = str(r["availableFrom"])
                af = f"{af[:4]}-{af[4:6]}-{af[6:]}" if len(af) == 8 and af.isdigit() else af
                out.setdefault(r["ticker"], []).append((af, float(r["istcTotqy"])))
    return {t: sorted(v) for t, v in out.items()}


def shares_as_of(recs, as_of):
    best = None
    for af, n in recs or []:
        if af <= as_of:
            best = n                     # 오름차순 → 마지막이 최신(같은 날은 뒤 줄)
    return best


# ───────────────────── 신호 (순수 함수) ─────────────────────
def raw_signals(s, C, V, a3, a3c):
    """유동 종목별 원시 신호 4개(좋은 쪽 = +)와 회계연도. 신호일 이후 가격·재무를 읽지 않는다."""
    cand = dr.liquid(s, C, V)
    hist = C.loc[:s, cand]
    lr = np.log(hist / hist.shift(1)).iloc[-60:]
    vol = lr.std().where(lr.notna().sum() >= 20)
    rev = hist.iloc[-1] / hist.iloc[-22] - 1 if len(hist) >= 22 else pd.Series(np.nan, index=cand)
    out, fys = {}, {}
    for t in cand:
        recs = a3.get(t)
        cur = qf.select_as_of(recs or [], s)
        _, _, roec, fy = qf.factors(recs, s)
        sh = shares_as_of(a3c.get(t), s)
        psr = None
        if cur is not None and cur[5] is not None and cur[5] > 0 and sh:
            psr = -(float(C.at[s, t]) * sh / cur[5])
        row = [psr, None if roec is None else (-1e9 if roec == -math.inf else roec),
               None if pd.isna(vol.get(t)) else -float(vol[t]), None if pd.isna(rev.get(t)) else -float(rev[t])]
        out[t] = [None if v is None else float(f"{v:.6g}") for v in row]
        if fy is not None:
            fys[str(fy)] = fys.get(str(fy), 0) + 1
    return out, dict(sorted(fys.items()))


def scores(raw):
    """raw: {t: [psr, roec, vol, rev]} → DataFrame(c4, v, c3) on rows; 순위 = 백분위(동점 평균)."""
    df = pd.DataFrame.from_dict(raw, orient="index", columns=list(SIGS), dtype=float)
    R = df.rank(pct=True)
    c4 = R.mean(axis=1).where(R.notna().sum(axis=1) >= 3)
    c3 = R[["psr", "roec", "vol"]].mean(axis=1).where(R[["psr", "roec", "vol"]].notna().sum(axis=1) >= 2)  # 기록 전용
    out = pd.DataFrame({"c4": c4, "v": R["psr"], "c3": c3})
    return out[out.c4.notna() & out.v.notna()]


def build_signal(s, C, V, a3, a3c):
    raw, fys = raw_signals(s, C, V, a3, a3c)
    n_common = len(scores(raw)) if raw else 0
    miss = {k: sum(r[i] is None for r in raw.values()) for i, k in enumerate(SIGS)}
    return {"type": "signal", "def": DEF_HASH, "signal_date": s, "n_liquid": len(raw), "n_common": n_common,
            "thin": n_common < MIN_ROWS, "bridge": s[:7] < JUDGE_FROM_MONTH, "missing": miss, "fy": fys,
            "raw": dict(sorted(raw.items()))}


def spearman(a, b):
    return float(a.rank().corr(b.rank()))


def cells_of(sig, ret):
    S = scores(sig["raw"])
    r = pd.Series({t: ret[t] for t in S.index}, dtype=float)
    ic4, icv = spearman(S.c4, r), spearman(S.v, r)
    return {"F1": ic4, "F2": ic4 - icv}


# ───────────────────── 기록 ─────────────────────
def run_update(C, V, a3, a3c, month_first, trading_days, existing, today):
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
            sig = build_signal(s, C, V, a3, a3c)
            sig["recorded_at"] = today
            sigs[s] = sig
            new.append(sig)
        if s in sigs and s not in matured and i + 2 < len(months):
            exit_, buffer = month_first[months[i + 1]], month_first[months[i + 2]]
            if not (qf.date_ready(C, exit_) and qf.date_ready(C, buffer)):
                continue
            entry = trading_days[trading_days.index(s) + 1]
            ret, flags = qf.stock_returns(C, list(sigs[s]["raw"]), entry, exit_)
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
    new = run_update(C, V, qf.load_a3(), load_a3c(), month_first, trading_days, existing, date.today().isoformat())
    qf.append_jsonl(RECORDS, new)
    tot = sum(r["type"] == "mature" for r in existing + new)
    print(f"추가: 신호 {sum(r['type'] == 'signal' for r in new)}달 · 성숙 {sum(r['type'] == 'mature' for r in new)}달"
          f"  (누적 성숙 {tot}달, 가격 마지막 {C.index[-1]})")
    for r in new:
        if r["type"] == "signal":
            print(f"  신호 {r['signal_date']}: 유동 {r['n_liquid']} · 공통 행 {r['n_common']}{' (부족)' if r['thin'] else ''}"
                  f"{' [다리]' if r['bridge'] else ''} · 결측 {r['missing']} · 회계연도 {r['fy']}")
    return 0


def cmd_dry_run(d):
    C, V = qf.load_prices(int(d[:4]) - (1 if d[5:7] <= "03" else 0))
    sig = build_signal(d, C, V, qf.load_a3(), load_a3c())
    print(f"dry-run {d}: 유동 {sig['n_liquid']} · 공통 행 {sig['n_common']} · 결측 {sig['missing']} · 회계연도 {sig['fy']}")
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


def record_only(sigs, mats, semi, market):
    """판정 불사용: 단순 t · 상위/하위 5분위 − 공통 행 등가중 · 교체율·net · V 같은 지표 · 3신호 IC · 시장별·반도체 제외 IC · 다리 · 연도별."""
    rows, prev_top = [], None
    for m in mats:
        s = sigs[m["signal_date"]]
        if s["thin"]:
            continue
        S = scores(s["raw"])
        r = pd.Series({t: m["ret"][t] for t in S.index}, dtype=float)
        q = pd.qcut(S.c4.rank(method="first"), 5, labels=False)
        qv = pd.qcut(S.v.rank(method="first"), 5, labels=False)
        top = set(S.index[q == 4])
        turn = 0.0 if prev_top is None else len(top - prev_top) / len(top)
        prev_top = top
        c3 = S.c3.dropna()
        row = {"date": m["signal_date"], "bridge": s["bridge"], "f1": spearman(S.c4, r), "f2": spearman(S.c4, r) - spearman(S.v, r),
               "top": float(r[q == 4].mean() - r.mean()), "bot": float(r[q == 0].mean() - r.mean()), "turn": turn,
               "v_top": float(r[qv == 4].mean() - r.mean()), "v_bot": float(r[qv == 0].mean() - r.mean()),
               "ic_c3": spearman(c3, r[c3.index])}
        for name, keep in (("ic_kospi", [t for t in S.index if market.get(t) == "KOSPI"]),
                           ("ic_kosdaq", [t for t in S.index if market.get(t) == "KOSDAQ"]),
                           ("ic_ex_semis", [t for t in S.index if t not in semi])):
            row[name] = spearman(S.c4[keep], r[keep]) if len(keep) >= MIN_ROWS else None
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    j = df[~df.bridge]
    mean = lambda c: float(j[c].dropna().mean()) if len(j) and j[c].notna().any() else None  # noqa: E731
    return {"simple_t": {c: (qf.t_one_sided(j[k].tolist())[1] if len(j) else None) for c, k in (("F1", "f1"), ("F2", "f2"))},
            "top_minus_pop_gross": mean("top"), "top_turnover": mean("turn"),
            "top_minus_pop_net": (mean("top") - COST_RT * mean("turn")) if len(j) else None,
            "bottom_minus_pop": mean("bot"), "v_top_minus_pop": mean("v_top"), "v_bottom_minus_pop": mean("v_bot"),
            "ic_c3_no_reversal": mean("ic_c3"), "ic_kospi": mean("ic_kospi"), "ic_kosdaq": mean("ic_kosdaq"),
            "ic_ex_semis": mean("ic_ex_semis"), "bridge": df[df.bridge][["date", "f1", "f2"]].to_dict("records"),
            "f1_by_year": j.assign(y=j["date"].str[:4]).groupby("y")["f1"].mean().round(4).to_dict()}


def load_market():
    out = {}
    with open(A1A, encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            out[r["ticker"]] = r.get("market")
    return out


def judge_cell(cell, sigs, use, mats):
    for stage, (need, _) in STAGES.items():
        path = REPORT / f"judge-{cell}-stage{stage}.json"
        if path.exists():
            prev = json.loads(path.read_text(encoding="utf-8"))
            if prev["verdict"] in ("SUPPORTED", "REJECT", "NOT_SUPPORTED"):
                return f"{cell}: 단계 {stage} 에서 이미 종결 {prev['verdict']}"
            continue
        if len(use) < need:
            return f"{cell} 단계 {stage}: 판정 달 {len(use)}(필요 {need}) - 아직 판정하지 않는다"
        if stage == 3 and json.loads((REPORT / f"judge-{cell}-stage2.json").read_text(encoding="utf-8"))["verdict"] != "INCONCLUSIVE":
            return f"{cell}: 단계 2 가 INCONCLUSIVE 가 아니라 연장하지 않는다"
        part = use[:need]
        xs = [cells_of(sigs[m["signal_date"]], m["ret"])[cell] for m in part]
        t, p = dr.nw_t(xs, NW_LAG)
        res = {"cell": cell, "stage": stage, "def": DEF_HASH, "computed_at": date.today().isoformat(),
               "months": [m["signal_date"] for m in part], "mean": float(np.mean(xs)), "nw_t": t, "p": p,
               "alpha": STAGES[stage][1], "verdict": stage_verdict(stage, float(np.mean(xs)), p),
               "record_only": record_only(sigs, mats, qf.semi_set(), load_market())}
        path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        return f"{cell} 단계 {stage} 판정 기록: {path.relative_to(REPO)}  {res['verdict']}"
    return f"{cell}: 모든 단계 판정이 이미 기록돼 있다"


def cmd_judge():
    recs = qf.read_jsonl(RECORDS)
    if any(r.get("def") != DEF_HASH for r in recs):
        raise SystemExit("정의 해시가 다른 기록이 있다 - 판정 거부")
    sigs, mats, use = judge_months(recs)
    for cell in CELLS:
        print(judge_cell(cell, sigs, use, mats))
    return 0


# ───────────────────── selftest ─────────────────────
def selftest():
    def ok(c, msg):
        if not c:
            print("selftest 실패:", msg); sys.exit(1)

    # 1) 발행주식수 PIT
    sh = [("2025-03-20", 100.0), ("2026-03-20", 200.0)]
    ok(shares_as_of(sh, "2025-12-31") == 100.0 and shares_as_of(sh, "2026-03-20") == 200.0 and shares_as_of(sh, "2024-01-01") is None, "주식수 PIT")
    # 2) 원시 신호: PSR·반전·변동성 방향, 미래 가격·재무 불사용
    days = pd.bdate_range("2026-06-01", periods=120).strftime("%Y-%m-%d").tolist()
    tick = [f"{i:06d}" for i in range(120)]
    rng = np.random.default_rng(1)
    C = pd.DataFrame(1000 * np.exp(np.cumsum(rng.normal(0, 0.02, (120, 120)), axis=0)), index=days, columns=tick)
    V = pd.DataFrame(1e6, index=days, columns=tick)
    a3 = {t: [("2026-03-20", 2025, 10, 100, 5, 1000.0 + i), ("2025-03-20", 2024, 8, 90, 4, 900.0)] for i, t in enumerate(tick)}
    a3c = {t: [("2026-03-20", 1e3)] for t in tick}
    s = days[80]
    raw, fys = raw_signals(s, C, V, a3, a3c)
    t0 = tick[0]
    ok(abs(raw[t0][0] - (-(C.at[s, t0] * 1e3 / 1000.0))) < 1e-3 * abs(raw[t0][0]), f"PSR {raw[t0][0]}")
    ok(abs(raw[t0][3] - (-(C.at[s, t0] / C[t0].iloc[80 - 21] - 1))) < 1e-5, "1개월반전 = −(종가/21거래일 전 − 1)")
    ok(abs(raw[t0][1] - 0.088888) < 1e-4 and fys == {"2025": 120}, f"ROE지속성 {raw[t0][1]}")
    C2 = C.copy(); C2.loc[days[81]:] *= 5
    a3f = {t: v + [("2026-12-01", 2026, -99, 1, 0, 1.0)] for t, v in a3.items()}
    ok(raw_signals(s, C2, V, a3f, a3c)[0] == raw, "신호가 미래 가격·재무를 읽는다")
    # 3) 점수: 4개 중 3개 이상, V 결측이면 공통 행 제외
    raw2 = {"a": [1, 1, 1, 1], "b": [2, None, 2, 2], "c": [3, None, None, 3], "d": [None, 4, 4, 4]}
    S = scores(raw2)
    ok(list(S.index) == ["a", "b"], f"공통 행 {list(S.index)}")
    # 4) F1·F2 방향: 수익률이 C4 순서면 F1 = 1, V 순서와 같으면 F2 = 0
    sig = {"raw": {f"t{i}": [i, i, i, i] for i in range(10)}}
    ret = {f"t{i}": i / 100 for i in range(10)}
    c = cells_of(sig, ret)
    ok(abs(c["F1"] - 1) < 1e-12 and abs(c["F2"]) < 1e-12, f"칸 {c}")
    sig2 = {"raw": {f"t{i}": [-i, i, i, i] for i in range(10)}}
    ok(cells_of(sig2, ret)["F2"] > 0, "V 가 반대면 F2 양")
    # 5) 신호 레코드·다리·부족
    rec = build_signal(s, C, V, a3, a3c)
    ok(rec["n_common"] == 120 and not rec["thin"] and rec["bridge"] and rec["missing"]["psr"] == 0, f"레코드 {rec['n_common']}")
    # 6) 단계 판정·판정 달
    ok(stage_verdict(1, 0.1, 0.001) == "CONTINUE" and stage_verdict(1, 0.1, 0.0004) == "SUPPORTED", "조기 α/2")
    ok(stage_verdict(2, 0.1, 0.03) == "INCONCLUSIVE" and stage_verdict(2, -0.01, 0.6) == "REJECT" and stage_verdict(3, 0.01, 0.2) == "NOT_SUPPORTED", "최종·연장")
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
