#!/usr/bin/env python3
"""점수체계 평가 계약 E1 — 난수 점수 영분포(문턱표) 산출. 모델을 평가하지 않는다.

초안: docs/control/점수체계-평가계약-E1-사전등록-초안-2026-12-20.md §9. 입력 = A5 PIT 패널(KR)의 날짜별 횡단면 + 이후 20일 수익(fwd.d20).
점수는 전부 난수(날짜마다 독립 무작위 순위) — 어떤 모델의 점수도 읽지 않는다. 출력 = 지표별 영분포 95·99 백분위(단측 우측).

고정(실행 전): 시드 20261220 · 반복 1000 · 지평 d20 · 모집단 = (ACTIVE|DELISTED 라벨) ∧ NORMAL ∧ fin 있음 ∧ 가치·기술 축 있음 ∧ fwdStatus.d20 OK,
날짜당 ≥ 30종목 (DELISTED 는 종목의 *최종* 상태 라벨이라 신호일에 거래 중이던 행도 포함 — ACTIVE 만 쓰면 사후 생존자만 남는 편향) · 상위 N = 20 · 5분위 · NW lag 4 · 구간 TRAIN ≤2022-06-30 / VALID ≤2024-01-01 / TEST 이후.
    python research/strategy-lab/score_eval_null.py            # 실행, .cache/score-eval-null/ 에 저장
    python research/strategy-lab/score_eval_null.py --selftest
"""
import argparse, glob, gzip, json, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
PANEL = HERE.parent.parent / "data" / "backfill" / "scores"
OUT = HERE / ".cache" / "score-eval-null"
SEED, REPS, TOPN, MINN, LAG = 20261220, 1000, 20, 30, 4
SEGS = {"TRAIN": ("", "2022-06-30"), "VALID": ("2022-06-30", "2024-01-01"), "TEST": ("2024-01-01", "9999-99-99"), "ALL": ("", "9999-99-99")}  # (lo, hi] 날짜 문자열
STATS = ["ic", "top20", "q5q1", "trend"]


def load():
    """날짜별 (fwd d20 배열) — 모집단 필터 적용. 반환 dict date -> np.array, 그리고 집계(제외 건수)."""
    by, tot, kept = {}, 0, 0
    for f in sorted(glob.glob(str(PANEL / "*.jsonl.gz"))):
        for line in gzip.open(f, "rt", encoding="utf-8"):
            r = json.loads(line)
            if "_meta" in r:
                continue
            tot += 1
            c = r.get("c") or {}
            if (r.get("listingStatus") in ("ACTIVE", "DELISTED") and r.get("tradingState") == "NORMAL" and r.get("fin") is not None
                    and c.get("valuation") is not None and c.get("technical") is not None
                    and (r.get("fwdStatus") or {}).get("d20") == "OK" and (r.get("fwd") or {}).get("d20") is not None):
                by.setdefault(r["d"], []).append(r["fwd"]["d20"]); kept += 1
    by = {d: np.array(v, dtype=np.float64) for d, v in by.items() if len(v) >= MINN}
    return by, tot, kept


def nw_t(x, lag=LAG):
    """x: (reps, T) -> NW t (reps,)."""
    T = x.shape[1]
    m = x.mean(1, keepdims=True); e = x - m
    v = (e * e).sum(1) / T
    for k in range(1, lag + 1):
        w = 1 - k / (lag + 1)
        v = v + 2 * w * (e[:, k:] * e[:, :-k]).sum(1) / T
    return m[:, 0] / np.sqrt(np.maximum(v, 1e-18) / T)


def null_series(by, reps, seed):
    """날짜마다 난수 순위로 지표 4종의 날짜별 값 (reps, T)."""
    rng = np.random.default_rng(seed)
    dates = sorted(by)
    S = {k: np.zeros((reps, len(dates))) for k in STATS}
    for j, d in enumerate(dates):
        f = by[d]; n = len(f)
        fr = f.argsort().argsort().astype(np.float64); frc = fr - fr.mean()
        nr = np.sqrt(n * (n * n - 1) / 12.0)
        perm = rng.random((reps, n)).argsort(axis=1)
        r = np.empty_like(perm); np.put_along_axis(r, perm, np.broadcast_to(np.arange(n), perm.shape), axis=1)
        S["ic"][:, j] = (r - (n - 1) / 2.0) @ frc / (nr * np.sqrt((frc ** 2).sum()))
        pm = f.mean()
        S["top20"][:, j] = ((r >= n - TOPN).astype(np.float64) @ f) / TOPN - pm
        q = (r * 5) // n
        qm = np.stack([((q == k).astype(np.float64) @ f) / np.maximum((q == k).sum(1), 1) - pm for k in range(5)], axis=1)
        S["q5q1"][:, j] = qm[:, 4] - qm[:, 0]
        S["trend"][:, j] = qm @ np.array([-2, -1, 0, 1, 2.0]) / 10.0
    return dates, S


def summarize(dates, S):
    out = {}
    for seg, (a, b) in SEGS.items():
        idx = [i for i, d in enumerate(dates) if a < d <= b]
        if len(idx) < 10:
            continue
        row = {"dates": len(idx)}
        for k in STATS:
            x = S[k][:, idx]
            mean, t = x.mean(1), nw_t(x)
            row[k] = {"mean_p95": float(np.percentile(mean, 95)), "mean_p99": float(np.percentile(mean, 99)),
                      "t_p95": float(np.percentile(t, 95)), "t_p99": float(np.percentile(t, 99)),
                      "mean_sd": float(mean.std())}
        out[seg] = row
    return out


def selftest():
    by = {f"2020-01-{i+1:02d}": np.random.default_rng(i).normal(0, 0.1, 300) for i in range(30)}
    dates, S = null_series(by, 200, 1)
    s = summarize(dates, S)["ALL"]
    assert abs(S["ic"].mean()) < 0.01 and abs(S["trend"].mean()) < 0.01   # 난수 점수의 기대값 ≈ 0
    assert s["ic"]["t_p95"] < 3 and s["ic"]["t_p95"] > 0.5
    a = nw_t(np.random.default_rng(0).normal(size=(2000, 200)))
    assert 1.4 < np.percentile(a, 95) < 1.9                               # 독립 표준정규의 t p95 ≈ 1.645
    d2, S2 = null_series(by, 200, 1)
    assert (S2["ic"] == S["ic"]).all()                                     # 시드 재현
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--selftest", action="store_true"); a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit()
    t0 = time.time()
    by, tot, kept = load()
    dates = sorted(by)
    print(f"패널 행 {tot:,} → 모집단 {kept:,}({kept/tot:.1%}) · 날짜 {len(dates)} ({dates[0]} ~ {dates[-1]}) · 날짜당 종목 중앙 {int(np.median([len(by[d]) for d in dates]))}")
    ds, S = null_series(by, REPS, SEED)
    res = dict(seed=SEED, reps=REPS, topN=TOPN, lag=LAG, horizon="d20", panelRows=tot, population=kept, dates=len(ds),
               firstDate=ds[0], lastDate=ds[-1], segments=summarize(ds, S), seconds=round(time.time() - t0, 1))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "null-thresholds.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for seg, row in res["segments"].items():
        print(seg, row["dates"], {k: (round(row[k]["mean_p95"], 5), round(row[k]["t_p95"], 2)) for k in STATS})
    print("saved", OUT / "null-thresholds.json", res["seconds"], "s")
